[English](README.md) | [Русский](README.ru.md)

# CS2 Bhop Map Generator

`cs2-bhop-gen` is a procedural generator of Counter-Strike 2 bunny-hop maps: a Python package with
no third-party runtime dependencies (`dependencies = []`) that emits Source 2 `.vmap` files, plus a
standalone Windows WPF launcher that drives generation, compilation and in-game launch. Download the
launcher from the [Releases](https://github.com/frostspb/cs2-bhop-gen/releases) page; it needs neither
Python nor the .NET runtime installed.

## 1. For Users

### Install and play

1. Download `BhopLauncher-win-x64-v1.0.0.zip` from [GitHub Releases](https://github.com/frostspb/cs2-bhop-gen/releases) and unzip it anywhere.
2. Run `BhopLauncher.exe`, check the CS2 root (default `C:\Program Files (x86)\Steam\steamapps\common\Counter-Strike Global Offensive`), pick a map name, seed, platform count and preset, press **«Собрать всё (all)»** ("Build all"), then **«Запустить в CS2»** ("Launch in CS2").

Requirements: Windows x64 and an installed Counter-Strike 2.

### Features

| Area | What you get |
| --- | --- |
| Courses | Multi-tier courses planned from a ballistic hop model and checked by the reachability validator before the `.vmap` is written; a blocking violation aborts the build with no file written. |
| Presets | `easy`, `medium` (default), `hard`. They change hop gap/drop ranges, turn limits and surf ramp density (one ramp per 5 / 4 / 3 segments) plus the push ascent height. |
| Push zones | `trigger_push` shafts with a solved launch arc and tier waves that climb by push (default) or by a stepped uphill route. |
| Surf ramps | Wedge-shaped surf ramps along the route; maps with 24 or more platforms include one mirrored pair of ramps with an airborne crossover. |
| Chutes | U-shaped trough chutes (floor and two side walls) for steep descents between tiers. |
| Secrets | A few hidden side platforms off the main path (1-2 per map by default); disable them with `--secrets off`. |
| Themes | Four themes: `hazard_industrial` (default), `greybox_dev`, `flat_plastic_lab`, `concrete_facility`; each can be rendered in `day` (default) or `night`. |
| Server cvars | Bhop server cvars are baked into the map via `logic_auto` and `point_servercommand` (leave them out with `--no-cvars`). |
| Launch | **«Запустить в CS2»** starts CS2 with `-insecure` and bhop cvars (`sv_cheats 1`, `sv_autobunnyhopping 1`, `sv_enablebunnyhopping 1`, `sv_airaccelerate 1000`, `sv_maxspeed 3500`). |
| Preview | After generation the launcher draws a 2D course preview (sidecar `<name>.preview.json`): **«Сверху»** (top) and **«Сбоку»** (side). |
| Live progress | Stage bar with elapsed time and log: Generating, Validating, Geometry, Visibility (VIS3), Baking (vrad3), Packing (.vpk), Publishing local (`game\csgo\maps`), Done. The launcher plays a system sound on success or failure; **«Отмена»** cancels the running step. |
| Map catalog | The map name dropdown lists maps already built in the CS2 folders; the **«📁»** button opens the maps folder. |
| Cleanup | **«Очистить старые .vpk»** deletes all `bhop_*.vpk` from the addon maps folder and `game\csgo\maps` after confirmation. |

### Where files go

| Artifact | Path (under the CS2 root) |
| --- | --- |
| Source `.vmap` + `<name>.preview.json` | `content\csgo_addons\bhop_ai\maps` |
| Compiled addon VPK (`<name>.vpk`) | `game\csgo_addons\bhop_ai\maps` |
| Published copy (CS2 loads the map from here) | `game\csgo\maps` |

**«Запустить в CS2»** copies a freshly built VPK into `game\csgo\maps` if needed and launches CS2
without `-addon`, because CS2 does not mount a freshly compiled addon VPK.

### Known limitations

- Visibility (VIS3) dominates compile time: a full build takes about 15 minutes even for a small course.
- Very long hard courses (60+ platforms) can fail with `TrajectoryError` for some seeds; pick another seed.
- Maps are launched locally only (`-insecure`); nothing is uploaded to the Steam Workshop.

## 2. For Developers

### Repository layout

```text
src/bhop_gen/               Python generator package
  kv3/                      KV3 text and .vmap schema builders (entities, brushes, I/O)
  geometry/                 AABB, meshes, ballistics, ramps, chutes, ramp pairs, secrets
  geometry/trajectory/      trajectory planner, presets, waves, ramp generation
  geometry/reachability/    reachability model, rules and validator
  layouts/                  map layouts: push, teleports, geometry, rooms, decor, skyline, ornaments
  compiler/runner.py        resourcecompiler.exe wrapper (streams compiler output)
  data/themes.json          theme material, sky and light definitions
  cli.py, preview.py, push_lab.py, themes.py
launcher/                   C# WPF launcher (.NET 8) with xUnit tests; see launcher/README.md
scripts/                    package_launcher.ps1, snapshot_hashes.py, play_map.ps1
docs/                       DEVLOG.md (history), DESIGN.md (backlog), specs/stage2.md
tests/                      Python pytest suite
```

### Local setup

Python >= 3.11 and, for the launcher, the .NET 8 SDK:

```powershell
uv venv
uv pip install -e .[dev]
```

The `dev` extra installs `pytest` and `ruff`; the runtime `dependencies` list is empty.

### CLI

Run the module with `PYTHONPATH=src` and the repository `.venv`:

```powershell
$env:PYTHONPATH = 'src'
.\.venv\Scripts\python.exe -m bhop_gen all --name bhop_demo --seed 7 --count 12 --preset medium
```

| Command | Purpose |
| --- | --- |
| `gen` | Write a `.vmap` (plus preview sidecar) and validate the trajectory. |
| `compile` | Compile an existing `<name>.vmap` from the addon maps folder. |
| `all` | `gen` + `compile`, then publish the VPK to `game\csgo\maps`. |
| `lab` | Build the `trigger_push` test lab map. |

| Flag | Meaning |
| --- | --- |
| `--name` | Map name; CLI pattern `^[a-z][a-z0-9_]{0,63}$` (the launcher allows up to 32 characters). |
| `--seed` | Trajectory RNG seed (default `0`). |
| `--count` | Number of platforms (default `24`; launcher allows 4-200). |
| `--preset easy\|medium\|hard` | Difficulty preset (default `medium`). |
| `--ramp-every` | One surf ramp per N segments; `0` disables ramps (default: preset value). |
| `--waves off\|push\|ramp` | Tier waves off, or ascent kind (default: preset, `push`). |
| `--ascent-height` | Push ascent rise in units (default: preset value). |
| `--secrets on\|off` | Hidden side platforms (default `on`). |
| `--theme` | Theme key or `random` (default `hazard_industrial`). |
| `--time day\|night` | Time of day (default `day`). |
| `--no-cvars` | Omit the `logic_auto` + `point_servercommand` cvar chain. |
| `--no-validate` | Skip the reachability validator (also `BHOP_SKIP_REACHABILITY=1`). |
| `--out` | Output `.vmap` path (`gen`/`all`; default: addon maps folder). |
| `--cs2-root` | CS2 install root (`compile`/`all`/`lab`; default is the standard Steam path). |

`gen` and `all` without `--out` write into `content\csgo_addons\bhop_ai\maps`. `all` publishes the
VPK to `game\csgo\maps`; `compile` alone leaves it in `game\csgo_addons\bhop_ai\maps`, and the
launcher copies it into `game\csgo\maps` when you launch the map.

### Tests and lint

```powershell
.\.venv\Scripts\pytest.exe -q --tb=short -p no:cacheprovider
.\.venv\Scripts\python.exe -m ruff check src tests
dotnet build launcher\BhopLauncher.sln --nologo -v q
dotnet test launcher\BhopLauncher.sln --nologo -v q
```

The Python suite has 497 tests and takes about 8 minutes; the launcher suite has 120 xUnit tests.
For behaviour-preserving refactors, `.\.venv\Scripts\python.exe scripts\snapshot_hashes.py` compares
the masked `.vmap` hashes of 10 seeds x 3 presets against the checked-in snapshot.

### Building the standalone distribution

```powershell
pwsh -NoProfile -File scripts\package_launcher.ps1
pwsh -NoProfile -File scripts\package_launcher.ps1 -SelfContained
```

The default build is framework-dependent (needs the .NET 8 runtime); `-SelfContained` produces a
single-file exe with the runtime bundled (~177 MB unpacked, ~76 MB zipped). Both write into
`launcher\dist\`, which bundles the pinned embeddable Python 3.12.10 and a copy of `src\bhop_gen`.
Close a running launcher before packaging (it locks files in `dist`). Use `pwsh`; the default
`powershell.exe` may be blocked by execution policy.

### Conventions

- Conventional Commits; keep one commit per logical change.
- Code comments and docs in English; the launcher UI stays in Russian.
- Python files target < 350 lines (hard cap 450); keep functions single-purpose.
- Done means `ruff`, `pytest` and `dotnet test` are green.
