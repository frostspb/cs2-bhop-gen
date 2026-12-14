"""In-memory model of a DMX document in its text (``keyvalues2`` / KV3) form."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass, field

# Types whose value is a single quoted token. ``element`` is the *null* element
# reference and keeps the empty string; inline elements use their own type name
# (``CMapWorld``, ``DmElement``, ...) instead, so they are never listed here.
SCALAR_TYPES: frozenset[str] = frozenset(
    {
        "string",
        "int",
        "float",
        "bool",
        "vector2",
        "vector3",
        "vector4",
        "qangle",
        "color",
        "matrix",
        "uint64",
        "elementid",
        "element",
    }
)

ELEMENT_ARRAY_TYPE = "element_array"


@dataclass
class Element:
    """A DMX element: a type name plus an ordered list of attributes."""

    type: str
    attrs: list["Attr"] = field(default_factory=list)

    def get_attr(self, key: str) -> "Attr | None":
        for attr in self.attrs:
            if attr.key == key:
                return attr
        return None

    def get(self, key: str) -> "AttrValue | None":
        """Value of the first attribute named ``key``, or ``None`` if absent."""
        attr = self.get_attr(key)
        return None if attr is None else attr.value

    def set(self, key: str, value: "AttrValue", attr_type: str | None = None) -> None:
        """Replace the value of ``key`` in place, or append a new attribute.

        The type token is preserved for existing attributes; for new ones it is
        taken from ``attr_type`` or inferred from the value.
        """
        attr = self.get_attr(key)
        if attr is not None:
            attr.value = value
            if attr_type is not None:
                attr.type = attr_type
            return
        self.attrs.append(Attr(key, attr_type or infer_type(value), value))

    def iter_elements(self) -> Iterator["Element"]:
        """Yield child elements (inline attributes and element arrays), depth-first."""
        for attr in self.attrs:
            value = attr.value
            if isinstance(value, Element):
                yield value
                yield from value.iter_elements()
            elif isinstance(value, list):
                for item in value:
                    if isinstance(item, Element):
                        yield item
                        yield from item.iter_elements()

    def find_all(self, pred: Callable[["Element"], bool]) -> list["Element"]:
        """All elements of this subtree (``self`` included) matching ``pred``."""
        found = [self] if pred(self) else []
        found.extend(child for child in self.iter_elements() if pred(child))
        return found


def infer_type(value: "AttrValue") -> str:
    if isinstance(value, Element):
        return value.type
    if isinstance(value, list):
        return "string_array"
    return "string"


AttrValue = str | list[str] | list[Element] | Element


@dataclass
class Attr:
    """A single ``"key" "type" "value"`` attribute of an element."""

    key: str
    type: str
    value: AttrValue
