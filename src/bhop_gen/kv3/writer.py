"""Writer for the text form of DMX documents (KV3 ``keyvalues2``).

Every formatting rule below was derived from a dump produced by
``dmxconvert -oe keyvalues2`` (``refs/template_ref.vmap.txt``):

* tabs only, one nesting level per tab, no indentation on top-level elements;
* a blank line after every inline element value;
* a single trailing space after the ``_array`` / ``binary`` type tokens;
* ``},`` separates entries of an ``element_array`` (no comma on the last one);
* the document ends with exactly one blank line after the last ``}``.
"""

from __future__ import annotations

from collections.abc import Sequence

from .model import Attr, Element
from .parser import Kv3SyntaxError, parse, split_header

HEADER = "<!-- dmx encoding keyvalues2 4 format vmap 40 -->"

_TAB = "\t"


def write(elements: Sequence[Element]) -> str:
    """Serialise ``elements`` into KV3 text."""
    lines = [HEADER]
    for element in elements:
        _element_lines(element, 0, lines)
    return "\n".join(lines) + "\n\n"


def validate(text: str) -> None:
    """Raise :class:`Kv3SyntaxError` unless ``text`` is well-formed KV3."""
    header, _ = split_header(text)
    if header != HEADER:
        raise Kv3SyntaxError(f"unexpected header: {header!r}", 1)
    parse(text)


def dump(elements: Sequence[Element]) -> str:
    """Serialise ``elements`` and validate the result."""
    text = write(elements)
    validate(text)
    return text


def _quote(text: str) -> str:
    return f'"{text}"'


def _element_lines(
    element: Element, depth: int, lines: list[str], trailing_comma: bool = False
) -> None:
    """Append ``"TypeName"`` / ``{`` / body / ``}`` (or ``},``) at ``depth``."""
    pad = _TAB * depth
    lines.append(pad + _quote(element.type))
    _body_lines(element, depth, lines, trailing_comma)


def _body_lines(
    element: Element, depth: int, lines: list[str], trailing_comma: bool = False
) -> None:
    """Append ``{`` / body / ``}`` (or ``},``) at ``depth``."""
    pad = _TAB * depth
    lines.append(pad + "{")
    for attr in element.attrs:
        _attr_lines(attr, depth + 1, lines)
    lines.append(pad + ("}," if trailing_comma else "}"))


def _attr_lines(attr: Attr, depth: int, lines: list[str]) -> None:
    pad = _TAB * depth
    head = f"{pad}{_quote(attr.key)} {_quote(attr.type)}"
    value = attr.value

    if isinstance(value, Element):
        lines.append(head)
        _body_lines(value, depth, lines)
        lines.append("")  # inline elements are followed by one blank line
        return

    if attr.type == "binary":
        lines.append(head + " ")
        body = str(value)
        if not (body.startswith("\n") and body.endswith("\n" + pad)):
            # Normalise to the multi-line layout: quote alone, 2-tab hex, quote.
            body = "\n" + body.strip("\n") + "\n" + pad
        lines.append(pad + '"' + body + '"')
        return

    if isinstance(value, list):
        lines.append(head + " ")
        lines.append(pad + "[")
        inner = _TAB * (depth + 1)
        last = len(value) - 1
        for index, item in enumerate(value):
            if isinstance(item, Element):
                _element_lines(item, depth + 1, lines, trailing_comma=index != last)
            else:
                lines.append(inner + _quote(item) + ("" if index == last else ","))
        lines.append(pad + "]")
        return

    lines.append(f"{head} {_quote(value)}")
