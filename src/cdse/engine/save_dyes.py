"""The colours that gear is dyed in.

A thing in a save has a row for each of its parts that was changed at a dyer:
which part, the colour with the dye it is of, and settings that stay as they
are here. Which parts there are is said by the 3D model of the thing
(``partprefabdyeslotinfo``); the way to that goes through its name, as the
game's own files of it aren't read. Something that looks different on
different people may have other parts on each, and gets the ones that all of
them have. The dyes and their colours are in ``dyecolorgroupinfo``.

Only a save in which something was dyed says how one is stored, so nothing
can be dyed in others.
"""
from __future__ import annotations

import logging
import re
import threading
import weakref
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from typing import Any

from cdse.engine import save_file as F
from cdse.engine import save_items as I
from cdse.engine.game_data import Catalog, LoadCancelled, MakerError
from cdse.engine.people_tables import _bare
from cdse.engine.skill_tree import _Rows, game_texts, reader

logger = logging.getLogger(__name__)

__all__ = ["GREYS", "SHADES", "Book", "Colour", "Dye", "dyeable", "knows",
           "load_dyes", "of_item", "put", "stored"]

LIST, _ROW = "_itemDyeDataList", "ItemDyeSaveData"
#: a dye's colours: the greys come first, then five shades of the others
GREYS, SHADES = 9, 5
#: _prefabDataList: how it lies on the ground, which nobody wears
_ON_THE_GROUND = 3
_LOCK = threading.Lock()
_BOOKS: weakref.WeakKeyDictionary[Catalog, Book | None] = \
    weakref.WeakKeyDictionary()

#: a part's dye and its colour, red first (0xRRGGBB)
Colour = tuple[int, int]


@dataclass(frozen=True)
class Dye:
    """One of the game's dyes."""

    key: int
    name: str
    colours: tuple[int, ...]


class Book:
    """What the game's tables say of dyeing."""

    def __init__(self, catalog: Catalog):
        self._catalog = catalog
        rows = _Rows(catalog, "dyecolorgroupinfo").base
        texts = game_texts(catalog, "dyecolorgroup.paloc")[
            "dyecolorgroup.paloc"]
        got = []
        for key, colours, name in _all(
                rows, "_dyeColorDataList", "_dyeColorGroupName"):
            said = _bare(name) or {}
            got.append((key, texts.get(said.get("index", 0), "").strip(),
                        tuple(c["m0"] & 0xFFFFFF for c in _bare(colours))))
        # some have one name and look different
        names = [name for _key, name, _colours in got]
        self.dyes = tuple(Dye(
            key, name if names.count(name) == 1 and name else
            f"{name} {names[:i + 1].count(name)}".strip(), colours)
            for i, (key, name, colours) in enumerate(got))
        #: the file name of a model -> its parts and what each is made of
        self._models: dict[str, dict[int, str]] = {}
        for _key, name, meshes in _all(
                _Rows(catalog, "partprefabdyeslotinfo").base,
                "_meshFileName", "_subMeshList"):
            of: dict[int, str] = {}
            for m in _bare(meshes):
                for i, slot in enumerate(m["m1"]):
                    if slot != 255:
                        of.setdefault(slot, _text(m[f"m{i + 2}"]))
            self._models[_text(name).rpartition("/")[2].lower()
                         .removesuffix(".pac")] = of
        if catalog._strings is None:
            catalog._strings = catalog._read_strings()
        self._parts: dict[int, dict[int, str]] = {}

    def dye(self, key: int) -> Dye | None:
        return next((d for d in self.dyes if d.key == key), None)

    def parts(self, key: int) -> dict[int, str]:
        """The parts of the item ``key`` that can be dyed, by their number:
        "cloth", "leather", "metal" or "". Empty when it has none or its
        model isn't known."""
        if key not in self._parts:
            self._parts[key] = self._read(key)
        return self._parts[key]

    def _read(self, key: int) -> dict[int, str]:
        try:
            r = self._catalog.item_fields(
                key, ("_isDyeable", "_prefabDataList"),
                dlc=I.comes_with_dlc(self._catalog, key))
        except MakerError as e:
            logger.info("dyes: item %d not read: %s", key, e)
            return {}
        if r is None or not r["_isDyeable"]:
            return {}
        models = [self._model(self._catalog._strings.get(name, ""))
                  for p in r["_prefabDataList"]
                  if p.get("m8") != _ON_THE_GROUND for name in p["m1"]]
        if not models or None in models:
            return {}
        first, *more = models
        return {slot: what for slot, what in sorted(first.items())
                if all(slot in m for m in more)}

    def _model(self, name: str) -> dict[int, str] | None:
        """The parts of a model. A variant of one, which its name ends with,
        has the same."""
        name = name.lower()
        for ending in ("", r"_index\d+(_[a-z]{1,2})?$|_[a-z]{1,2}$",
                       r"_index\d+(_[a-z]{1,2})?$"):
            name = re.sub(ending, "", name) if ending else name
            if name in self._models:
                return self._models[name]
        return None


def dyeable(catalog: Catalog, key: int) -> bool:
    """Whether the game lets the item ``key`` be dyed. Quick to tell."""
    try:
        r = catalog.item_fields(key, ("_isDyeable",),
                                dlc=I.comes_with_dlc(catalog, key))
    except MakerError as e:
        logger.info("dyes: item %d not read: %s", key, e)
        return False
    return r is not None and bool(r["_isDyeable"])


def _all(table: Any, *fields: str) -> Iterator[tuple]:
    names = [n for n, _d in table.fields]
    read = reader(table, [names.index(f) for f in fields])
    for rec in table.records:
        yield rec.key, *read(rec)


def _text(x: bytes | str) -> str:
    return x.decode("utf-8", "replace") if isinstance(x, bytes) else x


def load_dyes(catalog: Catalog) -> Book | None:
    """The dyes of the catalog's game, None when they can't be read."""
    with _LOCK:
        if catalog not in _BOOKS:
            try:
                book = Book(catalog)
            except LoadCancelled:
                raise
            except Exception as e:  # noqa: BLE001 - the rest still works
                logger.warning("dyes: not read: %s: %s", type(e).__name__, e)
                book = None
            _BOOKS[catalog] = book
        return _BOOKS[catalog]


# ── the save ───────────────────────────────────────────────────────────

_CHANNELS = ("_dyeColorR", "_dyeColorG", "_dyeColorB")
_ALPHA, _GROUP = "_dyeColorA", "_dyeColorGroupInfoKey"
#: the number of the part, as saves call it now and before
_SLOTS = ("_dyeSlotNoOrGroupNo", "_dyeSlotNo")
#: of furniture, most likely: no thing has it
_ODD = "_dyeingColorPalleteInfoKey"
_SIZES = {**dict.fromkeys((*_CHANNELS, _ALPHA), 1), _GROUP: 4}


def _slot_name(t: F.TypeDef) -> str:
    """What the number of the part is called, "" when a row isn't stored in
    the known way."""
    size = {f.name: f.size for f in t.fields if f.kind == 0}
    names = [n for n in _SLOTS if size.get(n) == 1]
    return names[0] if len(names) == 1 and all(
        size.get(n) == want for n, want in _SIZES.items()) else ""


def _row_type(types: Sequence[F.TypeDef]) -> F.TypeDef | None:
    found = [t for t in types if t.name == _ROW]
    return found[0] if len(found) == 1 and _slot_name(found[0]) else None


def knows(types: Sequence[F.TypeDef]) -> bool:
    """Whether the save says how a colour is stored."""
    return _row_type(types) is not None


def stored(x: F.Obj) -> bool:
    """Whether the dyes of a thing in the save are there in the known way."""
    if LIST not in x.type.index:
        return False
    rows = x.list(LIST)
    if any(r.type.name != _ROW or not (name := _slot_name(r.type))
           or r.has(_ODD) or r.id != F.NO_ID for r in rows):
        return False
    slots = [r.int(name, 0) for r in rows]
    return len(set(slots)) == len(slots) and all(
        r.has(_GROUP) == r.has(_ALPHA) and r.int(_ALPHA, 255) == 255
        and (r.has(_GROUP) or not any(r.has(c) for c in _CHANNELS))
        for r in rows)


def of_item(x: F.Obj) -> dict[int, Colour]:
    """The parts of a thing in the save that are dyed, and how."""
    out = {}
    if LIST in x.type.index:
        for r in x.list(LIST):
            if r.has(_GROUP) and (name := _slot_name(r.type)):
                red, green, blue = (r.int(c, 0) for c in _CHANNELS)
                out[r.int(name, 0)] = (
                    r.int(_GROUP), red << 16 | green << 8 | blue)
    return dict(sorted(out.items()))


def put(types: Sequence[F.TypeDef], x: F.Obj, now: dict[int, Colour]
        ) -> Iterator[tuple[tuple, Any, Any]]:
    """Give a thing in the save these colours and take the others from it:
    each difference that makes, as (path in it, old, new). What else a dyer
    changed on a part stays. The objects that change are new ones, as the old
    ones may be in a copy of the thing too."""
    had = x.raw(LIST)
    kind = _row_type(types)
    name = _slot_name(kind)
    rows, found, left, changes = [], [], dict(now), []
    for i, r in enumerate(had.items if had is not None else ()):
        want = left.pop(r.int(name, 0), None)
        new = _coloured(r, want)
        if all(v is None for n, v in zip(new.type.index, new.values)
               if n != name):
            # nothing is left on this part
            changes.append(((LIST, i, F.GONE), r, None))
            continue
        found += [((LIST, i, f), a, b) for f, a, b in zip(
            new.type.index, r.values, new.values) if a != b]
        rows.append(new)
    for slot, want in sorted(left.items()):
        r = F.Obj(kind, [None] * len(kind.fields))
        if slot:                            # the game leaves out a 0
            r.values[kind.index[name]] = r.bytes_for(name, slot)
        rows.append(_coloured(r, want))
        changes.append(((LIST, len(rows) - 1, F.NEW), None, rows[-1]))
    new = F.ObjList(rows, had.next_id if had is not None else 0) \
        if rows else None
    x.values[x.type.index[LIST]] = new
    if had is None or new is None:
        if had is not new:
            yield (LIST,), had, new
        return
    yield from found
    yield from changes


def _coloured(r: F.Obj, want: Colour | None) -> F.Obj:
    """A copy of a row with this colour, or without one."""
    out = F.Obj(r.type, list(r.values), r.id)
    values: dict[str, int] = {}
    if want is not None:
        dye, colour = want
        values = {_ALPHA: 255, _GROUP: dye} | {
            c: v for c, v in zip(_CHANNELS, colour.to_bytes(3, "big")) if v}
    for name in (*_CHANNELS, _ALPHA, _GROUP):
        out.values[r.type.index[name]] = out.bytes_for(
            name, values[name]) if name in values else None
    return out
