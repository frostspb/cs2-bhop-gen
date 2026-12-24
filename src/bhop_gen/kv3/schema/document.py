"""``MapDocument``: typed builders cloned from the reference template."""

from __future__ import annotations

import copy
from collections import Counter

from bhop_gen.geometry.brush_mesh import sheared_box_mesh
from bhop_gen.geometry.mesh import Box, scale_box
from bhop_gen.geometry.ramps import SurfRamp
from bhop_gen.geometry.wedge_mesh import wedge_mesh
from bhop_gen.kv3 import Attr, Element, clone, parse, walk
from bhop_gen.kv3 import dump as kv3_dump

from .constants import (
    ANGLES_KEY,
    ASSET_REFERENCES_KEY,
    CHILDREN_KEY,
    CLASSNAME_KEY,
    ENTITY_REFERENCE_TYPE,
    ENTITY_TYPE,
    MATERIAL_PREFIX,
    MATERIALS_KEY,
    MESH_TYPE,
    NODE_ID_KEY,
    ORIGIN_KEY,
    PREFIX_TYPE,
    REFERENCE_COUNTS_KEY,
    REFERENCE_NAMES_KEY,
    REFERENCE_TYPES_KEY,
    SKY_CLASSNAME,
    SKY_OVERRIDE_KEYS,
    SKYNAME_KEY,
    SPAWN_CLASSNAME,
    SUN_CLASSNAME,
    SUN_OVERRIDE_KEYS,
    TARGET_KEY,
    TARGETNAME_KEY,
    TELEPORT_DESTINATION_CLASSNAME,
    TRIGGER_MATERIAL,
    TRIGGER_PUSH_CLASSNAME,
    TRIGGER_PUSH_DROPPED_KEYS,
    TRIGGER_PUSH_SPAWNFLAGS,
    TRIGGER_TELEPORT_CLASSNAME,
    WORLD_KEY,
    WORLD_TYPE,
    Vec3,
)
from .helpers import (
    _apply_overrides,
    _check_rgb,
    _element,
    _max_node_id,
    _properties,
    _set_mesh_material,
    _set_vec3,
    _split_document,
    _wedge_reference,
    _world_children,
    entity_classname,
    format_vec3,
    template_text,
    wedge_text,
)
from .multiplayer import add_multiplayer_cvars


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

    def sheared_box(
        self,
        center: Vec3,
        spans: tuple[Vec3, Vec3, Vec3],
        material: str | None = None,
    ) -> Element:
        """World-level brush box mapped by the affine ``spans`` around ``center``.

        Each span is the full world vector from the negative to the positive
        face along a local template axis; this reuses the platform prototype
        and :func:`sheared_box_mesh` for inclined solids.
        """
        mesh = self._attach(sheared_box_mesh(self._platform_prototype, center, spans))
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

    def multiplayer_cvars(self, origin: Vec3 = (0.0, 0.0, 0.0)) -> Element:
        """Attach the bhop cvar chain (see :mod:`bhop_gen.kv3.schema.multiplayer`)."""
        return add_multiplayer_cvars(self, origin)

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
