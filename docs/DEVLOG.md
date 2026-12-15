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