"""Minimal VPK v2 directory-tree reader for asset existence tests.

Only the directory tree of ``pak01_dir.vpk`` is parsed; file data archives are
never read.  The CS2 install root comes from ``BHOP_CS2_ROOT`` or the project's
existing ``bhop_gen.compiler.runner.DEFAULT_CS2_ROOT``.
"""

from __future__ import annotations

import os
import struct
from pathlib import Path

VPK_SIGNATURE = 0x55AA1234
VPK_VERSION = 2


def cs2_root() -> Path:
    env = os.environ.get("BHOP_CS2_ROOT")
    if env:
        return Path(env)
    from bhop_gen.compiler.runner import DEFAULT_CS2_ROOT

    return Path(DEFAULT_CS2_ROOT)


def _cstr(buffer: bytes, pos: int) -> tuple[str, int]:
    end = buffer.index(b"\0", pos)
    return buffer[pos:end].decode("ascii", "replace"), end + 1


def read_vpk_tree(vpk_path: Path) -> set[str]:
    """Return every ``path/name.ext`` entry from the directory tree of a VPK v2."""
    with Path(vpk_path).open("rb") as handle:
        header = handle.read(28)
        signature, version, tree_size, _file_data, _md5, _other, _sig = struct.unpack(
            "<7I", header
        )
        if signature != VPK_SIGNATURE:
            raise ValueError(f"not a VPK file (signature {signature:#x})")
        if version != VPK_VERSION:
            raise ValueError(f"unsupported VPK version {version}")
        tree = handle.read(tree_size)

    entries: set[str] = set()
    pos = 0
    size = len(tree)
    while pos < size:
        ext, pos = _cstr(tree, pos)
        if ext == "":
            break
        while True:
            path, pos = _cstr(tree, pos)
            if path == "":
                break
            while True:
                name, pos = _cstr(tree, pos)
                if name == "":
                    break
                _crc, preload, _archive, _offset, _length = struct.unpack_from(
                    "<IHHII", tree, pos
                )
                pos += 16
                (terminator,) = struct.unpack_from("<H", tree, pos)
                pos += 2
                if terminator != 0xFFFF:
                    raise ValueError(
                        f"bad VPK directory entry terminator {terminator:#x} for {path}/{name}"
                    )
                pos += preload
                entries.add(f"{path}/{name}.{ext}")
    return entries
