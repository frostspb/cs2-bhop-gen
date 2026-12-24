"""Typed builders for a Source 2 ``.vmap`` document cloned from a reference template.

The template (``data/template_ref.vmap.txt``) is the ground truth for every
attribute: builders never invent keys, they deep-copy a prototype element taken
from the template and patch only what the caller supplies (origin, angles,
target names, brush dimensions).  ``clone()`` re-issues all element ids, so every
attached element is a fresh DMX node.
"""

from __future__ import annotations

import copy as copy
from collections import Counter as Counter
from functools import lru_cache as lru_cache
from importlib.resources import files as files
from typing import Final as Final

from bhop_gen.geometry.brush_mesh import sheared_box_mesh as sheared_box_mesh
from bhop_gen.geometry.mesh import Box as Box
from bhop_gen.geometry.mesh import fmt_float as fmt_float
from bhop_gen.geometry.mesh import scale_box as scale_box
from bhop_gen.geometry.ramps import SurfRamp as SurfRamp
from bhop_gen.geometry.wedge_mesh import wedge_mesh as wedge_mesh
from bhop_gen.geometry.wedge_mesh import wedge_prototype as wedge_prototype
from bhop_gen.kv3 import Attr as Attr
from bhop_gen.kv3 import Element as Element
from bhop_gen.kv3 import clone as clone
from bhop_gen.kv3 import parse as parse
from bhop_gen.kv3 import walk as walk

from .constants import ANGLES_KEY as ANGLES_KEY
from .constants import ASSET_REFERENCES_KEY as ASSET_REFERENCES_KEY
from .constants import CHILDREN_KEY as CHILDREN_KEY
from .constants import CLASSNAME_KEY as CLASSNAME_KEY
from .constants import ENTITY_REFERENCE_TYPE as ENTITY_REFERENCE_TYPE
from .constants import ENTITY_TYPE as ENTITY_TYPE
from .constants import MATERIAL_PREFIX as MATERIAL_PREFIX
from .constants import MATERIALS_KEY as MATERIALS_KEY
from .constants import MESH_TYPE as MESH_TYPE
from .constants import NODE_ID_KEY as NODE_ID_KEY
from .constants import ORIGIN_KEY as ORIGIN_KEY
from .constants import PREFIX_TYPE as PREFIX_TYPE
from .constants import PROPERTIES_KEY as PROPERTIES_KEY
from .constants import REFERENCE_COUNTS_KEY as REFERENCE_COUNTS_KEY
from .constants import REFERENCE_NAMES_KEY as REFERENCE_NAMES_KEY
from .constants import REFERENCE_TYPES_KEY as REFERENCE_TYPES_KEY
from .constants import ROOT_TYPE as ROOT_TYPE
from .constants import SKY_CLASSNAME as SKY_CLASSNAME
from .constants import SKY_OVERRIDE_KEYS as SKY_OVERRIDE_KEYS
from .constants import SKYNAME_KEY as SKYNAME_KEY
from .constants import SPAWN_CLASSNAME as SPAWN_CLASSNAME
from .constants import SUN_CLASSNAME as SUN_CLASSNAME
from .constants import SUN_OVERRIDE_KEYS as SUN_OVERRIDE_KEYS
from .constants import TARGET_KEY as TARGET_KEY
from .constants import TARGETNAME_KEY as TARGETNAME_KEY
from .constants import TELEPORT_DESTINATION_CLASSNAME as TELEPORT_DESTINATION_CLASSNAME
from .constants import TEMPLATE_RESOURCE as TEMPLATE_RESOURCE
from .constants import TRIGGER_MATERIAL as TRIGGER_MATERIAL
from .constants import TRIGGER_PUSH_CLASSNAME as TRIGGER_PUSH_CLASSNAME
from .constants import TRIGGER_PUSH_DROPPED_KEYS as TRIGGER_PUSH_DROPPED_KEYS
from .constants import TRIGGER_PUSH_SPAWNFLAGS as TRIGGER_PUSH_SPAWNFLAGS
from .constants import TRIGGER_PUSH_SPAWNFLAGS_ONCE_ONLY as TRIGGER_PUSH_SPAWNFLAGS_ONCE_ONLY
from .constants import TRIGGER_TELEPORT_CLASSNAME as TRIGGER_TELEPORT_CLASSNAME
from .constants import WEDGE_RESOURCE as WEDGE_RESOURCE
from .constants import WORLD_KEY as WORLD_KEY
from .constants import WORLD_TYPE as WORLD_TYPE
from .constants import Vec3 as Vec3
from .document import MapDocument as MapDocument
from .helpers import _apply_overrides as _apply_overrides
from .helpers import _check_rgb as _check_rgb
from .helpers import _element as _element
from .helpers import _max_node_id as _max_node_id
from .helpers import _properties as _properties
from .helpers import _set_mesh_material as _set_mesh_material
from .helpers import _set_vec3 as _set_vec3
from .helpers import _split_document as _split_document
from .helpers import _string as _string
from .helpers import _wedge_reference as _wedge_reference
from .helpers import _world_children as _world_children
from .helpers import entity_classname as entity_classname
from .helpers import format_vec3 as format_vec3
from .helpers import template_text as template_text
from .helpers import wedge_text as wedge_text
from .multiplayer import BHOP_CVARS as BHOP_CVARS
from .multiplayer import CONNECTION_DELAY as CONNECTION_DELAY
from .multiplayer import CONNECTION_FIRST_DELAY as CONNECTION_FIRST_DELAY
from .multiplayer import LOGIC_AUTO_CLASSNAME as LOGIC_AUTO_CLASSNAME
from .multiplayer import LOGIC_AUTO_SPAWNFLAGS as LOGIC_AUTO_SPAWNFLAGS
from .multiplayer import SERVER_COMMAND_CLASSNAME as SERVER_COMMAND_CLASSNAME
from .multiplayer import SERVER_COMMAND_TARGETNAME as SERVER_COMMAND_TARGETNAME
from .multiplayer import add_multiplayer_cvars as add_multiplayer_cvars
