"""KV3 key names, classnames and template resource names."""

from __future__ import annotations

from typing import Final

Vec3 = tuple[float, float, float]


TEMPLATE_RESOURCE: Final = "data/template_ref.vmap.txt"


WEDGE_RESOURCE: Final = "data/wedge_ref.vmap.txt"


PREFIX_TYPE: Final = "$prefix_element$"


ROOT_TYPE: Final = "CMapRootElement"


WORLD_KEY: Final = "world"


WORLD_TYPE: Final = "CMapWorld"


CHILDREN_KEY: Final = "children"


ENTITY_TYPE: Final = "CMapEntity"


MESH_TYPE: Final = "CMapMesh"


PROPERTIES_KEY: Final = "entity_properties"


CLASSNAME_KEY: Final = "classname"


TARGETNAME_KEY: Final = "targetname"


TARGET_KEY: Final = "target"


MATERIALS_KEY: Final = "materials"


SKYNAME_KEY: Final = "skyname"


MATERIAL_PREFIX: Final = "materials/"


TRIGGER_MATERIAL: Final = "materials/tools/toolstrigger.vmat"


NODE_ID_KEY: Final = "nodeID"


ORIGIN_KEY: Final = "origin"


ANGLES_KEY: Final = "angles"


ASSET_REFERENCES_KEY: Final = "map_asset_references"


REFERENCE_TYPES_KEY: Final = "map_subasset_reference_types"


REFERENCE_NAMES_KEY: Final = "map_subasset_reference_names"


REFERENCE_COUNTS_KEY: Final = "map_subasset_reference_counts"


ENTITY_REFERENCE_TYPE: Final = "entity"


SPAWN_CLASSNAME: Final = "info_player_terrorist"


SUN_CLASSNAME: Final = "light_environment"


SKY_CLASSNAME: Final = "env_sky"


TELEPORT_DESTINATION_CLASSNAME: Final = "info_teleport_destination"


TRIGGER_TELEPORT_CLASSNAME: Final = "trigger_teleport"


TRIGGER_PUSH_CLASSNAME: Final = "trigger_push"


#: ``light_environment`` prototype properties ``sun()`` may override (theme day
#: light and the Stage 3.4 night preset); every key exists in the template.
SUN_OVERRIDE_KEYS: Final = frozenset(
    {
        "color",
        "brightness",
        "skycolor",
        "skyintensity",
        "skytexture",
        "skytexturescale",
    }
)


#: ``env_sky`` prototype properties ``sky()`` may override.
SKY_OVERRIDE_KEYS: Final = frozenset(
    {
        SKYNAME_KEY,
        TARGETNAME_KEY,
        "tint_color",
        "brightnessscale",
    }
)


#: ``trigger_teleport`` prototype properties that do not exist on ``trigger_push``.
TRIGGER_PUSH_DROPPED_KEYS: Final = frozenset(
    {
        TARGET_KEY,
        "landmark",
        "use_landmark_angles",
        "mirror_player",
        "check_if_dest_clear_for_player",
    }
)


#: Default ``trigger_push`` spawnflags (base.fgd): 1 Clients + 4096 account for mass.
TRIGGER_PUSH_SPAWNFLAGS: Final = 4097


#: Production push zones (calibrated in the push lab): the defaults plus
#: 128 Once Only; paired with ``triggeronstarttouch=True``.
TRIGGER_PUSH_SPAWNFLAGS_ONCE_ONLY: Final = TRIGGER_PUSH_SPAWNFLAGS | 128
