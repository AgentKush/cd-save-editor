"""The game's lists of what stands where, and its models.

Qt-free, and only reads. Nothing of it is kept or shipped.

LISTS OF OBJECTS (game 2.07.03)
-------------------------------
``.palevel`` (a place, group ``0015``) and ``.prefab`` (a thing that is made of
others, group ``0000``) describe themselves the way a save does, see
``save_file``: the types first, then the objects. What is different:

* a place has several sections with 16 bytes in front (``PARC``, and at 4 the
  version). In those of version 2 a text is the number of one in a table.
* the names of sockets, and that table, are after the types.
* a list, and some numbers, have a byte in front that is 1 when it is missing.
* a list also says which of the objects it stands for are gone, or that all
  are (``0xffffffff``); in some each object has its position after its id.

A prefab inside of another list has the path as its type, and only what is
different there.

MODELS
------
``.pam``: the box around it (at 20 and 32), where its geometry is (60), a row
of 536 bytes for each part from 1040 on, then 20 bytes for each corner and 2
for each index, all of it packed with LZ4 when the number at 68 isn't 0.
``.pat``, the trees: the box at 16, how many models for how far away (40),
then for each of these where its corners (32 bytes each) and its indices
begin, and which picture is for which of them. Their height is the third
number.
"""
from __future__ import annotations

import re
import struct
from array import array
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any

from cdse.engine.save_file import (
    FieldDef,
    Obj,
    ObjList,
    TypeDef,
    UnknownSave,
    _Reader,
)

__all__ = ["Gone", "Model", "Part", "read_lists", "read_model", "read_tree"]

_ALL = 0xFFFFFFFF


class Gone(ObjList):
    """A list that also says what it takes away: ids, or None for all."""

    gone: list[bytes] | None


class _Lists(_Reader):
    """A section, or a prefab."""

    def __init__(self, data: bytes, numbered: bool, sockets: bool):
        self.d, self.p, self.end = data, 0, len(data)
        self.numbered, self.sockets = numbered, sockets
        self.texts: dict[int, str] = {}

    def text(self, most: int = 4096) -> str:
        n = self.u32()
        if n > most:
            raise UnknownSave(f"a text of {n}")
        return self.take(n).decode("utf-8", "replace")

    def _word(self) -> str:
        """A text, or the one with that number."""
        if not self.numbered:
            return self.text()
        n = self.u32()
        if n == _ALL:
            return ""
        if n not in self.texts:
            raise UnknownSave(f"no text {n}")
        return self.texts[n]

    def read(self) -> list[Obj]:
        if self.take(18)[:2] != b"\xff\xff":
            raise UnknownSave("not a list of objects")
        types = []
        for _ in range(self.u16()):
            name = self.text()
            fields = tuple(
                FieldDef(self.text(), self.text(), self.u16(), self.u16(),
                         self.u32()) for _ in range(self.u16()))
            types.append(TypeDef(name, fields, {
                f.name: i for i, f in enumerate(fields)}))
        self.types = tuple(types)
        if self.sockets:
            for _ in range(self.u32()):
                self.text()
        if self.numbered:
            self.texts = {self.u32(): self.text() for _ in range(self.u32())}
        elif not self.sockets:
            self.take(4)
        n = self.u32()
        self.u32()
        table = [(self.u32(), self.take(8), self.u32(), self.u32())
                 for _ in range(n)]
        out = []
        for t, ident, at, size in table:
            if at != self.p:
                raise UnknownSave("an object isn't where it should be")
            td = self._type(t)
            mask = self._mask(td)
            self._extra()
            out.append(Obj(td, self._values(td, mask), ident))
            if self.p != at + size:
                raise UnknownSave("an object has another size")
        return out

    def _extra(self) -> None:
        self.u16()
        for _ in range(self.u16()):
            self.u16()
            self._word()

    def _values(self, td: TypeDef, mask: int) -> list[Any]:
        out: list[Any] = []
        for i, f in enumerate(td.fields):
            k, on = f.kind, mask >> i & 1
            if k in (3, 6, 7, 10):
                if not on and f.flags & 0x200:
                    out.append(None)
                    continue
                missing = self.take(1)[0]
                if missing > 1:
                    raise UnknownSave(f"{td.name}.{f.name}")
                out.append(None if missing else self._many(f))
            elif not on:
                out.append(None)
            elif k in (0, 2):
                out.append(self.take(f.size))
            elif k == 1:
                out.append(self._word() if self.numbered and f.size == 1
                           else self.take(self.u32() * f.size))
            else:
                if k == 5:
                    self.take(1)
                out.append(self._one(False))
        return out

    def _many(self, f: FieldDef) -> Any:
        n = self.u32()
        if f.kind == 10:
            return [self._word() for _ in range(n)]
        if f.kind == 3:
            return self.take(n * f.size)
        placed, following = self.take(1)[0], self.u32()
        self.take(4)
        gone = None if (m := self.u32()) == _ALL else [
            self.take(8) for _ in range(m)]
        out = Gone([self._one(bool(placed)) for _ in range(n)], following)
        out.gone = gone
        return out

    def _one(self, placed: bool) -> Obj:
        n = self.u16()
        mask = int.from_bytes(self.take(n), "little")
        td = self._type(self.u16())
        if n != td.mask_size:
            raise UnknownSave(f"not a {td.name}")
        self.take(1)
        ident = self.take(8)
        if placed:
            self.take(4)
        if self.u32() != self.p:
            raise UnknownSave("an object isn't where it says")
        at = self.p
        self._extra()
        values = self._values(td, mask)
        if self.p - at != self.u32():
            raise UnknownSave(f"another size of {td.name}")
        return Obj(td, values, ident)


def read_lists(data: bytes) -> list[Obj]:
    """All objects of a place or prefab. Raises ``SaveFileError`` for what is
    not as it is known."""
    if data[:2] == b"\xff\xff":
        return _Lists(data, False, True).read()
    out: list[Obj] = []
    at = -1
    while (at := data.find(b"PARC", at + 1)) >= 0:
        if data[at + 16:at + 18] == b"\xff\xff":
            numbered = data[at + 4:at + 6] == b"\x02\x08"
            out += _Lists(data[at + 16:], numbered, numbered).read()
    return out


# -- models -----------------------------------------------------------------


@dataclass(frozen=True)
class Part:
    """Some of the triangles of a model, and what is on them."""

    first: int
    count: int
    #: what the game calls its material
    kind: str = ""
    picture: str = ""
    bumps: str = ""
    tint: tuple[float, float, float] = (1., 1., 1.)
    #: whether the picture has holes
    holes: bool = False
    solid: float = 1.


@dataclass(frozen=True)
class Model:
    """The geometry as the game has it: for each corner its place in the box
    as four numbers from 0 to 65535, its point in the picture, and packed
    directions."""

    low: tuple[float, float, float]
    size: tuple[float, float, float]
    #: bytes for each corner: 20, or 32 for a tree
    stride: int
    corners: bytes = field(repr=False)
    #: four bytes each
    index: bytes = field(repr=False)
    parts: tuple[Part, ...] = ()

    @property
    def tree(self) -> bool:
        return self.stride == 32


def _between(data: bytes, at: int) -> tuple[Any, Any]:
    lo, hi = (struct.unpack_from("<3f", data, at + k) for k in (0, 12))
    return lo, tuple(b - a for a, b in zip(lo, hi, strict=True))


def _value(text: str, name: str) -> str:
    m = re.search(rf'Name="{name}" Value="([^"]*)"', text)
    return m[1].lower() if m else ""


def _materials(text: str) -> Iterator[tuple[str, dict[str, Any]]]:
    for one in text.split("<Material ")[1:]:
        name = re.search('PrimitiveName="([^"]*)"', one)
        kind = re.search('MaterialName="([^"]*)"', one)
        tint = _value(one, "_tintColor").split()[:3]
        of: dict[str, Any] = {
            "kind": kind[1] if kind else "",
            "picture": _value(one, "_baseColorTexture")
            or _value(one, "_overlayColorTexture"),
            "bumps": _value(one, "_normalTexture"),
            "holes": 'AlphaTest="1"' in one,
            "solid": float(_value(one, "_opacity") or 1)}
        if len(tint) == 3:
            of["tint"] = tuple(float(x) ** 2.2 for x in tint)
        elif not of["picture"]:
            r = re.search(r'RepresentColor x="([\d.]+)" y="([\d.]+)" '
                          r'z="([\d.]+)"', one)
            of["tint"] = tuple(float(x) ** 2.2 for x in r.groups()) \
                if r else (.2, .2, .2)
        yield (name[1].lower() if name else ""), of


def read_model(data: bytes, materials: str) -> Model:
    """A model with what its ``.pami`` says is on it. Raises ``ValueError`` or
    ``struct.error`` for what isn't one."""
    if data[:4] != b"PAR ":
        raise ValueError("not a model")
    lo, size = _between(data, 20)
    many, = struct.unpack_from("<I", data, 16)
    start, long, packed = struct.unpack_from("<3I", data, 60)
    body = data[start:start + (packed or long)]
    if packed:
        import lz4.block
        body = lz4.block.decompress(body, uncompressed_size=long)
    rows = _rows(data, many)
    return _model(lo, size, rows, body, _told(rows, materials))


def _rows(data: bytes, many: int) -> list[tuple[tuple[int, ...], str]]:
    """The parts of a ``.pam``, with the name of what is on each."""
    rows = []
    for at in range(1040, 1040 + 536 * many, 536):
        end = data.index(b"\0", at + 16)
        rows.append((struct.unpack_from("<4I", data, at),
                     data[at + 16:end].decode("latin-1").lower()))
    return rows


def _told(rows: list[tuple[tuple[int, ...], str]], materials: str
          ) -> list[dict[str, Any]]:
    """What the ``.pami`` says of each part: by its name, or else the one at
    the same place."""
    have = list(_materials(materials))
    named: dict[str, dict[str, Any]] = {}
    for name, of in have:
        named.setdefault(name, of)
    return [named.get(name.removesuffix(".dds")) or (
        have[i][1] if i < len(have) else {})
        for i, (_row, name) in enumerate(rows)]


_NAME = re.compile(rb"[\x20-\x7e]{1,255}?\.dds\0")


def read_simpler(data: bytes, full: bytes, materials: str) -> list[Model]:
    """The simpler forms of a model for when it is far away, out of its
    ``.pamlod``: each has about half of what the one before it has, and often
    fewer parts, so ``full`` (the ``.pam``) says which is which. Raises
    ``ValueError`` or ``struct.error`` for what isn't one."""
    many, start = struct.unpack_from("<2I", data)
    lo, size = _between(data, 16)
    table = data.rfind(struct.pack("<I", start), 0, min(start, len(data)))
    if not 0 < many < 16 or table < 92:
        raise ValueError("not the simpler forms of a model")
    forms: list[list[tuple[tuple[int, ...], str]]] = []
    left, have = 0, (0, 0)
    for m in _NAME.finditer(data, 108, table):
        row = struct.unpack_from("<4I", data, m.start() - 16)
        if not left:                        # the next one begins
            nth, parts = struct.unpack_from("<2I", data, m.start() - 24)
            if row[2:] != (0, 0) or not 0 < parts < 1000 \
                    or nth not in (len(forms) + 1, many):
                continue
            forms.append([])
            left, have = parts, (0, 0)
        if row[2:] != have:
            continue                        # only what is left of a name
        have = have[0] + row[0], have[1] + row[1]
        forms[-1].append((row, m[0][:-1].decode("latin-1").lower()))
        left -= 1
    if left or len(forms) != many:
        raise ValueError("not the simpler forms of a model")
    whole = _rows(full, struct.unpack_from("<I", full, 16)[0])
    named: dict[str, list[dict[str, Any]]] = {}
    for (_row, name), of in zip(whole, _told(whole, materials), strict=True):
        named.setdefault(name, []).append(of)
    out = []
    for i, rows in enumerate(forms):
        at, long = struct.unpack_from("<2I", data, table + 12 * i)
        seen: dict[str, int] = {}
        told = []
        for _row, name in rows:
            if name not in named:
                raise ValueError("a part the model doesn't have")
            k = seen[name] = seen.get(name, -1) + 1
            told.append(named[name][min(k, len(named[name]) - 1)])
        out.append(_model(lo, size, rows, data[at:at + long], told))
    return out


def _model(lo: tuple[float, ...], size: tuple[float, ...],
           rows: list[tuple[tuple[int, ...], str]], body: bytes,
           told: list[dict[str, Any]]) -> Model:
    corners, indices = (sum(r[i] for r, _n in rows) for i in (0, 1))
    if not corners or len(body) != 20 * corners + 2 * indices:
        raise ValueError("not a model as they are known")
    short = array("H", body[20 * corners:])
    index, parts = array("I"), []
    for ((mine, n, first, at), name), of in zip(rows, told, strict=True):
        # the inside of a pond is there to swim in
        if "norender" in name or of.get("kind") in ("NoRender", "WaterVolume"):
            continue
        some = short[at:at + n]
        if len(some) != n or n and max(some) >= mine:
            raise ValueError("a corner is outside")
        parts.append(Part(len(index), n, **of))
        index.extend([first + k for k in some])
    return Model(lo, size, 20, body[:20 * corners], index.tobytes(),
                 tuple(parts))


def read_tree(data: bytes, most: int = 4000) -> Model:
    """A tree, as the first of its models with at most that many corners.
    Raises ``ValueError`` or ``struct.error`` for what isn't one."""
    if data[:4] != b"PAR ":
        raise ValueError("not a tree")
    lo, size = _between(data, 16)
    far, = struct.unpack_from("<I", data, 40)
    if not 0 < far < 16:
        raise ValueError("not a tree as they are known")
    row = f"<{far + 1}I"
    corner = struct.unpack_from(row, data, 44)
    points = 44 + 4 * (far + 1)
    at = points + 32 * corner[-1]
    indices = struct.unpack_from(row, data, at)
    first = at + 4 * (far + 1)
    at = first + 2 * indices[-1]
    ranges = struct.unpack_from(row, data, at)
    use = next((i for i in range(far) if corner[i + 1] - corner[i] <= most),
               far - 1)
    words = [m[0].decode() for m in re.finditer(rb"[\x20-\x7e]{6,}",
                                                data[at:])]
    pictures: list[str] = []
    for w in words:
        if w.endswith("_mat"):
            pictures.append("")
        elif pictures and not pictures[-1] \
                and (m := re.match(r"(.+_color)\.tga", w)):
            pictures[-1] = f"tree/texture/{m[1].lower()}.dds"
    short = array("H", data[first + 2 * indices[use]:
                            first + 2 * indices[use + 1]])
    mine = corner[use + 1] - corner[use]
    if not short or max(short) >= mine:
        raise ValueError("a corner is outside")
    parts = []
    for i in range(ranges[use], ranges[use + 1]):
        which, _kind, begin, n = struct.unpack_from(
            "<4I", data, at + 4 * (far + 1) + 16 * i)
        pic = pictures[which] if which < len(pictures) else ""
        if pic and begin + n <= len(short):
            parts.append(Part(begin, n, "Tree", pic, holes=True))
    return Model(lo, size, 32, data[points + 32 * corner[use]:
                                    points + 32 * corner[use + 1]],
                 array("I", short).tobytes(), tuple(parts))
