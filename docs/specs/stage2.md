# Stage 2 spec — seeded trajectory + surf ramps (`cs2-bhop-gen`)

Status: approved 2026-12-15. One section = one atomic subagent task (one module + its tests).
Every task ends with the full suite green and reports files, new/total test counts, exit code.

## Conventions (all sections)
- Repo root `E:\Projects\cs2-bhop-gen`. Run from there: `$env:PYTHONPATH='src'; .\.venv\Scripts\pytest.exe -q`.
- Map units, Z up, degrees. Heading 0 = +X, 90 = +Y (`x = cos(heading)`, `y = sin(heading)`).
- `Vec3 = tuple[float, float, float]`, `Vec2 = tuple[float, float]`; frozen dataclasses; `from __future__ import annotations`;
  stdlib + pytest only; English docstrings/comments; style follows `src/bhop_gen/geometry/mesh.py`.
- A module task edits only its own module and its test file. Never touch `PLAN.md`, `docs/`, memory blocks or git.
- Numeric assertions use `pytest.approx(..., abs=1e-9)` unless stated otherwise.

## 2.1 `src/bhop_gen/geometry/aabb.py` + `tests/test_aabb.py`
Pure math: no `kv3` import (define `Vec3` locally). `EPS = 1e-6`.

### API
```python
@dataclass(frozen=True)
class Aabb:
    min: Vec3   # inclusive lower bound
    max: Vec3   # inclusive upper bound

    @classmethod
    def from_bounds(cls, low: Vec3, high: Vec3) -> Aabb          # low[i] <= high[i] on every axis, else ValueError
    @classmethod
    def from_center_size(cls, center: Vec3, size: Vec3) -> Aabb  # size[i] > 0 on every axis, else ValueError
    @classmethod
    def from_points(cls, points) -> Aabb                        # empty -> ValueError
    @classmethod
    def from_box(cls, box) -> Aabb                              # duck-typed geometry.mesh.Box (.center, .size); no import
    # properties: center = (min + max) / 2, size = max - min
    def expanded(self, delta: float | Vec3) -> Aabb             # grow every side by delta (per axis when Vec3); negative allowed, not validated
    def translated(self, offset: Vec3) -> Aabb
    def union(self, other: Aabb) -> Aabb
    def contains_point(self, point: Vec3, eps: float = EPS) -> bool   # inclusive within eps
    def contains(self, other: Aabb, eps: float = EPS) -> bool         # inclusive within eps

def overlap(a: Aabb, b: Aabb, eps: float = EPS) -> bool
    # True iff on every axis: a.min[i] < b.max[i] - eps and b.min[i] < a.max[i] - eps.
    # Touching faces (zero gap) are NOT an overlap.
def overlap_mask(a, b, eps=EPS) -> tuple[bool, bool, bool]       # the rule above per axis
def intersection(a, b, eps=EPS) -> Aabb | None                   # None unless overlap(a, b, eps)
def separation(a, b, eps=EPS) -> Vec3
    # per axis s = max(b.min[i] - a.max[i], a.min[i] - b.max[i]): s > eps -> gap,
    # s < -eps -> penetration depth (negative), |s| <= eps -> 0.0
def clearance(a, b, eps=EPS) -> float
    # 0.0 when overlap(a, b, eps), else sqrt(sum(max(s, 0) ** 2 for s in separation(a, b, eps)))
def overlaps_any(subject: Aabb, others, ignore=(), eps=EPS) -> bool      # `ignore` = indices of `others` to skip
def min_clearance(subject: Aabb, others, ignore=(), eps=EPS) -> float    # ValueError when nothing is left to test
def nearest_index(subject: Aabb, others, ignore=(), eps=EPS) -> int      # index of the nearest box, ties -> lowest index
```

### Tests (`tests/test_aabb.py`)
1. `from_center_size((0,0,0),(2,4,6))` -> min `(-1,-2,-3)`, max `(1,2,3)`; `center`/`size` round-trip.
2. ValueError: `from_bounds` with low > high, `from_center_size` with a 0 or negative size, `from_points([])`.
3. `from_points` of 4 scattered points == `from_bounds(min, max)`; `from_box` of a simple object with `.center/.size` == `from_center_size`.
4. overlap: identical -> True; touching on X (a x 0..1, b x 1..2, same y/z) -> False; b shifted +1e-3 -> False; b x 0.999..1.999 -> True; overlapping on X/Y but separated on Z -> False.
5. eps: penetration 5e-7 -> False; 5e-5 -> True.
6. `overlap_mask` separated on Z only -> (True, True, False).
7. `separation`: a x 0..1, b x 3..5 -> 2.0 on X (and reversed -> 2.0); b x 0.5..1.5 -> -0.5; touching -> 0.0.
8. `clearance`: corner gaps (3, 4, 0) -> 5.0; face gap 2.0 -> 2.0; overlap -> 0.0; touching -> 0.0.
9. `expanded(1)`, `expanded((1,2,3))`, `translated`, `union` contains both operands.
10. `contains_point` on the corner -> True, just outside -> False; `contains` smaller -> True, partially outside -> False.
11. `intersection` of overlapping boxes == expected box; disjoint -> None.
12. `overlaps_any` honours `ignore`; `min_clearance` returns the nearest distance; empty after `ignore` -> ValueError; `nearest_index` tie -> lowest index.
13. Property loop, `random.Random(1234)`, 300 boxes in `[-50, 50]^3` with sizes `[1, 20]`: `clearance == 0` iff `overlap`; `intersection is None` iff not `overlap`; `a.union(b).contains(a)`.

## 2.2 `src/bhop_gen/geometry/trajectory.py` + `tests/test_trajectory.py`
Imports `Aabb`, `min_clearance` from `geometry.aabb` only.

### API
```python
@dataclass(frozen=True)
class TrajectoryParams:
    count: int = 8                                   # platforms in the chain, >= 1
    seed: int = 0
    platform_size: Vec3 = (512.0, 512.0, 64.0)       # full size (sx, sy, sz), all > 0
    gap: tuple[float, float] = (96.0, 192.0)         # edge-to-edge distance along the travel direction between consecutive platforms
    drop: tuple[float, float] = (0.0, 96.0)          # the next top is this much lower, >= 0
    turn: tuple[float, float] = (-45.0, 45.0)        # heading change per step, degrees
    clearance: float = 64.0                          # min clearance between non-consecutive platforms
    max_attempts: int = 64                           # resamples per platform before the chain restarts, >= 1
    max_restarts: int = 16                           # chain restarts before TrajectoryError, >= 0
    def validate(self) -> None                      # ValueError on any invalid value (range low > high included)

@dataclass(frozen=True)
class Platform:
    index: int
    center: Vec3      # centre of the TOP face (x, y, top_z)
    size: Vec3
    heading: float    # heading of the segment leaving the platform; the last platform repeats its incoming heading
    aabb: Aabb        # from_center_size((x, y, top_z - sz / 2), size)

@dataclass(frozen=True)
class Segment:
    start: int        # == end - 1
    end: int
    gap: float        # sampled edge-to-edge gap
    drop: float       # sampled drop
    turn: float       # sampled turn, degrees

@dataclass(frozen=True)
class Trajectory:
    params: TrajectoryParams
    platforms: tuple[Platform, ...]
    segments: tuple[Segment, ...]
    restarts: int     # chain restarts used
    bounds: Aabb      # union of all platform AABBs

class TrajectoryError(ValueError)

def wrap_angle(degrees: float) -> float             # (-180, 180]; 180 and -180 -> 180
def unit_direction(heading: float) -> Vec2          # (cos, sin)
def ray_exit(half_extents: Vec2, direction: Vec2) -> float
    # distance from a box centre to its boundary along unit `direction`:
    # min over axes with |direction[i]| > 0 of half_extents[i] / |direction[i]|; zero direction -> ValueError
def generate(params: TrajectoryParams | None = None, **overrides) -> Trajectory   # overrides replace params fields
```

### Algorithm (deterministic: one `random.Random(params.seed)` per `generate`, restarts keep consuming it)
1. `params.validate()`; start a chain with `Platform(0, (0.0, 0.0, 0.0), size, 0.0, aabb)`, `headings = [0.0]`, `segments = []`.
2. For `i` in `1..count-1`, try up to `max_attempts` times:
   `gap, drop, turn = rng.uniform(*gap_range), rng.uniform(*drop_range), rng.uniform(*turn_range)`;
   `heading = wrap_angle(headings[-1] + turn)`; `d = unit_direction(heading)`;
   `dist = 2 * ray_exit(half_size_xy, d) + gap` (both boxes share `platform_size`);
   `center = (prev.x + d.x * dist, prev.y + d.y * dist, prev.z - drop)`;
   accept the candidate iff `min_clearance(candidate.aabb, [p.aabb for p in chain[:-1]]) >= clearance`
   (no test when `chain[:-1]` is empty) -> append it, `segments.append(Segment(i-1, i, gap, drop, turn))`, `headings.append(heading)`.
3. `max_attempts` exhausted -> restart the chain from step 1 with the same rng, `restarts += 1`.
4. More than `max_restarts` restarts -> `TrajectoryError`.
5. Set every platform's `heading` to `headings[i]` (the last one repeats the last value) and return the `Trajectory`.

### Tests (`tests/test_trajectory.py`)
1. Same params -> equal `Trajectory` for seeds 0, 1, 42, 2024 (dataclass equality).
2. Seeds 1..5 produce different centre tuples.
3. `count` platforms with indices `0..count-1`; `count-1` segments with `start = i`, `end = i + 1`.
4. `platforms[0].center == (0, 0, 0)`, `heading == 0`.
5. Every `segment.gap` within `params.gap`.
6. Every `drop` within `params.drop`; tops non-increasing; `prev.z - next.z == segment.drop`.
7. Every `turn` within `params.turn`; all headings in `(-180, 180]`.
8. Centres follow the ray distance: `(dx, dy) == d * (2 * ray_exit + gap)` within 1e-6.
9. All pairs with `|i - j| >= 2`: `min_clearance >= params.clearance`.
10. `bounds` contains every platform AABB and equals their union.
11. Invalid params -> ValueError: count 0, size 0, gap (200, 100), drop (-1, 5), turn (10, -10), clearance -1, max_attempts 0.
12. `count=5, turn=(90, 90), gap=(8, 8), drop=(0, 0), max_attempts=4, max_restarts=2` -> `TrajectoryError`.
13. `wrap_angle`: 190 -> -170, -180 -> 180, 180 -> 180, 270 -> -90, 0 -> 0.
14. `ray_exit` with half (256, 256): (1, 0) -> 256; (1, 1) -> 256 * sqrt(2); (0.6, 0.8) -> 320; (0, 0) -> ValueError.
15. `generate(count=3, seed=7)` (kwargs form) works and equals `generate(TrajectoryParams(count=3, seed=7))`.

## 2.3 `src/bhop_gen/geometry/ramps.py` + `tests/test_ramps.py` — reference first
Never invent a mesh structure: 2.3 needs the wedge reference below before `wedge_mesh` is written.
- 2.3a (cs2-scout): glob `**/*.vmap` under the CS2 root, convert <= 3 candidates with
  `dmxconvert.exe -i <vmap> -o refs\wedge_scan\<name>.txt -oe keyvalues2` (cwd `game\bin\win64`), report a
  `CMapMesh` whose `vertexData` has `"size" "int" "6"`.
- 2.3b: none found -> the user draws a 3-sided block in Hammer in the canonical frame (ridge along Y,
  base towards +X, up +Z, origin at the brush centre) and saves
  `content\csgo_addons\bhop_ai\maps\template_wedge_ref.vmap`; cs2-scout converts it and writes
  `refs/wedge_ref_schema.md` (V/H/E/F counts, all index arrays, per-face normals/tangents/U-V axes,
  texcoord density, materials, flags). The digest is packaged as `src/bhop_gen/data/wedge_ref.vmap.txt`
  (LF-normalised) and loaded by `MapDocument` as `wedge_prototype` (2.4a).
- Outcome (2026-12-15): no closed wedge in CS2 content -> user-drawn wedge (ridge along X, base towards +Y, hence P below); packaged data/wedge_ref.vmap.txt = dump with CRLF->LF minus the two `"element" "<guid>"` references and one blank line between top-level elements (kv3 parser limitation, backlog).

### API
```python
BOOST: float = 1.1            # riding speed-up along the ridge (placeholder, tuned in game)
GRAVITY: float = 800.0        # Source 2 units / s^2
SLOPE_MIN, SLOPE_MAX = 45.0, 55.0

@dataclass(frozen=True)
class SurfRamp:
    center: Vec3       # centre of the wedge's own box (cross-section frame below), world space
    length: float      # along the ridge
    base_width: float  # horizontal extent of the base, perpendicular to the ridge
    slope_deg: float   # inclination of the surf face to the HORIZONTAL plane, SLOPE_MIN..SLOPE_MAX
    heading: float     # travel direction along the ridge, degrees (0 = +X, 90 = +Y)
    side: int          # +1: the base extends to the left of the travel direction (rotate +90), -1: to the right
    def validate(self) -> None   # length > 0, base_width > 0, slope within bounds, side in (-1, 1)
    height: float               # base_width * tan(radians(slope_deg))
    ridge_dir: Vec2             # unit_direction(heading)
    base_dir: Vec2              # side * (-ridge_dir.y, ridge_dir.x)
    def vertices(self) -> tuple[Vec3, ...]
        # 6 corners: ridge_top_start, ridge_top_end, base_start, base_end, foot_start, foot_end where
        # ridge_top = center + base_dir * (-W/2) + ridge_dir * (±L/2) + (0, 0, +H/2),
        # base      = center + base_dir * (+W/2) + ridge_dir * (±L/2) + (0, 0, -H/2),
        # foot      = ridge_top - (0, 0, H);   start = -L/2, end = +L/2 along the ridge
    aabb: Aabb                   # from_points(vertices())
    def exit_point(self) -> Vec3 # center + ridge_dir * (length / 2): midpoint of the far edge of the surf face
    def exit_velocity(self, entry_speed: float, boost: float = BOOST) -> Vec3
        # horizontal, along ridge_dir, magnitude entry_speed * boost. NO downhill component:
        # the rider strafes along the ridge and does not slide down the slope.

def flight_time(origin: Vec3, velocity: Vec3, target_z: float, gravity: float = GRAVITY) -> float
    # ballistic: t = (vz + sqrt(vz^2 + 2 * g * (z0 - target_z))) / g ; negative discriminant -> ValueError
def landing_point(origin, velocity, target_z, gravity=GRAVITY) -> Vec3   # origin + velocity * t, z = target_z

def wedge_mesh(prototype: Element, ramp: SurfRamp) -> Element
    # prototype = wedge brush in the reference frame (ridge along local X, base towards +Y, up +Z; data/wedge_ref.vmap.txt). clone it and apply the
    # linear map M = Q * S * P. P = PROTOTYPE_ROTATION, rows (0,1,0),(-1,0,0),(0,0,1): P(x, y, z) = (y, -x, z), prototype -> canonical (base -> +X, ridge -> +Y), det = +1. S = diag(W / W0, L / L0, H / H0) with W0, L0, H0 = extents of P(p - c0) along X, Y, Z and
    # Q = [base_dir | ridge_axis | Z] (columns), ridge_axis = -side * ridge_dir (det(Q) = +1 keeps face winding consistent with the normals; the wedge is symmetric along its ridge). Topology and index arrays stay untouched.
    # positions (LOCAL to the mesh origin): p' = M (p - c0), c0 = prototype position AABB centre
    # normals:   n' = normalize(M^-T n)                         (per face-vertex row)
    # tangents:  t' = normalize(M t - (M t . n') n'), w unchanged
    # texcoords: group rows by face loops (faceEdgeIndices -> edgeNextIndices; row of half-edge h = edgeVertexDataIndices[h];
    #            vertex of h = edgeVertexIndices[h]; position row = vertexDataIndices[vertex]). Per face the first loop row is the anchor and keeps its uv;
    #            uv_row = uv_anchor + ((p'_row - p'_anchor) . T', (p'_row - p'_anchor) . B') / 64 with T', n', w of the anchor row, B' = cross(n', T') * w
    #            -> 1/64 per world unit on every face, including the sloped one
    # set origin to ramp.center; return the mesh
```

### Tests (`tests/test_ramps.py`)
1. `validate`: slope 44 / 56, side 0, length 0 -> ValueError; 45 and 55 accepted.
2. `height`: base 256 -> 256 at 45 deg; `256 * tan(55 deg)` at 55.
3. `aabb` for heading 0, side +1 (base_dir = (0, 1)) -> size `(length, base_width, height)` centred at `center`;
   heading 30 -> `aabb == Aabb.from_points(vertices())`.
4. `exit_point == center + ridge_dir * length / 2`.
5. `exit_velocity`: magnitude `entry * boost`, z == 0, direction == ridge_dir; identical for slope 45 and 55.
6. `flight_time` origin z 0, zero velocity, target -800 -> `sqrt(2)`; `landing_point` origin (0,0,0), velocity (500,0,0),
   target -800 -> x == `500 * sqrt(2)`.
7. `landing_point` above the origin with zero vertical speed -> ValueError.
8. `wedge_mesh` (prototype from the packaged reference): `mesh_world_aabb(mesh) == ramp.aabb` for headings 0, 90 and 30.
9. Normals: the sloped face normal is `(0, sin(slope), cos(slope))` in the ramp frame: `slope` degrees with (0, 0, 1) and `90 - slope` degrees with the horizontal plane (exact to 1e-9 deg); all normals unit length;
   every tangent has |t| == 1, is perpendicular to its normal, w in {-1, 1}.
10. UV density: for every face, `|uv delta| == |position delta| / 64` between adjacent corners (approx 1e-6).
11. Determinism: two calls -> identical position / normal / texcoord streams.
12. The mesh round-trips through `kv3.write` / `kv3.parse` the way `tests/test_kv3_roundtrip.py` does.
13. `heading` rotates normals: heading 0 vs 90 -> the sloped normal rotated 90 deg around Z.
14. `clearance(ramp.aabb, platform aabb) >= 64` for a ramp whose `aabb` is 64 units away from a platform.
15. Prototype frame: after `P` the two top (max-z) prototype vertices sit at `x == -W0 / 2`, `y == +-L0 / 2`, `z == H0 / 2`; the slope normal in canonical coordinates is `(0.7071067811865476, 0, 0.7071067811865476)`.
16. Winding stays consistent: `sign((p1 - p0) x (p2 - p0) . n_face)` is the same for all faces in the prototype and in the output for headings 0, 90, 30 and both sides.
17. Prototype translation invariance: shifting all prototype positions by a constant leaves the position / normal / tangent / texcoord streams and the world AABB unchanged.

## 2.4 Integration (one module per task; finalise after the 2.3b digest)
- 2.4a `kv3/schema.py`: package `data/wedge_ref.vmap.txt`; `MapDocument.wedge_prototype`; `MapDocument.ramp(mesh)`
  attaches a world-level mesh. Tests in `tests/test_schema.py` (ramp attached, its material listed in asset references).
- 2.4b `geometry/trajectory.py`: `TrajectoryParams.ramp_every: int = 0` (0 = none; N = every N-th segment rides a ramp),
  `ramp_length`, `ramp_entry_speed`, `ramp_slope`. A ramp segment places the ramp with its ridge top on the previous
  platform top: `center = prev_top_center + d * (ray_exit + L / 2)`, `center.z = prev top - height / 2`,
  `heading = segment heading`, `side = +1`; the next platform centre = `landing_point(ramp.exit_point(),
  ramp.exit_velocity(ramp_entry_speed), target_z = prev top - drop)` (x, y). Ramps are stored in
  `Trajectory.ramps: tuple[tuple[int, SurfRamp], ...]` (segment index, ramp) and take part in the clearance test.
- 2.4c `layouts.py`: `trajectory_map(trajectory)` — platforms, ramps, spawn + teleport destination on platform 0,
  sun/sky at the bounds centre, one `trigger_teleport` under the bounds (XY = bounds + `TELEPORT_MARGIN`,
  Z from `bounds.min.z - 512` to `lowest top - 16`). `cli.py`: `--seed`, `--count`, `--ramp-every` on `gen|all`.
- 2.4d cs2-builder: `bhop_test_v2.vmap` (`--seed 1 --count 12 --ramp-every 4`) compiled with resourcecompiler,
  0 failed; `general`: full suite + `docs/DEVLOG.md`. No CS2 launch without a user request.
