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
