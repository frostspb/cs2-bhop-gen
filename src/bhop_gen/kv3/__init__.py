"""KV3 (DMX ``keyvalues2``) parsing, writing and element id helpers."""

from __future__ import annotations

from .guid import clone, new_element_id, new_reference_id, walk
from .model import Attr, AttrValue, Element, infer_type
from .parser import Kv3SyntaxError, parse, split_header
from .writer import HEADER, dump, validate, write

__all__ = [
    "HEADER",
    "Attr",
    "AttrValue",
    "Element",
    "Kv3SyntaxError",
    "clone",
    "dump",
    "infer_type",
    "new_element_id",
    "new_reference_id",
    "parse",
    "split_header",
    "validate",
    "walk",
    "write",
]
