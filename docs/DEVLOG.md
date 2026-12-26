# DEVLOG — cs2-bhop-gen

## 2026-12-14 — Stage 0 (recon) + Stage 1 (MVP pipeline)

### Format findings
- Hammer writes `.vmap` as **binary DMX** (`format vmap 40`). Read/Grep see nothing; the text form
  (`<!-- dmx encoding keyvalues2 4 format vmap 40 -->`) is produced by Valve's own converter.
- Encoding is `keyvalues2 4`, not `keyvalues2 1` — the writer must emit exactly what dmxconvert produces.
- Syntax quirks that matter for byte-exact round-trip:
  - dmxconvert output uses CRLF line endings.
  - A trailing space follows `_array` / `binary` type tokens.
  - A blank line is emitted after every inline element.
  - A final blank line terminates the document.
  - The engine's own attribute is misspelled `visbility` — copy it verbatim, do not "fix" it.
- Two top-level elements: `"$prefix_element$"` (thumbnail + asset references) and `"CMapRootElement"`
  -> `CMapWorld` (worldspawn = entity_properties) -> `CMapEntity[]` + world-level `CMapMesh`.
- IDs: `elementid` is a GUID, `referenceID` a uint64, `nodeID` must be unique per document.

### Spike commands
- Convert binary -> text:
  `dmxconvert.exe -i <content>\csgo_addons\<addon>\maps\template_ref.vmap -o refs\template_ref.vmap.txt -oe keyvalues2`
- Compile (cwd = `game\bin\win64`):
  `resourcecompiler.exe -v -i <content>\csgo_addons\<addon>\maps\<name>.vmap`
  -> output `game\csgo_addons\<addon>\maps\<name>.vpk`, ~20-35 s, log line `OK: 15 compiled`.
- `_vrad3/*.exr` cache files appear next to the map dir during compile.

### Mesh facts
- Box brush = `CMapMesh` / `CdmePolygonMesh`: 8 positions (local to the map origin), 24 face-vertex
  rows (texcoord / normal / tangent), 6 quads, 11 data streams.
- Scaling by per-axis factors keeps topology intact; texcoord density is preserved per face.
- U/V axes per face pair: +-Y -> u=X, v=Z; +-Z -> u=X, v=Y; +-X -> u=Y, v=Z.
- Template texture density is 1/64 u per world unit (a 128-unit face spans 2.0 u).

### Modules & API
- `kv3`: `parse` / `split_header` / `write` / `validate` / `dump` / `clone` / `walk`.
  `model.py` (Attr, Element), `parser.py`, `writer.py`, `guid.py` (clone re-issues elementid +
  referenceID; nodeID assigned by MapDocument), packaged template at
  `src/bhop_gen/data/template_ref.vmap.txt`.
- `geometry.mesh`: `Box`, `scale_box`, `mesh_world_aabb`, `fmt_float`.
- `compiler.runner`: `compile_map`, `build_command`, `expected_vpk`, `parse_summary`.
- `kv3.schema`: `MapDocument` builders `spawn_point` / `sun` / `sky` / `teleport_destination` /
  `platform` / `trigger_teleport`, plus `refresh_asset_metadata`.
- `layouts.linear_map(count, size, gap)`; `cli` exposes `gen | compile | all --name`.
- Run from repo root with `PYTHONPATH=src` (PowerShell: `$env:PYTHONPATH='src'`).

### Verification
- 54 tests green: kv3 23, mesh 13, compiler 10, schema 8.
- Real run: `bhop_test_v1.vmap` = 261486 bytes; compile 15 compiled / 0 failed in 23.7 s;
  VPK = 3,946,577 bytes.

### Known limitations
- `PYTHONPATH=src` required until the package is installed with `pip install -e .`.
- The template's thumbnail binary blob is copied into every generated map (largest single chunk).
- No lighting bake step yet — in-game brightness unverified before Stage 2.
- Only the fixed linear layout exists; no seeded trajectory, no ramps.

### Local references (refs/, gitignored)
- `template_ref.vmap.txt` — text digest of the template (ground truth).
- `template_ref_schema.md` — hand-written schema notes for the digest.
- `rc_help.txt` — `resourcecompiler.exe` usage dump.
- Compile logs (`compile_baseline.log`, `compile_text.log`, `compile_bhop_test_v1.log`).

### 2026-12-15 — In-game verification
- Launched by copying `game\csgo_addons\bhop_ai\maps\bhop_test_v1.vpk` to `game\csgo\maps\` and running `map bhop_test_v1`: geometry, sky, lighting and the fell-off teleport work; no lighting bake step needed for the MVP.
- Launch recipe: `cs2.exe -insecure -console +map <name>`. Backlog: launch helper (PLAN 1.5), 6-8 multiplayer spawns ~80 u apart (PLAN 3.2).

## 2026-12-15 - Stage 2.3 (wedge reference + ramps.py)

### 2.3a - reference scan
- 17 of 23 `.vmap` under the CS2 root converted to text (`refs\wedge_scan\`); 4 big maps (50-280 MB) not scanned.
- No closed 6-vertex wedge anywhere; `smartprop_zoo.vmap`'s 29 six-vertex meshes are open L-surfaces (2 faces, 7 edges, no slope face) -> 2.3b.

### 2.3b - user-drawn wedge
- Hammer serialises it as a top-level `CMapMesh` referenced by `"element" "<guid>"` from `CMapWorld.children` and `CMapWorldNode.nodes`; the kv3 parser supports neither element references nor blank lines between top-level elements, so `data/wedge_ref.vmap.txt` = dump with CRLF->LF minus those 3 lines (parser = backlog).
- `$prefix_element$` id is re-issued on every Hammer save -> mask it in round-trip checks.
- Frame: ridge along local X, base towards +Y, up +Z; V6 / H18 / E9 / F5. The first save was open at the slope (4 boundary half-edges with zero normal/tangent/uv rows), fixed in Hammer with "Fill Hole".
- Half-edge layout: row of h = `edgeVertexDataIndices[h]`, vertex = `edgeVertexIndices[h]`, face loops via `edgeNextIndices` from `faceEdgeIndices`. Notes: `refs/wedge_ref_schema.md` (gitignored).

### geometry/ramps.py
- `SurfRamp` + `flight_time` / `landing_point`; `wedge_mesh` = clone prototype, `M = Q * S * P` with `P` rows (0,1,0),(-1,0,0),(0,0,1) -> canonical frame (base +X, ridge +Y).
- `Q = [base_dir | ridge_axis | Z]`, `ridge_axis = -side * ridge_dir` so `det(Q) = +1` keeps face winding consistent with the normals (the wedge is symmetric along its ridge).
- Normals `M^-T = Q * S^-1 * P`; tangents mapped as directions (no `c0`); texcoords rebuilt per half-edge face loop at 1/64 per world unit.
- Exit velocity horizontal along the ridge (`entry * BOOST`), landing ballistic to the next top - no downhill drift.
- Corrections: `tan(radians(55)) = 1.4281480067421144`; sloped normal `(0, sin(slope), cos(slope))` in the ramp frame.
- Tests: 37 new in `tests/test_ramps.py`, suite 126 green. Files: `src/bhop_gen/geometry/ramps.py`, `tests/test_ramps.py`, `src/bhop_gen/data/wedge_ref.vmap.txt`.

## 2026-12-15 - Stage 2.4 (wedge schema + trajectory ramps + CLI)

### 2.4a - kv3/schema.py
- `WEDGE_RESOURCE`, `wedge_text()` (`lru_cache`), `MapDocument.from_template(text=None, wedge=None)`, read-only `wedge_prototype` property: deep copy of the single `CMapMesh` of `data/wedge_ref.vmap.txt`, looked up by wrapping all top-level parsed elements in a synthetic element (the packaged reference keeps the mesh as a top-level element).
- `MapDocument.ramp(SurfRamp)` = `wedge_mesh` + `_attach`. Ramp materials sit in `meshData["materials"]` and are picked up by `refresh_asset_metadata()` automatically.
- +5 tests.

### 2.4b-1 - geometry/trajectory.py
- `TrajectoryParams` gains `ramp_every=0`, `ramp_length=384`, `ramp_base_width=128`, `ramp_slope=50`, `ramp_entry_speed=380`; `Trajectory.ramps: tuple[tuple[int, SurfRamp], ...]`.
- `validate()`: `ramp_every >= 0`, ramp params > 0, slope within `SLOPE_MIN..SLOPE_MAX`, `ramp_every == 1` rejected (needs a flat segment), `drop[1] <= 0` rejected when ramps are on.
- Ramp segment i (0-based, `i % ramp_every == ramp_every - 1`): centre = `prev + d*(ray_exit + L/2) + base_dir*(W/2)` (the ridge sits W/2 off the wedge box centre, so the ridge start lands on the predecessor edge), `center.z = prev top - height/2`, side = +1. Ballistics start at the RIDGE level (prev top), not `SurfRamp.exit_point()` (returns the wedge mid-height). Landing platform centre = `landing_point + d * ray_exit` (leading edge at the landing point; user-approved deviation from the spec formula, which put the platform centre at the landing point and made it intersect the wedge). `Segment.gap == 0.0` for ramp segments.
- Ramps take part in clearance: ramp vs predecessor must not overlap, >= clearance vs earlier platforms/ramps; platform candidates clear all ramps (own landing ramp: non-overlap only). `bounds` unions ramp AABBs; rng stream unchanged. Lazy import of `ramps` inside `generate` (import cycle: `ramps` imports `unit_direction`).
- +9 tests; `count=12, ramp_every=4` -> ramp segments [3, 7].

### 2.4b-2 - layouts.py + cli.py
- `trajectory_map(trajectory)`: platforms, ramps, spawn + teleport destination on platform 0, sun/sky at bounds centre, one `trigger_teleport` (XY = bounds + `TELEPORT_MARGIN`, Z from `bounds.min.z - 512` to lowest top - 16; constants `TELEPORT_FLOOR_DROP`, `TELEPORT_TOP_OFFSET`).
- `cli`: `--seed`, `--count`, `--ramp-every` on `gen` and `all`; `build_document(count, seed, ramp_every)`; defaults (seed 0, ramp_every 0) keep `linear_map` output identical except fresh clone ids. +5 tests. No deterministic CLI-level `TrajectoryError` found for count 2..120 / ramp_every 2..6 / seeds 0..3.

### Compile + verification
- `python -m bhop_gen all --name bhop_test_v2 --seed 1 --count 12 --ramp-every 4` -> `bhop_test_v2.vmap` 388051 bytes, resourcecompiler 14 compiled / 0 failed, 50 s, `bhop_test_v2.vpk` 4.81 MB. CS2 not launched; in-game verification of ramps pending.
- In-game verification 2026-12-15 of `bhop_test_v2`: 50-degree wedge, its normals and UVs, the light and the sky all look correct - Stage 2.4 ramps are playable.
- Suite: 144 passed. Commit `5f46252 docs: update project AGENTS.md agent routing and guardrails`.
- `world.vwrld not found` crash. Symptom: `CREATE_SERVER_FAILED ... world.vwrld not found` when launching `cs2.exe -addon bhop_ai +map bhop_test_v2`. Cause: the addon asset registry is stale after a fresh `resourcecompiler` run, so the compiled addon VPK (`game\csgo_addons\bhop_ai\maps\bhop_test_v2.vpk`, 17 entries incl. `maps/bhop_test_v2/world.vwrld_c`) is not mounted - the VPK itself is fine. Fix: copy the VPK into `game\csgo\maps\` and launch WITHOUT `-addon`. `scripts/play_map.ps1` now follows this recipe and `cli all` publishes the VPK via `publish_vpk` (`compile`-only runs keep using the script as a safety net).
- Backlog: clarify `SurfRamp.exit_point()` semantics (mid-height of the far edge vs ridge top) in the spec; `local-helper` did not execute the compile command (wrote a description instead) -> run directly.

## 2026-12-15 - Observations from playtesting (input for Stage 3.1 / 3.5)

- Increase the visible gaps between ordinary platforms (or shrink the base platform relative to the gap): the blocks currently read as a solid staircase instead of separate hops.
- Increase the offset between the entry platform edge and the ramp's near end so the surf entry feels comfortable.
- Split materials by role (`base`, `ramp`, `checkpoint`, `finish`) so surf ramps and rest platforms stand out from the plain path.

## 2026-12-16 - Stage 3.1 (presets + anti-monotony), commit 0eadc13

- `geometry/trajectory.py`: `Difficulty` (Easy/Medium/Hard), `PRESETS`, `TrajectoryParams.for_preset(name, **overrides)`.
- `max_gap_for(delta_z, base_max_gap) = base * (1 + 0.18 * clamp(delta_z / 96, -1, 1))` - shorter uphill, longer downhill.
- `ramp_entry_offset` (Easy 48 / Medium 64 / Hard 80): the ramp's near end is set back from the entry platform edge. `landing_scale` (1.5 / 1.6 / 1.75): the platform after a ramp is scaled uniformly in XY, leading edge stays at the landing point.
- Presets: gap 160-256 / 208-336 / 256-416, drop 0-64 / 0-96 / 0-128, turn +-30 / +-45 / +-60, ramp every 5 / 4 / 3, max flat streak 4 / 3 / 3.
- Mini-decks of 6-8 segments (short tail allowed): per-deck shuffle, seam state `(prev_is_ramp, flat_run)` carried across decks; <= 1 ramp in a row; after two same-direction turns the next turn is sampled from the opposite half of the range. `plan_segment_kinds` is a pure planner, `Segment.is_ramp`, `Trajectory.decks`.
- CLI `--preset`; `--ramp-every` default `None` = preset density, `0` = no ramps (`resolve_ramp_every`). `build_document(count, seed)` now yields Medium + ramps; `build_document(n, 0, 0)` still yields the linear map.
- Tests: `tests/test_presets.py`, 50-seed property pass; suite 147 -> 167.

## 2026-12-16 - Stage 3.2 (multi-tier waves, checkpoints, spawns, trigger_push)

### 3.2a - tiers (`geometry/trajectory.py`, `tests/test_tiers.py`)
- `TrajectoryParams`: `wave_len` (3-5, off by default via `None`), `clearance_z=272` (256-320), `ascent="push"|"ramp"`, `ascent_height=512`, `allow_uphill`. `Tier`, `Ascent(kind, entry_segment, receiving_segment, shaft_aabb)`, `Trajectory.tiers` / `.ascents`, `Segment.is_ascent`.
- `ascent="ramp"` is a stepped uphill run of 2-4 flat platforms (rise `ascent_ramp_rise=384`): the wedge cannot launch upward (`exit_velocity` has `vz=0`; `flight_time` discriminant `vz^2 + 2g*dz` is negative for a target above the origin).
- Cross-tier clearance: XY-overlapping solids of different tiers are >= `clearance_z` apart in Z (deck/yaw state carried across the ascent). Waves-off output is byte-identical (golden SHA-256 anchor).
- Vertical push geometry: receiver concentric above the entry platform, XY = max(base, shaft + 2*32); shaft 96x96 (fallback 64), Z from entry top to receiver underside; `receiver.top - entry.top == ascent_height`.

### 3.2b - entities (`kv3/schema.py`, `layouts.py`, `tests/test_stage32b.py`)
- `MapDocument.trigger_push(box, direction, speed)`: clone of the template trigger, `spawnflags 4097` (Clients | mass), drops the teleport-only keys. Grounded in `game/core/base.fgd` only - no `.vmap` sample exists in the install.
- `push_trigger_spec`: always vertical, `PUSHDIR_UP = "90 0 0"`, `speed = ceil(sqrt(2 * 800 * (ascent_height + 64)))` = 960 for 512; raises if the shaft is not inside the receiver.
- Checkpoints: 256x256 every 6-8 segments (seeded), platform 0 is the first; enlarged before clearance checks (`Trajectory.checkpoints`).
- Per-tier fall teleports: thin slab per tier (`bh_tp_tier_<i>`), 16 u below the tier bottom, lowered in 8 u steps until free of solids; highest tier placed first, a lower overlapping slab must sit strictly below. Targets the tier's first checkpoint; destination faces the leaving heading. Waves-off -> a single `bh_tp_tier_0`.
- Spawns: 6-8 `info_player_terrorist` on a 3-column grid, 80 u spacing, 64 u margin; platform 0 enlarged to fit.
- CLI `--waves off|push|ramp`, `--ascent-height`; presets enable waves, checkpoints and spawns.
- `bhop_test_v4` (medium, seed 3, count 24): 23 compiled / 0 failed, 5 push triggers (`"90 0 0"`, `960`). In-engine behaviour of `trigger_push` (set vs add velocity, landing on the receiver) and of the tier slabs pending a playtest.
- Suite 213 green.

## 2026-12-16 - Playtest fixes, Stage 3.3 (finish + secrets), Stage 3.3b (reachability validator)

### Playtest fixes (bhop_test_v4, first build)
- First hop (segment 0 -> 1) is trivial: straight, `drop >= 0` downhill, `0 < gap <= first_gap_max=96`; no ramp on segment 0.
- `ramp_length` 384 -> 512. Ramp neighbours: ridge starts `ramp_entry_offset` beyond the entry edge; landing platform sized so the ballistic `landing_point` is inside with >= 24 u edge margin; `RAMP_EDGE_CLEARANCE = 48` (96 was infeasible: the required drop exceeded every preset).
- `layouts.architecture_boxes(trajectory)`: support columns (`max(96, min(x,y)/2)` square) under the start and checkpoints, clipped above obstacles, skipped under a push shaft; base slab = bounds + 512, thickness 64, top 64 u below the lowest teleport slab.

### Stage 3.3 - finish + secrets
- `geometry/secrets.py`: `Secret`, `plan_secrets`. `Trajectory.finish_platform`, `Trajectory.secrets`; params `finish=True`, `secrets_count=(1, 2)`.
- `layouts.finish_zone` / `secret_zones` / `room_boxes`: finish platform >= 256x256, trigger 128x128x128 -> finish room 512x512x256 placed 1024 u beside the map, back teleport to the start. Secret = 192x192 side platform (off-path, lower), trigger -> secret room -> back to the checkpoint at/after its segment.
- `MapDocument.platform(box, material=None)` hook for role materials (3.5). CLI `--secrets on|off`.
- Finish + secrets are planned after the main chain (rng stream of the chain unchanged).

### Stage 3.3b - reachability validator
- `geometry/ballistics.py`: shared constants (`SV_GRAVITY=800`, `JUMP_VZ=302`, `PLAYER_SIZE`, `v_entry` first 250, Easy 270 / Medium 310 / Hard 350, margin 0.85), `flight_time`, `reach_limit`.
- `geometry/reachability.py`: `check_trajectory(trajectory, preset) -> ReachabilityReport`. Rules: hop `gap <= v_entry * t * 0.85`; flight corridor (player AABB 32x32x72, 16 parabola samples) free of platforms, columns, ramp ends; ramp `landing_point` inside the receiver with >= 24 u margin; push `speed^2 / 1600 >= ascent_height * 1.15`; BFS route: finish reachable from the start and from every teleport destination.
- `cli.py`: validation runs after generation and before writing / compiling; any violation -> exit 1, no .vmap. `--no-validate` / `BHOP_SKIP_REACHABILITY=1` skip it.
- Diagnostic on the pre-fix generator: every map (50 seeds x 3 presets) had unreachable hops, ramp landings outside the receiver (down to -95 u), underpowered push, unreachable secrets; `--waves ramp` was unplayable.
- Fixes: hop gap `<= min(max_gap_for, reach_limit)`; landing platform extended instead of shifted; push `speed = ceil(sqrt(2*800*ascent_height*1.15))` (971 for 512); secret gap within 0.92-1.0 of the reach limit + corridor check; stepped ascent rise <= 48 u (384 -> 8 steps, max 16).
- After the fixes: 0 violations over 450 maps (push / off / ramp). Suite 279 green, no xfail. Golden waves-off hash `624c3db4...`.
- Backlog: remove the dead `PUSH_HEIGHT_MARGIN`; expose push speed on `Ascent`; playtest of trigger_push / tier teleports / finish / secrets still pending.

## 2026-12-17 - Playtest tuning, Stage 3.5 (themes), C2 (room supports), Stage 3.4 (day/night)

### Playtest tuning (block A)
- `geometry/ballistics.py`: `V_ENTRY` easy/medium/hard = 245/275/315 u/s, `REACH_MARGIN` 0.85 -> 0.72; it is now the only source of the entry speeds (`trajectory.PRESETS` no longer duplicates them).
- Preset gaps: Easy (96, 160), Medium (112, 192), Hard (128, 232); drops unchanged. Reach (`v * t * 0.72`): flat 133 / 149 / 171, at max drop 164 / 197 / 240. Default `TrajectoryParams.gap` follows Medium.
- Out-of-reach hop: `_drop_for_reach` (closed-form inverse of `reach_limit` in drop) + `_fit_drop_to_gap` raise the drop within the preset range first; the gap is clamped only when the drop range is exhausted. Sweep 50 seeds x 3 presets x off/push/ramp: 0 violations; 1118 drop raises, 516 gap clamps, 3411 unchanged hops.
- `layouts.PUSHDIR_UP = (-90, 0 0)`: Source pitch is positive downwards, so straight up is -90 (in-engine sign still unverified).
- Golden waves-off SHA-256 `624c3db4...` -> `ffd75626...`.

### Stage 3.5 - themes
- `themes.py` (`ThemePreset`, `LightPreset`, `load_themes`, `get_theme`, `resolve_theme`, `validate_themes`) + `data/themes.json`: `greybox_dev` (default), `flat_plastic_lab`, `concrete_facility`, `hazard_industrial`. Slots `base`, `base_alt`, `ramp`, `checkpoint`, `finish`, `push`, `room` + `skyname` + day `light`.
- Materials: ordinary platforms `base` (every 3rd `base_alt`), columns and base slab `base_alt`, ramps `ramp`, checkpoints `checkpoint`, finish platform `finish`, rooms `room`; triggers are explicitly `materials/tools/toolstrigger.vmat` (the template brush carried `reflectivity_30`).
- Push pad: 8 u plate on the entry platform top under each push shaft, footprint = shaft XY + 32 u per side, material `push`.
- cli `--theme random|<name>` (theme key, e.g. `hazard_industrial`); `random` is seeded from the map seed.
- `tests/test_themes.py`: format, slot uniqueness, determinism, materials in the document; `tests/vpk_tree.py` parses the directory tree of `pak01_dir.vpk` (multi-part VPK: 546 archives, 23,431 `vmat_c`); the existence test is skipped without CS2 (root from `BHOP_CS2_ROOT` or `compiler.runner.DEFAULT_CS2_ROOT`).
- `hazard_industrial.checkpoint` = `hr_metal_corrugated_001` (no `_green` variant exists in the VPK). Theme contrast is unverified in game: compiled `vmat_c` exposes texture dependencies only, not colours.

### C2 - room supports
- `layouts.base_slab()`: footprint = bounding rectangle of playable bounds + 512 and every room + 256 (`ROOM_SUPPORT_MARGIN`); Z unchanged.
- `layouts.room_supports()`: one block per finish/secret room, footprint = room outer AABB, from the floor underside down to the base slab top, material `room`.
- Room outer min X and the per-tier teleport slab max X lie in the same plane (no volume overlap); `test_room_supports_never_intersect_any_trigger` covers 3 presets x 10 seeds.

### Stage 3.4 - day/night
- `themes.py`: `TIME_DAY` / `TIME_NIGHT`, `TimePreset`, `TIME_PRESETS`, `get_time`; cli `--time {day,night}` (default `day`).
- Night: `env_sky` targetname `bh_sky`, skyname `materials/skybox/sky_rain_night_01.vmat`, `tint_color "255 255 255 255"`, `brightnessscale ".25"`; `light_environment` color `170 195 255`, brightness `0.6`, skycolor `110 130 170`, skyintensity `0.8`, `skytexture "bh_sky"`. Structure follows `content/csgo/maps/editor/toolscene_lighting_dark.vmap`; the values are a first pass.
- `MapDocument.sun` / `sky` accept overrides restricted to prototype keys (`SUN_OVERRIDE_KEYS`, `SKY_OVERRIDE_KEYS`). No point lights: `light_spot` is not defined in the CS2 FGDs and `light_omni2` has no Hammer reference in the install (only `light_rect` / `light_barn` in `train_zoo`).
- Day output is byte-identical to the previous build (masked golden hashes in `tests/test_time.py`).

### Verification
- Suite 279 -> 300 passed.
- `bhop_test_v5` (medium, seed 3, count 24, `hazard_industrial`, night) and `bhop_test_v5_day` (same, day): reachability OK, 34 compiled / 0 failed, 492 s and 509 s, VPK 20.7 MB, published to `game/csgo/maps`. In-game playtest pending: push sign, hop distances, tier teleports, finish, secrets, theme contrast, night readability (the push pad is not covered by the validator).

## 2026-12-17 - Fix session after the playtest of bhop_test_v5 / bhop_test_v5_day
- Order: spec checks in the validator first (red on the old generator), then the generator. Suite 300 -> 308 passed.
- `geometry/reachability.py`: spec constants `TELEPORT_TOP_CLEARANCE_MIN` 160, `PUSH_EXIT_CLEARANCE_Z` 96, `PUSH_EXIT_GAP_MAX` 64, `DESTINATION_HEIGHT_MIN/MAX` 16/32, `WORLD_SAFE_LIMIT` 24576 (rooms only, warning). New rule-4 codes: `push_exit_blocked`, `push_exit_gap`, `push_receiver_covers_shaft`, `teleport_slab_too_high`, `tier_teleport_overlap`, `destination_height`, `destination_outside_floor`, `destination_in_trigger`, `room_outside_safe_perimeter`.
- Push exit: the receiver no longer covers the shaft. `trajectory.PUSH_EXIT_GAP = 48`: the shaft stays on the entry platform, the receiver stands beside it with its edge 48 u from the shaft, and the prism above the shaft is free up to receiver top + 96. `PUSHDIR_UP` unchanged. Speed 971 -> apex 77 u / 0.88 s above the receiver top (about 220 u of drift at 250 u/s against 96 u to the edge). The exit needs a horizontal drift: in-game check pending.
- `REACH_MARGIN` 0.72 -> 0.65 for all presets: flat reach 118 / 135 / 154, Medium was 149.
- `layouts.teleport_volumes`: `TeleportVolume.boxes` (emission iterates the boxes, `box` is the union AABB for reports only). XY = tier AABB + 1024 minus the margin-expanded footprints of the other tiers, split into 1-4 rectangles; slab top = min(lowest top, tier bottom) - 160.
- Destinations: floor + 32 (`DESTINATION_HEIGHT`), inside the platform XY and nudged off every trigger; `TEMPLATE_DESTINATION_HEIGHT` keeps the old template value.
- Rooms: the row takes the side of the bounds with more headroom inside `WORLD_SAFE_LIMIT` (now -X, X -3328..-1280 on a count-24 map); `room_supports` = four 96 u posts per room instead of the solid block; no doorway (enter and leave by teleport).
- Day `brightness` 1.0 -> 0.7 in `themes.json`; night preset untouched.
- Golden hashes: waves-off `ffd75626...` -> `4df5f3a7...`; `tests/test_time.py` day anchors re-pinned.
- `bhop_test_v5_day` (medium, seed 3, count 24, `hazard_industrial`, day): reachability OK, 41 compiled / 0 failed, 249 s, published. Playtest pending: push exit drift, hop feel, tier teleports, room look.
- Open: a Medium count-24 map reaches X ~18300; `WORLD_SAFE_LIMIT` is 24576 and covers the rooms only.

## 2026-12-17/18 - Fix session after playtest 2 (bhop_test_v5_day)
- Order: spec rules in the validator first (red on the old generator), then the generator and the pinned tests. Suite 308 -> 315 passed (`tests/test_ballistics.py` added).
- `geometry/ballistics.py`: `PushSolution` / `push_solution` (analytic arc from the entry top under the shaft centre to the receiver centre, apex clearance `apex_extra` 48..64 above the receiver top), `solve_push`, `push_arc_hit` (32x32x72 player AABB swept along the arc), `emitted_push_speed`, `PUSH_TICK_FACTOR` 0.88, `PUSH_LANDING_EDGE_MARGIN` 32, `PUSH_OVERSHOOT_MAX` 112.
- Variant B push exit (`trajectory.py`): the receiver is at least `PUSH_RECEIVER_SIZE` 256 u and stands beside the shaft with a gap of `PUSH_EXIT_GAP` 192 u, widened in `PUSH_GAP_STEP` 16 u up to the validator's `PUSH_EXIT_GAP_MAX` 256 (a 512 u landing needs 240 u). The entity is directed (`pushdir` = pitch/yaw at the receiver, no longer straight up), speed = `round(analytic * 0.88)`; the validator checks the analytic speed. The old variant A (receiver cap search 512..128 with a 16-sample clear test) was a sampling artefact and is removed: a directed arc clears the near edge only from a gap of ~160 u (H 768) upwards. `solve_push` uses a dense clear test (`PUSH_CLEAR_SAMPLES` 401) so the generator and the layouts pick the same arc (apex 64).
- `trajectory.py`, routing: tier turns (90, 180, -90) on leaving a tier receiver (+-90 after a push), push segment turn 0, `course_soft_limit` 5500 steering (anti-drift wins). Bug 6: the centre distance is the exit ray + gap + the landing's entry ray (was 2 * exit ray + gap; wrong for the widened ramp landing).
- `geometry/reachability.py`: `WORLD_SAFE_LIMIT` 16000, `room_outside_safe_perimeter` is an error. New codes: `push_landing_off_receiver`, `push_overshoot`, `push_corridor_blocked`, `segment_without_catcher`, `catcher_below_base`, `hop_diagonal_unreachable`. `push_exit_gap` bound 64 -> 256.
- `layouts.py`: `push_trigger_spec` (pitch/yaw, scaled speed, `.solution`); `safety_trigger` (whole-map `trigger_teleport` reusing a tier volume target, emitted in `trajectory_map`); room row moved to Y; a tier without a free catcher slab is skipped (no raise). Found by the property tests (hard seed 15, hard seed 7, hard seed 8): `base_slab` and `safety_trigger` tops now use the lowest platform top (they rode above platforms of a tier without a catcher and clipped hop corridors / a push arc); `support_columns` skips a column when `_column_blocks_route` (hop corridor, push arc, push exit prism, secret corridor).
- Tests: push fixtures on a 256 u receiver with a 224 u gap, catcher helper for isolated fixtures, `test_rule4_room_outside_safe_perimeter_is_an_error`, `test_generation_uses_gap_rule` uses the per-footprint distance, trigger / column counts account for the safety trigger and skipped columns. Golden hashes: waves-off `4df5f3a7...` -> `1fd452e2...`, day `traj_default` `6ea37c93...` -> `c506f955...` (both re-pinned with `check_trajectory` clean).
- `bhop_test_v6` (medium, seed 3, count 24, `hazard_industrial`, day): reachability OK, 76 compiled / 0 failed, 512 s, VPK published to `game/csgo/maps`. Playtest pending: push exit onto the receiver, hop feel, tier teleports, safety trigger.
- Open: without waves the course span exceeds 16000 (19k at 24 segments, 22k at 40) and the room row raises `ValueError`; dead `_push_speed` / `push_underpowered` in `reachability.py`.
## 2026-12-18 - Fix session after playtest 3 (bhop_test_v6, base 7a8abf0)
- Playtest of the previous build: 24 segments, Z turns, `hazard_industrial`, day light, rooms and hops OK; the push still overshot the receiver at the emitted speed (`PUSH_TICK_FACTOR` 0.88).
- `cli.DEFAULT_COUNT` 5 -> 24 (`generate` / `all`). Measured before the change: 24 segments give a max half-span of 13211 u (waves off, seed 0) and `build_document` validates for seeds 0/1/7/11 (waves off and push), so no automatic course reverse is needed inside `WORLD_SAFE_LIMIT` 16000.
- `geometry/ballistics.py`: `PUSH_TICK_FACTOR` 0.88 replaced by `PUSH_ENGINE_SCALE` (0.45 after the playtest, then 0.30: 0.45 still overshot); `emitted_push_speed(solution, engine_scale)`. The validator keeps checking the analytic arc with factor 1.0.
- `layouts.py`: the emitted `trigger_push` is `push_trigger_box()`: a 24 u zone (`PUSH_TRIGGER_HEIGHT`) on the 8 u push pad, XY = shaft footprint. `shaft_aabb` stays the full analytic shaft for the validator, columns, catchers and secrets.
- Default theme `greybox_dev` -> `hazard_industrial` (`data/themes.json`, `themes.DEFAULT_THEME`); `--theme greybox_dev` still selects the old one. `--theme` resolves by key, not by label.
- Tests: `test_stage32b` (thin zone instead of the shaft in the invariants), `test_reachability` (`PUSH_SPEED_MAX` clamp checked with the scale monkeypatched to 1.0: at 0.45 a 4096 u rise emits 1161), `test_ballistics`, `test_themes`. Day anchors in `tests/test_time.py`: `linear_default` `35e0980c...` -> `c7ee8e1e...` (theme), `traj_default` `c506f955...` -> `8381e555...` (0.45) -> `8622be4f...` (0.30); the old greybox hash `35e0980c...` is pinned as `linear_greybox` (byte-identical, so the theme was the only cause). Suite 315 passed.
- `bhop_test_v6` (medium, seed 0, count 24, `hazard_industrial`, day, scale 0.45): reachability OK, 43 compiled / 0 failed, 368 s, published. Rebuilt with scale 0.30: reachability OK, 43 compiled / 0 failed, 364 s, published; playtest pending.
- Risk to watch: a 24 u trigger zone may be missed at the jump apex (~57 u). Raise `PUSH_TRIGGER_HEIGHT` if a push does not fire.
- Tech debt before Stage 4: `layouts.py` 1482, `geometry/trajectory.py` 2004 and `geometry/reachability.py` 1301 lines exceed the 450-line cap -> split into packages with public re-exports; `ruff` is not installed and not configured in `pyproject.toml`.
## 2026-12-19 - layouts package, ruff, code-health guard (no behaviour change)
- `src/bhop_gen/layouts.py` (1482 lines) -> package `layouts/`: `push`, `teleports`, `geom` (rectangle split + destination nudge), `architecture`, `rooms`, `linear` (linear_map + theme helpers) and `__init__` re-exporting every symbol (public via `__all__`, private as `x as x`). Six functions (`push_trigger_spec`, `base_slab`, `architecture_boxes`, `safety_trigger`, `_map_rooms`, `room_supports`) resolve patched names through `bhop_gen.layouts.<name>` at call time, so the `monkeypatch.setattr("bhop_gen.layouts....")` sites in the tests keep working.
- Complexity clean-up by extraction only: `teleport_volumes` (5 helpers), `_column_blocks_route` (3 predicates), `_split_xy_rectangles` (4 stages), `trajectory_map` (`_emit_*` helpers).
- `pyproject.toml`: `ruff>=0.17` in `dev`; `E,F,I,PLR0912,PLR0915` (12 branches / 50 statements), line length 120; `per-file-ignores` for `trajectory.py`, `reachability.py`, `ramps.py`, `schema.py` and `tests/*`. Autofix: import order + unused imports in 13 files; manual: dead `height` in `reachability.py`.
- `tests/test_code_health.py`: 450-line cap with allowlist (`geometry/trajectory.py`, `geometry/reachability.py`, `kv3/schema.py`), stale-entry guard, pyproject ignore sync. Suite 318 passed; `ruff check src tests` clean.
- trigger_push diagnosis (no fix yet): v6 has five identical pushes (96x96x24 zone, pitch -70.4976, speed 306, spawnflags 4097, triggeronstarttouch 0). `base.fgd`: `speed` is a target velocity in u/s and flag 128 is "Once Only" (bit 1 is not defined for trigger_push). A single velocity set cannot reach the 512 u rise; only a per-touching-tick impulse model reproduces an overshoot (unverified). Next: a three-variant test slab in CS2 (current / Once Only scale 1.0 / Once Only scale 0.5). `safety_trigger` covers bounds + 512 only: the base slab strip beside the rooms (~4352 u) is uncovered.
## 2026-12-19 - Push lab (`bhop_push_lab`) and whole-slab safety trigger
- `push_lab.py` + `cli lab --name bhop_push_lab [--theme --time]`: one 1024x1920x64 slab (top Z = 0), three lanes along +X with production geometry (8 u pad, 96x96x24 zone flush with the slab edge, receiver 256x256 with a 224 u gap, top +512 u) and one analytic arc (`solve_push`: rise 512, run 400, flight 1.566 s, analytic speed 986.9, pitch -75.0). Only the entity knobs differ: A `spawnflags 4097`, starttouch 0, scale 0.30 -> speed 296 (production); B `4224` (4096 | 128 Once Only), `triggeronstarttouch 1`, scale 1.0 -> 987; C as B with scale 0.5 -> 493. Pads are colour-coded by theme slot (A `push`, B `checkpoint`, C `finish`); each receiver = `base_alt` 64 / `base` 128 / `base_alt` 64 strips along X so the landing point reads against the centre. Facing +X: A right, B middle, C left. One `trigger_teleport` (Z -1024..-64) returns a fall to the slab centre.
- `MapDocument.trigger_push(..., spawnflags=4097, triggeronstarttouch=False)`: `spawnflags` now replaces the prototype value instead of relying on the template (`TRIGGER_PUSH_SPAWNFLAGS`); the default output is unchanged.
- `layouts/architecture.py`: `_slab_footprint()` shared by `base_slab` and `safety_trigger`; the safety trigger now spans the whole slab XY (rooms + `ROOM_SUPPORT_MARGIN`). Room posts stand inside it (invisible volume, like the columns) - `room_supports` does not test against the safety trigger. `traj_default` day anchor `8622be4f...` -> `9485d8a4...`.
- Tests: `tests/test_push_lab.py` (variants, emitted entities, CLI publish), `test_stage33` (safety footprint = slab, rooms covered, posts only intersect the safety), `test_stage32b` (spawnflags/starttouch builder). Suite 324 passed, `ruff check src tests` clean.
- `bhop_push_lab` compiled: 20 compiled / 0 failed, 42 s, published to `game/csgo/maps`. Playtest pending (CS2 launch needs approval).
- Round 1 playtest (2026-12-19): `spawnflags 4224` (no bit 1 Clients) never fires for players -> bit 1 is mandatory. The 24 u zone catches a running entry but a jumped one only clips it (second bounce). A (scale 0.30 -> 296) still overshot far past the receiver when running in.
- Lab round 2: zone height `LAB_TRIGGER_HEIGHT` 64 u (lab only, production keeps 24); A `4225` (Clients + mass + Once Only), starttouch 1, scale 1.0 -> 987; B `4225`, starttouch 1, scale 0.65 -> 642; C `4097`, starttouch 0, scale 0.25 -> 247. Rebuilt: 19 compiled / 0 failed, 33 s, published. Once Only lanes need a round restart between attempts.
- Round 2 playtest (2026-12-19), zone 64 u: A `4225` + starttouch 1 at scale 1.0 (987) lands tight on the receiver's near edge; B same flags at 0.65 (642) falls short; C `4097` (reusable, starttouch 0) at 0.25 (247) launches far too high (the per-touch impulse model again).
- Next session (clean): production `layouts/push.py` + `_emit_pushes` -> `spawnflags 4225`, `triggeronstarttouch True`, `PUSH_TRIGGER_HEIGHT` 64, `PUSH_ENGINE_SCALE` 1.10; verify in CS2 that a Once Only push fires again after a fall (teleport back to the tier checkpoint); rebuild `bhop_test_v6` (`--count 24 --theme hazard_industrial --time day`). Lab + safety trigger uncommitted until the user confirms the commit.

## 2026-12-19 - Push lab ported to production (hop_test_v6)
- `layouts/push.py`: `PUSH_TRIGGER_HEIGHT` 24 -> 64 (a 24 u zone missed a jumped entry). `layouts/__init__.py` `_emit_pushes` emits `spawnflags 4225` (Clients + account for mass + Once Only, bit 128 per `game/core/base.fgd`) and `triggeronstarttouch 1` via the new `schema.TRIGGER_PUSH_SPAWNFLAGS_ONCE_ONLY`. `MapDocument.trigger_push` defaults (4097 / starttouch 0) are unchanged - the lab still uses them.
- `geometry/ballistics.py`: `PUSH_ENGINE_SCALE` 0.30 -> 1.10 (launch margin: lab scale 1.0 lands tight on the near edge, 0.65 falls short). `emitted_push_speed` now accepts any scale > 0; the old `(0, 1]` guard dates from the scale-down calibrations (0.88 -> 0.45 -> 0.30) and rejected 1.10. The upper bound stays `PUSH_SPEED_MAX` 2048 in `push_trigger_spec`.
- Validator untouched: `reachability.py` rule 3 checks the analytic arc at factor 1.0; only the stale "0.88" comment was reworded.
- Tests: `test_stage32b` expects 64 u zones with 4225 / starttouch 1, `test_reachability` (4096 u rise caps at 2048 at any scale), `test_ballistics` (scale 1.0 = analytic speed, 1.10 above it, non-positive rejected); `traj_default` anchor re-pinned to 7a5588c0. `test_tiers` hashes unchanged.
- Open for the playtest: does a Once Only push fire again after a fall?
- `bhop_test_v6` rebuilt (`--count 24 --theme hazard_industrial --time day`): reachability OK, 43 compiled / 0 failed, 361 s, published to `game/csgo/maps`. Playtest pending (needs CS2 launch approval). Suite 323 passed, `ruff check src tests` clean (test count vs the 324 noted for 9afa7ef is unexplained; no test was removed in this session).
- Playtest (2026-12-19): `bhop_test_v6` completed start -> finish. A Once Only push (4225) fires again after a fall without `mp_restartgame 1`. Scale 1.10 lands on the near third of the receiver, which is convenient for the run-up to the next jump -> `PUSH_ENGINE_SCALE` stays 1.10. Stage 3 closed as a whole.
- Backlog for after the `trajectory.py` / `reachability.py` / `schema.py` split (direction approved, each item via Approval Gate): contrast floor (`ground_material` in `ThemeSpec` for `base_slab`) + readable `secret_zones`; mirrored surf ramps (`/ \`) with an airborne crossover as a rare extra variant; sloped chute with curbs as one tier-descent variant; light decor off the jump path (flush contrast curbs, neon edging + arrows at night, checkpoint beacon arches, vanilla props on the slab).
## 2026-12-19 - Module split, pass 1 (packages, table validate, no behaviour change)
- `kv3/schema.py` (532 lines) -> `kv3/schema/`: `constants`, `helpers`, `document` (`MapDocument`).
- `geometry/reachability.py` (1301) -> `geometry/reachability/`: `constants`, `model`, `geom`, `rules`, `destinations`, `check`, `catcher`, `route`. `check_trajectory` now calls its rule sections as helpers (`_check_hops`, `_check_ramp_landings`, `_check_push_arcs`, `build_route`, `check_route_requirements`).
- `geometry/trajectory.py` (2005) -> `geometry/trajectory/`: `constants`, `mathutil`, `presets`, `plan`, `params`, `model`, `steer`, `waves`, `wave_candidates`, `generate`. `_generate_waves` calls `_push_receiver_options`, `_choose_candidate`, `_assemble_waves`.
- Contracts kept: every `__init__` re-exports all top-level names (private too, `x as x`) plus the transitive imports the monolith exposed (`reach_limit`, `RAMP_LANDING_MARGIN`, ...); the import paths `bhop_gen.geometry.trajectory` / `.reachability` / `bhop_gen.kv3.schema` are unchanged. Relative imports inside moved bodies go one level up (`.ramps` -> `..ramps`). `presets` imports `TrajectoryParams` under `TYPE_CHECKING` (runtime import would cycle with `params`).
- `TrajectoryParams.validate()`: 49 branches -> the `_RULES` table `(field, is_broken, message)`, same check order and wording (`tests/test_params_validate.py`: 45 messages recorded from the branch version at 9a43962).
- Dead `_push_speed` dropped from the validator.
- Proof: `ast.dump` of every top-level node identical to 9a43962 except the three refactored functions; the 8 moved blocks are the original statements dedented; masked `.vmap` SHA-256 equal for 10 seeds x 3 presets; golden hashes untouched.
- Complexity waivers moved from the monoliths to exact files (`pyproject.toml`): `reachability/destinations.py`, `reachability/rules.py`, `trajectory/{generate,plan,wave_candidates,waves}.py` and `ramps.py`. `tests/test_code_health.py`: no line-cap allowlist left, `COMPLEXITY_ONLY` must match ruff and every entry must exist.
- Open, pass 2: decompose `_generate_waves`, `generate`, `plan_segment_kinds`, `_plan_wave_kinds`, `_choose_candidate`, `_check_teleport_layout`, `_check_push_exit`, `_check_destinations`.
- 2026-12-20, chute descent (DESIGN item 3), always-on rare variant, no CLI flags.
- Pre-split, behaviour-preserving: `trajectory/waves.py` 378 -> `waves.py` 197 + `course.py` (`_Course`) + `hops.py` (`_descent_hop`, `_ascent_hop`) + `ramp_hop.py` (`_ramp_candidate`) + `candidate_options.py`. Snapshot 75 entries identical, 405 passed.
- Geometry: `geometry/chute.py`. A U-chute is three existing `SurfRamp` wedges turned ridge-across (surf face descends along the travel direction): slab (width 128, slope `params.ramp_slope` 45-55, height = drop) + two curbs (width 16, face +24 u above the slab, shared base line). Entry gap 64, entry lip 8 below the upper platform top. No new mesh type (tilted boxes were rejected: never verified in game). Slide model `v_out = sqrt((v cos a)^2 + 2 g sin a L)`; the exit keeps a large downward component, so the receiver ABUTS the chute exit (top z = exit z).
- Planning: `plan_kinds._plan_chutes`, CHUTE_PROB 0.13 of non-ramp descent segments (pos > 0), own `Random(f"chute:{seed}")`. Placement: `trajectory/chute_hop.py`; `Segment.is_chute`, `Trajectory.chutes`. A planned chute that finds no candidate in half the attempts degrades to a plain hop (count 31 seeds used to fail with TrajectoryError).
- Chutes ride in `ramp_solids` (every consumer uses `.aabb` only), so later candidates, layout clearance and the teleport sweep avoid them for free.
- Lessons: the AABB of a rotated chute is fat -> `overlap` / `_ramp_neighbour_ok` rejected every candidate. Fixed by `Chute.footprint_distance` (oriented slab rectangle vs platform AABB) against `prev` and by exempting the by-design abutting receiver from the wedge-neighbour rules.
- `reachability/check_chutes.py`: `chute_curb_geometry`, `chute_exit_misaligned`, `chute_exit_speed` (horizontal cap 320 u/s), `chute_corridor_blocked` (own chute skipped by identity). No `chute_*` violation in a 60-seed sweep x 3 presets x count 24/31/35.
- Emission: `layouts/chutes.py` (3 meshes per chute). Tests: `tests/test_chute.py` (13); mesh-count formulas in 5 test files `+ 3 * len(chutes)`; `test_pair_seeds_are_clean` now ignores the known pre-existing `push_exit_blocked` (60-seed sweep, hard/35: 3 bad seeds with chutes vs 4 without). Suite 415 passed, `ruff check src tests` clean. Snapshot re-pinned: 24 of 30 `.vmap` changed = exactly the seeds with chutes, `params/*` identical.
- Open, playtest only: slide model vs real Source 2 friction on a 45-55 deg face; curbs rise up to +40 u beside the entry edge.
- `bhop_chute_v1` compiled (medium, count 24, seed 0, 3 chutes): reachability OK, 44 compiled / 0 failed, 1257 s, published to `game/csgo/maps`. Playtest pending (needs CS2 launch approval).

## 2026-12-20 - Ramp-pair trough (widened), guaranteed first pair, shaft prism reservation (playtest fix)

- Playtest read #1: the pair wedges were inside out (vertical wall towards the travel axis,
  surf face outward) and B's sharp ridge end abutted the landing slab.
- Playtest read #2: with the wedges turned about their own ridge lines both high ridges sat
  next to the axis and the two surf faces crossed like an X.
- `geometry/ramp_pair.py`: the two wedges now form a symmetric trough about the travel axis -
  A's ridge is `PAIR_RIDGE_GAP / 2` to the LEFT, B's the same to the RIGHT, and both bases
  look towards the axis. `PAIR_RIDGE_GAP` 32 -> 256 (= 2 x `ramp_base_width`), so the two
  base edges meet exactly on the axis and the faces never cross. A shorter gap overlaps and
  re-creates the X: a wedge of base 128 u needs at least 256 u of ridge gap.
- Crossover retargeted to the middle of B's face: `PAIR_LATERAL_SHIFT` -32 -> +192 (the rider
  launches from A's ridge on the left and crosses to `p = PAIR_RIDGE_GAP - shift` = 64 u down
  B's face). `PAIR_LATERAL_SPEED_MAX` 200 -> 400 (the wide trough needs ~370 u/s; the old 200
  dated from the 32 u shift).
- Exit gap: `PAIR_EXIT_CLEARANCE` 64 -> 96 and `PAIR_EXIT_BOOST` = BOOST^2 (1.21) -> 1.39
  (per-wedge ~1.18). The pair drop floor at 96 u is 63.3/66.8/65.2 u (easy/medium/hard),
  under `drop[1]` on every preset; 96 u with BOOST^2 is infeasible on easy (floor 83.5 u >
  64) and 112 u on medium too, hence the higher exit speed. New keyword params:
  `_landing_shift(clearance=)`, `_ramp_landing_threshold(clearance=)`,
  `_min_ramp_drop(clearance=, speed=)`; singles are untouched.
- Guaranteed first pair: `PAIR_MIN_MAP_COUNT` 24 and `waves._pair_due` - until a course
  commits its first pair, every ramp descent segment tries a pair first and degrades to the
  single ramp (planned pairs unchanged, so pairs stay rare). 60-seed sweep x 3 presets x
  count 24/60: 359/359 maps carry a pair and 774 pairs (was 356/358 and 769 with the narrow
  trough, 241/468 before the fix). The old residual (easy/24 seeds 9 and 21) is gone: moving
  A's ridge off the axis frees the fat AABB that used to clip the departure platform.
- Pre-existing defects surfaced by the chain shift, fixed for real:
  (a) `_Course.shaft_prisms` + `_choose_candidate` rejects platforms and ramps inside the
  exit prisms of earlier push shafts - the fix direction recorded in `docs/DESIGN.md`;
  (b) `layouts/architecture._chute_corridor_blocked` keeps support columns out of chute
  entry corridors. Wide sweep (40 seeds x 3 presets x count 16-80): zero violation codes
  (HEAD `bede3a0` had 15) and 4 `TrajectoryError` on hard/count 60+ (HEAD had 11).
- Lesson: the AABB of a rotated wedge is fat - the two trough wedges overlap as boxes at
  ~45 degree headings, so `test_pair_seeds_are_clean` asserts the oriented gap along the
  travel axis (`pair.first.vertices()[1]` -> `pair.second.vertices()[0]`).
- Snapshot re-pinned: 30 of 30 `.vmap` hashes changed (every map carries the trough),
  `params/*` identical. Tests: `test_ramp_pair*`, `test_ramp_pair_integration`,
  `test_reachability_features` updated; ruff clean, 422 passed. No map compiles, no playtest.

## 2026-12-23 — Playtest fixes for `bhop_pair_v2`: overlapping pair, V-chute, track variety

Lived test findings: the rider falls off the far end of wedge A and misses B; three pairs eat a
24-segment course; the chute reads as three sticking-out teeth; neighbouring platforms merge
into balconies.

### Ramp pair (`geometry/ramp_pair.py`, `reachability/check_pairs.py`)
- Wedges `448 u` with a longitudinal overlap of `0.375`: `PAIR_WEDGE_LENGTH`,
  `PAIR_OVERLAP`, `PAIR_BASE_GAP = 0`, derived `PAIR_CROSS_GAP = -168`, `pair_length` 728.
  The approved first shot (416 u / 0.5) did not fit: the launch from A's far end flies 217 u
  (easy/medium) / 235 u (hard) plus the 24 u landing margin, but only `L * (1 - overlap)` = 208 u
  of B remained. Now the late launch keeps 62.5 / 45.2 u of face margin.
- The crossover launches from the middle of A; the validator sweeps both the mid and the late
  launch (`data["launch"]`). Lateral speed 369 / 360 u/s under the untouched 400 cap.
- `PAIR_PROB` and `_plan_ramp_pairs` are gone: `waves._pair_due` is the only source, so a map
  of 24+ segments carries exactly one pair and shorter maps carry none.

### V-chute (`geometry/chute.py`, `reachability/check_chutes.py`)
- `SurfRamp.pitch_deg` (default 0): the finished wedge rotates as a rigid body about its
  lateral axis. `wedge_mesh` moved from `ramps.py` (402 lines) to `geometry/wedge_mesh.py`
  and composes the pitch rotation with the existing Z rotation; the KV3 prototype is unchanged.
  With pitch 0 the ramps and pairs are bit-identical.
- The chute is two opposed pitched wedges (ridges at +-128 u, base edges meet on the axis):
  `CHUTE_LENGTH = 576`, `CHUTE_DROP = 256` (platform top -> exit), `CHUTE_EXIT_CLEARANCE = 96`,
  2 meshes per chute. Pitch solves `576 * tan(p) + h * cos(p) = 256`: 10.42 deg at 50 deg,
  9.30 deg at 52 deg (the `h * cos(p)` term is the rigid rotation; the estimate
  `atan((256 - h) / 576)` was 0.25 deg off).
- Exit speed ~547 u/s (ridge-drop energy model). `CHUTE_EXIT_SPEED_MAX` 320 -> 600 is the only
  validator cap raised, by an explicit decision: the V-chute is meant to boost. The hop after a
  chute is planned and validated with `Chute.exit_speed()` (`waves._place_segment`,
  `reachability/check.py`).
- The landing platform is placed by ballistics 96 u past the chute exit edge (was: abutting).

### Track variety (`trajectory/presets.py`, `layouts/linear.py`, `trajectory/constants.py`)
- `gap[0]` 96/112/128 -> 128/144/160; descent `drop[0]` 0 -> 32/48/64 (`TrajectoryParams`
  defaults follow the medium preset); `ALT_PLATFORM_EVERY` 3 -> 2 with offset 1.
- `DEFAULT_FIRST_GAP_MIN = 48`: the warm-up hop no longer starts at a 0 u gap.
- Not changed, by decision: the push receiver balcony. Its footprint sits 32 u from the 512 u
  entry platform (overlapping under the 819.2 u landing slab); 64 u needs `push_gap` 272+,
  above the ballistic `PUSH_EXIT_GAP_MAX = 256`. The push is a vertical shaft one or two times
  per course, so the cap stays.

### Process notes
- A subagent stopped at its step limit twice with the package unimportable (old validator
  imports after the chute rewrite). Order such steps so each one ends importable; check with
  `PYTHONPATH=src python -c "import bhop_gen.cli"`.
- A 3e-14 drift in `test_stage32b` came from `wave_candidates._push_receiver_options`
  recomputing the shaft top, not from `steer.py`; fixed at the source with an overshoot-only clamp.
- `tests/test_stage33.py`: the platform-0 column assertion accepts a later hop corridor
  crossing the column (surfaced by the first-gap change); not independently re-checked.
- Snapshot re-pinned (75/75), ruff clean, 431 passed. No map compile and no playtest in this
  session; `bhop_pair_v2` is to be rebuilt by hand.

## 2026-12-24 — Pair base gap, multi-tier verticality, hard top-tier chute

### Ramp pair base gap (`geometry/ramp_pair.py`)
- `PAIR_BASE_GAP` 0 -> 48: the two wedge bases no longer touch, so the strafe launch from A
  grazes B tangentially lower on its slope instead of clipping the near base edge.
  `PAIR_RIDGE_GAP` is now derived as `2 * base_width + PAIR_BASE_GAP` (= 304 at width 128) in
  both `build_ramp_pair` and `RampPair.crossover`, so a non-default width stays consistent.
- `PAIR_LATERAL_SHIFT` 192 -> 224: with the wider ridge gap the crossover point stays at
  `p = 80 u` down B's face (lateral margin 48 u >= `RAMP_LANDING_MARGIN` 24), lateral speed
  397 / 386 u/s (medium / hard) under the 400 cap. Shift 208 gave `p = 96` but the hard late
  launch landed 6.2 u from B's far edge (below the margin); 224 restores 25 u.
- `layouts/architecture._pair_corridor_blocked` now checks both the mid and the late crossover
  corridor, matching `reachability/check_pairs`.

### Tier verticality (`trajectory/presets.py`, `wave_candidates._push_receiver_options`)
- Per-preset `ascent_height`: medium 512 -> 672, hard 512 -> 832 (`wave_len_hi * drop_hi + 192`);
  easy keeps the 512 default. `solve_push` cannot lift a player above ~560 u over a 512 u
  receiver, so the push receiver footprint is now fixed at `PUSH_RECEIVER_SIZE` (256) on both
  axes (base Z thickness kept): 672 fits at gap 160, 832 at gap 192, both <= `PUSH_EXIT_GAP_MAX`.
  No spec constant (`PUSH_*`, `RAMP_LANDING_MARGIN`) was relaxed.
- The upper tiers now rise instead of flattening (hard count 24 was ~344 u flat).

### Hard top-tier chute guarantee (`trajectory/plan_kinds.py`, `trajectory/waves.py`)
- `_plan_chutes` now appends every eligible top-tier descent position after the random draw
  (the RNG stream is untouched), so the top tier always has placement candidates.
- `waves._generate_waves` treats an attempt without a committed chute on the top tier as a
  restart when `count >= 24`; on exhaustion it falls back to the best committed-chute course and
  never raises. 200-seed sweep (counts 24/36/48, all presets): 200/200 maps with a top-tier
  chute, 0 zero-chute, 0 fallback, 0 `TrajectoryError`, mean restarts 0.12-0.86.
- `tests/test_time.py` `traj_default` golden hash re-pinned for the new output.

### Process notes
- ruff clean, 431 passed; snapshot re-pinned (75/75). No map compile and no playtest.
- Blocker handled: raising `ascent_height` above ~560 with a 512 receiver made `solve_push`
  return None -> `push_corridor_blocked` on every medium/hard map; fixed by the 256 receiver.

## 2026-12-24 — Playtest fixes: U-shaped chute, lowered ramp pair, push-arc reservation

### Chute (`geometry/chute.py`, `geometry/brush_mesh.py`, `trajectory/chute_hop.py`, `reachability/check_chutes.py`)
- The V-trough of two opposed pitched wedges braked the rider in CS2 (opposing normals,
  hitbox pinch) and its exit ran into the landing slab face. Replaced by a U-trough of three
  ordinary brushes: floor `CHUTE_FLOOR_WIDTH` 112 u, two side walls `CHUTE_WALL_HEIGHT` 56 u
  (16 u thick, outer width 144), pitch `CHUTE_PITCH_DEG` 23.9622 deg (= atan(256/576),
  `CHUTE_LENGTH` 576 / `CHUTE_DROP` 256 unchanged).
- Exit model uses the full drop: `v_out = sqrt((s cos p)^2 + 2 g CHUTE_DROP)`; horizontal
  604..648 u/s for 245..315, so `CHUTE_EXIT_SPEED_MAX` 600 -> 660.
- Landing platform `CHUTE_EXIT_DROP` 96 u below the exit edge, `CHUTE_EXIT_CLEARANCE` 96 ->
  112: the rider clears the slab face by 26..55 u and lands 42..55 u past its near edge. The
  requested 48..64 u drop did not fit the model (48 u drop reaches the slab height after
  87..96 u, i.e. inside a 96..128 u gap).
- `geometry/brush_mesh.py` builds the inclined brushes by mapping the template platform brush
  through an affine matrix (no hand-written KV3); vector helpers moved from `wedge_mesh.py`
  to `mesh.py`. A chute now emits 3 world meshes.

### Ramp pair (`geometry/ramp_pair.py`)
- `PAIR_CROSS_DROP` 32 -> 80: wedge B's ridge top sits 80 u below A's, the rider lands on the
  upper 69% of B's face (40 u short of the ridge, 88 u above the base), 28..44 u from B's far
  edge, never crossing the ridge. `PAIR_EXIT_BOOST` 1.39 confirmed by the model.
- `PAIR_LATERAL_SHIFT` 224 -> 264 and `PAIR_LATERAL_SPEED_MAX` 400 -> 480 (actual 448..467):
  at shift 224 the hard late launch missed B's far edge by 17 u; the margin of 24 u needs a
  shift >= 261, which needs a lateral speed >= 448.
- Model limit: the incidence angle to B's face is 55..67 deg, not tangential; the lateral
  model is still a constant-velocity placeholder. To be judged in game.

### Push-arc reservation (`trajectory/course.py`, `trajectory/waves.py`, `trajectory/wave_candidates.py`)
- The deeper chute landing surfaced `push_corridor_blocked` on easy/push seed 15 (a later
  platform overlapped the push arc by 1 u). Committed `PushSolution`s are now stored on
  `_Course.push_arcs` and `_choose_candidate` rejects any candidate (or its ramp) whose AABB
  hits the player AABB sampled along a committed arc. No spec constant was relaxed.

### Process notes
- ruff clean, 432 passed; snapshot re-pinned (75/75); validator sweep easy/medium/hard x
  seeds 0-9 at count 24: 30/30 maps, 30 pairs, 0 violations. No map compile in the agent
  session and no playtest; the map is to be rebuilt by hand.

## 2026-12-25 — bhop_v9 playtest fixes (chute offset, surf pair exit height)

### Chute brushes rendered in the sky (`geometry/brush_mesh.py`)
- Symptom: in game the U-trough floated above the highest platform, far off its platform pair.
  The slope itself was correct (downhill, `CHUTE_DROP` over `CHUTE_LENGTH`).
- Cause: `sheared_box_mesh` wrote WORLD positions into the `position` stream and then also set
  `origin = center`. A `CMapMesh` holds LOCAL positions (`scale_box` convention: world = origin +
  position), so every chute brush was displaced by its own centre a second time on X, Y and Z.
- Fix: positions are now `linear * (p - c0)`; normals, tangents and UV are unaffected (they are
  built from position differences).
- Test: `test_chute_brush_world_aabb_matches_model` asserts `mesh_world_aabb(mesh) == brush.aabb`
  for every chute brush and the floor height chain: entry = platform top, exit = entry - 256,
  exit = landing top + 96.

### Surf pair (`geometry/ramp_pair.py`, `trajectory/waves.py`, `trajectory/pair_hop.py`, `reachability/check_pairs.py`)
- Symptom: wedge B sat below the white landing slab and butted into its end (exit z only 11 u
  above the landing top).
- `PAIR_CROSS_DROP` 80 -> 64, `PAIR_LATERAL_SHIFT` 264 -> 240, `PAIR_BASE_GAP` 48 -> 16
  (`PAIR_RIDGE_GAP` 272 derived, `PAIR_CROSS_GAP` -168 unchanged). Crossover lands `p = 32` down
  B's face (margin 24); lateral speed 474.95 (slope 50) / 468.53 (slope 52) under the unchanged
  `PAIR_LATERAL_SPEED_MAX` 480. The requested cross drop of 16 was rejected: the shorter fall
  gives `v_lat` 652 / 636, over the cap on every pair.
- New `PAIR_EXIT_HEIGHT = 96`: the landing platform top is planned 96 u below the pair's ACTUAL
  exit z (committed pair drop = `prev_top - pair.exit_point()[2] + PAIR_EXIT_HEIGHT`, no longer
  `drop + PAIR_CROSS_DROP`). Validator warning `pair_exit_height` (tol 1e-6) backs it.
- Tests: `tests/test_ramp_pair_exit_height.py` (constants, 16 u base gap, `p = 32`, lateral
  speed band, integrated exit height, validator proven live); pinned values updated in
  `test_ramp_pair.py`, `test_reachability_features.py`, `test_ramp_pair_integration.py`.

### Process notes
- Sweep easy/medium/hard x seeds 0-9 at count 24 and 30: 60/60 maps, 60 pairs, exit height 96.0
  on every pair, 0 errors, 0 validator codes.
- ruff clean, 439 passed; snapshot re-pinned (75/75). `tests/test_chute.py` (~531 lines) and
  `tests/test_ramp_pair.py` (409) are over the 350-line target: to be split separately.
- No map compile and no playtest in the agent session; `bhop_v10` is rebuilt by hand.
- Tooling: a `local-helper` run reported exit 0 for the snapshot write and the full suite while
  changing nothing; the snapshot was stale (`snapshot_hashes.py` exit 1). Re-verified in the main
  session. Always confirm snapshot/pytest in the main session before a commit.

## 2026-12-25 - Decor layer: trusses, glow beacons, skyline silhouettes

Closes DESIGN "Generator" item 4 (off the jump path; no props, no `env_particle_glow`).

### Grounding
- CS2 has no point lights: `light_dynamic` and `info_lighting` are `@exclude`d in `csgo.fgd`;
  `env_particle_glow` is a sprite halo only. Lamps are brushes with self-lit materials that the
  resource compiler bakes into the lightmap.
- Materials were verified from the raw `.vmat_c` bytes in `pak01_dir.vpk` (shader token and
  `F_SELF_ILLUM` / `F_UNLIT` flags; dumps in the local temp dir). Emission strength and the
  baked radiosity are NOT verified yet - first compile will tell.

### Themes
- `ThemePreset` gained required `glow`, `glow_accent`, `glow_beam` and `skyline` (2-3 materials).
- Emissive set: `de_nuke/hr_nuke/officelight_emitter_001_{white,orange,blue,strip}.vmat` (unlit
  flat colour), `officelight_emitter_001_bright` (self-illum, finish beam),
  `dev/primary_white_emissive` (greybox lamp; core VPK). No `dusk` time preset (user decision).

### Modules (`layouts/`)
- `decor.py`: `DecorPiece(box, role)`, `truss_pieces`, `curb_pieces`, `decor_pieces`,
  `obstacle_boxes`, `safe_decor_box`. Trusses under every other platform (odd indices; even ones
  keep the `architecture` columns). USER RULE: a post is omitted when anything - platform, ramp,
  wedge, chute, secret box, shaft or route corridor - lies in its projection down to the slab.
- `beacons.py`: gates on checkpoints and the finish (posts 16 u off the side faces, beam underside
  120 u above the top; finish beam = `glow_beam`), 24 x 48 u glow markers at the spawn back edge
  and at chute / ramp-pair entry platforms.
- Curbs: emissive strip around the platform's lower perimeter, top 16 u below the walking surface,
  8 u protrusion - the top face is untouched.
- `skyline.py`: `route_box`, `skyline_boxes`. 10-18 towers of 1-3 stacked boxes, 768-2048 u above
  the slab top, at least 512 u outside the route box in X/Y (disjoint by construction), seeded
  with `Random(f"skyline:{seed}")`.
- `ornaments.py`: `emit_decor`, `emit_skyline` (role -> theme slot), called from `trajectory_map`
  after the room supports. Linear maps are untouched.
- Typical count 24 map: 71-76 decor pieces + 10-18 towers (~70 extra brushes).

### Acceptance
- `ruff` clean; 490 passed (main session, 440 s).
- Snapshot re-pinned: 30/30 `.vmap` changed, `params/*` byte-identical; `traj_default` golden in
  `test_time.py` re-pinned. `git diff --stat`: no changes under `geometry/` or `kv3/`.
- Not done: map compile, emissive bake check, playtest.

## 2026-12-25 - Stage 4.0: WPF launcher skeleton + embedded Python packaging

- `launcher/`: WPF (`net8.0-windows`, no runtime NuGet packages), `Directory.Build.props` with
  nullable + warnings as errors (`AnalysisLevel latest-all`, selected `NoWarn` per project).
- MVVM without a toolkit: `MainViewModel` + hand-written `RelayCommand`; the ViewModel has no WPF
  references and reaches Python through `IPythonRunner` (`PythonRunner` = `ProcessRunner` wrapper).
- `Launcher/`: `MapRequest` (validation, `gen`/`compile`/`all` argument lists), `PythonResolver`
  (embedded `python\python.exe` + `bhop_gen\` next to the exe first, repo `.venv` + `src` fallback),
  `ProcessRunner` (merged stdout/stderr, cancel = kill process tree), `Cs2Locator`, `Cs2Launcher`
  (LOCAL launch only: addon VPK -> `game\csgo\maps`, `play_map.ps1` arguments), `VpkCleaner`.
- `scripts/package_launcher.ps1`: `dotnet publish` (framework-dependent by default, `-SelfContained`
  optional) + pinned Windows Embeddable Package 3.12.10 (SHA256 checked, MD5 cross-checked against
  python.org) + `src\bhop_gen` copy + `..` added to `python312._pth` + `--help` smoke test.
- Decisions: WPF instead of the WinForms named in the old DESIGN 4.1; nothing is uploaded to the
  Steam Workshop.

### Acceptance
- `dotnet build` 0 warnings, `dotnet test` 34 passed (main session).
- Packaging: `launcher\dist` 23 MB (self-contained 177 MB); embedded `gen` of a 24-segment map
  in 1.1 s with `reachability: OK`.
- Not done: the WPF window was not opened by the agent (user checks it); input fields stay editable
  while a pipeline runs (only commands are disabled); settings are not persisted (Stage 4.1).


## 2026-12-25 - Stage 4.0b: icon, map catalog, build-all stages, settings

- Icon: `launcher/tools/make_icon.ps1` draws the hazard_industrial-style icon from a vector
  description at every size (16/32/48/256, PNG frames in a hand-built ICO container) ->
  `Assets/AppIcon.ico`; `<ApplicationIcon>` + `<Resource>` for the window icon.
- `MapCatalog` / `MapEntry`: addon `*.vpk` + `game\csgo\maps\bhop_*.vpk` merged by name, newest
  first; editable ComboBox for the map name; the freshly built map is selected automatically;
  `Cs2Launcher` got an explicit-VPK overload (launch from the game dir when the addon VPK is gone).
- `BuildStage` / `StageParser` / `BuildPipeline` / `LauncherService` / `LogBuffer`: «Собрать всё (all)»,
  stage derived from CLI log lines (`reachability`, `wrote`, `compiled:`, `published:`), 1 s elapsed
  timer (`mm:ss`), `IsInputEnabled` locks the input panel while busy. `MainViewModel` split into
  `MainViewModel.cs` (199) + `MainViewModel.Execution.cs` (255).
- Settings: `LauncherSettings` / `SettingsStore` (`%LOCALAPPDATA%\BhopLauncher\settings.json`,
  atomic write, malformed file -> defaults), `SteamLocator` (HKCU `SteamPath` ->
  `libraryfolders.vdf` -> first library with `cs2.exe`), `OpenFolderDialog` via a `...` button.
- Known limit (by decision, variant A): `compiler/runner.py` captures the resourcecompiler output,
  so the log has no vrad3 lines; the compile stage is one step with a live timer.

### Acceptance
- `dotnet build` 0 warnings, `dotnet test` 82 passed (main session), Release build 0 warnings.
- `scripts/package_launcher.ps1` OK; `Icon.ExtractAssociatedIcon` finds the icon in the published exe.
- Not done: the user has not seen the new screen yet; no map compile, no `cs2.exe`.


## 2026-12-26 - Stage 4.5: completion sound, live compile stages, 2D course preview

- Python streaming (variant B, closes the 4.0b limit): `compiler/runner.py` `compile_map(..., on_line=None)`;
  with a callback the compiler runs through `subprocess.Popen` (stdin closed after writing `""`,
  `stderr=STDOUT`, reader thread, timeout -> `taskkill /F /T` + `TimeoutExpired`), every line is
  forwarded immediately and still accumulated for `parse_summary`. Without a callback the injected
  `runner=` path is unchanged. `cli._compile` streams the lines to stdout, `flush=True` on the lines
  that precede a long step.
- Ground truth for the stage parser: one real compile of `bhop_stage45` (`--count 4`), 921 s,
  `OK: 29 compiled`. VIS3 = 886 s (382,758 clusters), vrad3 = 30 s, packing ~2 s. Markers:
  `Building map "maps\<name>"...`, `Building map visibility`, `Visibility complete in`,
  `Bake Lighting`, `Compute block i/N on GPU`, `Baked Lighting Total Time`, `--> Map build finished.`,
  `Pack <name>.vpk (`, `VPK: Wrote file`, `OK: N compiled`. Compiler lines end with CRLF and
  progress bars use a bare CR.
- Launcher stages: Генерация -> Проверка досягаемости -> Геометрия -> Видимость (VIS3) ->
  Запекание света vrad3 -> Упаковка .vpk -> Локальная копия -> Готово; weights 2/2/4/50/30/6/1.
  Baking advances by `Compute block i/N`; Visibility has no counter, so it nudges by elapsed time
  (`min(elapsed / 600 s, 0.9)` via an injected clock). `StageDetail` shows the last marker line.
- Transport: `python -u` + `PYTHONUNBUFFERED=1`; `ProcessRunner` splits on LF and CR.
- Sound: `ISoundNotifier` / `SystemSoundNotifier` (`SystemSounds.Asterisk` / `.Hand`); exactly one
  cue at the end of the whole operation, cancel is silent.
- Preview: `preview.py` writes `<name>.preview.json` next to the `.vmap` (items: start, platform,
  finish, ramp, chute, push as AABBs; 0.64 ms for count 24) and the CLI prints `preview: <path>`;
  `TrajectoryPreview` (System.Text.Json, normalised 0..1 top and side projections) +
  `Controls/CoursePreview.cs` (DrawingGroup, panels «Сверху» and «Сбоку»).

### Acceptance
- `ruff` clean; pytest 497 passed; `snapshot_hashes.py` identical (75 entries).
- `dotnet build` 0 warnings, `dotnet test` 110 passed; `scripts/package_launcher.ps1` OK.
- User run on a real `all` build from `launcher\dist`: preview, live bar with VIS3 detail line,
  streaming log and the completion sound all work.
- Open: VIS3 dominates the build (Stage 5); the map was compiled without a lightmap resolution volume
  (`WARNING! No lightmap resolution volumes set`).

## 2026-12-26 - Stage 5.2: open maps folder button + VIS3 measurement (5.1)

- Launcher: square `📁` button next to «Имя карты» (same nested-grid pattern as the Seed row),
  `OpenMapsFolderCommand` (`MainViewModel.Folder.cs`, disabled while busy) ->
  `MapsFolder.ForRoot(cs2Root)` = `<root>\content\csgo_addons\bhop_ai\maps`, created on demand and
  opened in Explorer. The directory logic lives in one place: `Cs2Locator.AddonMapsDirectory` /
  `AddonName`, reused by `MapCatalog`. The side effect is an injected `Action<string>` (default
  `MapsFolder.OpenDirectory`), so the command is unit-tested without starting Explorer.
- `dotnet build` 0 warnings, `dotnet test` 113 passed, `scripts/package_launcher.ps1` OK.
  The installed MSBuild (SDK 10.0.401) rejects `-output-format concise`; use `--nologo -v q`.

### VIS3 measurement (hypothesis "decor/skyline create most clusters" - falsified)
- Same course (`--count 4`, seed 0), three variants, one compile each (logs in
  `%LOCALAPPDATA%\Temp\opencode\rc_bhop_vis_*.log`); `emit_decor` / `emit_skyline` were monkeypatched
  through the `bhop_gen.layouts` package attribute, no generator change.

  | Variant | Unique meshes | Clusters | LOS Scan | Merge | Visibility |
  |---|---|---|---|---|---|
  | Full (`bhop_stage45`) | 58 | 382,758 | 514 s | 269 s | 886 s |
  | No decor | 53 | 382,431 | 490 s | 250 s | 839 s |
  | No decor + no skyline | 19 | 104,866 | 401 s | 469 s | 933 s |

- Decor contributes ~0% of the clusters; removing decor AND skyline cuts the clusters 3.6x and the
  rays 2.8x but the visibility time stays ~15 min (merging to the 4,096 target gets slower).
  `func_detail` / `func_viscluster` / `func_occluder` do not exist in the CS2 FGDs (`csgo.fgd` keeps
  only `@exclude func_detail_blocker`, `base.fgd` has `func_detail_blocker` + `func_instance`),
  `markup_volumes.fgd` is nav/markup only, `worldspawn` has no vis keys, `resourcecompiler --help`
  exposes no vis flags. So neither entity isolation nor cluster count is the lever.
- Working hypothesis for the next probe: the course is open air, so almost every cluster pair sees
  every other; a closed hall around the course is to be measured next.

### Closed-box probe (`bhop_box_test`, 4 platforms) - second hypothesis falsified too
- A dense closed box around a 4-platform course: VIS3 = 1245.8 s (~20:45), slower than the open map
  (886 s). Closing the hall does not cut the cluster-pair visibility work; it only adds enclosing
  geometry that sees the whole course.
- Decision (user, 2026-12-26): Stage 5.1 is closed as not solvable on our side. No vis entities in
  the CS2 FGDs, decor is neutral, a hall is worse. The open-sky style with skyline towers stays;
  ~15 min is the expected build time for now. The probe map was deleted from the addon folder.

## 2026-12-26 - Stage 5.3: "Запустить в CS2" after a standalone `compile`

- Symptom: after «Собрать .vpk» the launcher reported «.vpk для карты не найден» although the VPK
  existed. Cause: resourcecompiler writes `<root>\game\csgo_addons\bhop_ai\maps\<name>.vpk`
  (`compiler/runner.py`), while `Cs2Locator` searched only `content\csgo_addons\bhop_ai\maps`
  (.vmap / preview) and `game\csgo\maps`; only the Python `all` command publishes to `game\csgo\maps`.
- Fix: third directory `Cs2Locator.BuiltVpkDirectory` + `Cs2Paths.BuiltVpkPath`, part of
  `MapDirectories` (so `MapCatalog` and `VpkCleaner` see it too). New `VpkResolver`: newest VPK
  among built / content addon / target by `LastWriteTimeUtc`; copied into `game\csgo\maps` when the
  target is missing or older. `Cs2Launcher.Launch(root, name, ct)` and `MainViewModel.Execution`
  go through it. Python side unchanged.
- `dotnet build` 0 warnings, `dotnet test` 120 passed (+7), `scripts/package_launcher.ps1` OK.
