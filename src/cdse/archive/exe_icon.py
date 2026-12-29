"""The icon of a Windows program, read from its file."""
from __future__ import annotations

import struct
from pathlib import Path

#: the kinds of resource: one picture, and the list of an icon's pictures
_PICTURE, _ICON = 3, 14
_MOST = 4 << 20


def read(exe: Path) -> bytes:
    """The program's first icon as an .ico file, with every size of it. A
    ValueError or an OSError when there is none. Only its own few parts of
    the file are read: the game's is 300 MB."""
    with open(exe, "rb") as f:
        def at(place: int, size: int) -> bytes:
            if size > _MOST:
                raise ValueError("too long")
            f.seek(place)
            data = f.read(size)
            if len(data) != size:
                raise ValueError("cut off")
            return data

        try:
            return _read(at)
        except (struct.error, IndexError, KeyError) as e:
            raise ValueError(f"no icon: {type(e).__name__}") from e


def _read(at) -> bytes:
    if at(0, 2) != b"MZ":
        raise ValueError("not a program")
    pe, = struct.unpack("<I", at(0x3C, 4))
    if at(pe, 4) != b"PE\0\0":
        raise ValueError("not a program")
    count, = struct.unpack("<H", at(pe + 6, 2))
    size, = struct.unpack("<H", at(pe + 20, 2))
    head = pe + 24
    magic, = struct.unpack("<H", at(head, 2))
    # the third of the folders in the header is that of the resources
    top, = struct.unpack("<I", at(head + (112 if magic == 0x20B else 96) + 16, 4))
    parts = [struct.unpack("<4I", at(head + size + 40 * i + 8, 16))
             for i in range(count)]

    def place(address: int) -> int:
        for virtual, start, raw, offset in parts:
            if start <= address < start + max(virtual, raw):
                return address - start + offset
        raise ValueError("outside the file")

    root = place(top)

    def folder(offset: int) -> dict[int, int]:
        named, numbered = struct.unpack("<2H", at(root + offset + 12, 4))
        rows = at(root + offset + 16, 8 * (named + numbered))
        return dict(struct.iter_unpack("<2I", rows))

    def first(offset: int) -> bytes:
        """The first thing below there, in whatever language it is."""
        while offset & 0x80000000:
            offset = next(iter(folder(offset & 0x7FFFFFFF).values()), -1)
            if offset < 0:
                raise ValueError("an empty folder")
        address, length = struct.unpack("<2I", at(root + offset, 8))
        return at(place(address), length)

    kinds = folder(0)
    pictures = folder(kinds[_PICTURE] & 0x7FFFFFFF)
    listed = first(kinds[_ICON])
    n, = struct.unpack("<H", listed[4:6])
    if not n:
        raise ValueError("an icon without pictures")
    rows, body = b"", b""
    for i in range(n):
        row = listed[6 + 14 * i:20 + 14 * i]
        data = first(pictures[struct.unpack("<H", row[12:14])[0]])
        rows += row[:8] + struct.pack("<2I", len(data), 6 + 16 * n + len(body))
        body += data
    return struct.pack("<3H", 0, 1, n) + rows + body
