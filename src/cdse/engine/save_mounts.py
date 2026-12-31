"""The player's horses and other mounts in a save, and the pets, farm animals,
fish and insects: their levels, what they wear, and new ones.

Qt-free; ``save_editor`` does the rest, and moves what a mount no longer wears
to the bag.

WHAT IS KNOWN (game 2.07.03)
----------------------------
A mount is a companion, one ``MercenarySaveData`` in
``MercenaryClanSaveData._mercenaryDataList``, which is in the order of
``_mercenaryNo``. That number comes from the same counter as the items' own.

Its character's record has one entry for each level. In the save ``_level``
counts from 1 and is left out for the first; ``_exp`` is what it has towards
the next one and is left out when there is none. The health is the level's
plus what the gear gives, and ``_currentHp`` is left out on many that are
well, but never 0: it is only written where there is one.

The gear is a list of items as they are in the bag, without the object around
them that the character's own has. What fits says the row of ``equipslotinfo``
that the character names: kinds of gear and their slot. Gear that is made for
some builds only names those.

A new one that was never called has only the fields of :func:`_new`, whatever
gave it. The first of its kind is also the one that is called, and Kliff's.

The animals at the camp are companions too, of four kinds of their own. Nobody
calls a new one. Farm animals of which each looks different have three more
numbers for that, and only looks that a real one had are given. The game
counts what the player takes in for its challenges, not what is there.
"""
from __future__ import annotations

import logging
import struct
from collections import Counter
from collections.abc import Callable, Collection, Iterator, Mapping
from dataclasses import dataclass, field
from typing import Any

from cdse.engine import save_file as F
from cdse.engine import save_items as I
from cdse.engine.dlc_gate import DlcAccess
from cdse.engine.game_data import (
    Catalog,
    LoadCancelled,
    MakerError,
    go_on,
    stoppable,
)
from cdse.engine.map_tables import _records
from cdse.engine.people_tables import _bare
from cdse.engine.save_gear import NAMES
from cdse.engine.save_storage import levels_on
from cdse.engine.skill_tree import _Rows, game_texts
from cdse.i18n import tr

__all__ = ["ANIMALS", "CARD", "DLC_TABLES", "FARM", "FISH", "GEAR", "INSECTS",
           "LEVEL", "MOUNTS", "NEW", "OWN", "PETS", "PLACES", "RIDDEN", "RIDER",
           "SOLD",
           "Book", "Kind", "Mount", "MountEdits", "Piece",
           "card_of", "companion", "load_mounts", "put_among", "ridden",
           "writes"]

logger = logging.getLogger(__name__)

#: the changes to them: this and the mount's number, or NEW_CARD and the key
CARD = "mounts/"
_NEW_CARD = "mounts/new/"
#: what a change is about: the level, that it is new, or GEAR and the slot
LEVEL, NEW, GEAR = "level", "new", "gear/"
#: and who calls it: a character's key
RIDER = "rider"
#: the cards of what the mounts of the save wear: this, the mount's number
#: and the slot
RIDDEN = "ridden/"

BLOCK, LIST = "MercenaryClanSaveData", "_mercenaryDataList"
#: the kinds of companions that are ridden or driven, by what they are called
KINDS = {78: "horse", 81: "special", 66: "wagon", 85: "ship", 79: "dragon",
         80: "machine", 82: "machine", 65: "special"}
#: The change that turns on what finished challenges for pets give and the
#: save doesn't have: a place for more of them each.
PLACES = "places/pets"
#: that place (GamePlayVariableInfoKey) -> the challenge
_PLACES = {1000057: 1004472, 1000047: 1004465, 1000048: 1004466,
           1000049: 1004467}
MOUNTS, PETS, FARM, FISH, INSECTS = "mounts", "pet", "farm", "fish", "insect"
#: the kinds of companions that are animals at the camp, and their group
ANIMALS = {67: PETS, 68: FARM, 69: FISH, 84: INSECTS}
#: The kinds of which each character has one. Of the others they share the
#: one that comes, which the save has as Kliff's.
OWN = (78,)
#: the tables that the mounts of the DLC are in
DLC_TABLES = ("characterinfo",)
#: StatusInfoKey of the health
_HEALTH = 1000000
_KLIFF = 1

#: The horses that the stables of the base game sell, which each has only by
#: the name of its breed.
SOLD = (31357, 31364, 31370, 31373, 32340, 32501, 32502, 32503, 32504, 32505,
        32516, 32518, 32531, 32532, 32533, 32534, 32535, 32546, 32549, 32591,
        32592, 32593, 32607, 1000390)
#: The others that can be added: the game gives each of them for a job of the
#: camp's or a sigil. Those of a quest that asks for them, that somebody
#: starts with, that a pet grows into or that come with gear of their own are
#: left out.
_GIVEN = (1003917, 1003918, 1003919, 1003915, 1003912,
          1002041, 1002042, 1002043, 1001108, 1000288, 1000715)

#: The looks of farm animals of which no two are the same: which one of the
#: character's, once for the body and once for the rest, and the dye. Each is
#: of an animal that the game gave to somebody.
_LOOKS = {1000977: (3, 8, 86), 1001056: (7, 28, 11), 32214: (16, 31, 144),
          30026: (42, 35, 31), 1003108: (18, 15, 252), 1003106: (11, 7, 20)}
#: those that can be added of the ones that have no looks of their own; the
#: young ones are what the shops sell
_FARM = (1003764, 1003765, 1003766, 1003767, 1003768, 30080, 30151, 1003109,
         1004838, 1004839, 1004840)
#: Pets that aren't offered: the two that grow into a mount, which the game
#: counts for a challenge.
_GROWS = (1004045, 1004087)
#: a pet that a quest gives -> the quest's step that has to be done first
_FIRST = {1000368: 1001835}
#: gear of which the tables don't say what it is made for
_ANYBODYS = (1004315,)
#: animals -> the camp's buildings (GamePlayVariableInfoKey), of which one
#: must be there, and what it is called
_HOMES = {FARM: ((1000001, 1000000), "save.animals.no_ranch"),
          FISH: ((1000045,), "save.animals.no_pond"),
          INSECTS: ((1000058,), "save.animals.no_storage")}

_FIELDS = ("_characterName", "_mercenaryInfo", "_equipInfo",
           "_characterLevelDataList", "_characterTribeAndGenderString",
           "_uiPortraitPath", "_isUnique")
_ANIMAL_FIELDS = ("_isUnique", "_isMercenaryCountAble",
                  "_mercenaryFireableType", "_isRandomAppearance",
                  "_convertItemInfo", "_grownLevel")
_GEAR_FIELDS = ("_equipTypeInfo", "_prefabDataList", "_enchantDataList",
                "_occupiedEquipSlotDataList")


# ── the game's tables ──────────────────────────────────────────────────


@dataclass(frozen=True)
class Kind:
    """A mount as the game's tables have it."""

    key: int
    name: str
    #: its MercenaryInfoKey
    kind: int
    #: for each level the experience to the next one and the health
    levels: tuple[tuple[int, int], ...]
    #: slot -> the kinds of gear that go in it
    slots: dict[int, tuple[int, ...]]
    build: int
    #: the game's name for its picture
    picture: str = ""
    dlc: bool = False
    #: it takes one of the places there are for its kind
    counted: bool = True
    #: only its own quest may give it
    special: bool = False
    #: the item whose picture it has, 0 for none
    item: int = 0
    #: the highest level it can be given, 0 for all; the young ones grow up
    #: by themselves at the next
    top: int = 0

    @property
    def group(self) -> str:
        return ANIMALS.get(self.kind, MOUNTS)

    @property
    def most(self) -> int:
        return self.top or len(self.levels)


@dataclass(frozen=True)
class Piece:
    """Gear for mounts."""

    key: int
    kind: int
    #: the builds it is made for, empty for all
    builds: frozenset[int]
    health: int
    #: it takes no other slot
    single: bool


class Book:
    """What the game's tables say of the mounts. Each is read when it is
    asked for the first time."""

    #: the animals that can be added, by the kind of companion
    animals: Mapping[int, tuple[int, ...]] = {}

    def __init__(self, catalog: Catalog):
        self.catalog = catalog
        self._chars = _Rows(catalog, "characterinfo")
        self._slots = _Rows(catalog, "equipslotinfo")
        self._limits = _Rows(catalog, "mercenaryinfo")
        self._names = game_texts(catalog, "character.paloc")[
            "character.paloc"]
        if catalog._strings is None:
            catalog._strings = catalog._read_strings()
        self._kinds: dict[int, Kind | None] = {}
        self._pieces: dict[int, Piece | None] = {}
        #: the gear that can be put on some mount, by its kind
        self.gear: dict[int, list[Piece]] = {}

    def kind(self, key: int) -> Kind | None:
        """A character that can be ridden or driven, None for any other."""
        if key not in self._kinds:
            self._kinds[key] = self._read(key)
        return self._kinds[key]

    def knows(self, key: int) -> bool:
        """Whether the tables have this character, whatever it is. Those of a
        DLC that isn't installed are missing."""
        return self._chars.get(key, ("_mercenaryInfo",)) is not None

    def _read(self, key: int) -> Kind | None:
        r = self._chars.get(key, _FIELDS)
        if r is None or (kind := _bare(r["_mercenaryInfo"])) not in KINDS \
                and kind not in ANIMALS:
            return None
        more = {}
        if kind in ANIMALS:
            a = {n: _bare(v) for n, v in self._chars.get(
                key, _ANIMAL_FIELDS).items()}
            more = {"counted": bool(a["_isMercenaryCountAble"]),
                    "special": bool(a["_isUnique"])
                    or not a["_isMercenaryCountAble"]
                    or not a["_mercenaryFireableType"],
                    "item": a["_convertItemInfo"] or 0
                    if ANIMALS[kind] in (FISH, INSECTS) else 0,
                    "top": max(0, (a["_grownLevel"] or 0) - 1)}
        rows = _bare(r["_characterLevelDataList"])
        rows = rows["v"] if isinstance(rows, dict) else rows
        levels = []
        for i, row in enumerate(rows):
            number, need = struct.unpack_from("<2I", _packed(row["m0"]))
            if number != i + 1:
                raise ValueError(f"the levels of {key} are out of order")
            health, = struct.unpack_from("<q", _packed(row["m4"][0]))
            levels.append((need, health))
        said = _bare(r["_characterName"]) or {}
        slots = self._slots.get(_bare(r["_equipInfo"]) or 0, ("_list",))
        return Kind(
            key, " ".join(self._names.get(said.get("index", 0), "").split()),
            kind, tuple(levels),
            {x["m0"]["m2"]: tuple(x["m0"]["m0"])
             for x in _bare(slots["_list"])} if slots else {},
            _bare(r["_characterTribeAndGenderString"]),
            self.catalog._strings.get(_bare(r["_uiPortraitPath"]), ""),
            dlc=not self._chars.base.has(key), **more)

    def read_animals(self) -> None:
        """Find the animals that can be added."""
        found: dict[int, list[int]] = {k: [] for k in ANIMALS}
        for table in filter(None, (self._chars.base, self._chars.dlc)):
            for key, r in _records(table, ("_mercenaryInfo",)):
                kind = _bare(r["_mercenaryInfo"])
                if kind in found and key not in found[kind] and (
                        ANIMALS[kind] != FARM or key in _LOOKS
                        or key in _FARM) and key not in _GROWS:
                    x = self.kind(key)
                    if not x.special and x.name and x.levels:
                        found[kind].append(key)
        self.animals = {k: tuple(v) for k, v in found.items()}

    def places(self, kind: int) -> dict[int, int]:
        """What makes more room for a kind: a game play variable, and how
        many places it gives."""
        r = self._limits.get(kind, ("_expandedSlotList",))
        out = {}
        for x in _bare(r["_expandedSlotList"]) if r else ():
            _zero, key, more = struct.unpack("<IIQ", _packed(x))
            out[key] = more
        return out

    def limit(self, kind: int) -> int:
        """How many of a kind the game lets the player have."""
        r = self._limits.get(kind, ("_defaultLimitHireCount",))
        return _bare(r["_defaultLimitHireCount"]) if r else 0

    def piece(self, key: int) -> Piece | None:
        """An item as gear, None when it isn't in the game's list."""
        if key not in self._pieces:
            try:
                r = self.catalog.item_fields(
                    key, _GEAR_FIELDS,
                    dlc=I.comes_with_dlc(self.catalog, key))
            except MakerError as e:
                logger.info("save mounts: gear %d not read: %s", key, e)
                r = None
            self._pieces[key] = r and Piece(
                key, r["_equipTypeInfo"],
                frozenset(b for p in r["_prefabDataList"]
                          for b in p.get("m4") or ()),
                _health(r), not r["_occupiedEquipSlotDataList"].get("flag"))
        return self._pieces[key]

    def read_gear(self) -> None:
        """Find the gear among what can be added. It takes a moment."""
        wanted = {k for x in self._kinds.values() if x is not None
                  for kinds in x.slots.values() for k in kinds}
        if wanted <= self.gear.keys():
            return
        found: dict[int, list[Piece]] = {k: [] for k in wanted}
        for key, offer in I.offers(self.catalog).items.items():
            if offer.stack == 1:
                go_on()
                p = self.piece(key)
                if p is not None and p.kind in found and p.single \
                        and key not in _ANYBODYS:
                    found[p.kind].append(p)
        self.gear = found

    def fits(self, kind: Kind, slot: int) -> list[Piece]:
        """The gear that can be added and goes in this slot."""
        return [p for k in kind.slots.get(slot, ()) for p in
                self.gear.get(k, ()) if not p.builds
                or kind.build in p.builds]


def _packed(x: Any) -> bytes:
    """A row of numbers of the same size, however the table gives it."""
    return x if isinstance(x, bytes) else struct.pack(f"<{len(x)}I", *x)


def _health(r: dict) -> int:
    """What a piece of gear that wasn't refined gives to the health."""
    rows = r["_enchantDataList"]
    rows = rows.get("value") if isinstance(rows, dict) else rows
    if not rows:
        return 0
    return sum(struct.unpack_from("<q", x, 4)[0]
               for x in rows[0]["m0"]["m1"]["m0"]
               if struct.unpack_from("<I", x)[0] == _HEALTH)


def load_mounts(catalog: Catalog | None,
                cancelled: Callable[[], bool] = lambda: False
                ) -> Book | None:
    """The mounts of the catalog's game; None when there is no game or its
    files don't hold them the way it is known. Raises
    :class:`LoadCancelled` soon after ``cancelled`` says so."""
    if catalog is None:
        return None
    try:
        return catalog._mounts_book
    except AttributeError:
        pass
    book = None
    try:
        with stoppable(cancelled):
            book = Book(catalog)
            for key in (*SOLD, *_GIVEN):
                go_on()
                book.kind(key)
            book.read_animals()
            book.read_gear()
    except LoadCancelled:
        raise
    except Exception as e:  # noqa: BLE001 - the rest of a save still works
        logger.warning("save mounts: not read: %s: %s", type(e).__name__, e)
        book = None
    catalog._mounts_book = book
    return book


# ── the save ───────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Mount:
    """A mount with the changes."""

    card: str
    kind: Kind
    title: str
    level: int
    #: what it has towards the next level
    exp: int
    #: how much health it has at most
    health: int
    #: slot -> the item it wears there
    gear: dict[int, int]
    new: bool = False
    #: the one of its kind that comes when it is called
    main: bool = False
    #: who calls it, 0 when it stays at home
    rider: int = 0
    changed: bool = False
    #: slot -> what is new there
    put_on: frozenset[int] = frozenset()

    @property
    def kind_name(self) -> str:
        return KINDS.get(self.kind.kind) or self.kind.group


@dataclass
class _Owned:
    at: tuple
    kind: Kind
    level: int
    exp: int
    name: str
    main: bool
    rider: int
    #: slot -> the item
    gear: dict[int, int] = field(default_factory=dict)


def ridden(body: F.Body) -> list[tuple[str, tuple, F.Obj]]:
    """What the companions wear: a card for it, its place in the body and the
    item. Whose number or slot can't be told apart is left out."""
    out = []
    for nth, b in enumerate(body.blocks):
        if b.type.name != BLOCK or LIST not in b.type.index:
            continue
        for i, m in enumerate(b.list(LIST)):
            if m.type.name != "MercenarySaveData":
                continue
            out += [(f"{RIDDEN}{m.int('_mercenaryNo')}/{x.int('_slotNo')}",
                     (nth, LIST, i, "_equipItemList", j), x)
                    for j, x in enumerate(m.list("_equipItemList"))
                    if x.type.name == "ItemSaveData"
                    and x.int("_slotNo") is not None]
    count = Counter(card for card, _at, _x in out)
    return [x for x in out if count[x[0]] == 1]


def played(body: F.Body, who: Collection[int]) -> dict[int, tuple]:
    """Where these characters, who are companions of Kliff's, have the list of
    what they wear. Who isn't with him yet, or is there in another way than
    known, is left out."""
    out: dict[int, tuple] = {}
    twice: set[int] = set()
    for nth, b in enumerate(body.blocks):
        if b.type.name != BLOCK or LIST not in b.type.index:
            continue
        for i, m in enumerate(b.list(LIST)):
            if m.type.name != "MercenarySaveData" \
                    or (key := m.int("_characterKey")) not in who:
                continue
            things = m.list("_equipItemList")
            slots = {x.int("_slotNo", 0) for x in things
                     if x.type.name == "ItemSaveData" and x.has("_itemKey")}
            if key in out or len(slots) != len(things):
                twice.add(key)
            out[key] = nth, LIST, i, "_equipItemList"
    return {k: path for k, path in out.items() if k not in twice}


def card_of(piece: str) -> tuple[str, int]:
    """The mount that a piece's card (:func:`ridden`) is of, and the slot."""
    number, _, slot = piece.removeprefix(RIDDEN).partition("/")
    return f"{CARD}{number}", int(slot)


class MountEdits:
    """The mounts of a save, and the changes to them, which are in
    ``edits``. ``off`` says whether a piece of theirs, by its card, is taken
    off."""

    def __init__(self, body: F.Body, book: Book,
                 edits: dict[tuple[str, str], int], dlc: DlcAccess,
                 gear_dlc: DlcAccess, off: Callable[[str], bool]):
        self.book, self._edits, self._off = book, edits, off
        self._dlc, self._gear_dlc = dlc, gear_dlc
        self._body = body
        self._owned: dict[str, _Owned] = {}
        #: how many the save has that can't be shown: the DLC's when it isn't
        #: installed, or not stored in the known way
        self.unknown = 0
        #: the same for the animals, by their group
        self.unknown_animals: Counter[str] = Counter()
        #: those: the kind and character, None when not known, whether it is
        #: the main one, and who calls it
        self._others: list[tuple[int | None, int | None, bool, int]] = []
        #: who can call a horse of their own
        self.riders = (_KLIFF,)
        #: why nothing can be added, or ""
        self.note = ""
        blocks = [(n, b) for n, b in enumerate(body.blocks)
                  if b.type.name == BLOCK and LIST in b.type.index]
        if len(blocks) != 1 or not _writes(body) or _now(body) is None:
            self.note = tr("save.mounts.save_unknown")
            return
        nth, clan = blocks[0]
        self.riders += tuple(played(body, [k for k in NAMES if k != _KLIFF]))
        numbers = [m.int("_mercenaryNo") for m in clan.list(LIST)]
        if None in numbers or numbers != sorted(set(numbers)):
            self.note = tr("save.mounts.save_unknown")
        for i, m in enumerate(clan.list(LIST)):
            self._read(nth, i, m, numbers.count(m.int("_mercenaryNo")))
        book.read_gear()

    def _read(self, nth: int, i: int, m: F.Obj, same: int) -> None:
        key = m.int("_characterKey")
        kind = self.book.kind(key) if key is not None else None
        level = m.raw("_levelData")
        if kind is None and key is not None and self.book.knows(key):
            return                          # people and pets are here too
        if kind is None or same != 1 or not isinstance(level, F.Obj) \
                or not kind.levels:
            if kind is not None and kind.kind in ANIMALS:
                self.unknown_animals[kind.group] += 1
            else:
                self.unknown += 1
            self._others.append((kind and kind.kind, key,
                                 bool(m.int("_isMainMercenary", 0)),
                                 m.int("_ownedCharacterKey", 0)))
            return
        now = level.int("_level", 1)
        name = m.raw("_mercenaryName")
        self._owned[f"{CARD}{m.int('_mercenaryNo')}"] = _Owned(
            (nth, LIST, i), kind, now, level.int("_exp", 0),
            name.decode("utf-8", "replace") if name else "",
            bool(m.int("_isMainMercenary", 0)),
            m.int("_ownedCharacterKey", 0),
            {x.int("_slotNo"): x.int("_itemKey")
             for x in m.list("_equipItemList")
             if x.type.name == "ItemSaveData"
             and x.int("_slotNo") is not None})

    # -- what there is --------------------------------------------------

    def mounts(self, group: str = MOUNTS) -> list[Mount]:
        """The player's mounts or animals of a group, with the changes, the
        new ones last."""
        return [self.mount(card) for card in (*self._owned, *self._new())
                if self._of(card).group == group]

    def _of(self, card: str) -> Kind:
        o = self._owned.get(card)
        return o.kind if o else self.book.kind(int(card.rpartition("/")[2]))

    def unknown_in(self, group: str) -> int:
        return self.unknown_animals[group] if group != MOUNTS \
            else self.unknown

    def _new(self, edits: Mapping | None = None) -> list[str]:
        return [card for card, name in (
            self._edits if edits is None else edits) if name == NEW
            and card.startswith(CARD)]

    def mount(self, card: str) -> Mount | None:
        """One of them with the changes, None when there is none."""
        return self._mount(card, self._edits)

    def _mount(self, card: str, edits: Mapping[tuple[str, str], int]
               ) -> Mount | None:
        o = self._owned.get(card)
        new = o is None and (card, NEW) in edits
        if o is None and not new:
            return None
        kind = self._of(card)
        level = edits.get((card, LEVEL), o.level if o else 1)
        gear, put_on = self._gear(card, edits)
        same = o is not None and level == o.level
        health = self._health(kind, level, gear)
        title = self.title(kind)
        if o and o.name:
            title = f"{o.name} ({title})"
        rider = self._riders(edits)[card]
        moved = o is not None and rider != o.rider
        return Mount(
            card, kind, title, level,
            o.exp if same else self._exp(o, level) if o else 0, health,
            gear, new, o.main if o and not moved else rider == _KLIFF, rider,
            new or not same or moved or bool(put_on) or gear.keys() != (
                o.gear.keys() if o else set()), frozenset(put_on))

    def _health(self, kind: Kind, level: int, gear: Mapping[int, int]
                ) -> int:
        """How much it has at most."""
        return (kind.levels[min(level, len(kind.levels)) - 1][1] + sum(
            p.health for k in gear.values()
            if (p := self.book.piece(k)))) // 1000

    @staticmethod
    def _exp(o: _Owned, level: int) -> int:
        """What it keeps of its experience at another level: less than the
        next one takes, and nothing at the highest."""
        need = o.kind.levels[level - 1][0]
        return 0 if level >= len(o.kind.levels) else max(
            0, min(o.exp, need - 1))

    def _gear(self, card: str, edits: Mapping[tuple[str, str], int]
              ) -> tuple[dict[int, int], set[int]]:
        """What it wears with the changes, and the slots with a new piece."""
        o = self._owned.get(card)
        number = card.removeprefix(CARD)
        gear = {s: k for s, k in (o.gear if o else {}).items()
                if not self._off(f"{RIDDEN}{number}/{s}")}
        new = {int(name.removeprefix(GEAR)): key
               for (c, name), key in edits.items()
               if c == card and name.startswith(GEAR)}
        return dict(sorted((gear | new).items())), set(new)

    def title(self, kind: Kind) -> str:
        """Its name. The horses of one breed look different and have the same
        name, so those that can be added are numbered."""
        name = kind.name or tr("save.mounts.no_name", n=kind.key)
        among = SOLD if kind.key in SOLD else self.book.animals.get(
            kind.kind, ())
        same = [k for k in among if (x := self.book.kind(k))
                and x.name == kind.name] if kind.key in among else []
        return tr("save.mounts.numbered", name=name,
                  n=same.index(kind.key) + 1) if len(same) > 1 else name

    def fits(self, card: str, slot: int) -> dict[int, str]:
        """The gear for this slot: "" when it can be put on, else why not."""
        got = self.book.fits(self.mount(card).kind, slot)
        known = I.offers(self.book.catalog).items
        return {p.key: self._gear_dlc.why if known[p.key].dlc else ""
                for p in got}

    # -- new ones -------------------------------------------------------

    def offers(self, group: str = MOUNTS) -> dict[int, str]:
        """The mounts or animals that can be added: "" when it can be, else
        why not."""
        if group != MOUNTS:
            return self._animals(group)
        out = {}
        have = {o.kind.key for o in self._owned.values()} | {
            int(c.rpartition("/")[2]) for c in self._new()} | {
            key for _kind, key, *_ in self._others}
        count = Counter([m.kind.kind for m in self.mounts()] + [
            kind for kind, *_ in self._others])
        for key in (*SOLD, *_GIVEN):
            kind = self.book.kind(key)
            if kind is None or kind.dlc:
                continue
            limit = self.book.limit(kind.kind)
            out[key] = self.note or (
                tr("save.mounts.have_it") if key in have else
                tr("save.mounts.too_many", most=limit)
                if count[kind.kind] >= limit else "")
        return out

    def _animals(self, group: str) -> dict[int, str]:
        kind = next(k for k, g in ANIMALS.items() if g == group)
        have = {self._of(c).key for c in (*self._owned, *self._new())}
        room = self.room(group)
        why = self.note or self._no_home(group) or (
            tr("save.animals.no_room", most=room[1]) if room[0] >= room[1]
            else "")
        out = {}
        for key in self.book.animals.get(kind, ()):
            first = _FIRST.get(key)
            out[key] = self.note or (
                self._dlc.why if self.book.kind(key).dlc else "") or (
                tr("save.mounts.have_it")
                if group == PETS and key in have else
                tr("save.animals.quest_first") if first is not None
                and not self._finished(first) else why)
        return out

    def _no_home(self, group: str) -> str:
        """Why the camp has nowhere to keep them, or ""."""
        any_of, why = _HOMES.get(group, ((), ""))
        return tr(why) if any_of and not levels_on(self._body, any_of) else ""

    def _finished(self, step: int) -> bool:
        return any(x.int("_state") == _FINISHED for x in _rows_of(
            self._body, "MissionStateData") if x.int("_key") == step)

    def room(self, group: str) -> tuple[int, int]:
        """How many places are taken with the changes, and how many there
        are."""
        kind = next(k for k, g in ANIMALS.items() if g == group)
        more = self.book.places(kind)
        most = self.book.limit(kind) + sum(
            more[k] for k in levels_on(self._body, more) or ())
        if group == PETS and (PLACES, NEW) in self._edits:
            most += self.lost_places()
        if group == FARM:
            most += sum(x.int("_expandedFarmSlotCount", 0)
                        for x in self._body.blocks if x.type.name == BLOCK
                        and "_expandedFarmSlotCount" in x.type.index)
        return sum(m.kind.counted for m in self.mounts(group)) \
            + self.unknown_animals[group], most

    def lost_keys(self) -> tuple[int, ...]:
        """What the finished challenges for pets should have turned on, and
        the save doesn't have."""
        on = levels_on(self._body, _PLACES)
        if on is None:
            return ()
        rows = {x.int("_gamePlayVariableKey") for x in _rows_of(
            self._body, "GamePlayVariableElementSaveData")}
        return tuple(k for k, step in _PLACES.items()
                     if k not in rows and self._finished(step)) \
            if rows else ()

    def lost_places(self) -> int:
        """How many more places for pets that is."""
        more = self.book.places(next(k for k, g in ANIMALS.items()
                                     if g == PETS))
        return sum(more.get(k, 0) for k in self.lost_keys())

    def why_not_add(self, key: int) -> str:
        kind = self.book.kind(key)
        return self.offers(kind.group if kind else MOUNTS).get(
            key, tr("save.mounts.not_offered"))

    def new_card(self, key: int) -> str:
        """The card of one that is added now. There can be several of an
        animal; the key always comes last."""
        out, n = f"{_NEW_CARD}{key}", 1
        while (out, NEW) in self._edits:
            n += 1
            out = f"{_NEW_CARD}{n}/{key}"
        return out

    def _first(self, card: str, edits: Mapping[tuple[str, str], int]
               ) -> bool:
        """Whether a new one is the only one of its kind: the game calls
        that one then."""
        def kind(c: str) -> int:
            return self.book.kind(int(c.rpartition("/")[2])).kind
        mine = kind(card)
        return not any(o.kind.kind == mine for o in self._owned.values()) \
            and not any(k == mine or k is None and main
                        for k, _key, main, _who in self._others) \
            and next(c for c in self._new(edits) if kind(c) == mine) == card

    # -- who calls them -------------------------------------------------

    def _kind_of(self, card: str) -> int:
        return self._of(card).kind

    def _riders(self, edits: Mapping[tuple[str, str], int]
                ) -> dict[str, int]:
        """Who calls each of them, 0 for nobody."""
        out = {c: o.rider for c, o in self._owned.items()} | {
            c: _KLIFF if self._of(c).group == MOUNTS
            and self._first(c, edits) else 0 for c in self._new(edits)}
        for (card, name), who in edits.items():
            if name == RIDER and card in out:
                kind = self._kind_of(card)
                for c in out:
                    if out[c] == who and self._kind_of(c) == kind:
                        out[c] = 0
                out[card] = who
        return out

    def called_by(self, card: str, who: int) -> str:
        """The one of the kind of ``card`` that this character calls now."""
        kind = self._kind_of(card)
        return next((c for c, w in self._riders(self._edits).items()
                     if w == who and self._kind_of(c) == kind), "")

    def callers(self, card: str) -> tuple[int, ...]:
        """Who can have a mount come when it is called."""
        if self._of(card).group != MOUNTS:
            return ()
        return self.riders if self._kind_of(card) in OWN else (_KLIFF,)

    def why_not_call(self, card: str, who: int) -> str:
        """Why a mount can't become the one that this character calls, or
        ""."""
        now, kind = self.mount(card).rider, self._kind_of(card)
        if now == who:
            return ""
        if who not in self.callers(card) or now not in (0, *self.riders) \
                or any(k in (None, kind) and (w == who or main)
                       for k, _key, main, w in self._others):
            return tr("save.mounts.other_called")
        if now and not self.called_by(card, who):
            return tr("save.mounts.no_swap", who=NAMES[now])
        return ""

    def set_rider(self, card: str, who: int) -> None:
        """Have a mount come when this character calls. When it is somebody
        else's already, the two swap. ``why_not_call`` says why not."""
        now, had = self.mount(card).rider, self.called_by(card, who)
        if now == who:
            return
        want = self._riders(self._edits)
        if had:
            want[had] = now
        want[card] = who
        self.forget_riders(card)
        as_it_was = self._riders(self._edits)
        for c, w in want.items():
            if w and w != as_it_was[c] and self._kind_of(c) \
                    == self._kind_of(card):
                self._edits[c, RIDER] = w

    def take_back_rider(self, card: str) -> None:
        """Take back who calls this one, with all that was swapped for it.
        What has nothing to do with it stays."""
        kind, now = self._kind_of(card), self._riders(self._edits)
        was = self._riders({k: v for k, v in self._edits.items()
                            if k[1] != RIDER})
        moved = {c: {was[c], w} - {0} for c, w in now.items()
                 if w != was[c] and self._kind_of(c) == kind}
        with_it, who = {card}, set(moved.get(card, ()))
        while more := {c for c, of in moved.items()
                       if c not in with_it and of & who}:
            with_it |= more
            who.update(*(moved[c] for c in more))
        for c in with_it:
            self._edits.pop((c, RIDER), None)

    def forget_riders(self, card: str) -> None:
        """Take back who calls the mounts of this one's kind."""
        kind = self._kind_of(card)
        for k in [k for k in self._edits if k[1] == RIDER
                  and k[0].startswith(CARD) and self._kind_of(k[0]) == kind]:
            del self._edits[k]

    # -- changing -------------------------------------------------------

    def add(self, key: int) -> str:
        """Add a mount; gives its card. ``why_not_add`` says why not."""
        card = self.new_card(key)
        self._edits[card, NEW] = 1
        return card

    def set_level(self, card: str, level: int) -> None:
        """``level`` is one that it can have."""
        m = self.mount(card)
        if not 1 <= level <= m.kind.most:
            raise ValueError("no such level")
        if level == (self._owned[card].level if not m.new else 1):
            self._edits.pop((card, LEVEL), None)
        else:
            self._edits[card, LEVEL] = level

    def low(self, why_not: Callable[[str], str], group: str = MOUNTS
            ) -> list[Mount]:
        """The mounts below their highest level that may be changed;
        ``why_not`` says for a card why it may not."""
        return [m for m in self.mounts(group) if m.level < m.kind.most
                and not why_not(m.card)]

    def all_levels(self, why_not: Callable[[str], str] = lambda _c: "",
                   group: str = MOUNTS) -> int:
        """Give them all their highest level; says how many it changed."""
        low = self.low(why_not, group)
        for m in low:
            self.set_level(m.card, m.kind.most)
        return len(low)

    def change_text(self, card: str, name: str) -> str:
        """A change as a sentence."""
        m = self.mount(card)
        if name == NEW:
            return tr(_ADDED[m.kind.group], mount=m.title)
        if name == LEVEL:
            was = self._owned[card].level if not m.new else 1
            return tr("save.mounts.change_level", mount=m.title, before=was,
                      after=m.level)
        if name == RIDER:
            return tr("save.mounts.change_caller", mount=m.title,
                      who=NAMES[m.rider]) if m.kind.kind in OWN \
                else tr("save.mounts.change_called", mount=m.title)
        return tr("save.mounts.change_gear", mount=m.title,
                  item=self.book.catalog.item_title(self._edits[card, name]))

    def uses_dlc(self) -> bool:
        """Whether a change is on a mount of the DLC's."""
        return any(c.startswith(CARD) and (m := self.mount(c)) is not None
                   and m.kind.dlc for c, _name in self._edits)

    def uses_dlc_gear(self) -> bool:
        """Whether something new that a mount wears is the DLC's."""
        return any(c.startswith(CARD) and name.startswith(GEAR)
                   and I.needs_dlc(self.book.catalog, key)
                   for (c, name), key in self._edits.items())

    @property
    def new_numbers(self) -> int:
        """How many numbers the changes take when the save is written."""
        return sum(c.startswith(CARD) and (name == NEW
                                           or name.startswith(GEAR))
                   for c, name in self._edits)

    # -- writing --------------------------------------------------------

    def write(self, body: F.Body, edits: Mapping[tuple[str, str], int],
              wanted: dict[tuple, tuple], *, counter: int, when: int
              ) -> None:
        """Put the changes in ``body``, which has lost what was taken off,
        and the differences they make in ``wanted``."""
        numbers = I.free_numbers(I.used_numbers(body), counter)
        changed = {c for c, _name in edits}
        riders = self._riders(edits)
        changed |= {c for c, o in self._owned.items() if riders[c] != o.rider}
        for card, o in self._owned.items():
            if card in changed or self._gear(card, edits)[0] != o.gear:
                self._write_owned(body, card, edits, numbers, when, wanted)
        made = []
        for card in self._new(edits):
            x = self._make(body, card, edits, next(numbers))
            self._put_on(body, x, card, edits, numbers, when)
            made.append(x)
        put_among(body, made, wanted)

    def _write_owned(self, body: F.Body, card: str,
                     edits: Mapping[tuple[str, str], int],
                     numbers: Iterator[int], when: int,
                     wanted: dict[tuple, tuple]) -> None:
        at = self._owned[card].at
        m, was = (b.blocks[at[0]].list(LIST)[at[2]] for b in (
            body, self._body))

        def put(x: F.Obj, name: str, value: int | None, path: tuple) -> None:
            old = x.raw(name)
            new = None if value is None else x.bytes_for(name, value)
            x.values[x.type.index[name]] = new
            if new != old:
                wanted[(*path, name)] = old, new
        if (level := edits.get((card, LEVEL))) is not None:
            for name, value in (
                    ("_level", level if level > 1 else None),
                    ("_exp", self._exp(self._owned[card], level) or None)):
                put(m.raw("_levelData"), name, value, (*at, "_levelData"))
        who = self._riders(edits)[card]
        if who != self._owned[card].rider:
            put(m, "_ownedCharacterKey", who or None, at)
            put(m, "_isMainMercenary", 1 if who == _KLIFF else None, at)
            if m.has("_lastSummoned"):
                # only one that somebody calls is out in the world
                put(m, "_lastSummoned", None, at)
        name = "_equipItemList"
        had, path = was.raw(name), (*at, name)
        fresh = {id(x) for x in self._put_on(
            body, m, card, edits, numbers, when)}
        has = m.raw(name)
        if had is None:
            if has is not None:
                wanted[path] = None, has
        elif had.items and not has.items:
            # no mount in a save has a list with nothing in it
            for k in [k for k in wanted if k[:len(path)] == path]:
                del wanted[k]
            m.values[m.type.index[name]] = None
            wanted[path] = had, None
        else:
            wanted |= {(*path, i, F.NEW): (None, x)
                       for i, x in enumerate(has.items) if id(x) in fresh}
        o, new = self._owned[card], self._mount(card, edits).health
        old = self._health(o.kind, o.level, o.gear)
        if m.has("_currentHp") and new != old:
            # as much is missing as before
            hp = m.int("_currentHp")
            put(m, "_currentHp",
                max(1, min(hp + new - old, max(new, hp))), at)

    def _put_on(self, body: F.Body, m: F.Obj, card: str,
                edits: Mapping[tuple[str, str], int], numbers: Iterator[int],
                when: int) -> list[F.Obj]:
        """Give a mount its new gear, in the order of the slots."""
        known = I.offers(self.book.catalog).items
        fresh = []
        for slot in sorted(self._gear(card, edits)[1]):
            offer = known[edits[card, f"{GEAR}{slot}"]]
            x = I.new_item(body.types, offer, number=next(numbers), slot=slot,
                           count=1, level=offer.level, when=when)
            x.values[x.type.index["_isNewMark"]] = None
            if m.raw("_equipItemList") is None:
                m.values[m.type.index["_equipItemList"]] = F.ObjList([])
            items = m.raw("_equipItemList").items
            if any(y.int("_slotNo") == slot for y in items):
                raise F.UnknownSave("a mount wears something there")
            items.append(x)
            items.sort(key=lambda y: y.int("_slotNo", 0))
            fresh.append(x)
        return fresh

    def _make(self, body: F.Body, card: str,
              edits: Mapping[tuple[str, str], int], number: int) -> F.Obj:
        """A mount as the game writes one that was never called."""
        key = int(card.rpartition("/")[2])
        x = companion(body, key, number, edits.get((card, LEVEL), 1),
                      self._riders(edits)[card])
        if self._of(card).group == FARM and key in _LOOKS:
            nude, rest, dye = _LOOKS[key]
            for name, value in (
                    ("_nudeAppearanceIndexKey", nude << 32 | key),
                    ("_customizationAppearanceIndexKey", rest << 32 | key),
                    ("_armorDyeAppearanceIndexKey", dye)):
                f = x.type.fields[x.type.index[name]] \
                    if name in x.type.index else None
                if f is None or (f.type, f.kind, f.size) != _LOOK_FIELDS[name]:
                    raise F.UnknownSave("the looks aren't stored as known")
                x.values[x.type.index[name]] = x.bytes_for(name, value)
        return x

    def came_out(self, done: MountEdits,
                 edits: Mapping[tuple[str, str], int]) -> bool:
        """Whether the written save, read again, has these mounts."""
        def told(m: Mount) -> tuple:
            return (m.kind.key, m.level, m.exp, m.health, m.main, m.rider,
                    m.gear)
        mine = [told(self._mount(c, edits)) for c in (
            *self._owned, *self._new(edits))]
        have = [told(done.mount(c)) for c in done._owned]
        return all(have.count(x) == mine.count(x) for x in (*mine, *have))


_ADDED = {MOUNTS: "save.mounts.change_added", PETS: "save.animals.added_pet",
          FARM: "save.animals.added_farm", FISH: "save.animals.added_fish",
          INSECTS: "save.animals.added_insect"}
#: what a step of a quest that is done has as its state
_FINISHED = 5
_LOOK_FIELDS = {
    "_nudeAppearanceIndexKey": ("CharacterAppearanceIndexKey", 0, 8),
    "_customizationAppearanceIndexKey": ("CharacterAppearanceIndexKey", 0, 8),
    "_armorDyeAppearanceIndexKey": ("uint8", 0, 1)}
_MOUNT, _LEVELS, _COUNTS = (
    "MercenarySaveData", "ExperienceLevelSaveData", "FriendlyDailyCountSaveData")
#: what the level of a new one has that is empty
_DAILY = ("_gimmickEventDailyCountData", "_actionFrameEventDailyCountData",
          "_talkEventDailyCountData", "_shareKnowledgeRewardDailyCountData",
          "_presentDailyCountData")
#: field -> its type, kind and size, as this module writes it
_WRITTEN = {
    _MOUNT: {
        "_characterKey": ("CharacterKey", 0, 4),
        "_mercenaryNo": ("MercenaryNo", 0, 8),
        "_ownedCharacterKey": ("CharacterKey", 0, 4),
        "_levelData": ("ReflectObject", 4, 8),
        "_lastPaidTime": ("uint64", 0, 8),
        "_lastBreedingTime": ("uint64", 0, 8),
        "_isMainMercenary": ("bool", 0, 1),
        "_isInitialize": ("bool", 0, 1),
        "_equipItemList": ("ReflectObject", 6, 0),
        "_currentHp": ("TStat", 0, 8)},
    _LEVELS: {"_level": ("TLevel", 0, 4), "_exp": ("TExperience", 0, 8),
              _DAILY[0]: ("ReflectObject", 4, 8)},
    _COUNTS: {}}


def companion(body: F.Body, key: int, number: int, level: int = 1,
              who: int = 0) -> F.Obj:
    """A new companion as the game writes one. ``who`` calls it, 0 for
    nobody."""
    of = {t.name: t for t in body.types}

    def empty(name: str) -> F.Obj:
        return F.Obj(of[name], [None] * len(of[name].fields))
    levels = empty(_LEVELS)
    for name in _DAILY:
        if name in levels.type.index:
            levels.values[levels.type.index[name]] = empty(_COUNTS)
    if level > 1:
        levels.values[levels.type.index["_level"]] = levels.bytes_for(
            "_level", level)
    x, now = empty(_MOUNT), _now(body)
    for name, value in {
            "_characterKey": key, "_mercenaryNo": number,
            "_ownedCharacterKey": who or None,
            "_lastPaidTime": now, "_lastBreedingTime": now,
            "_isMainMercenary": 1 if who == _KLIFF else None,
            "_isInitialize": 1}.items():
        if value is not None:
            x.values[x.type.index[name]] = x.bytes_for(name, value)
    x.values[x.type.index["_levelData"]] = levels
    return x


def put_among(body: F.Body, made: Collection[F.Obj],
              wanted: dict[tuple, tuple]) -> None:
    """Put new companions where the game keeps them, in the order of their
    numbers, and the differences in ``wanted``, which may have some
    already."""
    if not made:
        return
    nth, clan = next((i, b.list(LIST)) for i, b in enumerate(body.blocks)
                     if b.type.name == BLOCK)
    there = [k for k in wanted if len(k) == 4 and k[:2] == (nth, LIST)
             and k[3] == F.NEW]
    fresh = {id(x) for x in (*made, *(wanted.pop(k)[1] for k in there))}
    clan += made
    clan.sort(key=lambda m: m.int("_mercenaryNo"))
    wanted |= {(nth, LIST, i, F.NEW): (None, x)
               for i, x in enumerate(clan) if id(x) in fresh}


def writes(body: F.Body) -> bool:
    """Whether companions can be added to this save."""
    numbers = [x.int("_mercenaryNo") for b in body.blocks
               if b.type.name == BLOCK and LIST in b.type.index
               for x in b.list(LIST)]
    return sum(b.type.name == BLOCK for b in body.blocks) == 1 \
        and _writes(body) and _now(body) is not None \
        and None not in numbers and numbers == sorted(set(numbers))


def _rows_of(body: F.Body, name: str) -> Iterator[F.Obj]:
    """Everything of a type that a block of the save has in a list."""
    for b in body.blocks:
        for f in b.type.fields:
            if isinstance(got := b.raw(f.name), F.ObjList):
                yield from (x for x in got.items if x.type.name == name)


def _writes(body: F.Body) -> bool:
    """Whether the save stores mounts in the known way."""
    has = {t.name: {f.name: (f.type, f.kind, f.size) for f in t.fields}
           for t in body.types}
    return I.knows(body.types) and all(
        name in has and all(has[name].get(f) == want
                            for f, want in fields.items())
        for name, fields in _WRITTEN.items())


def _now(body: F.Body) -> int | None:
    """The game's own clock when the save was made, None when it can't be
    told."""
    got = [x.int("_fieldTimeRaw") for b in body.blocks
           if b.type.name == "TransformSaveData" for x in b.walk()
           if "_fieldTimeRaw" in x.type.index]
    return got[0] if len(got) == 1 else None
