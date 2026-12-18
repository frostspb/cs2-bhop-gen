"""Stage 3.3: the finish zone and hidden secret platforms."""

from __future__ import annotations

import re
from collections import Counter
from pathlib import Path

import pytest

from bhop_gen.cli import build_document, main
from bhop_gen.geometry.aabb import Aabb, overlap
from bhop_gen.geometry.mesh import mesh_world_aabb
from bhop_gen.geometry.secrets import SECRET_SIZE, SECRET_TRIGGER_SIZE
from bhop_gen.geometry.trajectory import (
    FINISH_SIZE,
    Difficulty,
    TrajectoryParams,
    generate,
    max_gap_for,
    unit_direction,
)
from bhop_gen.kv3 import Element, parse, validate, write
from bhop_gen.layouts import (
    FINISH_TRIGGER_SIZE,
    ROOM_CLEARANCE,
    _column_blocks_route,
    architecture_boxes,
    base_slab,
    column_at,
    finish_zone,
    linear_map,
    room_boxes,
    secret_zones,
    support_columns,
    teleport_volumes,
    trajectory_map,
    zone_boxes,
)

PRESETS = (Difficulty.EASY, Difficulty.MEDIUM, Difficulty.HARD)
SEEDS = 50


def _properties(entity: Element) -> Element:
    properties = entity.get("entity_properties")
    assert isinstance(properties, Element)
    return properties


def _mask_ids(text: str) -> str:
    """Replace fresh per-document GUIDs and reference ids with placeholders."""
    text = re.sub(
        r'"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"',
        '"<guid>"',
        text,
    )
    return re.sub(r'("referenceID" "uint64" )"0x[0-9a-fA-F]+"', r'\1"<ref>"', text)


def _entity_aabb(entity: Element) -> Aabb:
    children = entity.get("children")
    assert isinstance(children, list) and len(children) == 1
    low, high = mesh_world_aabb(children[0])
    return Aabb(low, high)


def _targetname(entity: Element) -> str:
    name = _properties(entity).get("targetname")
    assert isinstance(name, str)
    return name


def _target(entity: Element) -> str:
    target = _properties(entity).get("target")
    assert isinstance(target, str)
    return target


def _solids(trajectory) -> list[Aabb]:
    solids = [platform.aabb for platform in trajectory.platforms]
    solids.extend(ramp.aabb for _, ramp in trajectory.ramps)
    solids.extend(
        ascent.shaft_aabb
        for ascent in trajectory.ascents
        if ascent.shaft_aabb is not None
    )
    return solids


def _support_column_obstacles(trajectory, index: int) -> list[Aabb]:
    """Obstacles ``support_columns`` excludes ``index`` against (mirror of layouts)."""
    obstacles = [ramp.aabb for _, ramp in trajectory.ramps]
    obstacles.extend(
        ascent.shaft_aabb
        for ascent in trajectory.ascents
        if ascent.shaft_aabb is not None
    )
    obstacles.extend(secret.box for secret in trajectory.secrets)
    obstacles.extend(
        platform.aabb
        for other, platform in enumerate(trajectory.platforms)
        if other != index
    )
    return obstacles


def _lateral_offset(secret, source) -> float:
    """Perpendicular distance from the source heading line to the secret's nearest edge."""
    direction = unit_direction(source.heading)
    perp = (-direction[1], direction[0])
    corners = [
        (x, y)
        for x in (secret.box.min[0], secret.box.max[0])
        for y in (secret.box.min[1], secret.box.max[1])
    ]
    return min(
        abs((x - source.center[0]) * perp[0] + (y - source.center[1]) * perp[1])
        for x, y in corners
    )


# --- finish zone ------------------------------------------------------------


@pytest.mark.parametrize("preset", PRESETS)
def test_finish_platform_trigger_and_column(preset: Difficulty) -> None:
    for seed in range(SEEDS):
        params = TrajectoryParams.for_preset(preset, count=25, seed=seed)
        traj = generate(params)
        assert traj.finish_platform == len(traj.platforms) - 1
        finish_platform = traj.platforms[traj.finish_platform]
        assert finish_platform.size[0] >= FINISH_SIZE[0]
        assert finish_platform.size[1] >= FINISH_SIZE[1]

        finish = finish_zone(traj)
        assert finish is not None
        trigger = Aabb.from_center_size(finish.trigger.center, finish.trigger.size)
        # The trigger stands on the finish platform top, fully inside its footprint.
        assert trigger.min[2] == pytest.approx(finish_platform.center[2], abs=1e-9)
        assert trigger.max[2] - trigger.min[2] == pytest.approx(FINISH_TRIGGER_SIZE[2])
        assert trigger.min[0] >= finish_platform.aabb.min[0] - 1e-9
        assert trigger.max[0] <= finish_platform.aabb.max[0] + 1e-9
        assert trigger.min[1] >= finish_platform.aabb.min[1] - 1e-9
        assert trigger.max[1] <= finish_platform.aabb.max[1] + 1e-9
        for solid in _solids(traj):
            assert not overlap(trigger, solid)

        # The finish platform is supported: a centred column reaches its
        # underside.  support_columns() drops a decorative column whose shaft
        # would block a hop / push arc / secret corridor, and the final push
        # ascent's shaft may abut the platform instead (the shaft then carries
        # it, so column_at correctly yields nothing).
        volumes = teleport_volumes(traj)
        base = base_slab(traj, volumes)
        assert base is not None
        base_top = base.center[2] + base.size[2] / 2.0
        columns = dict(support_columns(traj, base_top))
        if traj.finish_platform in columns:
            column = columns[traj.finish_platform]
            assert column.center[2] + column.size[2] / 2.0 == pytest.approx(
                finish_platform.aabb.min[2], abs=1e-9
            )
        else:
            abutting = any(
                ascent.shaft_aabb is not None
                and ascent.shaft_aabb.max[2]
                == pytest.approx(finish_platform.aabb.min[2], abs=1e-6)
                and ascent.shaft_aabb.min[0] < finish_platform.center[0] < ascent.shaft_aabb.max[0]
                and ascent.shaft_aabb.min[1] < finish_platform.center[1] < ascent.shaft_aabb.max[1]
                for ascent in traj.ascents
            )
            raw = column_at(
                finish_platform.aabb,
                base_top,
                _support_column_obstacles(traj, traj.finish_platform),
            )
            skipped_for_route = raw is not None and _column_blocks_route(
                Aabb.from_box(raw), traj
            )
            assert abutting or skipped_for_route, (
                "finish platform support: a column, an abutting shaft, or a "
                "column dropped because it would block a route"
            )


@pytest.mark.parametrize("preset", PRESETS)
def test_finish_entities_are_single_and_wired(preset: Difficulty) -> None:
    for seed in range(20):
        params = TrajectoryParams.for_preset(preset, count=25, seed=seed)
        traj = generate(params)
        document = trajectory_map(traj)
        finish_triggers = [
            entity
            for entity in document.entities("trigger_teleport")
            if _target(entity) == "bh_tp_finish"
        ]
        finish_destinations = [
            entity
            for entity in document.entities("info_teleport_destination")
            if _targetname(entity) == "bh_tp_finish"
        ]
        assert len(finish_triggers) == 1
        assert len(finish_destinations) == 1
        # The destination lives in the finish room, far outside the playable
        # bounds on the Y side (the finish/secret room row runs along Y, centred
        # on the bounds in X) where the safe world has more headroom.
        origin = finish_destinations[0].get("origin")
        assert isinstance(origin, str)
        y = float(origin.split()[1])
        assert (
            y >= traj.bounds.max[1] + ROOM_CLEARANCE - 1e-6
            or y <= traj.bounds.min[1] - ROOM_CLEARANCE + 1e-6
        )
        # The room back-teleport targets the start platform.
        back_triggers = [
            entity
            for entity in document.entities("trigger_teleport")
            if _target(entity) == "bh_tp_finish_back"
        ]
        assert len(back_triggers) == 1
        back_destinations = [
            entity
            for entity in document.entities("info_teleport_destination")
            if _targetname(entity) == "bh_tp_finish_back"
        ]
        assert len(back_destinations) == 1
        start = traj.platforms[0]
        back_origin = back_destinations[0].get("origin")
        assert isinstance(back_origin, str)
        assert float(back_origin.split()[0]) == pytest.approx(start.center[0], abs=1e-9)
        assert float(back_origin.split()[1]) == pytest.approx(start.center[1], abs=1e-9)


@pytest.mark.parametrize("preset", PRESETS)
def test_rooms_are_clear_of_the_map(preset: Difficulty) -> None:
    for seed in range(20):
        params = TrajectoryParams.for_preset(preset, count=25, seed=seed)
        traj = generate(params)
        solids = _solids(traj)
        volumes = teleport_volumes(traj)
        base = base_slab(traj, volumes)
        assert base is not None
        base_box = Aabb.from_center_size(base.center, base.size)
        slab_boxes = [
            Aabb.from_center_size(box.center, box.size)
            for v in volumes
            for box in v.boxes
        ]
        for box in zone_boxes(traj):
            room_box = Aabb.from_center_size(box.center, box.size)
            for solid in solids:
                assert not overlap(room_box, solid)
            assert not overlap(room_box, base_box)
            for slab in slab_boxes:
                assert not overlap(room_box, slab)
        # The finish/secret triggers never overlap the per-tier fall slabs.
        finish = finish_zone(traj)
        triggers = [Aabb.from_center_size(finish.trigger.center, finish.trigger.size)]
        triggers.extend(
            Aabb.from_center_size(zone.trigger.center, zone.trigger.size)
            for zone in secret_zones(traj)
        )
        for trigger in triggers:
            for slab in slab_boxes:
                assert not overlap(trigger, slab)


@pytest.mark.parametrize("preset", PRESETS)
def test_rooms_do_not_overlap_each_other(preset: Difficulty) -> None:
    for seed in range(20):
        params = TrajectoryParams.for_preset(preset, count=25, seed=seed)
        traj = generate(params)
        boxes = zone_boxes(traj)
        # Each room contributes a floor and four walls; group them per room.
        assert len(boxes) % 5 == 0
        rooms = []
        for start in range(0, len(boxes), 5):
            group = boxes[start : start + 5]
            room = Aabb.from_center_size(group[0].center, group[0].size)
            for box in group[1:]:
                room = room.union(Aabb.from_center_size(box.center, box.size))
            rooms.append(room)
        for i, first in enumerate(rooms):
            for second in rooms[i + 1 :]:
                assert not overlap(first, second)
        # The finish room and every secret room occupy distinct slots.
        finish = finish_zone(traj)
        assert finish is not None
        assert len(rooms) == 1 + len(secret_zones(traj))


def test_every_teleport_target_resolves_to_one_destination() -> None:
    for preset in PRESETS:
        for seed in range(10):
            traj = generate(TrajectoryParams.for_preset(preset, count=25, seed=seed))
            document = trajectory_map(traj)
            destinations = [_targetname(e) for e in document.entities("info_teleport_destination")]
            targets = [_target(e) for e in document.entities("trigger_teleport")]
            assert len(destinations) == len(set(destinations))
            assert all(name.startswith("bh_") for name in destinations)
            assert set(targets) == set(destinations)
            assert len(targets) >= len(destinations)


# --- secrets ----------------------------------------------------------------


@pytest.mark.parametrize("preset", PRESETS)
def test_secrets_are_off_path_and_clear(preset: Difficulty) -> None:
    for seed in range(SEEDS):
        params = TrajectoryParams.for_preset(preset, count=25, seed=seed)
        traj = generate(params)
        assert 0 <= len(traj.secrets) <= 2
        solids = _solids(traj)
        for secret in traj.secrets:
            source = traj.platforms[secret.segment_index]
            # Off the heading line by at least one base max flat gap.
            assert _lateral_offset(secret, source) >= params.gap[1] - 1e-6
            # The secret platform never overlaps the source platform.
            assert not overlap(secret.box, source.aabb)
            # No solid intersections for the platform or its trigger volume.
            for solid in solids:
                assert not overlap(secret.box, solid)
                assert not overlap(secret.trigger_aabb, solid)
            # The trigger stands on the secret platform top, inside its footprint.
            assert secret.trigger_aabb.min[2] == pytest.approx(secret.box.max[2], abs=1e-9)
            assert secret.trigger_aabb.min[0] >= secret.box.min[0] - 1e-9
            assert secret.trigger_aabb.max[0] <= secret.box.max[0] + 1e-9
            assert secret.trigger_aabb.min[1] >= secret.box.min[1] - 1e-9
            assert secret.trigger_aabb.max[1] <= secret.box.max[1] + 1e-9
            assert secret.box.size == pytest.approx(SECRET_SIZE)
            assert secret.trigger_aabb.size == pytest.approx(SECRET_TRIGGER_SIZE)
            # The secret sits below the source (hidden, not on the path).
            assert secret.box.max[2] < source.center[2]
            # The back-teleport lands on a checkpoint at or after the source.
            assert secret.checkpoint_platform in traj.checkpoints
            assert secret.checkpoint_platform >= secret.segment_index


@pytest.mark.parametrize("preset", PRESETS)
def test_secret_rooms_and_back_teleports(preset: Difficulty) -> None:
    for seed in range(20):
        params = TrajectoryParams.for_preset(preset, count=25, seed=seed)
        traj = generate(params)
        document = trajectory_map(traj)
        zones = secret_zones(traj)
        assert len(zones) == len(traj.secrets)
        for zone in zones:
            trigger = Aabb.from_center_size(zone.trigger.center, zone.trigger.size)
            secret = traj.secrets[zone.index]
            assert trigger.min == pytest.approx(secret.trigger_aabb.min, abs=1e-9)
            assert trigger.max == pytest.approx(secret.trigger_aabb.max, abs=1e-9)
            # The room back-teleport destination is a checkpoint platform,
            # DESTINATION_HEIGHT above its top and inside its XY footprint.
            checkpoint = traj.platforms[secret.checkpoint_platform]
            back = zone.room.back_destination
            assert checkpoint.aabb.min[0] - 1e-6 <= back[0] <= checkpoint.aabb.max[0] + 1e-6
            assert checkpoint.aabb.min[1] - 1e-6 <= back[1] <= checkpoint.aabb.max[1] + 1e-6
            assert back[2] == pytest.approx(checkpoint.center[2] + 32.0, abs=1e-9)
            # The room is a solid, open-top box clear of the map.
            boxes = room_boxes(zone.room)
            assert len(boxes) == 5
            for box in boxes:
                assert box.size[0] > 0 and box.size[1] > 0 and box.size[2] > 0
            destinations = [
                _targetname(e)
                for e in document.entities("info_teleport_destination")
            ]
            assert zone.destination_targetname in destinations
            assert zone.room.back_target in destinations
        # Every secret trigger is on the secret platform top.
        for secret in traj.secrets:
            assert secret.trigger_aabb.min[2] == pytest.approx(secret.box.max[2], abs=1e-9)


def test_secret_count_distribution_over_the_property_run() -> None:
    distribution: Counter[tuple[Difficulty, int]] = Counter()
    for preset in PRESETS:
        for seed in range(SEEDS):
            traj = generate(TrajectoryParams.for_preset(preset, count=25, seed=seed))
            distribution[(preset, len(traj.secrets))] += 1
    report = {
        preset: {count: distribution[(preset, count)] for count in range(3)}
        for preset in PRESETS
    }
    # Report the distribution (visible with -s) and assert the 0..2 bound.
    print(f"secret count distribution over {SEEDS} seeds x 3 presets: {report}")
    for preset in PRESETS:
        assert sum(report[preset].values()) == SEEDS
        assert report[preset][2] > 0, "some seeds must reach the 2-secret cap"


def test_secrets_can_be_disabled() -> None:
    params = TrajectoryParams.for_preset("medium", count=25, seed=0, secrets_count=0)
    traj = generate(params)
    assert traj.secrets == ()
    assert secret_zones(traj) == ()
    document = trajectory_map(traj)
    assert not any(
        _targetname(e).startswith("bh_tp_secret")
        for e in document.entities("info_teleport_destination")
    )


def test_finish_can_be_disabled() -> None:
    params = TrajectoryParams.for_preset("medium", count=25, seed=0, finish=False)
    traj = generate(params)
    assert traj.finish_platform is None
    assert finish_zone(traj) is None
    document = trajectory_map(traj)
    assert not any(
        _targetname(e) == "bh_tp_finish"
        for e in document.entities("info_teleport_destination")
    )
    # No finish column either.
    volumes = teleport_volumes(traj)
    base = base_slab(traj, volumes)
    assert base is not None
    base_top = base.center[2] + base.size[2] / 2.0
    columns = dict(support_columns(traj, base_top))
    assert len(traj.platforms) - 1 not in columns


def test_finish_column_present_without_tiers() -> None:
    # A waves-off chain has no final push shaft, so the finish platform gets a
    # centred support column reaching its underside, like a checkpoint.
    traj = generate(TrajectoryParams(count=12, seed=5, ramp_every=4, wave_len=None))
    assert traj.finish_platform == len(traj.platforms) - 1
    volumes = teleport_volumes(traj)
    base = base_slab(traj, volumes)
    assert base is not None
    base_top = base.center[2] + base.size[2] / 2.0
    columns = dict(support_columns(traj, base_top))
    assert traj.finish_platform in columns
    finish_platform = traj.platforms[traj.finish_platform]
    column = columns[traj.finish_platform]
    assert column.center[2] + column.size[2] / 2.0 == pytest.approx(
        finish_platform.aabb.min[2], abs=1e-9
    )


def test_room_material_hook() -> None:
    # The room brushes reuse the platform template material by default; the
    # ``material`` hook recolours a single brush without touching the prototype.
    from bhop_gen.geometry.mesh import Box
    from bhop_gen.kv3 import Element
    from bhop_gen.kv3.schema import MapDocument

    document = MapDocument.from_template()
    box = Box(center=(0.0, 0.0, 0.0), size=(64.0, 64.0, 64.0))
    default_mesh = document.platform(box)
    default_data = default_mesh.get("meshData")
    assert isinstance(default_data, Element)
    default_materials = default_data.get("materials")
    assert isinstance(default_materials, list) and default_materials

    custom_mesh = document.platform(box, "materials/dev/dev_measuregeneric01")
    custom_data = custom_mesh.get("meshData")
    assert isinstance(custom_data, Element)
    assert custom_data.get("materials") == ["materials/dev/dev_measuregeneric01"]
    # The earlier brush keeps its template material.
    assert default_data.get("materials") == default_materials


def test_finish_size_constant_and_small_platform_enlargement() -> None:
    assert FINISH_SIZE == (256.0, 256.0)
    params = TrajectoryParams(
        count=8,
        seed=2,
        platform_size=(128.0, 128.0, 64.0),
        checkpoint_every=None,
        spawn_count=None,
        ramp_every=0,
    )
    traj = generate(params)
    finish_platform = traj.platforms[traj.finish_platform]
    assert finish_platform.size[0] >= FINISH_SIZE[0]
    assert finish_platform.size[1] >= FINISH_SIZE[1]


# --- waves-off / linear map unchanged ---------------------------------------


def test_linear_map_is_unchanged() -> None:
    document = linear_map(5)
    assert len(document.world_meshes()) == 5
    assert len(document.entities("trigger_teleport")) == 1
    assert len(document.entities("info_teleport_destination")) == 1
    assert document.entities("trigger_push") == []
    # The default-seed rampless CLI call still yields the plain linear row.
    assert _mask_ids(build_document(5, 0, 0).dump()) == _mask_ids(linear_map(5).dump())


def test_waves_off_trajectory_map_keeps_the_golden_chain() -> None:
    # The finish/secret planning consumes RNG only after the chain, so the
    # waves-off chain geometry is unchanged (golden hash lives in test_tiers).
    params = TrajectoryParams(count=12, seed=5, ramp_every=4)
    traj = generate(params)
    assert traj.finish_platform == 11
    # Disabling finish/secrets does not change the chain either.
    plain = generate(TrajectoryParams(count=12, seed=5, ramp_every=4, finish=False, secrets_count=0))
    assert plain.platforms == traj.platforms
    assert plain.segments == traj.segments


# --- CLI --------------------------------------------------------------------


def test_cli_secrets_off_and_on(tmp_path: Path) -> None:
    on = build_document(25, 2)
    off = build_document(25, 2, secrets="off")
    assert _mask_ids(off.dump()) != _mask_ids(on.dump())
    off_params = TrajectoryParams.for_preset("medium", count=25, seed=2, secrets_count=0)
    assert _mask_ids(off.dump()) == _mask_ids(trajectory_map(generate(off_params)).dump())
    with pytest.raises(ValueError):
        build_document(25, 2, secrets="maybe")

    out = tmp_path / "secrets_off.vmap"
    assert main(
        [
            "gen",
            "--name",
            "secrets_off",
            "--seed",
            "2",
            "--count",
            "25",
            "--secrets",
            "off",
            "--out",
            str(out),
        ]
    ) == 0
    text = out.read_text(encoding="utf-8")
    validate(text)
    assert write(parse(text)) == text
