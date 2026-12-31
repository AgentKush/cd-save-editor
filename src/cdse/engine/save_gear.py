"""What a character can wear, and in which of its slots.

The game's ``equipslotinfo`` lists the slots of every character and the kinds
of gear that go in each, and ``iteminfo`` says which kind an item is. What
Kliff wears is in the save's ``EquipmentSaveData``: a list with one object
for each piece, whose ``_slotNo`` is the slot it is worn in. The game moves a
piece between there and the bag with all it has and only gives it another
``_slotNo``. That list is always Kliff's, whoever is played. Damiane and
Oongka are among the companions, each with a list of the items themselves.

A slot of somebody's is one number here, a "spot": the slot, and for others
than Kliff a hundred times their CharacterKey more (:func:`spot`).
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

__all__ = ["DAMIANE", "FISTS", "KLIFF", "NAMES", "OONGKA", "PIECE", "QUICK",
           "REMEMBERS", "Fit", "copied", "empty_quick_slots", "fit", "goes_in",
           "new_piece", "slot_of", "spot", "takes_too", "who_of"]

#: the CharacterKeys of those who are played, and what they are called
KLIFF, DAMIANE, OONGKA = 1, 4, 6
NAMES = {KLIFF: "Kliff", DAMIANE: "Damiane", OONGKA: "Oongka"}
#: the tribes that their gear is made for
_TRIBES = {KLIFF: 4234598676, DAMIANE: 650024735, OONGKA: 2278589063}
#: In these the game remembers what was last in the hands before what is in
#: them now: a copy of something that is in the bag, with its number. It isn't
#: worn, and takes no other slot.
REMEMBERS = frozenset((22, 23, 24))
#: Nothing is put in those, or in one that the game fills by itself.
_NOT_OURS = REMEMBERS | {21}
_WEAPON, _SHIELD = 0, 1
_APART = 100
_FIELDS = ("_equipTypeInfo", "_prefabDataList", "_occupiedEquipSlotDataList")
#: the type of what the list of worn gear holds each piece in, and of a
#: quick slot
PIECE = "EquipSlotElementSaveData"
QUICK = "UseItemReserveSlotElementSaveData"
_NOTHING, _NO_SLOT = (1 << 64) - 1, 0xFFFF
#: ReserveSlotKey of the slot of the arrows, which is emptied in its own way
_AMMO = 1000000


#: Bare hands are an item too, each character's own. It is worn where a
#: two-handed weapon goes while there is none, and else waits in an inventory
#: that the game never shows.
FISTS = {KLIFF: 1001523, DAMIANE: 1003687, OONGKA: 1003688}
TWO_HANDS, WAITING = 13, 14


def spot(who: int, slot: int) -> int:
    """This slot of a character as one number."""
    return slot if who == KLIFF else who * _APART + slot


def who_of(at: int) -> int:
    """Whose slot that is."""
    return at // _APART if at >= _APART else KLIFF


def slot_of(at: int) -> int:
    """Which slot of theirs."""
    return at % _APART if at >= _APART else at


@dataclass(frozen=True)
class Fit:
    """The spots that an item can be worn in."""

    slots: tuple[int, ...] = ()
    #: why nowhere, or ""
    why: str = ""


_LOCK = threading.Lock()
_KNOWN: weakref.WeakKeyDictionary[
    Catalog, dict[int, dict[int, tuple[int, ...]]]] = \
    weakref.WeakKeyDictionary()


def _slots(catalog: Catalog, who: int) -> dict[int, tuple[int, ...]]:
    """Kind of gear -> the slots of this character that it goes in."""
    with _LOCK:
        known = _KNOWN.setdefault(catalog, {})
        if (got := known.get(who)) is not None:
            return got
        out: dict[int, list[int]] = {}
        try:
            rows = catalog.other_fields("equipslotinfo", who, ["_list"])
            for row in rows["_list"] if rows else ():
                slot = row["m0"]["m2"]
                for kind in row["m0"]["m0"]:
                    if slot not in _NOT_OURS:
                        out.setdefault(kind, []).append(slot)
        except (LookupError, TypeError) as e:
            logger.info("save editor: the slots of gear not read: %s", e)
            out = {}
        # the game's table also lets a second weapon in the shield's slot,
        # which only Oongka's have shown
        got = known[who] = {
            kind: tuple(s for s in slots if s != _SHIELD
                        or _WEAPON not in slots or who == OONGKA)
            for kind, slots in out.items()}
        return got


def _read(catalog: Catalog, key: int) -> dict | None:
    try:
        return catalog.item_fields(key, _FIELDS,
                                   dlc=comes_with_dlc(catalog, key))
    except MakerError as e:
        logger.info("save editor: gear %d not read: %s", key, e)
        return None


def no_slot(who: int) -> str:
    """That something can't be worn at all."""
    return tr("save.save.wear_no_slot", who=NAMES[who])


def fit(catalog: Catalog, key: int, who: int = KLIFF) -> Fit:
    """Where this character can wear the item ``key``."""
    r = _read(catalog, key)
    if r is None:
        return Fit(why=tr("save.save.item_not_in_game"))
    slots = _slots(catalog, who).get(r["_equipTypeInfo"], ())
    if not slots:
        return Fit(why=no_slot(who))
    made_for = [p["m4"] for p in r["_prefabDataList"] if p.get("m4")]
    if made_for and not any(_TRIBES[who] in tribes for tribes in made_for):
        return Fit(why=tr("save.save.wear_not_his", who=NAMES[who]))
    if too := _takes(r):
        # only Oongka's greataxes have been seen: one is in his right hand,
        # with nothing in the other
        if who != OONGKA or too != {_SHIELD} or _WEAPON not in slots:
            return Fit(why=tr("save.save.wear_two_slots"))
        slots = (_WEAPON,)
    return Fit(tuple(spot(who, s) for s in slots))


def _takes(r: dict) -> set[int]:
    """The slots that something takes besides the one it is worn in."""
    more = r["_occupiedEquipSlotDataList"]
    return {s for row in more["value"] for s in row["m1"]} \
        if more.get("flag") else set()


def goes_in(catalog: Catalog | None, key: int, at: int) -> bool:
    """Whether the item ``key`` can be worn in this spot."""
    return catalog is not None and at in fit(catalog, key, who_of(at)).slots


def takes_too(catalog: Catalog | None, key: int, at: int) -> frozenset[int]:
    """The spots that an item worn ``at`` one takes besides that."""
    r = _read(catalog, key) if catalog is not None \
        and slot_of(at) not in REMEMBERS else None
    return frozenset() if r is None else frozenset(
        spot(who_of(at), s) for s in _takes(r))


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


def empty_quick_slots(of: F.Obj, path: tuple, name: str,
                      things: set[tuple[int, int]]) -> dict[tuple, tuple]:
    """Empty the quick slots that hold one of these (number, item) as the
    game does it. They are in the list ``name`` of what is at ``path``. What
    comes back are the differences there must be."""
    out: dict[tuple, tuple] = {}
    held = of.list(name) if name in of.type.index else []
    for i, q in enumerate(held):
        if q.type.name != QUICK or not isinstance(
                x := q.raw("_reserveItem"), F.Obj):
            continue
        if (x.int("_itemNo"), x.int("_itemKey")) not in things and (
                q.int("_reserveItemNo"), q.int("_itemKey")) not in things:
            continue
        at = (*path, name, i)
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
