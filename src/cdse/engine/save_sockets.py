"""The sockets of gear, and the abyss gear in them.

A save has five places for each thing, whatever it is; the first
``_validSocketCount`` of them are open. How many can be opened is in the
item's own record: the game asks a price for each, ``m2`` of
``_dropDefaultData``. An abyss gear says in ``_equipAbleHash`` what it is made
for, and ``equiptypeinfo`` lists for every kind of gear which of those it
takes. All 1,500 that are in the game's own gear and in the saves this was
checked against fit by that, and none of those things has more open.
"""
from __future__ import annotations

import logging
import threading
import weakref
from collections.abc import Collection, Iterator
from typing import Any

from cdse.engine import save_file as F
from cdse.engine import save_items as I
from cdse.engine.game_data import ITEMS, Catalog, MakerError

logger = logging.getLogger(__name__)

__all__ = ["about", "comes_out", "fits", "most", "of_offer", "opened", "put",
           "stored", "wear"]

#: _itemType of abyss gear, and what the internal name of each has in it
_ABYSS_GEAR, _NAME = 74, "AbyssGear"
_LOCK = threading.Lock()
#: abyss gear -> what it is made for
_KNOWN: weakref.WeakKeyDictionary[Catalog, dict[int, int]] = \
    weakref.WeakKeyDictionary()


def _record(catalog: Catalog, key: int, *names: str) -> dict[str, Any] | None:
    try:
        return catalog.item_fields(key, names,
                                   dlc=I.comes_with_dlc(catalog, key))
    except MakerError as e:
        logger.info("save editor: item %d not read: %s", key, e)
        return None


def most(catalog: Catalog | None, key: int) -> int:
    """How many sockets the item ``key`` can have, 0 when it has none."""
    r = _record(catalog, key, "_dropDefaultData") \
        if catalog is not None else None
    new = r["_dropDefaultData"] if r is not None else {}
    return min(I.SOCKETS, len(new["value"].get("m2", ()))) \
        if new.get("flag") else 0


def _made_for(catalog: Catalog) -> dict[int, int]:
    with _LOCK:
        got = _KNOWN.get(catalog)
        if got is None:
            got = {}
            for e in catalog.entries(ITEMS):
                if _NAME not in e.internal:
                    continue
                r = _record(catalog, e.key, "_itemType", "_equipAbleHash")
                if r is not None and r["_itemType"] == _ABYSS_GEAR:
                    got[e.key] = r["_equipAbleHash"]
            _KNOWN[catalog] = got
        return got


def fits(catalog: Catalog, key: int) -> frozenset[int]:
    """The abyss gear that goes in the sockets of the item ``key``."""
    r = _record(catalog, key, "_equipTypeInfo")
    kind = catalog.other_fields(
        "equiptypeinfo", r["_equipTypeInfo"], ["_equipAbleHashList"]) \
        if r is not None else None
    takes = set(kind["_equipAbleHashList"]) if kind else set()
    return frozenset(k for k, what in _made_for(catalog).items()
                     if what in takes)


def about(catalog: Catalog, key: int) -> str:
    """What the game says this one abyss gear does, "" when it only has the
    words that all of them have."""
    r = _record(catalog, key, "_itemDesc")
    parts = catalog.item_text(r["_itemDesc"]["index"]).split("<br") \
        if r is not None else []
    text = parts[-1].partition(">")[2].strip() if len(parts) > 1 else ""
    # it begins with the name, which stands above it
    return text.removeprefix(catalog.item_title(key)).lstrip(":： ")


# ── the save ───────────────────────────────────────────────────────────


def opened(x: F.Obj) -> tuple[int, ...]:
    """What is in each open socket of a thing in the save, 0 for nothing."""
    return tuple(s.int("_itemKey", 0) for s in x.list("_socketSaveDataList")[
        :x.int("_validSocketCount", 0)])


def of_offer(offer: I.Offer) -> tuple[int, ...]:
    """The same of a new item."""
    return (*offer.held, *(0,) * I.SOCKETS)[:offer.opened]


def wear(x: F.Obj) -> dict[int, int]:
    """The wear of what is in the sockets of a thing in the save."""
    return {s.int("_itemKey"): s.int("_currentEndurance", 0)
            for s in x.list("_socketSaveDataList") if s.int("_itemKey", 0)}


def stored(x: F.Obj) -> bool:
    """Whether its sockets are there as in every known save: five places,
    with nothing in those that aren't open."""
    places = x.list("_socketSaveDataList")
    return len(places) == I.SOCKETS >= x.int("_validSocketCount", 0) \
        and all(s.type.name == "ItemSocketSaveData" for s in places) \
        and not any(s.int("_itemKey", 0) for s in places[
            x.int("_validSocketCount", 0):])


def comes_out(was: Collection[int], now: Collection[int]) -> list[int]:
    """What is in the first and not in the second any more."""
    left = list(now)
    out = []
    for key in filter(None, was):
        if key in left:
            left.remove(key)
        else:
            out.append(key)
    return out


def put(x: F.Obj, held: tuple[int, ...], wear: dict[int, int]
        ) -> Iterator[tuple[tuple, Any, Any]]:
    """Put these in the open sockets of a thing: each difference that makes,
    as (path in it, old, new). What stays where it was keeps its wear;
    ``wear`` is that of new ones. The objects that change are new ones, as
    the old ones may be in a copy of the thing too."""
    if held and x.int("_validSocketCount", 0) != len(held):
        at = "_validSocketCount"
        old, new = x.raw(at), x.bytes_for(at, len(held))
        x.values[x.type.index[at]] = new
        yield (at,), old, new
    places = x.raw("_socketSaveDataList")
    items = list(places.items)
    for i, key in enumerate(held):
        s = items[i]
        if s.int("_itemKey", 0) == key:
            continue
        # the game leaves both out of an empty one
        now = F.Obj(s.type, list(s.values), s.id)
        for name, value in (("_itemKey", key),
                            ("_currentEndurance", wear.get(key))):
            old = s.raw(name)
            new = s.bytes_for(name, value) if key else None
            now.values[s.type.index[name]] = new
            if old != new:
                yield ("_socketSaveDataList", i, name), old, new
        items[i] = now
    x.values[x.type.index["_socketSaveDataList"]] = F.ObjList(
        items, places.next_id)
