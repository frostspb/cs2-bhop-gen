"""Parser for the text form of DMX documents (KV3 ``keyvalues2``).

The grammar implemented here is the one produced by ``dmxconvert -oe keyvalues2``
and consumed by ``resourcecompiler.exe``: one attribute per line, tabs only,
``"key" "type" "value"`` triplets, ``"<t>_array"`` blocks and inline elements.
"""

from __future__ import annotations

import re

from .model import ELEMENT_ARRAY_TYPE, SCALAR_TYPES, Attr, Element

_TAB = "\t"

_HEADER_RE = re.compile(
    r"<!-- dmx encoding (?P<encoding>\w+) (?P<encoding_version>\d+)"
    r" format (?P<format>\w+) (?P<format_version>\d+) -->\Z"
)


class Kv3SyntaxError(ValueError):
    """Malformed KV3 text; ``line`` is the 1-based line number in the input."""

    def __init__(self, message: str, line: int) -> None:
        super().__init__(f"line {line}: {message}")
        self.message = message
        self.line = line


def split_header(text: str) -> tuple[str, str]:
    """Split ``text`` into its ``<!-- dmx ... -->`` header line and the rest."""
    header, sep, body = text.partition("\n")
    if not sep:
        raise Kv3SyntaxError("missing header line", 1)
    return header, body


def parse(text: str) -> list[Element]:
    """Parse KV3 ``text`` into its top-level elements, preserving attribute order."""
    header, body = split_header(text)
    if header.endswith("\r"):
        header = header[:-1]
    if not _HEADER_RE.match(header):
        raise Kv3SyntaxError(f"malformed DMX header: {header!r}", 1)
    parser = _Parser(body.split("\n"))
    elements: list[Element] = []
    while True:
        remaining = parser.remaining()
        if not remaining or all(line == "" for line in remaining):
            return elements
        if parser.peek() == "":
            raise parser.error("unexpected blank line")
        elements.append(parser.element(0))


def _read_quoted(text: str) -> tuple[str, str]:
    """Read a ``"..."`` token at the start of ``text``; return it and the remainder."""
    if not text.startswith('"'):
        raise ValueError(f"expected a quoted token, found {text!r}")
    end = text.find('"', 1)
    if end < 0:
        raise ValueError(f"unterminated quoted token: {text!r}")
    return text[1:end], text[end + 1 :]


class _Parser:
    """Line-oriented recursive-descent parser over the body of a KV3 document."""

    def __init__(self, lines: list[str]) -> None:
        self._lines = lines
        self._pos = 0

    # -- low level helpers ---------------------------------------------------
    def remaining(self) -> list[str]:
        return self._lines[self._pos :]

    def peek(self) -> str | None:
        return self._lines[self._pos] if self._pos < len(self._lines) else None

    def error(self, message: str) -> Kv3SyntaxError:
        # Line 1 is the header, so the body starts at line 2.
        return Kv3SyntaxError(message, min(self._pos, len(self._lines)) + 2)

    def line(self, depth: int) -> str:
        """Content of the current line, after verifying its tab indentation."""
        line = self.peek()
        if line is None:
            raise self.error("unexpected end of file")
        if not line.startswith(_TAB * depth):
            raise self.error(f"expected {depth} tab(s) of indentation, found {line[:8]!r}")
        rest = line[depth:]
        if rest[:1] in (" ", _TAB):
            raise self.error(f"indentation must use tabs only, found {line[:8]!r}")
        return rest

    def take(self, depth: int) -> str:
        rest = self.line(depth)
        self._pos += 1
        return rest

    def expect(self, depth: int, token: str) -> None:
        rest = self.line(depth)
        if rest != token:
            raise self.error(f"expected {token!r}, found {rest!r}")
        self._pos += 1

    def _split(self, text: str) -> tuple[str, str]:
        try:
            return _read_quoted(text)
        except ValueError as exc:
            raise self.error(str(exc)) from None

    # -- grammar -------------------------------------------------------------
    def element(self, depth: int) -> Element:
        element, _ = self._element(depth, allow_comma=False)
        return element

    def _element(self, depth: int, allow_comma: bool) -> tuple[Element, bool]:
        """Parse ``"TypeName"`` + ``{ ... }`` at ``depth``; report a trailing comma."""
        return self.body(self.type_line(depth), depth, allow_comma)

    def type_line(self, depth: int) -> str:
        """Consume a bare ``"TypeName"`` line at ``depth``."""
        type_name, rest = self._split(self.line(depth))
        if rest:
            raise self.error(f"unexpected text after element type {type_name!r}: {rest!r}")
        self._pos += 1
        return type_name

    def body(self, type_name: str, depth: int, allow_comma: bool) -> tuple[Element, bool]:
        """Parse the ``{ ... }`` block of ``type_name`` at ``depth``."""
        self.expect(depth, "{")
        pad = _TAB * depth
        attrs: list[Attr] = []
        while self.peek() not in (pad + "}", pad + "},"):
            if self.peek() is None:
                raise self.error(f"unterminated element {type_name!r}")
            attrs.append(self.attr(depth + 1))
        comma = self.closing(depth, allow_comma)
        return Element(type_name, attrs), comma

    def closing(self, depth: int, allow_comma: bool) -> bool:
        """Consume the ``}`` / ``},`` line that ends an element body; report the comma."""
        rest = self.line(depth)
        if rest not in ("}", "},"):
            raise self.error(f"expected '}}' to close the element, found {rest!r}")
        if rest == "}," and not allow_comma:
            raise self.error("unexpected ',' after element")
        self._pos += 1
        return rest == "},"

    def attr(self, depth: int) -> Attr:
        key, rest = self._split(self.line(depth))
        if not rest.startswith(" "):
            raise self.error(f"expected a space after key {key!r}")
        type_name, rest = self._split(rest[1:])

        if type_name in SCALAR_TYPES:
            if not rest.startswith(" "):
                raise self.error(f"expected a space after type {type_name!r}")
            value, rest = self._split(rest[1:])
            if rest:
                raise self.error(f"unexpected trailing text after value of {key!r}: {rest!r}")
            self._pos += 1
            return Attr(key, type_name, value)

        self._pos += 1  # the key/type line is understood, the value follows it
        if type_name == "binary":
            return Attr(key, type_name, self._binary(depth, rest))
        if type_name.endswith("_array"):
            return Attr(key, type_name, self._array(depth, type_name, rest))

        # Any other type name denotes an inline element value.
        if rest:
            raise self.error(f"unexpected text after element type {type_name!r}: {rest!r}")
        element, _ = self.body(type_name, depth, allow_comma=False)
        if self.peek() == "":
            self._pos += 1  # inline elements are followed by exactly one blank line
        return Attr(key, type_name, element)

    def _binary(self, depth: int, rest: str) -> str:
        """Return the verbatim text between the quotes of a multi-line binary value."""
        if rest != " ":
            raise self.error('expected a space after the "binary" type token')
        pad = _TAB * depth
        if self.peek() != pad + '"':
            raise self.error('expected an opening quote for the binary value')
        self._pos += 1
        chunks: list[str] = []
        while True:
            current = self.peek()
            if current is None:
                raise self.error("unterminated binary value")
            if current == pad + '"':
                self._pos += 1
                return "\n" + "\n".join(chunks) + "\n" + pad
            chunks.append(_TAB * (depth + 1) + self.take(depth + 1))

    def _array(self, depth: int, type_name: str, rest: str) -> list[str] | list[Element]:
        if rest != " ":
            raise self.error(f"expected a space after the {type_name!r} type token")
        self.expect(depth, "[")
        if type_name == ELEMENT_ARRAY_TYPE:
            return self._elements(depth)
        return self._scalars(depth)

    def _at_close_bracket(self, depth: int, need_more: bool, have_items: bool) -> bool:
        """True once the closing ``]`` has been consumed."""
        current = self.peek()
        if current is None:
            raise self.error("unterminated array")
        if current == _TAB * depth + "]":
            if need_more:
                raise self.error('trailing "," before "]"')
            self._pos += 1
            return True
        if have_items and not need_more:
            raise self.error("missing ',' between array entries")
        return False

    def _scalars(self, depth: int) -> list[str]:
        """Parse quoted array values up to and including the closing ``]``."""
        values: list[str] = []
        need_more = False
        while not self._at_close_bracket(depth, need_more, bool(values)):
            value, rest = self._split(self.line(depth + 1))
            if rest == ",":
                need_more = True
            elif rest == "":
                need_more = False
            else:
                raise self.error(f"unexpected text after array value: {rest!r}")
            self._pos += 1
            values.append(value)
        return values

    def _elements(self, depth: int) -> list[Element]:
        """Parse ``"TypeName" { ... }`` array entries up to and including ``]``."""
        values: list[Element] = []
        need_more = False
        while not self._at_close_bracket(depth, need_more, bool(values)):
            element, comma = self._element(depth + 1, allow_comma=True)
            values.append(element)
            need_more = comma
        return values
