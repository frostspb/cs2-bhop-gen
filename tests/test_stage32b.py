from __future__ import annotations

import re
from dataclasses import replace
from math import hypot
from pathlib import Path

import pytest

from bhop_gen.cli import build_document, main
from bhop_gen.geometry.aabb import Aabb, min_clearance, overlap
from bhop_gen.geometry.ballistics import PUSH_ENGINE_SCALE
from bhop_gen.geometry.mesh import Box, mesh_world_aabb
from bhop_gen.geometry.reachability import PUSH_EXIT_CLEARANCE_Z, PUSH_EXIT_GAP_MAX, TELEPORT_TOP_CLEARANCE_MIN
from bhop_gen.geometry.trajectory import (
    ASCENT_SHAFT_MIN_SIZE,
    ASCENT_SHAFT_SIZE,
    CHECKPOINT_SIZE,
    DEFAULT_WAVE_LEN,
    PUSH_EXIT_GAP,
    PUSH_GAP_STEP,
    PUSH_RECEIVER_SIZE,
    SPAWN_SPACING,
    Difficulty,
    TrajectoryParams,
    generate,
    spawn_footprint,
    unit_direction,
)
from bhop_gen.kv3 import Element, parse, validate, walk, write
from bhop_gen.kv3.schema import MapDocument, format_vec3
from bhop_gen.layouts import (
    DESTINATION_HEIGHT,
    PUSH_PAD_THICKNESS,
    PUSH_TRIGGER_HEIGHT,
    SPAWN_HEIGHT,
    TELEPORT_MARGIN,
    architecture_boxes,
    decor_pieces,
    push_pad_boxes,
    push_trigger_spec,
    room_supports,
    safety_trigger,
    skyline_boxes,
    spawn_points,
    teleport_volumes,
    trajectory_map,
    zone_boxes,
)

SPAWN_HEIGHT_LAYOUT = 0.4147644043
DESTINATION_HEIGHT_LAYOUT = 0.0000305176


def _vec3(value: str) -> tuple[float, float, float]:
    x, y, z = (float(part) for part in value.split())
    return (x, y, z)


def _properties(entity: Element) -> Element:
    properties = entity.get("entity_properties")
    assert isinstance(properties, Element)
    return properties


def _entity_box(entity: Element) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
    children = entity.get("children")
    assert isinstance(children, list) and len(children) == 1
    return mesh_world_aabb(children[0])


def _aabb(entity: Element) -> Aabb:
    low, high = _entity_box(entity)
    return Aabb(low, high)


def _mask_ids(text: str) -> str:
    text = re.sub(
        r'"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"',
        '"<guid>"',
        text,
    )
    return re.sub(r'("referenceID" "uint64" )"0x[0-9a-fA-F]+"', r'\1"<ref>"', text)


# --- trigger_push schema builder -------------------------------------------


def test_trigger_push_builder_props_brush_and_roundtrip() -> None:
    document = MapDocument.from_template()
    document.clear_world()
    box = Box(center=(120.0, -40.0, 96.0), size=(64.0, 64.0, 512.0))
    entity = document.trigger_push(box, (81.5, 30.0, 0.0), 970)
    assert document.entities("trigger_push") == [entity]
    props = _properties(entity)
    assert props.get("classname") == "trigger_push"
    assert props.get("pushdir") == "81.5 30 0"
    assert props.get("speed") == "970"
    assert props.get("triggeronstarttouch") == "0"
    assert props.get("spawnflags") == "4097"
    for key in (
        "target",
        "landmark",
        "use_landmark_angles",
        "mirror_player",
        "check_if_dest_clear_for_player",
    ):
        assert props.get(key) is None
    singular_window = _aabb(entity)
    assert singular_window.min == pytest.approx((88.0, -72.0, -160.0), abs=1e-9)
    assert singular_window.max == pytest.approx((152.0, -8.0, 352.0), abs=1e-9)

    default = MapDocument.from_template()
    default.clear_world()
    default_entity = default.trigger_push(box)
    assert _properties(default_entity).get("pushdir") == "90 0 0"
    assert _properties(default_entity).get("speed") == "40"

    with pytest.raises(ValueError):
        document.trigger_push(box, speed=0)

    # Experimental variants (push lab): Once Only + start-touch variants.
    once = document.trigger_push(
        box, (81.5, 30.0, 0.0), 970, spawnflags=4224, triggeronstarttouch=True
    )
    once_props = _properties(once)
    assert once_props.get("spawnflags") == "4224"
    assert once_props.get("triggeronstarttouch") == "1"
    assert once_props.get("pushdir") == "81.5 30 0"
    assert sum(1 for attr in once_props.attrs if attr.key == "spawnflags") == 1
    with pytest.raises(ValueError):
        document.trigger_push(box, spawnflags=0)

    text = document.dump()
    validate(text)
    assert write(parse(text)) == text
    prefix = parse(text)[0]
    assert "materials/tools/toolstrigger.vmat" in prefix.get("map_asset_references")
    node_ids = [
        node.get("nodeID") for element in parse(text) for node in walk(element) if node.get("nodeID") is not None
    ]
    assert len(node_ids) == len(set(node_ids))


# --- push ascent physics ----------------------------------------------------


def test_push_speed_formula_and_geometry() -> None:
    params = TrajectoryParams.for_preset("medium", count=25, seed=0)
    traj = generate(params)
    pushes = [ascent for ascent in traj.ascents if ascent.kind == "push"]
    assert pushes
    for ascent in pushes:
        assert ascent.shaft_aabb is not None
        spec = push_trigger_spec(traj, ascent)
        segment = traj.segments[ascent.receiving_segment]
        entry = traj.platforms[segment.start]
        receiver = traj.platforms[segment.end]
        height = receiver.center[2] - entry.center[2]
        assert height == pytest.approx(params.ascent_height)
        # The entity speed is the analytic arc speed scaled by the tick factor
        # (the old analytic ceil(sqrt(2*g*h*1.15)) formula is gone).
        assert spec.speed == round(spec.solution.speed * PUSH_ENGINE_SCALE)
        # The arc is directed at the receiver (not straight up) and lands on its
        # centre top.
        assert spec.direction == (spec.solution.pitch, spec.solution.yaw, 0.0)
        assert spec.solution.landing_xy == pytest.approx(
            (receiver.center[0], receiver.center[1]), abs=1e-6
        )
        assert spec.solution.point_at(spec.solution.flight_time)[2] == pytest.approx(
            receiver.center[2], abs=1e-6
        )
        # The receiver is at least PUSH_RECEIVER_SIZE in XY.
        assert receiver.size[0] >= PUSH_RECEIVER_SIZE
        assert receiver.size[1] >= PUSH_RECEIVER_SIZE
        # The receiving platform is raised and shifted forward, never above the
        # shaft exit (the player launches up out of the shaft towards it).
        shaft = ascent.shaft_aabb
        assert shaft.center[0] == pytest.approx(entry.center[0])
        assert shaft.center[1] == pytest.approx(entry.center[1])
        dx = max(
            receiver.aabb.min[0] - shaft.max[0],
            shaft.min[0] - receiver.aabb.max[0],
            0.0,
        )
        dy = max(
            receiver.aabb.min[1] - shaft.max[1],
            shaft.min[1] - receiver.aabb.max[1],
            0.0,
        )
        gap = (dx * dx + dy * dy) ** 0.5
        assert PUSH_EXIT_GAP - 1e-6 <= gap <= PUSH_EXIT_GAP_MAX + 1e-6
        assert receiver.aabb.min[2] >= shaft.max[2]


def test_vertical_push_ascent_invariants_50_seeds() -> None:
    """Every push ascent is vertical and safely contained inside its receiver."""
    for preset in (Difficulty.EASY, Difficulty.MEDIUM, Difficulty.HARD):
        for count in (9, 17, 25):
            for seed in range(50):
                params = TrajectoryParams.for_preset(preset, count=count, seed=seed)
                traj = generate(params)
                for ascent in traj.ascents:
                    if ascent.kind != "push":
                        continue
                    assert ascent.shaft_aabb is not None
                    segment = traj.segments[ascent.receiving_segment]
                    entry = traj.platforms[segment.start]
                    receiver = traj.platforms[segment.end]
                    shaft = ascent.shaft_aabb
                    assert receiver.center[2] - entry.center[2] == pytest.approx(
                        params.ascent_height
                    )
                    assert ASCENT_SHAFT_MIN_SIZE - 1e-6 <= shaft.size[0] <= ASCENT_SHAFT_SIZE + 1e-6
                    assert shaft.size[0] == pytest.approx(shaft.size[1])
                    # The shaft stays centred over the entry platform while the
                    # receiver is shifted forward: it never covers the exit.
                    assert shaft.center[0] == pytest.approx(entry.center[0])
                    assert shaft.center[1] == pytest.approx(entry.center[1])
                    direction = unit_direction(entry.heading)
                    axis = 0 if abs(direction[0]) >= abs(direction[1]) else 1
                    # The receiver sits `gap` ahead along the dominant axis; the
                    # gap widens from PUSH_EXIT_GAP in PUSH_GAP_STEP up to
                    # PUSH_EXIT_GAP_MAX (a wider receiver needs more room).
                    offset = abs(receiver.center[axis] - entry.center[axis])
                    gap = offset - shaft.size[axis] / 2.0 - receiver.size[axis] / 2.0
                    assert PUSH_EXIT_GAP - 1e-6 <= gap <= PUSH_EXIT_GAP_MAX + 1e-6
                    step_rem = (gap - PUSH_EXIT_GAP) % PUSH_GAP_STEP
                    assert min(step_rem, PUSH_GAP_STEP - step_rem) == pytest.approx(
                        0.0, abs=1e-6
                    )
                    assert receiver.center[1 - axis] == pytest.approx(entry.center[1 - axis])
                    dx = max(
                        receiver.aabb.min[0] - shaft.max[0],
                        shaft.min[0] - receiver.aabb.max[0],
                        0.0,
                    )
                    dy = max(
                        receiver.aabb.min[1] - shaft.max[1],
                        shaft.min[1] - receiver.aabb.max[1],
                        0.0,
                    )
                    assert (dx * dx + dy * dy) ** 0.5 == pytest.approx(gap)
                    assert shaft.min[2] == pytest.approx(entry.center[2])
                    assert shaft.max[2] == pytest.approx(
                        receiver.center[2] - receiver.size[2]
                    )
                    # The prism above the shaft exit is free of every solid.
                    prism = Aabb(
                        (shaft.min[0], shaft.min[1], shaft.max[2]),
                        (
                            shaft.max[0],
                            shaft.max[1],
                            receiver.aabb.max[2] + PUSH_EXIT_CLEARANCE_Z,
                        ),
                    )
                    # The exit prism was reserved free of every solid placed
                    # *before* this ascent (later tiers are not re-checked).
                    for platform in traj.platforms[: entry.index + 1]:
                        assert not overlap(prism, platform.aabb)
                    for segment, ramp in traj.ramp_solids:
                        if segment >= ascent.entry_segment:
                            continue
                        assert not overlap(prism, ramp.aabb)
                    spec = push_trigger_spec(traj, ascent)
                    assert spec.direction == (spec.solution.pitch, spec.solution.yaw, 0.0)
                    assert spec.speed == round(spec.solution.speed * PUSH_ENGINE_SCALE)
                    assert spec.solution.point_at(
                        spec.solution.flight_time
                    )[2] == pytest.approx(receiver.center[2], abs=1e-6)


@pytest.mark.parametrize("height", [512.0, 640.0, 768.0])
@pytest.mark.parametrize("preset", [Difficulty.EASY, Difficulty.MEDIUM, Difficulty.HARD])
def test_push_speed_formula_other_heights(
    preset: Difficulty, height: float
) -> None:
    for seed in range(10):
        params = TrajectoryParams.for_preset(
            preset, count=17, seed=seed, ascent_height=height
        )
        traj = generate(params)
        for ascent in traj.ascents:
            if ascent.kind != "push":
                continue
            segment = traj.segments[ascent.receiving_segment]
            entry = traj.platforms[segment.start]
            receiver = traj.platforms[segment.end]
            assert receiver.center[2] - entry.center[2] == pytest.approx(height)
            spec = push_trigger_spec(traj, ascent)
            assert spec.speed == round(spec.solution.speed * PUSH_ENGINE_SCALE)
            assert spec.direction == (spec.solution.pitch, spec.solution.yaw, 0.0)
            assert spec.solution.landing_xy == pytest.approx(
                (receiver.center[0], receiver.center[1]), abs=1e-6
            )


def test_push_trigger_emitted_in_reserved_shaft_and_ramp_ascent_emits_none() -> None:
    push_params = TrajectoryParams.for_preset("medium", count=25, seed=1, ascent="push")
    push_traj = generate(push_params)
    push_doc = trajectory_map(push_traj)
    push_triggers = push_doc.entities("trigger_push")
    assert len(push_triggers) == len([a for a in push_traj.ascents if a.kind == "push"])
    for trigger, ascent in zip(push_triggers, push_traj.ascents):
        assert ascent.shaft_aabb is not None
        box = _aabb(trigger)
        # 64 u calibrated zone on the pad (XY = shaft footprint), not the shaft.
        assert box.min[:2] == pytest.approx(ascent.shaft_aabb.min[:2], abs=1e-9)
        assert box.max[:2] == pytest.approx(ascent.shaft_aabb.max[:2], abs=1e-9)
        entry = push_traj.platforms[push_traj.segments[ascent.receiving_segment].start]
        assert box.min[2] == pytest.approx(entry.center[2] + PUSH_PAD_THICKNESS, abs=1e-9)
        assert box.size[2] == pytest.approx(PUSH_TRIGGER_HEIGHT, abs=1e-9)
        assert box.max[2] <= ascent.shaft_aabb.max[2] + 1e-9
        spec = push_trigger_spec(push_traj, ascent)
        props = _properties(trigger)
        assert props.get("pushdir") == format_vec3(spec.direction)
        # Directed at the receiver: Source 2 pitch is negative (upwards).
        assert float(props.get("pushdir").split()[0]) < 0.0
        assert props.get("speed") == str(spec.speed)
        assert props.get("triggeronstarttouch") == "1"
        assert props.get("spawnflags") == "4225"

    ramp_params = TrajectoryParams.for_preset("medium", count=25, seed=1, ascent="ramp")
    ramp_traj = generate(ramp_params)
    ramp_doc = trajectory_map(ramp_traj)
    assert ramp_doc.entities("trigger_push") == []
    assert all(ascent.kind == "ramp" for ascent in ramp_traj.ascents)


# --- rest checkpoints -------------------------------------------------------


def test_checkpoints_interval_size_and_clearance() -> None:
    for seed in range(6):
        params = TrajectoryParams.for_preset("medium", count=26, seed=seed)
        traj = generate(params)
        assert traj.checkpoints[0] == 0
        assert list(traj.checkpoints) == sorted(traj.checkpoints)
        for earlier, later in zip(traj.checkpoints, traj.checkpoints[1:]):
            assert params.checkpoint_every[0] <= later - earlier <= params.checkpoint_every[1]
        for index in traj.checkpoints:
            platform = traj.platforms[index]
            assert platform.size[0] >= CHECKPOINT_SIZE[0]
            assert platform.size[1] >= CHECKPOINT_SIZE[1]
            assert platform.size[2] == params.platform_size[2]
        assert len(traj.checkpoints) > 1


def test_checkpoints_enlarge_small_platforms_and_keep_clearance_and_landing_rule() -> None:
    params = TrajectoryParams(
        count=15,
        seed=3,
        ramp_every=3,
        platform_size=(128.0, 128.0, 64.0),
        checkpoint_every=(2, 2),
        spawn_count=(6, 6),
    )
    traj = generate(params)
    assert traj.checkpoints == (0, 2, 4, 6, 8, 10, 12, 14)
    for index in traj.checkpoints:
        platform = traj.platforms[index]
        assert platform.size[0] >= 256.0
        assert platform.size[1] >= 256.0
        assert platform.size[2] == 64.0
    # Platform 0 also fits the spawn grid.
    footprint = spawn_footprint(traj.spawn_count)
    assert traj.platforms[0].size[0] >= footprint[0]
    assert traj.platforms[0].size[1] >= footprint[1]
    assert traj.platforms[0].center[2] == 0.0
    # Widened landing after a surf ramp still holds (max of both rules).
    landing = params.platform_size[0] * params.landing_scale
    ramp_landings = {segment + 1 for segment, _ in traj.ramp_solids}
    assert ramp_landings
    for index in ramp_landings:
        platform = traj.platforms[index]
        assert platform.size[0] >= landing - 1e-9
        assert platform.size[1] >= landing - 1e-9
        if index in traj.checkpoints:
            assert platform.size[0] >= 256.0 and platform.size[1] >= 256.0
    # Clearance holds after enlarging before candidate acceptance.
    for i, platform in enumerate(traj.platforms):
        for j in range(i + 2, len(traj.platforms)):
            other = traj.platforms[j]
            assert not overlap(platform.aabb, other.aabb)
            assert min_clearance(platform.aabb, [other.aabb]) >= params.clearance
    for segment, ramp in traj.ramp_solids:
        for index, platform in enumerate(traj.platforms):
            assert not overlap(ramp.aabb, platform.aabb)
            if index not in (segment, segment + 1):
                assert min_clearance(ramp.aabb, [platform.aabb]) >= params.clearance


# --- spawn points -----------------------------------------------------------


def test_spawns_count_spacing_facing_and_on_platform(tmp_path: Path) -> None:
    for preset in Difficulty:
        for seed in range(5):
            params = TrajectoryParams.for_preset(preset, count=20, seed=seed)
            traj = generate(params)
            assert 6 <= traj.spawn_count <= 8
            origins = spawn_points(traj)
            assert len(origins) == traj.spawn_count
            platform = traj.platforms[0]
            heading = platform.heading
            for x, y, z in origins:
                assert abs(x - platform.center[0]) <= platform.size[0] / 2
                assert abs(y - platform.center[1]) <= platform.size[1] / 2
                assert z == pytest.approx(platform.center[2] + SPAWN_HEIGHT, abs=1e-9)
            for i, a in enumerate(origins):
                nearest = min(
                    hypot(a[0] - b[0], a[1] - b[1])
                    for j, b in enumerate(origins)
                    if j != i
                )
                assert nearest == pytest.approx(SPAWN_SPACING, abs=1e-9)
            document = trajectory_map(traj)
            spawn_entities = document.entities("info_player_terrorist")
            assert len(spawn_entities) == traj.spawn_count
            for entity, origin in zip(spawn_entities, origins):
                raw = entity.get("origin")
                assert isinstance(raw, str)
                assert _vec3(raw) == pytest.approx(origin, abs=1e-9)
                angles = entity.get("angles")
                assert isinstance(angles, str)
                assert float(angles.split()[1]) == pytest.approx(heading, abs=1e-6)

    # Small platform 0 is enlarged to fit the grid, keeping its top at Z = 0.
    params = TrajectoryParams(
        count=6,
        seed=2,
        platform_size=(128.0, 128.0, 64.0),
        spawn_count=(8, 8),
        checkpoint_every=None,
    )
    traj = generate(params)
    assert traj.spawn_count == 8
    footprint = spawn_footprint(8)
    assert traj.platforms[0].size[0] >= footprint[0]
    assert traj.platforms[0].size[1] >= footprint[1]
    assert traj.platforms[0].center[2] == 0.0
    for x, y, _ in spawn_points(traj):
        assert abs(x) <= traj.platforms[0].size[0] / 2
        assert abs(y) <= traj.platforms[0].size[1] / 2

    # Legacy direct params keep one spawn in the platform centre.
    legacy = generate(count=8, seed=1)
    assert legacy.spawn_count == 1
    assert spawn_points(legacy) == (
        (legacy.platforms[0].center[0], legacy.platforms[0].center[1], legacy.platforms[0].center[2] + SPAWN_HEIGHT),
    )
    assert SPAWN_HEIGHT_LAYOUT == SPAWN_HEIGHT


# --- per-tier teleports -----------------------------------------------------


def _assert_map_invariants(traj, document: MapDocument) -> None:
    """Check every Stage 3.2b invariant on a built document."""
    platforms = traj.platforms
    architecture = architecture_boxes(traj)
    base = architecture[0]
    base_top = base.center[2] + base.size[2] / 2.0
    expected_meshes = (
        len(platforms)
        + len(traj.ramps)
        # Each mirrored surf ramp pair is emitted as two separate world meshes.
        + 2 * len(traj.ramp_pairs)
        # Each chute is emitted as three separate world meshes.
        + 3 * len(traj.chutes)
        + len(architecture)
        + len(zone_boxes(traj))
        + len(room_supports(traj))
        + len(decor_pieces(traj, base_top))
        + len(skyline_boxes(traj, base, 0))
        + len(push_pad_boxes(traj))
    )
    assert len(document.world_meshes()) == expected_meshes
    solids = [platform.aabb for platform in platforms] + [ramp.aabb for _, ramp in traj.ramp_solids]

    push_entities = document.entities("trigger_push")
    push_shafts = [ascent.shaft_aabb for ascent in traj.ascents if ascent.kind == "push" and ascent.shaft_aabb is not None]
    assert len(push_entities) == len(push_shafts)
    push_boxes = []
    for entity, shaft in zip(push_entities, push_shafts):
        box = _aabb(entity)
        # 64 u zone on the pad: XY = shaft footprint, Z = pad top .. +PUSH_TRIGGER_HEIGHT.
        assert box.min[:2] == pytest.approx(shaft.min[:2], abs=1e-9)
        assert box.max[:2] == pytest.approx(shaft.max[:2], abs=1e-9)
        assert box.size[2] == pytest.approx(PUSH_TRIGGER_HEIGHT, abs=1e-9)
        assert shaft.min[2] - 1e-9 <= box.min[2] and box.max[2] <= shaft.max[2] + 1e-9
        props = _properties(entity)
        assert props.get("triggeronstarttouch") == "1"
        assert props.get("spawnflags") == "4225"
        for key in ("pushdir", "speed"):
            assert isinstance(props.get(key), str) and props.get(key)
        push_boxes.append(box)

    triggers = document.entities("trigger_teleport")
    destinations = document.entities("info_teleport_destination")
    expected_volumes = teleport_volumes(traj)
    assert len(triggers) >= len(expected_volumes)
    dest_names = []
    destination_origins: dict[str, tuple[float, float, float]] = {}
    for destination in destinations:
        name = _properties(destination).get("targetname")
        assert isinstance(name, str) and name.startswith("bh_")
        dest_names.append(name)
        raw = destination.get("origin")
        assert isinstance(raw, str)
        destination_origins[name] = _vec3(raw)
    assert len(dest_names) == len(set(dest_names))
    # Every trigger_teleport target resolves to a destination; a tier volume
    # emits one trigger per split rectangle, all sharing its targetname.
    targets = []
    trigger_boxes: dict[str, list[Aabb]] = {}
    for trigger in triggers:
        target = _properties(trigger).get("target")
        assert isinstance(target, str) and target.startswith("bh_")
        targets.append(target)
        low, high = _entity_box(trigger)
        trigger_boxes.setdefault(target, []).append(Aabb(low, high))
    assert set(targets) == set(dest_names)
    assert all(trigger_boxes[name] for name in dest_names)

    # A safety trigger is emitted below the whole map when it fits; it reuses
    # the first volume's targetname, adding one extra trigger box last.
    safety = safety_trigger(traj)
    embedded_volume_boxes: list[Aabb] = []
    for volume in expected_volumes:
        assert volume.targetname in destination_origins
        planned = [
            Aabb.from_center_size(box.center, box.size) for box in volume.boxes
        ]
        actual = trigger_boxes.get(volume.targetname, [])
        safety_extra = (
            1 if safety is not None and safety.targetname == volume.targetname else 0
        )
        assert len(actual) == len(planned) + safety_extra >= 1
        for box, planned_box in zip(actual, planned):
            # Each emitted trigger matches one planned split box.
            assert box.min == pytest.approx(planned_box.min, abs=1e-9)
            assert box.max == pytest.approx(planned_box.max, abs=1e-9)
            for solid in solids + push_boxes:
                assert not overlap(box, solid), (
                    "teleport intersects solid",
                    volume.tier_index,
                )
            for other in embedded_volume_boxes:
                assert not overlap(box, other), (
                    "teleport volumes overlap",
                    volume.tier_index,
                )
            embedded_volume_boxes.append(box)

        assert destination_origins[volume.targetname] == pytest.approx(
            volume.destination, abs=1e-9
        )
        checkpoint = platforms[volume.checkpoint_platform]
        assert volume.destination[2] == pytest.approx(
            checkpoint.center[2] + DESTINATION_HEIGHT, abs=1e-9
        )
        # Destination stays inside its checkpoint platform footprint and off
        # every trigger (validator rule 4).
        assert (
            checkpoint.aabb.min[0] - 1e-6
            <= volume.destination[0]
            <= checkpoint.aabb.max[0] + 1e-6
        )
        assert (
            checkpoint.aabb.min[1] - 1e-6
            <= volume.destination[1]
            <= checkpoint.aabb.max[1] + 1e-6
        )
        # Destination faces the leaving segment of its checkpoint platform.
        matching = [
            entity
            for entity in destinations
            if _properties(entity).get("targetname") == volume.targetname
        ]
        assert len(matching) == 1
        angles = matching[0].get("angles")
        assert isinstance(angles, str)
        assert float(angles.split()[1]) == pytest.approx(checkpoint.heading, abs=1e-6)

    # Spawns exist and sit on platform 0.
    if traj.spawn_count > 1:
        spawn_entities = document.entities("info_player_terrorist")
        assert len(spawn_entities) == traj.spawn_count
        expected_origins = spawn_points(traj)
        for entity, origin in zip(spawn_entities, expected_origins):
            raw = entity.get("origin")
            assert isinstance(raw, str)
            assert _vec3(raw) == pytest.approx(origin, abs=1e-9)

    # Checkpoint platforms satisfy the minimum footprint.
    for index in traj.checkpoints:
        assert platforms[index].size[0] >= CHECKPOINT_SIZE[0]
        assert platforms[index].size[1] >= CHECKPOINT_SIZE[1]


def test_per_tier_teleport_volume_geometry_and_wiring() -> None:
    params = TrajectoryParams.for_preset("medium", count=25, seed=0)
    traj = generate(params)
    assert len(traj.tiers) >= 2
    document = trajectory_map(traj)
    _assert_map_invariants(traj, document)

    for volume in teleport_volumes(traj):
        tier = traj.tiers[volume.tier_index]
        segment_set = set(tier.segments)
        boxes = [traj.platforms[i].aabb for i in tier.platforms] + [
            ramp.aabb for segment, ramp in traj.ramp_solids if segment in segment_set
        ]
        bounds = boxes[0]
        for box in boxes[1:]:
            bounds = bounds.union(box)
        lowest_top = min(traj.platforms[i].center[2] for i in tier.platforms)
        tier_bottom = min(box.min[2] for box in boxes)
        assert volume.boxes
        for planned in volume.boxes:
            low_z = planned.center[2] - planned.size[2] / 2
            high_z = planned.center[2] + planned.size[2] / 2
            # Each split rectangle lies inside the tier footprint expanded by
            # TELEPORT_MARGIN and clears the tier top by the minimum slab
            # clearance (older constants are superseded).
            assert planned.center[0] - planned.size[0] / 2 >= bounds.min[0] - TELEPORT_MARGIN - 1e-9
            assert planned.center[0] + planned.size[0] / 2 <= bounds.max[0] + TELEPORT_MARGIN + 1e-9
            assert planned.center[1] - planned.size[1] / 2 >= bounds.min[1] - TELEPORT_MARGIN - 1e-9
            assert planned.center[1] + planned.size[1] / 2 <= bounds.max[1] + TELEPORT_MARGIN + 1e-9
            assert low_z < high_z
            assert high_z <= tier_bottom - TELEPORT_TOP_CLEARANCE_MIN + 1e-6
            assert high_z <= lowest_top - TELEPORT_TOP_CLEARANCE_MIN + 1e-6
        # Split boxes never overlap another tier's expanded footprint (the
        # per-tier XY isolation rule).
        for other in teleport_volumes(traj):
            if other.tier_index == volume.tier_index:
                continue
            for planned in volume.boxes:
                for other_box in other.boxes:
                    assert not overlap(
                        Aabb.from_center_size(planned.center, planned.size),
                        Aabb.from_center_size(other_box.center, other_box.size),
                    )
        # Destination is the first checkpoint owned by the tier (platform 0 for tier 0).
        owned_checkpoints = [c for c in traj.checkpoints if c in set(tier.platforms)]
        expected_checkpoint = owned_checkpoints[0] if owned_checkpoints else tier.platforms[0]
        assert volume.checkpoint_platform == expected_checkpoint
        assert volume.targetname == f"bh_tp_tier_{tier.index}"


@pytest.mark.parametrize("preset", [Difficulty.EASY, Difficulty.MEDIUM, Difficulty.HARD])
def test_property_20_seeds_3_presets_through_trajectory_map(preset: Difficulty) -> None:
    for seed in range(20):
        params = TrajectoryParams.for_preset(preset, count=25, seed=seed)
        traj = generate(params)
        assert traj == generate(params)
        assert params.waves_enabled
        assert params.ascent == "push"
        assert len(traj.tiers) >= 2
        # Checkpoint interval drawn deterministically within (6, 8).
        assert traj.checkpoints[0] == 0
        for earlier, later in zip(traj.checkpoints, traj.checkpoints[1:]):
            assert 6 <= later - earlier <= 8
        assert 6 <= traj.spawn_count <= 8
        document = trajectory_map(traj)
        _assert_map_invariants(traj, document)
        text = document.dump()
        validate(text)
    # A ramp-wave map emits no trigger_push while keeping the same teleport invariants.
    ramp_params = TrajectoryParams.for_preset(preset, count=25, seed=0, ascent="ramp")
    ramp_traj = generate(ramp_params)
    ramp_doc = trajectory_map(ramp_traj)
    assert ramp_doc.entities("trigger_push") == []
    _assert_map_invariants(ramp_traj, ramp_doc)


# --- CLI --------------------------------------------------------------------


def test_cli_waves_and_ascent_height(tmp_path: Path) -> None:
    count, seed = 25, 2
    default = build_document(count, seed)
    default_params = TrajectoryParams.for_preset("medium", count=count, seed=seed, ramp_every=4)
    assert default_params.wave_len == DEFAULT_WAVE_LEN
    assert default_params.ascent == "push"
    assert _mask_ids(default.dump()) == _mask_ids(
        trajectory_map(generate(default_params), seed=seed).dump()
    )

    off = build_document(count, seed, waves="off")
    off_params = replace(default_params, wave_len=None)
    assert _mask_ids(off.dump()) == _mask_ids(trajectory_map(generate(off_params), seed=seed).dump())
    assert off.entities("trigger_push") == []

    ramp = build_document(count, seed, waves="ramp")
    ramp_params = replace(default_params, ascent="ramp")
    assert _mask_ids(ramp.dump()) == _mask_ids(trajectory_map(generate(ramp_params), seed=seed).dump())
    assert ramp.entities("trigger_push") == []

    raised = build_document(count, seed, ascent_height=768)
    raised_params = replace(default_params, ascent_height=768.0)
    assert _mask_ids(raised.dump()) == _mask_ids(
        trajectory_map(generate(raised_params), seed=seed).dump()
    )
    speeds = {_properties(e).get("speed") for e in default.entities("trigger_push")}
    raised_speeds = {_properties(e).get("speed") for e in raised.entities("trigger_push")}
    assert speeds != raised_speeds
    with pytest.raises(ValueError):
        build_document(count, seed, waves="teleport")

    out = tmp_path / "waves_t.vmap"
    assert main(
        [
            "gen",
            "--name",
            "waves_t",
            "--seed",
            str(seed),
            "--count",
            str(count),
            "--waves",
            "off",
            "--out",
            str(out),
        ]
    ) == 0
    text = out.read_text(encoding="utf-8")
    validate(text)
    assert _mask_ids(text) == _mask_ids(off.dump())
