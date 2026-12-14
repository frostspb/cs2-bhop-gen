"""Element id / reference id helpers for regenerated DMX subtrees."""

from __future__ import annotations

import copy
import random
import uuid
from collections.abc import Iterator
from typing import Any

from .model import Element

_ID_KEY = "id"
_REFERENCE_KEY = "referenceID"


def new_element_id() -> str:
    """Fresh ``elementid`` GUID (lowercase, hyphenated)."""
    return str(uuid.uuid4())


def new_reference_id(rng: Any = random) -> str:
    """Non-zero 64-bit ``uint64`` reference id as ``0x`` + 16 lowercase hex digits."""
    while True:
        value = int(rng.getrandbits(64))
        if value:
            return f"0x{value:016x}"


def walk(element: Element) -> Iterator[Element]:
    """Depth-first traversal of ``element`` and all of its descendants."""
    yield element
    yield from element.iter_elements()


def clone(element: Element, rng: Any = random) -> Element:
    """Deep copy ``element`` with freshly generated ids.

    Every ``id`` of type ``elementid`` becomes a new GUID and every
    ``referenceID`` a new non-zero value; ``targetReferenceID`` and all other
    attributes are copied unchanged.
    """
    duplicate = copy.deepcopy(element)
    for node in walk(duplicate):
        for attr in node.attrs:
            if attr.key == _ID_KEY and attr.type == "elementid":
                attr.value = new_element_id()
            elif attr.key == _REFERENCE_KEY:
                attr.value = new_reference_id(rng)
    return duplicate
