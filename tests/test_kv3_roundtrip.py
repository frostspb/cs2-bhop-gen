from __future__ import annotations

import random
import re
import uuid
from pathlib import Path

import pytest

import bhop_gen
from bhop_gen.kv3 import (
    HEADER,
    Attr,
    Element,
    Kv3SyntaxError,
    clone,
    dump,
    new_element_id,
    new_reference_id,
    parse,
    split_header,
    validate,
    walk,
    write,
)

DATA = Path(bhop_gen.__file__).parent / "data" / "template_ref.vmap.txt"
TEMPLATE_TEXT = DATA.read_bytes().decode("utf-8")
ROOT_TYPE = "CMapRootElement"
ELEMENTID_KEYS = ("id",)
REFERENCE_KEYS = ("referenceID", "targetReferenceID")


def _document(*lines: str) -> str:
    """Wrap ``lines`` into a complete KV3 document (header, body, trailing blank)."""
    return "\n".join([HEADER, *lines]) + "\n\n"


def _root(elements: list[Element]) -> Element:
    return next(element for element in elements if element.type == ROOT_TYPE)


# --- (a) header -------------------------------------------------------------


def test_template_header_equals_writer_header() -> None:
    header, body = split_header(TEMPLATE_TEXT)
    assert header == HEADER
    assert body.startswith('"$prefix_element$"\n{\n\t"id" "elementid" "')


def test_template_is_lf_utf8_without_bom() -> None:
    raw = DATA.read_bytes()
    assert not raw.startswith(b"\xef\xbb\xbf")
    assert b"\r" not in raw
    assert raw.endswith(b"}\n\n")


# --- (b) round trip ---------------------------------------------------------


def test_round_trip_is_byte_identical() -> None:
    elements = parse(TEMPLATE_TEXT)
    assert [element.type for element in elements] == ["$prefix_element$", ROOT_TYPE]
    assert write(elements) == TEMPLATE_TEXT


def test_dump_round_trip_is_stable() -> None:
    first = dump(parse(TEMPLATE_TEXT))
    assert write(parse(first)) == TEMPLATE_TEXT == first


def test_template_attribute_order_is_preserved() -> None:
    root = _root(parse(TEMPLATE_TEXT))
    assert [attr.key for attr in root.attrs][:5] == [
        "id",
        "isprefab",
        "editorbuild",
        "editorversion",
        "itemFile",
    ]
    assert root.get("editorversion") == "400"
    assert root.get("rootSelectionSet").get("selectionSetData") == ""


# --- (c) validation ---------------------------------------------------------


GOOD = _document('"Root"', "{", '\t"name" "string" "x"', "}")


@pytest.mark.parametrize(
    ("label", "text"),
    [
        (
            "wrong header",
            GOOD.replace(HEADER, "<!-- dmx encoding keyvalues2 4 format vmap 39 -->", 1),
        ),
        ("missing closing brace", GOOD[:-3] + "\n\n"),
        ("extra closing bracket", GOOD + "]\n"),
        ("space indentation", GOOD.replace('\t"name"', '    "name"', 1)),
        ("trailing comma in array", _document('"Root"', "{", '\t"a" "int_array" ', "\t[", '\t\t"1",', "\t]", "}")),
        ("missing comma after element", _document('"Root"', "{", '\t"a" "element_array" ', "\t[", '\t\t"A"', "\t\t{", "\t\t}", '\t\t"B"', "\t\t{", "\t\t}", "\t]", "}")),
    ],
)
def test_validate_rejects_malformed_text(label: str, text: str) -> None:
    with pytest.raises(Kv3SyntaxError):
        validate(text)


def test_validate_accepts_template_and_reports_line_numbers() -> None:
    validate(TEMPLATE_TEXT)
    broken = _document('"Root"', "{", '\t"a" "string" "x"', '\t"b" "string"', "}")
    with pytest.raises(Kv3SyntaxError) as info:
        parse(broken)
    assert info.value.line == 5
    assert isinstance(info.value, ValueError)


# --- (d) formatting snippets -----------------------------------------------


def test_empty_array() -> None:
    text = _document('"Root"', "{", '\t"items" "string_array" ', "\t[", "\t]", "}")
    root = parse(text)[0]
    assert root.get("items") == []
    assert write([root]) == text


def test_null_element_and_empty_string() -> None:
    text = _document(
        '"Root"',
        "{",
        '\t"selectionSetData" "element" ""',
        '\t"selectionSetName" "string" ""',
        "}",
    )
    root = parse(text)[0]
    assert root.get("selectionSetData") == ""
    assert root.get("selectionSetName") == ""
    assert write([root]) == text


def test_element_array_uses_comma_separators() -> None:
    text = _document(
        '"Root"',
        "{",
        '\t"children" "element_array" ',
        "\t[",
        '\t\t"A"',
        "\t\t{",
        '\t\t\t"id" "elementid" "11111111-1111-4111-8111-111111111111"',
        "\t\t},",
        '\t\t"B"',
        "\t\t{",
        '\t\t\t"id" "elementid" "22222222-2222-4222-8222-222222222222"',
        "\t\t}",
        "\t]",
        "}",
    )
    root = parse(text)[0]
    children = root.get("children")
    assert isinstance(children, list)
    assert [child.type for child in children] == ["A", "B"]
    assert write([root]) == text


def test_inline_element_is_followed_by_blank_line() -> None:
    text = _document(
        '"Root"',
        "{",
        '\t"child" "Child"',
        "\t{",
        '\t\t"n" "int" "1"',
        "\t}",
        "",
        '\t"after" "bool" "0"',
        "}",
    )
    root = parse(text)[0]
    child = root.get("child")
    assert isinstance(child, Element)
    assert child.type == "Child"
    assert root.get_attr("child").type == "Child"
    assert write([root]) == text


def test_multiline_binary_value_is_verbatim() -> None:
    text = _document(
        '"Root"',
        "{",
        '\t"blob" "binary" ',
        '\t"',
        "\t\tFFD8FFE0",
        "\t\tFFD9",
        '\t"',
        "}",
    )
    root = parse(text)[0]
    assert root.get("blob") == "\n\t\tFFD8FFE0\n\t\tFFD9\n\t"
    assert write([root]) == text


def test_quoted_keys_and_vector_values() -> None:
    text = _document(
        '"Root"',
        "{",
        '\t"3dcameras" "int" "-1"',
        '\t"with space" "string" "a b"',
        '\t"origin" "vector3" "1 -0 0"',
        '\t"referenceID" "uint64" "0x0"',
        "}",
    )
    root = parse(text)[0]
    assert [attr.key for attr in root.attrs] == [
        "3dcameras",
        "with space",
        "origin",
        "referenceID",
    ]
    assert root.get_attr("3dcameras").type == "int"
    assert root.get("origin") == "1 -0 0"
    assert write([root]) == text


# --- model helpers ----------------------------------------------------------


def test_element_helpers() -> None:
    root = _root(parse(TEMPLATE_TEXT))
    assert root.get_attr("nope") is None
    assert root.get("nope") is None
    world = root.get("world")
    assert isinstance(world, Element)

    meshes = root.find_all(lambda element: element.type == "CMapMesh")
    assert len(meshes) == 2
    assert len(root.find_all(lambda element: True)) == 1 + len(list(root.iter_elements()))

    root.set("editorversion", "999")
    assert root.get("editorversion") == "999"
    assert root.get_attr("editorversion").type == "int"
    root.set("brandNew", ["a", "b"])
    assert root.get_attr("brandNew") == Attr("brandNew", "string_array", ["a", "b"])
    root.set("inline", Element("DmElement"))
    assert root.get_attr("inline").type == "DmElement"


# --- (e) clone --------------------------------------------------------------


def _values(element: Element, keys: tuple[str, ...]) -> list[str]:
    return [
        str(attr.value)
        for node in walk(element)
        for attr in node.attrs
        if attr.key in keys and isinstance(attr.value, str)
    ]


def _signature(element: Element) -> tuple:
    """Structure-only signature with ids and reference ids blanked out."""
    attrs = []
    for attr in element.attrs:
        value = attr.value
        if attr.key in ELEMENTID_KEYS + REFERENCE_KEYS:
            attrs.append((attr.key, attr.type, None))
        elif isinstance(value, Element):
            attrs.append((attr.key, attr.type, _signature(value)))
        elif isinstance(value, list):
            attrs.append(
                (
                    attr.key,
                    attr.type,
                    [(_signature(item) if isinstance(item, Element) else item) for item in value],
                )
            )
        else:
            attrs.append((attr.key, attr.type, value))
    return (element.type, attrs)


def test_clone_regenerates_ids_and_keeps_structure() -> None:
    root = _root(parse(TEMPLATE_TEXT))
    source_ids = _values(root, ELEMENTID_KEYS)
    source_refs = _values(root, ("referenceID",))
    assert len(source_ids) == 69  # 70 element ids in the file, 1 belongs to the prefix element

    copy = clone(root, rng=random.Random(2026))
    cloned_ids = _values(copy, ELEMENTID_KEYS)
    cloned_refs = _values(copy, ("referenceID",))

    assert len(cloned_ids) == len(source_ids)
    assert len(set(cloned_ids)) == len(cloned_ids)
    assert not set(cloned_ids) & set(source_ids)
    for value in cloned_ids:
        assert uuid.UUID(value).version == 4

    assert len(cloned_refs) == len(source_refs)
    assert len(set(cloned_refs)) == len(cloned_refs)
    assert all(int(value, 16) != 0 for value in cloned_refs)

    assert _signature(copy) == _signature(root)
    assert _values(root, ELEMENTID_KEYS) == source_ids  # source untouched


def test_clone_keeps_target_reference_id() -> None:
    text = _document(
        '"Root"',
        "{",
        '\t"referenceID" "uint64" "0x7"',
        '\t"targetReferenceID" "uint64" "0x9"',
        "}",
    )
    root = parse(text)[0]
    copy = clone(root, rng=random.Random(7))
    assert root.get("targetReferenceID") == copy.get("targetReferenceID") == "0x9"
    assert copy.get("referenceID") != "0x7"


# --- guid helpers -----------------------------------------------------------


def test_new_element_id_is_a_uuid4() -> None:
    value = new_element_id()
    assert uuid.UUID(value).version == 4
    assert new_element_id() != value


def test_new_reference_id_format_and_non_zero() -> None:
    value = new_reference_id(random.Random(1))
    assert re.fullmatch(r"0x[0-9a-f]{16}", value)
    assert int(value, 16) != 0


def test_new_reference_id_skips_zero() -> None:
    class _ZeroThenValue:
        def __init__(self) -> None:
            self.calls = 0

        def getrandbits(self, bits: int) -> int:
            self.calls += 1
            return 0 if self.calls == 1 else 0xABCD

    rng = _ZeroThenValue()
    assert new_reference_id(rng) == "0x000000000000abcd"
    assert rng.calls == 2
