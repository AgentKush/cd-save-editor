"""What the character can wear, and in which of its slots.

The game's ``equipslotinfo`` lists the slots of every character and the kinds
of gear that go in each, and ``iteminfo`` says which kind an item is. What is
worn is in the save's ``EquipmentSaveData``: a list with one object for each
piece, whose ``_slotNo`` is the slot it is worn in. The game moves a piece
between there and the bag with all it has and only gives it another
``_slotNo``. That list is always Kliff's, whoever is played.
"""
from __future__ import annotations

import logging
import threading
import weakref
from collections.abc import Collection
from dataclasses import dataclass

from cdse.engine import save_file as F
from cdse.engine.game_data import Catalog, MakerError
from cdse.engine.save_items import comes_with_dlc
from cdse.i18n import tr

logger = logging.getLogger(__name__)

__all__ = ["PIECE", "QUICK", "Fit", "copied", "empty_quick_slots", "fit", "new_piece",
           "takes_too"]

#: CharacterKey of Kliff, and the tribe that his gear is made for
_KLIFF, _TRIBE = 1, 4234598676
#: Slots that no save has shown anything in: the second ones for a weapon and
#: a shield, and one without a name. Nothing is put there.
_UNSEEN = frozenset((21, 22, 23))
_WEAPON, _SHIELD = 0, 1
_FIELDS = ("_equipTypeInfo", "_prefabDataList", "_occupiedEquipSlotDataList")
#: the type of what the list of worn gear holds each piece in, and of a
#: quick slot
PIECE = "EquipSlotElementSaveData"
QUICK = "UseItemReserveSlotElementSaveData"
_NOTHING, _NO_SLOT = (1 << 64) - 1, 0xFFFF
#: ReserveSlotKey of the slot of the arrows, which is emptied in its own way
_AMMO = 1000000


@dataclass(frozen=True)
class Fit:
    """Where an item can be worn."""

    slots: tuple[int, ...] = ()
    #: why nowhere, or ""
    why: str = ""


_LOCK = threading.Lock()
_KNOWN: weakref.WeakKeyDictionary[Catalog, dict[int, tuple[int, ...]]] = \
    weakref.WeakKeyDictionary()


def _slots(catalog: Catalog) -> dict[int, tuple[int, ...]]:
    """Kind of gear -> the slots it goes in."""
    with _LOCK:
        if (got := _KNOWN.get(catalog)) is not None:
            return got
        out: dict[int, list[int]] = {}
        try:
            rows = catalog.other_fields("equipslotinfo", _KLIFF, ["_list"])
            for row in rows["_list"] if rows else ():
                slot = row["m0"]["m2"]
                for kind in row["m0"]["m0"]:
                    if slot not in _UNSEEN:
                        out.setdefault(kind, []).append(slot)
        except (LookupError, TypeError) as e:
            logger.info("save editor: the slots of gear not read: %s", e)
            out = {}
        # the game's table also lets a second weapon in the shield's slot,
        # which no save has shown
        got = _KNOWN[catalog] = {
            kind: tuple(s for s in slots
                        if s != _SHIELD or _WEAPON not in slots)
            for kind, slots in out.items()}
        return got


def _read(catalog: Catalog, key: int) -> dict | None:
    try:
        return catalog.item_fields(key, _FIELDS,
                                   dlc=comes_with_dlc(catalog, key))
    except MakerError as e:
        logger.info("save editor: gear %d not read: %s", key, e)
        return None


def fit(catalog: Catalog, key: int) -> Fit:
    """The slots that Kliff can wear the item ``key`` in."""
    r = _read(catalog, key)
    if r is None:
        return Fit(why=tr("save.save.item_not_in_game"))
    slots = _slots(catalog).get(r["_equipTypeInfo"], ())
    if not slots:
        return Fit(why=tr("save.save.wear_no_slot"))
    made_for = [p["m4"] for p in r["_prefabDataList"] if p.get("m4")]
    if made_for and not any(_TRIBE in tribes for tribes in made_for):
        return Fit(why=tr("save.save.wear_not_his"))
    if r["_occupiedEquipSlotDataList"].get("flag"):
        return Fit(why=tr("save.save.wear_two_slots"))
    return Fit(slots)


def takes_too(catalog: Catalog | None, key: int) -> frozenset[int]:
    """The slots that a worn item takes besides its own."""
    r = _read(catalog, key) if catalog is not None else None
    if r is None or not r["_occupiedEquipSlotDataList"].get("flag"):
        return frozenset()
    return frozenset(s for row in r["_occupiedEquipSlotDataList"]["value"]
                     for s in row["m1"])


# ── the save ───────────────────────────────────────────────────────────


def copied(x: F.Obj) -> F.Obj:
    """The same object once more, with copies of those in it, so that
    changing one leaves the other alone. Lists in it are shared."""
    return F.Obj(x.type, [copied(v) if isinstance(v, F.Obj) else v
                          for v in x.values], x.id)


def new_piece(types: Collection[F.TypeDef], x: F.Obj) -> F.Obj:
    """The object that the list of worn gear holds ``x`` in."""
    got = [t for t in types if t.name == PIECE]
    if len(got) != 1 or got[0].index.get("_item") is None:
        raise F.UnknownSave("worn gear is stored differently")
    out = F.Obj(got[0], [None] * len(got[0].fields))
    out.values[got[0].index["_item"]] = x
    return out


def empty_quick_slots(gear: F.Obj, block: int, things: set[tuple[int, int]]
                      ) -> dict[tuple, tuple]:
    """Empty the quick slots that hold one of these (number, item) as the
    game does it. What comes back are the differences there must be."""
    out: dict[tuple, tuple] = {}
    held = gear.list("_useItemSaveList") \
        if "_useItemSaveList" in gear.type.index else []
    for i, q in enumerate(held):
        if q.type.name != QUICK or not isinstance(
                x := q.raw("_reserveItem"), F.Obj):
            continue
        if (x.int("_itemNo"), x.int("_itemKey")) not in things and (
                q.int("_reserveItemNo"), q.int("_itemKey")) not in things:
            continue
        at = (block, "_useItemSaveList", i)
        arrows = q.int("_useItemReserveSlotKey") == _AMMO
        new = {"_reserveItemNo": None, "_itemKey": None, "_itemTag": None,
               "_enchantLevel": None, "_equipSlotNo": _NO_SLOT,
               "_inventorySlotNo": None if arrows else _NO_SLOT}
        if not arrows:
            new["_inventoryType"] = None
        out |= _set(q, new, at)
        out |= _set(x, dict.fromkeys(x.type.index) | {
            "_saveVersion": x.int("_saveVersion"), "_itemNo": _NOTHING,
            "_chargedUseableCount": 0}, (*at, "_reserveItem"))
    return out


def _set(x: F.Obj, new: dict[str, int | None], at: tuple
         ) -> dict[tuple, tuple]:
    out = {}
    for name, value in new.items():
        if name not in x.type.index:
            continue
        old = x.raw(name)
        now = None if value is None else x.bytes_for(name, value)
        if old != now:
            x.values[x.type.index[name]] = now
            out[(*at, name)] = old, now
    return out
