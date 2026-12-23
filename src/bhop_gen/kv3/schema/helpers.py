"""Template accessors and element patch helpers."""

from __future__ import annotations

import copy
from functools import lru_cache
from importlib.resources import files

from bhop_gen.geometry.mesh import fmt_float
from bhop_gen.geometry.wedge_mesh import wedge_prototype
from bhop_gen.kv3 import Attr, Element, parse, walk

from .constants import (
    CHILDREN_KEY,
    CLASSNAME_KEY,
    MATERIALS_KEY,
    MESH_TYPE,
    NODE_ID_KEY,
    PREFIX_TYPE,
    PROPERTIES_KEY,
    ROOT_TYPE,
    TEMPLATE_RESOURCE,
    WEDGE_RESOURCE,
    WORLD_TYPE,
    Vec3,
)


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
