"""The icon of a Windows program, read from its file and written to it."""
from __future__ import annotations

import os
import struct
from pathlib import Path

#: the kinds of resource: one picture, and the list of an icon's pictures
_PICTURE, _ICON = 3, 14
_MOST = 4 << 20
#: the end of the name of a program that is being changed
PART = ".icon"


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


def _sections(data: bytes) -> tuple[list[tuple[int, int, int, int]], int]:
    """Size, address, size in the file and place there of each section, and
    the address of the resources."""
    pe, = struct.unpack_from("<I", data, 0x3C)
    if data[:2] != b"MZ" or data[pe:pe + 4] != b"PE\0\0":
        raise ValueError("not a program")
    count, = struct.unpack_from("<H", data, pe + 6)
    size, magic = struct.unpack_from("<H2xH", data, pe + 20)
    top, = struct.unpack_from(
        "<I", data, pe + 24 + (112 if magic == 0x20B else 96) + 16)
    return [struct.unpack_from("<4I", data, pe + 24 + size + 40 * i + 8)
            for i in range(count)], top


def _icons(data: bytes) -> list[tuple[int, int, int]]:
    """Kind, number and language of everything that belongs to an icon."""
    parts, top = _sections(data)
    root = next(top - start + at for virtual, start, raw, at in parts
                if start <= top < start + max(virtual, raw))

    def folder(offset: int) -> list[tuple[int, int]]:
        at = root + (offset & 0x7FFFFFFF)
        n = sum(struct.unpack_from("<2H", data, at + 12))
        return [struct.unpack_from("<2I", data, at + 16 + 8 * i)
                for i in range(n)]
    return [(kind, number, language)
            for kind, below in folder(0) if kind in (_PICTURE, _ICON)
            for number, last in folder(below)
            for language, _at in folder(last)]


def write(exe: Path, icon: bytes) -> None:
    """Give a program another icon, that of an .ico file. Windows does it. What
    comes after the program in the same file, as in one that PyInstaller
    made, is taken off for that and put back. The file is only replaced once
    all is done. A ValueError or an OSError when it doesn't work."""
    import ctypes
    from ctypes import wintypes as w
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.BeginUpdateResourceW.argtypes = [w.LPCWSTR, w.BOOL]
    k.BeginUpdateResourceW.restype = w.HANDLE
    k.UpdateResourceW.argtypes = [w.HANDLE, ctypes.c_void_p, ctypes.c_void_p,
                                  w.WORD, ctypes.c_char_p, w.DWORD]
    k.EndUpdateResourceW.argtypes = [w.HANDLE, w.BOOL]

    data = Path(exe).read_bytes()
    try:
        parts, _top = _sections(data)
        old = _icons(data)
        n, = struct.unpack_from("<H", icon, 4)
        rows = [struct.unpack_from("<8s2I", icon, 6 + 16 * i)
                for i in range(n)]
    except (struct.error, StopIteration) as e:
        raise ValueError(f"no icon: {type(e).__name__}") from e
    if not n or not any(kind == _ICON for kind, _n, _l in old):
        raise ValueError("an icon without pictures")
    end = max(raw + at for _v, _s, raw, at in parts)
    listed, language = next((n, l) for kind, n, l in old if kind == _ICON)
    if listed & 0x80000000:
        raise ValueError("an icon with a name")
    group = struct.pack("<3H", 0, 1, n) + b"".join(
        head + struct.pack("<IH", size, i + 1)
        for i, (head, size, _at) in enumerate(rows))
    new = {(_ICON, listed, language): group, **{
        (_PICTURE, i + 1, language): icon[at:at + size]
        for i, (_h, size, at) in enumerate(rows)}}
    part = Path(exe).with_name(Path(exe).name + PART)
    try:
        part.write_bytes(data[:end])
        h = k.BeginUpdateResourceW(str(part), False)
        good = bool(h)
        for what in dict.fromkeys((*old, *new)):
            body = new.get(what)
            good = good and bool(k.UpdateResourceW(
                h, *what, body, len(body or b"")))
        if h:
            good = bool(k.EndUpdateResourceW(h, not good)) and good
        if not good:
            raise OSError(f"Windows didn't: {ctypes.get_last_error()}")
        with open(part, "ab") as f:
            f.write(data[end:])
        if read(part) != icon:
            raise ValueError("another icon than asked for")
        os.replace(part, exe)
    finally:
        part.unlink(missing_ok=True)
