"""Typed builders for a Source 2 ``.vmap`` document cloned from a reference template.

The template (``data/template_ref.vmap.txt``) is the ground truth for every
attribute: builders never invent keys, they deep-copy a prototype element taken
from the template and patch only what the caller supplies (origin, angles,
target names, brush dimensions).  ``clone()`` re-issues all element ids, so every
attached element is a fresh DMX node.
"""

from __future__ import annotations

import copy
from collections import Counter
from functools import lru_cache
from importlib.resources import files
from typing import Final

from bhop_gen.geometry.mesh import Box, fmt_float, scale_box
from bhop_gen.geometry.ramps import SurfRamp, wedge_mesh, wedge_prototype
from bhop_gen.kv3 import Attr, Element, clone, parse, walk
from bhop_gen.kv3 import dump as kv3_dump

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


@lru_cache(maxsize=1)
def template_text() -> str:
    """The packaged reference template as KV3 text."""
    return (files("bhop_gen") / TEMPLATE_RESOURCE).read_text(encoding="utf-8")


@lru_cache(maxsize=1)
def wedge_text() -> str:
    """The packaged wedge (surf ramp) reference as KV3 text."""
    return (files("bhop_gen") / WEDGE_RESOURCE).read_text(encoding="utf-8")


def format_vec3(values: Vec3) -> str:
    """Format a vector the way the template does (``"0 0 0.4147644043"``)."""
    return " ".join(fmt_float(value) for value in values)


def entity_classname(entity: Element) -> str:
    """The ``classname`` of a ``CMapEntity``."""
    return _string(_properties(entity), CLASSNAME_KEY)


# --- internal helpers -------------------------------------------------------


def _string(element: Element, key: str) -> str:
    value = element.get(key)
    if not isinstance(value, str):
        raise ValueError(f"{element.type} without a string {key!r}")
    return value


def _element(element: Element, key: str, type_name: str) -> Element:
    value = element.get(key)
    if not isinstance(value, Element) or value.type != type_name:
        raise ValueError(f"{element.type} without a {type_name!r} {key!r}")
    return value


def _properties(entity: Element) -> Element:
    return _element(entity, PROPERTIES_KEY, "EditGameClassProps")


def _world_children(world: Element) -> list[Element]:
    """The live ``world.children`` list (mutations are visible in the document)."""
    children = world.get(CHILDREN_KEY)
    if not isinstance(children, list):
        raise ValueError(f"{WORLD_TYPE} without a {CHILDREN_KEY!r} element_array")
    return children


def _set_vec3(element: Element, key: str, values: Vec3) -> None:
    element.set(key, format_vec3(values), "vector3")


def _check_rgb(value: str, key: str) -> str:
    """Validate a ``"r g b"`` light colour string (three numeric components)."""
    text = str(value)
    parts = text.split()
    if len(parts) != 3:
        raise ValueError(f"{key} must be a 3-component 'r g b' colour, got {value!r}")
    try:
        for part in parts:
            float(part)
    except ValueError:
        raise ValueError(f"{key} colour components must be numeric, got {value!r}") from None
    return text


def _apply_overrides(
    entity: Element, allowed: frozenset[str], overrides: dict[str, str | None]
) -> None:
    """Set ``overrides`` on ``entity_properties`` as strings; reject unknown keys."""
    properties = _properties(entity)
    for key, value in overrides.items():
        if value is None:
            continue
        if key not in allowed or properties.get(key) is None:
            raise ValueError(f"{entity_classname(entity)} has no overridable property {key!r}")
        properties.set(key, str(value), "string")


def _max_node_id(*elements: Element) -> int:
    highest = 0
    for element in elements:
        for node in walk(element):
            value = node.get(NODE_ID_KEY)
            if isinstance(value, str):
                highest = max(highest, int(value))
    return highest


def _split_document(elements: list[Element]) -> tuple[Element, Element]:
    """Return the ``($prefix_element$, CMapRootElement)`` pair of a parsed document."""
    prefix = next((item for item in elements if item.type == PREFIX_TYPE), None)
    root = next((item for item in elements if item.type == ROOT_TYPE), None)
    if prefix is None or root is None:
        raise ValueError(f"document must contain {PREFIX_TYPE!r} and {ROOT_TYPE!r}")
    return prefix, root


def _set_mesh_material(mesh: Element, material: str | None) -> None:
    """Override ``meshData.materials`` when ``material`` is given."""
    if material is None:
        return
    mesh_data = mesh.get("meshData")
    if not isinstance(mesh_data, Element):
        raise ValueError(f"{MESH_TYPE} without a meshData element")
    mesh_data.set(MATERIALS_KEY, [material], "string_array")


def _wedge_reference(text: str) -> Element:
    """A standalone copy of the single wedge ``CMapMesh`` in a wedge reference document."""
    elements = parse(text)
    # The packaged reference keeps the brush as a top-level element, so wrap the
    # whole document (prefix element included) instead of only its root element.
    document = Element("PackagedDocument", [Attr("elements", "element_array", elements)])
    try:
        return copy.deepcopy(wedge_prototype(document))
    except ValueError as error:
        raise ValueError(f"wedge reference must contain exactly one {MESH_TYPE}: {error}") from None


class MapDocument:
    """A ``.vmap`` document assembled from template prototypes."""

    def __init__(
        self,
        prefix: Element,
        root: Element,
        world: Element,
        prototypes: dict[str, Element],
        platform_prototype: Element,
        wedge_prototype: Element,
        asset_references: tuple[str, ...],
        next_node_id: int,
    ) -> None:
        self.prefix = prefix
        self.root = root
        self.world = world
        self._prototypes = prototypes
        self._platform_prototype = platform_prototype
        self._wedge_prototype = wedge_prototype
        self._template_asset_references = asset_references
        self._next_node_id = next_node_id

    @property
    def wedge_prototype(self) -> Element:
        """The stored wedge prototype (never mutated by :meth:`ramp`)."""
        return self._wedge_prototype

    # -- construction --------------------------------------------------------
    @classmethod
    def from_template(cls, text: str | None = None, wedge: str | None = None) -> MapDocument:
        """Parse ``text`` (default: the packaged template) and collect prototypes.

        ``wedge`` is the surf-ramp reference document (default: the packaged
        ``data/wedge_ref.vmap.txt``); it must contain exactly one ``CMapMesh``.
        """
        prefix, root = _split_document(parse(template_text() if text is None else text))
        world = _element(root, WORLD_KEY, WORLD_TYPE)
        wedge_prototype_element = _wedge_reference(wedge_text() if wedge is None else wedge)

        prototypes: dict[str, Element] = {}
        platform: Element | None = None
        for child in _world_children(world):
            if child.type == ENTITY_TYPE:
                prototypes[entity_classname(child)] = copy.deepcopy(child)
            elif child.type == MESH_TYPE and platform is None:
                platform = copy.deepcopy(child)
        if platform is None:
            raise ValueError(f"template {WORLD_TYPE} without a world-level {MESH_TYPE}")

        references = prefix.get(ASSET_REFERENCES_KEY)
        if not isinstance(references, list):
            raise ValueError(f"{PREFIX_TYPE} without {ASSET_REFERENCES_KEY!r}")

        return cls(
            prefix=prefix,
            root=root,
            world=world,
            prototypes=prototypes,
            platform_prototype=platform,
            wedge_prototype=wedge_prototype_element,
            asset_references=tuple(references),
            next_node_id=_max_node_id(root) + 1,
        )

    # -- world contents ------------------------------------------------------
    def _attach(self, element: Element) -> Element:
        """Give ``element``'s subtree fresh ``nodeID``s and append it to ``world``."""
        for node in walk(element):
            if node.get_attr(NODE_ID_KEY) is not None:
                node.set(NODE_ID_KEY, str(self._next_node_id), "int")
                self._next_node_id += 1
        _world_children(self.world).append(element)
        return element

    def clear_world(self) -> None:
        """Drop every child of ``world`` (prototypes survive as independent copies)."""
        del _world_children(self.world)[:]

    def entities(self, classname: str | None = None) -> list[Element]:
        """World-level ``CMapEntity`` elements, optionally filtered by classname."""
        found = [child for child in _world_children(self.world) if child.type == ENTITY_TYPE]
        if classname is None:
            return found
        return [entity for entity in found if entity_classname(entity) == classname]

    def world_meshes(self) -> list[Element]:
        """World-level ``CMapMesh`` elements (world brushes, not entity brushes)."""
        return [child for child in _world_children(self.world) if child.type == MESH_TYPE]

    # -- builders ------------------------------------------------------------
    def _prototype(self, classname: str) -> Element:
        try:
            return self._prototypes[classname]
        except KeyError:
            raise ValueError(f"template has no {classname!r} entity") from None

    def spawn_point(self, origin: Vec3, angles: str | None = None) -> Element:
        """``info_player_terrorist`` at ``origin``, optionally facing ``angles``."""
        entity = clone(self._prototype(SPAWN_CLASSNAME))
        _set_vec3(entity, ORIGIN_KEY, origin)
        if angles is not None:
            entity.set(ANGLES_KEY, angles, "qangle")
        return self._attach(entity)

    def sun(
        self,
        origin: Vec3,
        angles: str,
        *,
        color: str | None = None,
        brightness: str | None = None,
        skyintensity: str | None = None,
        skycolor: str | None = None,
        skytexture: str | None = None,
        skytexturescale: str | None = None,
    ) -> Element:
        """``light_environment`` at ``origin`` with ``angles`` (``"pitch yaw roll"``).

        ``color``, ``brightness``, ``skyintensity``, ``skycolor``, ``skytexture``
        and ``skytexturescale`` optionally override the template day-light
        properties (theme light values or the night preset); ``None`` keeps the
        template values.  Only keys present on the template prototype are
        accepted; colours are ``"r g b"`` strings.
        """
        entity = clone(self._prototype(SUN_CLASSNAME))
        _set_vec3(entity, ORIGIN_KEY, origin)
        entity.set(ANGLES_KEY, angles, "qangle")
        _apply_overrides(
            entity,
            SUN_OVERRIDE_KEYS,
            {
                "color": None if color is None else _check_rgb(color, "color"),
                "brightness": brightness,
                "skycolor": None if skycolor is None else _check_rgb(skycolor, "skycolor"),
                "skyintensity": skyintensity,
                "skytexture": skytexture,
                "skytexturescale": skytexturescale,
            },
        )
        return self._attach(entity)

    def sky(
        self,
        origin: Vec3,
        skyname: str | None = None,
        *,
        targetname: str | None = None,
        tint_color: str | None = None,
        brightnessscale: str | None = None,
    ) -> Element:
        """``env_sky`` at ``origin``, optionally with a theme ``skyname`` material.

        ``targetname``, ``tint_color`` and ``brightnessscale`` optionally
        override the template sky properties (night preset); ``None`` keeps
        the template values.
        """
        entity = clone(self._prototype(SKY_CLASSNAME))
        _set_vec3(entity, ORIGIN_KEY, origin)
        _apply_overrides(
            entity,
            SKY_OVERRIDE_KEYS,
            {
                SKYNAME_KEY: skyname,
                TARGETNAME_KEY: targetname,
                "tint_color": tint_color,
                "brightnessscale": brightnessscale,
            },
        )
        return self._attach(entity)

    def teleport_destination(
        self, origin: Vec3, targetname: str, angles: str | None = None
    ) -> Element:
        """``info_teleport_destination`` at ``origin`` with ``targetname`` and optional ``angles``."""
        entity = clone(self._prototype(TELEPORT_DESTINATION_CLASSNAME))
        _set_vec3(entity, ORIGIN_KEY, origin)
        _properties(entity).set(TARGETNAME_KEY, targetname, "string")
        if angles is not None:
            entity.set(ANGLES_KEY, angles, "qangle")
        return self._attach(entity)

    def platform(self, box: Box, material: str | None = None) -> Element:
        """World-level brush occupying ``box`` (template platform, rescaled).

        ``material`` optionally overrides the brush's material reference (a
        ``materials/...`` path) so the finish/secret rooms can be recoloured
        later; ``None`` keeps the template material.
        """
        mesh = self._attach(scale_box(self._platform_prototype, box))
        _set_mesh_material(mesh, material)
        return mesh

    def ramp(self, ramp: SurfRamp, material: str | None = None) -> Element:
        """World-level wedge brush shaped for ``ramp`` (the prototype stays untouched).

        ``wedge_mesh`` clones the stored prototype, so every call returns an
        independent mesh with fresh ids; ``material`` optionally overrides the
        ramp brush material (a ``materials/...`` path).
        """
        mesh = self._attach(wedge_mesh(self._wedge_prototype, ramp))
        _set_mesh_material(mesh, material)
        return mesh

    def trigger_teleport(self, box: Box, target: str) -> Element:
        """``trigger_teleport`` owning one brush that fills ``box`` and teleports to ``target``."""
        entity = clone(self._prototype(TRIGGER_TELEPORT_CLASSNAME))
        children = entity.get(CHILDREN_KEY)
        if not isinstance(children, list) or not children:
            raise ValueError(f"{TRIGGER_TELEPORT_CLASSNAME} without a brush child")
        mesh = scale_box(children[0], box)  # sets the mesh origin to box.center
        _set_mesh_material(mesh, TRIGGER_MATERIAL)
        entity.set(CHILDREN_KEY, [mesh], "element_array")
        _set_vec3(entity, ORIGIN_KEY, box.center)
        _properties(entity).set(TARGET_KEY, target, "string")
        return self._attach(entity)

    def trigger_push(
        self,
        box: Box,
        direction: Vec3 = (90.0, 0.0, 0.0),
        speed: int = 40,
        spawnflags: int = TRIGGER_PUSH_SPAWNFLAGS,
        triggeronstarttouch: bool = False,
    ) -> Element:
        """``trigger_push`` owning one brush that fills ``box``.

        Cloned from the ``trigger_teleport`` template prototype because the
        packaged reference contains no ``trigger_push`` entity.  Per the
        ``base.fgd`` definition its ``entity_properties`` are strings:
        ``pushdir`` is a Pitch Yaw Roll angle and ``speed`` an integer; the
        trigger-only properties of the prototype (``target``, ``landmark`` ...)
        are removed.  ``spawnflags`` defaults to ``4097`` (Clients + account
        for mass) and ``triggeronstarttouch`` to ``"0"``.
        """
        if not isinstance(spawnflags, int) or spawnflags <= 0:
            raise ValueError(f"trigger_push spawnflags must be a positive int, got {spawnflags!r}")
        if not isinstance(speed, int) or speed <= 0:
            raise ValueError(f"trigger_push speed must be a positive int, got {speed!r}")
        if len(direction) != 3:
            raise ValueError(f"pushdir must be a pitch/yaw/roll triple, got {direction!r}")
        entity = clone(self._prototype(TRIGGER_TELEPORT_CLASSNAME))
        children = entity.get(CHILDREN_KEY)
        if not isinstance(children, list) or not children:
            raise ValueError(f"{TRIGGER_TELEPORT_CLASSNAME} without a brush child")
        mesh = scale_box(children[0], box)
        _set_mesh_material(mesh, TRIGGER_MATERIAL)
        entity.set(CHILDREN_KEY, [mesh], "element_array")
        _set_vec3(entity, ORIGIN_KEY, box.center)

        properties = _properties(entity)
        push_attrs = [
            Attr("pushdir", "string", format_vec3(direction)),
            Attr("speed", "string", str(speed)),
            Attr("triggeronstarttouch", "string", "1" if triggeronstarttouch else "0"),
        ]
        rebuilt: list[Attr] = []
        inserted = False
        for attr in properties.attrs:
            if attr.key in TRIGGER_PUSH_DROPPED_KEYS:
                continue
            if attr.key == CLASSNAME_KEY:
                rebuilt.append(Attr(attr.key, attr.type, TRIGGER_PUSH_CLASSNAME))
                continue
            if attr.key == "spawnflags":
                rebuilt.append(Attr(attr.key, attr.type, str(spawnflags)))
                continue
            rebuilt.append(attr)
            if attr.key == "filtername":
                rebuilt.extend(push_attrs)
                inserted = True
        if not inserted:
            rebuilt.extend(push_attrs)
        properties.attrs = rebuilt
        return self._attach(entity)

    # -- metadata / output ---------------------------------------------------
    def refresh_asset_metadata(self) -> None:
        """Rebuild the prefix element's asset reference lists from the current world."""
        entities = self.entities()
        classnames = [entity_classname(entity) for entity in entities]
        names = sorted(set(classnames))
        counts = Counter(classnames)

        references = set(self._template_asset_references)
        for node in walk(self.root):
            materials = node.get(MATERIALS_KEY)
            if isinstance(materials, list):
                references.update(materials)
        for entity in self.entities(SKY_CLASSNAME):
            skyname = _properties(entity).get(SKYNAME_KEY)
            if isinstance(skyname, str) and skyname.startswith(MATERIAL_PREFIX):
                references.add(skyname)

        self.prefix.set(ASSET_REFERENCES_KEY, sorted(references), "string_array")
        self.prefix.set(
            REFERENCE_TYPES_KEY, [ENTITY_REFERENCE_TYPE] * len(entities), "string_array"
        )
        self.prefix.set(REFERENCE_NAMES_KEY, names, "string_array")
        self.prefix.set(
            REFERENCE_COUNTS_KEY, [str(counts[name]) for name in names], "int_array"
        )

    def dump(self) -> str:
        """Validated KV3 text of the whole document."""
        self.refresh_asset_metadata()
        return kv3_dump([self.prefix, self.root])
