"""The save editor's rules: which saves there are, what in them may be
changed and to what, the list of changes, and writing them safely.

Qt-free; ``save_file`` reads and writes the files themselves. Every
function but :func:`find_slots`, :func:`game_running` and the
:class:`OpenSave` methods can take a few seconds: call it from a worker.

What goes wrong is raised as :class:`SaveProblem`, whose text is for the
user and never holds a path: a save sits in folders named after the user
and the account, so nothing here logs or shows a path or an
``OSError``'s own text.

Of the character's things only the bag and the camp's Private Storage
(``save_storage``) are changed: the money, the count of ordinary items, the
refine level of gear, and new items put in one of them (``save_items`` says
which, and builds them). A thing can also move from the bag to the storage,
where it keeps all it has but the number of its slot. That happens by itself
when the bag is too full for the rewards of what is completed. The storage
gets its 1,000 slots with the full-size camp (``save_camp``), and the bag any
size up to what the game gives: 240 slots, or 1,000 while the mod for that is
on (``save_bag``). The camp's
resources are in a list of their own (``save_supplies``). The character can
be put in the camp (``save_place``), wherever that is by then. The skills
(``skill_tree``), the world map (``save_map``), the people (``save_people``)
and the Journal (``save_journal``) have rules of their own. An item is only
ever looked for inside these two, as shops keep old copies of what they bought
under the same number. The running game takes an edited save: changed money,
added items and opened Abyss Nexuses were seen in it. Free skills, names,
Trust and the Journal weren't tried there yet, nor was anything that moved to
the storage, nor the full-size camp, nor the camp's resources, nor a bag with
another size, nor a character that was put in the camp.
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import logging
import os
import re
import secrets
import shutil
import struct
import threading
import time
from collections import Counter
from collections.abc import (
    Callable,
    Collection,
    Iterable,
    Iterator,
    Mapping,
)
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from datetime import datetime
from functools import cached_property
from itertools import islice
from pathlib import Path
from typing import Any

from cdse.engine import camp_plan as CP
from cdse.engine import camp_scene as CS
from cdse.engine import dlc_gate
from cdse.engine import journal_tables as J
from cdse.engine import map_tables as W
from cdse.engine import people_tables as PT
from cdse.engine import quest_edits as QE
from cdse.engine import quest_finish as Q
from cdse.engine import save_alerts as A
from cdse.engine import save_bag as B
from cdse.engine import save_buildings as BD
from cdse.engine import save_builds as V
from cdse.engine import save_camp as C
from cdse.engine import save_comrades as CR
from cdse.engine import save_dyes as Y
from cdse.engine import save_file as F
from cdse.engine import save_fishing as FI
from cdse.engine import save_gear as G
from cdse.engine import save_houses as HO
from cdse.engine import save_items as I
from cdse.engine import save_journal as N
from cdse.engine import save_look as K
from cdse.engine import save_map as M
from cdse.engine import save_mounts as H
from cdse.engine import save_people as P
from cdse.engine import save_place as L
from cdse.engine import save_plot as PL
from cdse.engine import save_sockets as X
from cdse.engine import save_storage as R
from cdse.engine import save_supplies as U
from cdse.engine import save_time as TM
from cdse.engine import skill_tree as T
from cdse.engine.game_data import (
    ITEMS,
    BadValue,
    Card,
    Catalog,
    LoadCancelled,
    MakerError,
    Setting,
    check_value,
    parse_text,
)
from cdse.engine.save_items import BAG, in_a_row
from cdse.engine.save_storage import STORAGE
from cdse.i18n import tr, trn
from cdse.platform import IS_MACOS, IS_WINDOWS, app_data_dir

logger = logging.getLogger(__name__)

__all__ = ["AddPlan", "Backup", "BadValue", "Change", "GameRunning",
           "OpenSave", "SaveChanged", "SaveProblem", "SavedItem", "Slot",
           "Summary", "default_save_folder", "find_slots", "game_running",
           "list_backups", "money_text", "open_save", "restore", "save",
           "summary"]

SAVE, LOBBY = "save.save", "lobby.save"

#: ItemKey of the money; 100 Copper are 1 Silver
COPPER = 1
#: The most Copper a save is given: 100,000 Silver. The game's table says
#: 100,000 for a stack of it, but also that this isn't a hard limit
#: (``_applyMaxStackCap`` is 0), and played saves hold several times that.
#: No limit of the game's own is known. This is well above what those saves
#: hold, and small enough for every kind of number: a count takes 64 bits in
#: the save, and up to 2**24 even a small float is exact.
MOST_COPPER = 10_000_000

MONEY, COUNT, REFINE = "money", "count", "refine"
#: the change of what is in the sockets of something: its value is what each
#: open one has, 0 for nothing
SOCKETS = "sockets"
#: the change of how something is dyed: its value is the colour of each part
DYES = "dyes"
#: the changes that an item is new, and that it moves to the storage
ADDED, MOVED = "added", "moved"
REMOVED, PUT_ON, TAKEN_OFF = "removed", "put on", "taken off"
#: a place like BAG and STORAGE, for what is put on
WORN = 0
#: the inventories whose things can't be changed, only taken out or put on
_SHOWN = K.SPECIAL_GOODS, K.KEY_ITEMS
#: the Journal's changes that have nothing to do with things
_KNOWS = N.KNOW, N.MANY
#: the change that things move there for the rewards of what is completed
ROOM = "room"
#: the change that the storage gets all its slots, or no more
_CAMP = C.CARD, C.FULL
#: the change that the character is put in the camp
_GO = L.CARD, L.GO
#: the change of the time of day
_TIME = TM.CARD, TM.HOUR
#: that the house at the camp moves to where the camp is
_HOUSE = PL.CARD, PL.MOVE
#: the change of the bag's size
#: the cards of what the character and what the mounts wear
ON_SOMEBODY = "worn/", H.RIDDEN
_SIZE = B.CARD, B.SLOTS
#: "everything was seen": no thing has the "!" of a new one any more
SEEN = "seen"
_ALL_SEEN = SEEN, SEEN
#: that the character is put in the camp, by which one it is
_MOVED_TO = {L.HILL.name: "save.save.change_place_hill",
             L.CITY.name: "save.save.change_place_city"}
_NOT_KEPT = "save.save.move_not_kept"


class SaveProblem(Exception):
    """Something that can't be done, said so a user understands it."""


class GameRunning(SaveProblem):
    """The game is open."""


class SaveChanged(SaveProblem):
    """The file isn't the one that was opened any more: open it again."""


# ── the saves on this computer ─────────────────────────────────────────


@dataclass(frozen=True)
class Slot:
    """One save slot. ``folder`` holds the account's number: don't show or
    log it."""

    #: "Slot 0", with the account's place in the list when there are more
    label: str
    folder: Path = field(repr=False)
    #: the save is gone, but the app has backups of it
    gone: bool = False


@dataclass(frozen=True)
class Summary:
    """What the list shows of a slot."""

    slot: Slot
    #: the name the player gave it, or ""
    name: str = ""
    #: when the game saved it, in local time
    saved: datetime | None = None
    #: in Copper; None when it couldn't be read
    money: int | None = None
    #: why it can't be opened, or ""
    problem: str = ""


def default_save_folder() -> Path | None:
    """Where the game keeps its saves, None when that isn't found out.

    The macOS place comes from the game's own macOS program (it adds
    ``/Pearl Abyss`` and then ``CD/save`` to the user's Application Support
    folder). The part below that is how a player's saves from a Mac lie."""
    if IS_WINDOWS:
        base = os.environ.get("LOCALAPPDATA")
        root = Path(base) if base else Path.home() / "AppData" / "Local"
    elif IS_MACOS:
        root = Path.home() / "Library" / "Application Support"
    else:
        from cdse.storage.game_finder import linux_save_folder
        return linux_save_folder()
    return root / "Pearl Abyss" / "CD" / "save"


_SLOT = re.compile(r"slot(\d{1,6})", re.IGNORECASE)


def _folders(folder: Path) -> list[Path]:
    try:
        return sorted(p for p in folder.iterdir() if p.is_dir())
    except OSError:
        return []


def _slots_in(folder: Path) -> list[tuple[int, Path]]:
    return sorted((int(m[1]), p) for p in _folders(folder)
                  if (m := _SLOT.fullmatch(p.name)))


def find_slots(folder: Path | str | None = None) -> list[Slot]:
    """The slots in ``folder`` (by default the game's own place). It may
    be a slot, the folder of an account, the ``save`` folder or one of the
    two above that. Saves that are gone but were backed up are there too."""
    top = Path(folder) if folder is not None else default_save_folder()
    if top is None \
            or top.resolve().is_relative_to(backups_folder().resolve()):
        return []
    m = _SLOT.fullmatch(top.name)
    if m or (top / SAVE).is_file():
        return [Slot(tr("save.save.slot", n=int(m[1])) if m
                     else tr("save.save.slot_chosen"), top)]
    for root in (top, top / "save", top / "CD" / "save",
                 top / "Pearl Abyss" / "CD" / "save"):
        groups = {f.resolve(): g for f in (root, *_folders(root))
                  if (g := _slots_in(f))}
        if groups:
            break
    here = {_backups_of(Slot("", p)) for g in groups.values() for _n, p in g}
    out = []
    gone = set()
    for place in _backed_up(top.resolve(), here):
        gone.add(place)
        if m := _SLOT.fullmatch(place.name):
            groups.setdefault(place.parent, []).append((int(m[1]), place))
        else:
            out.append(Slot(tr("save.save.slot_chosen"), place, gone=True))
    for i, (_f, g) in enumerate(sorted(groups.items()), 1):
        out += [Slot(tr("save.save.slot_of_account", account=i, n=n)
                     if len(groups) > 1 else tr("save.save.slot", n=n),
                     p, gone=p in gone)
                for n, p in sorted(g)]
    return out


# ── reading ────────────────────────────────────────────────────────────


def _tries() -> Iterator[bool]:
    """A few goes at something a virus scanner or Steam may be holding up
    for a moment; True on the last."""
    for i in range(4):
        if i:
            time.sleep(0.1 * i)
        yield i == 3


def _why(e: OSError) -> str:
    """An error for the log: its own text would hold the path."""
    return f"{type(e).__name__} {e.errno}"


def _read(path: Path) -> bytes:
    for last in _tries():
        try:
            if path.stat().st_size > F.HEADER_SIZE + F.MAX_BODY:
                raise SaveProblem(tr("save.save.file_too_big",
                                     file=path.name))
            return path.read_bytes()
        except FileNotFoundError:
            raise SaveProblem(tr("save.save.file_missing")) from None
        except OSError as e:
            if last:
                logger.info("save editor: %s not read: %s", path.name,
                            _why(e))
    raise SaveProblem(tr("save.save.file_in_use"))


@contextlib.contextmanager
def _plainly(what: str) -> Iterator[None]:
    """Say what's wrong with a file in plain words."""
    try:
        yield
    except (F.UnknownSave, TypeError, AttributeError) as e:
        # the last two: a field held something else than it is read as
        logger.info("save editor: %s not understood: %s", what, e)
        raise SaveProblem(tr("save.save.save_unknown")) from None
    except (ValueError, LookupError, struct.error, RecursionError,
            MemoryError) as e:
        logger.info("save editor: %s not read: %s: %s", what,
                    type(e).__name__, e)
        raise SaveProblem(tr("save.save.save_damaged")) from None


def _only_block(body: bytes, name: str) -> F.Obj:
    got = F.read_blocks(body, {name})
    if len(got) != 1:
        raise F.UnknownSave(f"{len(got)} blocks named {name}")
    _check_type(got[0].type)
    return got[0]


def _bag(inventory: F.Obj) -> tuple[int, F.Obj]:
    """The character's bag and its place in the list, which varies."""
    bags = inventory.list("_inventorylist")
    for b in bags:
        _check_type(b.type)
    got = [(i, b) for i, b in enumerate(bags)
           if b.int("_inventoryKey") == BAG]
    if len(got) != 1:
        raise F.UnknownSave(f"{len(got)} character bags")
    for t in {id(x.type): x.type for x in got[0][1].list("_itemList")
              if x.type.name == "ItemSaveData"}.values():
        _check_type(t)
    return got[0]


def _coppers(bag: F.Obj) -> list[tuple[int, F.Obj]]:
    return [(i, x) for i, x in enumerate(bag.list("_itemList"))
            if x.type.name == "ItemSaveData"
            and x.int("_itemKey") == COPPER]


@dataclass(frozen=True)
class _About:
    """What lobby.save says of a save."""

    #: the player's name for it, or ""
    name: str = ""
    saved: datetime | None = None
    #: ``saved`` as the game stores it, 0 when it isn't there
    when: int = 0
    #: how far the game's count of item numbers has come, 0 when it isn't
    #: known
    counter: int = 0
    #: the DLCs the game wrote the save with
    dlcs: frozenset[int] = frozenset()


def _lobby_facts(body: bytes) -> _About:
    lobby = _only_block(body, "LobbySaveData")
    counter = lobby.int("_generateNo", 0) if any(
        (f.name, f.type, f.kind, f.size) == ("_generateNo", "int64", 0, 8)
        for f in lobby.type.fields) else 0
    dlcs = lobby.raw("_additionalResourceKeyList") if any(
        (f.name, f.kind, f.size) == ("_additionalResourceKeyList", 3, 4)
        for f in lobby.type.fields) else None
    dlcs = frozenset(struct.unpack(f"<{len(dlcs or b'') // 4}I", dlcs or b""))
    about = lobby.raw("_slotSaveData")
    if about is None:
        return _About(counter=counter, dlcs=dlcs)
    _check_type(about.type)
    name = about.raw("_customDisplayName") or b""
    text = " ".join(name.decode("utf-8", "replace").split())
    text = "".join(c for c in text if c.isprintable())[:80]
    when = about.int("_generatedTime")
    try:
        saved = datetime.fromtimestamp(when).astimezone() if when else None
    except (ValueError, OverflowError, OSError):
        saved = None
    return _About(text, saved, when or 0, counter, dlcs)


def summary(slot: Slot) -> Summary:
    """The slot's name, date and money. Never raises: ``problem`` says why
    a save can't be read."""
    out = Summary(slot)
    if slot.gone:
        return replace(out, problem=tr("save.save.save_gone"))
    try:
        lobby = _read(slot.folder / LOBBY)
        with _plainly(LOBBY):
            about = _lobby_facts(F.decode(lobby))
        out = replace(out, name=about.name, saved=about.saved)
        raw = _read(slot.folder / SAVE)
        with _plainly(SAVE):
            money = _coppers(_bag(_only_block(
                F.decode(raw), "InventorySaveData"))[1])
        if len(money) == 1:
            out = replace(out, money=money[0][1].int("_stackCount"))
    except SaveProblem as e:
        out = replace(out, problem=str(e))
    return out


def money_text(copper: int) -> str:
    """``34567`` -> ``345 Silver 67 Copper``."""
    silver, copper = divmod(copper, 100)
    if not silver:
        return tr("save.save.money_copper", copper=copper)
    if not copper:
        return tr("save.save.money_silver", silver=f"{silver:,}")
    return tr("save.save.money_both", silver=f"{silver:,}", copper=copper)


# ── an open save ───────────────────────────────────────────────────────


@dataclass(frozen=True)
class SavedItem:
    """Something in the bag, or worn, with the changes in it."""

    id: str
    key: int
    title: str
    count: int
    refine: int
    worn: bool = False
    #: what can be changed: COUNT, REFINE, both or nothing
    settings: tuple[Setting, ...] = ()
    #: why nothing can be, or ""
    note: str = ""
    #: it isn't in the save yet: the user added it
    added: bool = False
    #: what a new one has in it, or ""
    about: str = ""
    #: it is in the Private Storage, or goes there
    stored: bool = False
    #: it is in the bag of the save, and moves there
    moved: bool = False
    #: the game hasn't shown it to the player yet
    new: bool = False
    #: the abyss gear in each open socket, 0 for an empty one
    sockets: tuple[int, ...] = ()
    #: the parts that are dyed, and how
    dyes: tuple[tuple[int, Y.Colour], ...] = ()
    #: where it is worn, None for what isn't
    worn_at: int | None = None
    #: the InventoryKey of a thing that can't be changed here: a special good or
    #: a key item. It can only be taken out, so it has no settings.
    only_shown: int = 0

    @property
    def card(self) -> Card:
        """It as a card the mod maker's widgets show."""
        return Card(self.id, self.title, self.note, self.key, self.settings)

    @property
    def changed(self) -> bool:
        return any(s.changed for s in self.settings)


@dataclass(frozen=True)
class Change:
    """One line of the list of changes."""

    id: str
    text: str
    #: the card it is on: MONEY, ROOM, ``save_camp.CARD``, a ``SavedItem.id``,
    #: or one of the camp's resources', the skills', the map's, the people's
    #: or the Journal's
    card: str
    #: it follows from other changes, so it can't be taken back by itself
    follows: bool = False


@dataclass(frozen=True)
class AddPlan:
    """What :meth:`OpenSave.add` would do with an item."""

    #: how many (COUNT) or the refine level (REFINE) there is to choose,
    #: None when there is nothing to choose
    setting: Setting | None
    #: what to know about it first, or ""
    note: str = ""
    #: the card of the stack it goes on, "" when it takes a slot of its own
    onto: str = ""
    #: why it may not work, or ""
    warning: str = ""


#: the slot in the bag of something new that was put on at once
_NO_SLOT = -1


@dataclass(frozen=True)
class _Added:
    """An item that isn't in the save yet."""

    offer: I.Offer
    #: in the bag, the storage or the key items, also while it is worn
    slot: int
    number: int
    count: int
    level: int
    place: int = BAG


#: (type, kind, size) of everything that is read or changed
_SCHEMA = {
    "InventorySaveData": {"_inventorylist": ("ReflectObject", 6, 0)},
    "InventoryElementSaveData": {
        "_inventoryKey": ("InventoryKey", 0, 2),
        "_itemList": ("ReflectObject", 6, 0)},
    "ItemSaveData": {
        "_itemNo": ("ItemNo", 0, 8), "_itemKey": ("ItemKey", 0, 4),
        "_slotNo": ("TItemSlotNo", 0, 2),
        "_stackCount": ("TStackCount", 0, 8),
        "_enchantLevel": ("TEnchantLevel", 0, 2)},
    "EquipmentSaveData": {"_list": ("ReflectObject", 6, 0)},
}
_LOBBY_SCHEMA = {
    "LobbySaveData": {"_slotSaveData": ("ReflectObject", 4, 8)},
    "SlotSaveData": {"_generatedTime": ("Ctc64", 0, 8),
                     "_customDisplayName": ("staticstringA", 1, 1)},
}
_NO_NUMBER = (1 << 64) - 1
#: ReserveSlotKey of the slot of the arrows
_AMMO = 1000000


def _check_type(t: F.TypeDef) -> None:
    """That what is read of this type is stored the way it is read."""
    wanted = _SCHEMA.get(t.name) or _LOBBY_SCHEMA.get(t.name)
    if wanted is None:
        raise F.UnknownSave(f"an unexpected {t.name}")
    has = {f.name: (f.type, f.kind, f.size) for f in t.fields}
    if any(has.get(n) != w for n, w in wanted.items()):
        raise F.UnknownSave(f"{t.name} is stored differently")


def _check_schema(body: F.Body) -> None:
    for name in _SCHEMA:
        got = [t for t in body.types if t.name == name]
        if len(got) != 1:
            raise F.UnknownSave(f"{len(got)} types named {name}")
        _check_type(got[0])


#: held while the game's tables are read
_READING = threading.Lock()


@contextmanager
def _one_reader(cancelled: Callable[[], bool]) -> Iterator[None]:
    """One at a time at the game's tables: the map, the people and the
    Journal are read by workers of their own."""
    while not _READING.acquire(timeout=.1):
        if cancelled():
            raise LoadCancelled
    try:
        yield
    finally:
        _READING.release()


def _extras(x: F.Obj) -> dict[str, Any]:
    """What is drawn of an item besides its picture and numbers."""
    opened = x.int("_validSocketCount", 0)
    return {"new": bool(x.int("_isNewMark", 0)), "sockets": X.opened(x)
            if opened and x.has("_socketSaveDataList") else (),
            "dyes": tuple(Y.of_item(x).items())}


def _own(block: F.Obj) -> Iterator[F.Obj]:
    """All that is in a block but what quick slots have copies of."""
    yield block
    for v in block.values:
        for x in v.items if isinstance(v, F.ObjList) else (v,):
            if isinstance(x, F.Obj) and x.type.name != G.QUICK:
                yield from _own(x)


def _items(objects: Iterable[Any]) -> Iterator[F.Obj]:
    return (o for o in objects if isinstance(o, F.Obj)
            and o.type.name == "ItemSaveData" and o.has("_itemKey"))


class OpenSave:
    """A save as it was read, and the changes to it. Nothing is written
    before :func:`save`. Not thread-safe: leave it alone while a worker
    saves it."""

    def __init__(self, slot: Slot, raw: bytes, lobby: bytes, body: F.Body,
                 about: _About, catalog: Catalog | None):
        self.slot = slot
        self.name, self.saved = about.name, about.saved
        self._about = about
        self._raw, self._lobby, self._body = raw, lobby, body
        self._catalog = catalog
        #: the numbers of the bag with a mod that is on, or None
        self._mod_room = B.with_mods(catalog)
        #: card id -> the item's place in the body
        self._at: dict[str, tuple] = {}
        #: (card id, setting) -> the new stored value
        self._edits: dict[tuple[str, str], int] = {}
        #: (what it was in, the abyss gear, the stack it went to) -> how many
        #: of that stack came out of its sockets: 0 when the stack went
        self._came_out: dict[tuple[str, int, str], int] = {}
        #: card id -> an item to add
        self._added: dict[str, _Added] = {}
        self._made = 0                          # cards of added items so far
        #: what went with a change that was taken back, for :meth:`went`
        self._went: Counter[str] = Counter()
        #: what of the camp went with another change
        self._went_camp: list[str] = []
        #: the same for the character, who isn't moved any more
        self._stays = ""
        #: items whose number can't be changed
        self._stuck: set[int] = set()
        #: card id -> its slot in the bag or the storage of the save
        self._slots: dict[str, int] = {}
        #: card id of something in the bag -> the slot of the storage that it
        #: moves to
        self._stored: dict[str, int] = {}
        #: the cards of what is taken out of the save for good
        self._gone: dict[str, None] = {}
        #: card id of something in the bag -> the slot it is put on in
        self._on: dict[str, int] = {}
        #: card id of something worn -> the slot that it goes to,
        #: the card of what is put on in its place, or "", and the inventory
        #: that it goes to: the storage when the bag has no room
        self._off: dict[str, tuple[int, str, int]] = {}
        #: card id -> the place in the body of what can't be changed, only
        #: taken out, taken off or both: it isn't in ``_at``
        self._held_at: dict[str, tuple] = {}
        #: the cards of quest items, money and other things that nobody
        #: may be able to get again
        self._rare: set[str] = set()
        #: card id -> when it came into the bag
        self._since: dict[str, int] = {}
        #: the set of gear that was put on last: for whom, and the changes
        #: before and after it
        self._last_set: tuple[int, tuple, tuple] | None = None
        #: item -> what ``save_storage.stores`` says of it
        self._goes: dict[int, tuple[bool, int, bool]] = {}
        _check_schema(body)
        inventory = body.block("InventorySaveData")
        nth, bag = _bag(inventory)
        block = next(i for i, b in enumerate(body.blocks) if b is inventory)
        self._path = (block, "_inventorylist", nth, "_itemList")
        #: where the list of the storage is, None when the save has none
        self._chest_path: tuple | None = None
        #: how many slots the storage has, None when that can't be told, and
        #: why nothing can be put in it, or ""
        self.storage_size = R.size(body, catalog)
        self.storage_note = R.why_not(body, self.storage_size)
        #: that the app made the camp the full-size one, or None, why that
        #: can't be told, or "", and how big the storage was before
        self._made_full: C.Made | None = None
        self._whose, self._note_unread = "", False
        try:
            self._made_full, self._whose = C.find(
                body, _camps_made(slot), about.when)
        except (OSError, ValueError):
            if C.LEVELS & (R.levels_on(body) or set()):
                self._whose, self._note_unread = C.UNREAD, True
        # without the note, what may have been added doesn't count
        self._small_size = R.size(
            body, catalog, self._made_full.added if self._made_full else
            C.LEVELS if self._note_unread else ())
        #: where the camp is in the save, once it was asked
        self._camp_at: L.Camp | None = None
        #: whether the house didn't move there, once it was asked
        self._house_stayed: bool | None = None
        self._clock: TM.Clock | None = None
        #: the biggest catches in the save, once they were asked for
        self._catches: dict[int, float] | None = None
        #: why the camp can't be made bigger and smaller, once it is known
        self._camp_whys: dict[bool, str] = {}
        chest: list[F.Obj] = []
        for i, b in enumerate(inventory.list("_inventorylist")):
            if b.int("_inventoryKey") == STORAGE:
                self._chest_path = (block, "_inventorylist", i, "_itemList")
                chest = b.list("_itemList")
        self._money, self.money_note = self._read_money(bag)
        self._stock = U.read(body, catalog)
        self._at |= {f"{U.CARD}{k}": at
                     for k, at in self._stock.places.items()}
        #: how many things of the player have an item number
        self._owners = Counter(x.int("_itemNo") for x in _items(
            y for b in body.blocks if b.type.name in (
                "InventorySaveData", "EquipmentSaveData",
                "MercenaryClanSaveData") for y in _own(b)))
        #: number -> where the game has a copy of it, as what was last in
        #: somebody's hands
        self._last_held = self._read_last_held()
        self._owners.subtract(self._last_held.keys())
        numbers = Counter(x.int("_itemNo") for x in _items(
            [*bag.list("_itemList"), *chest]))
        self._bag = self._read_things("bag", self._path,
                                      bag.list("_itemList"), numbers)
        self._chest = self._read_things("store", self._chest_path, chest,
                                        numbers) if chest else ()
        self._taken = {n for x in bag.list("_itemList")
                       if (n := x.int("_slotNo")) is not None}
        self._chest_taken = {n for x in chest
                             if (n := x.int("_slotNo")) is not None}
        self._more_slots = bag.int("_varyExpandSlotCount", 0) \
            if I.knows(body.types) else 0
        #: the slots of what comes next
        self._shown_slots: dict[str, int] = {}
        #: the special goods and the key items, which can only be taken out
        #: or put on: they are in none of the lists above, which all changes
        #: of things go by
        self._shown_only = {
            kind: self._read_shown(kind, name, inventory, block)
            for kind, name in ((K.SPECIAL_GOODS, "special"),
                               (K.KEY_ITEMS, "key"))}
        #: where the things with the "!" of a new one are, in all the places
        #: that are shown
        self._marked = [
            (block, "_inventorylist", i, "_itemList", j)
            for i, b in enumerate(inventory.list("_inventorylist"))
            if b.int("_inventoryKey") in (BAG, STORAGE, *self._shown_only)
            for j, x in enumerate(b.list("_itemList"))
            if x.type.name == "ItemSaveData" and x.int("_isNewMark", 0)]
        #: the knowledge the player has, for the '?'
        self._read = {x.int("_key") for b in body.blocks
                      if b.type.name == "KnowledgeSaveData"
                      for x in b.list("_list")}
        self._coins = [x.int("_stackCount", 1) for _i, x in _coppers(bag)]
        # what a quick slot holds isn't in the bag
        self._in_quick = [(x.int("_itemNo"), x.int("_itemKey")) for q in
                          body.block("EquipmentSaveData").walk()
                          if q.type.name == G.QUICK
                          for x in _items(q.values)]
        self._quick = {key for _no, key in self._in_quick}
        self._numbers = I.used_numbers(body)
        #: item -> how many, and how many slots they take, with the quest
        #: items, and how many of those slots are free
        self._quest_items = Counter(), Counter(), 0
        for b in inventory.list("_inventorylist"):
            if b.int("_inventoryKey") == I.QUEST_BAG:
                things = b.list("_itemList")
                for x in things:
                    self._quest_items[0][x.int("_itemKey")] += x.int(
                        "_stackCount", 1)
                    self._quest_items[1][x.int("_itemKey")] += 1
                self._quest_items = (*self._quest_items[:2],
                                     N.QUEST_SLOTS - len(things))
        #: what the player has for the quests, and what that was read from
        self._had: tuple[tuple, Q.Bag] | None = None
        book = T.load_book(catalog)
        #: The skills, None when the game's tables couldn't be read. Their
        #: changes are in ``_edits`` too.
        self.skills = T.Skills(
            body, book, self._edits, self.dlc_access().why if any(
                n.dlc for t in book.trees for n in t.nodes) else "") \
            if book is not None else None
        #: The world map, None before :meth:`open_map` and when the game's
        #: files couldn't be read. Its changes are in ``_edits`` too.
        self.map: M.MapEdits | None = None
        #: The people, None before :meth:`open_people` and when the game's
        #: files couldn't be read. Their changes are in ``_edits`` too.
        self.people: P.PeopleEdits | None = None
        #: The Journal, the same way, by :meth:`open_journal`.
        self.journal: N.JournalEdits | None = None
        #: The horses and other mounts, the same way, by
        #: :meth:`open_mounts`.
        self.mounts: H.MountEdits | None = None
        #: the comrades and the DLC's houses, once :meth:`open_camp` read them
        self.comrades: CR.ComradeEdits | None = None
        self.houses: HO.HouseEdits | None = None
        #: the camp's buildings, and both camps from above, once
        #: :meth:`open_plan` read them
        self.buildings: BD.BuildingEdits | None = None
        self.plans: Mapping[str, CP.Plan] = {}
        #: character -> the list of what they wear
        self._wearers: dict[int, tuple] = {}
        #: character -> where the bare hands are, if they are there, and the
        #: slots taken where they wait
        self._fists: dict[int, tuple] = {}
        self._waiting = {
            x.int("_slotNo", 0) for b in inventory.list("_inventorylist")
            if b.int("_inventoryKey") == G.WAITING
            for x in _items(b.list("_itemList"))}
        #: what the characters wear in the save, without them
        self._worn = self._read_worn()
        #: and what the mounts and the companions wear
        self._ridden = self._read_ridden()
        #: The arrows that are ready to shoot: a stack in the bag of the
        #: save, or None.
        self._ammo = self._read_ammo()
        # read here, by a worker, and not when it is drawn
        K.prepare(catalog, {COPPER, *(it.key for it in (
            *self._bag, *self._chest, *self._worn, *self.special,
            *self.key_items))})

    def dlc_access(self, *tables: str) -> dlc_gate.DlcAccess:
        """Whether what comes with the DLC may be changed in this save;
        ``tables`` are ones of the DLC's that have to be readable for it.
        Takes a moment the first time."""
        return dlc_gate.access(self._catalog, self._about.dlcs,
                               tables=tables)

    def open_map(self, cancelled: Callable[[], bool] = lambda: False
                 ) -> M.MapEdits | None:
        """Read the world map, which takes some seconds the first time: call
        it from a worker. ``cancelled`` is as for ``map_tables.load_map``."""
        with _one_reader(cancelled):
            book = W.load_map(self._catalog, cancelled)
            if self.map is None and book is not None:
                mine = M.MapEdits(self._body, book, self._edits,
                                  self.dlc_access(*W.DLC_TABLES))
                mine.read_ahead()           # or the window does it
                self.map = mine
        return self.map

    def open_people(self, cancelled: Callable[[], bool] = lambda: False
                    ) -> P.PeopleEdits | None:
        """Read the people, as :meth:`open_map` does the map. The first time
        takes about ten seconds."""
        with _one_reader(cancelled):
            book = PT.load_people(self._catalog, cancelled)
            if self.people is None and book is not None:
                self.people = P.PeopleEdits(
                    self._body, book, self._edits,
                    self.dlc_access(*PT.DLC_TABLES), self._new_level,
                    lambda step, state: self.journal.planned(step, state)
                    if self.journal is not None else state)
        return self.people

    def open_mounts(self, cancelled: Callable[[], bool] = lambda: False
                    ) -> H.MountEdits | None:
        """Read the horses and other mounts, as :meth:`open_map` does the
        map."""
        with _one_reader(cancelled):
            book = H.load_mounts(self._catalog, cancelled)
            if self.mounts is None and book is not None:
                self.mounts = H.MountEdits(
                    self._body, book, self._edits,
                    self.dlc_access(*H.DLC_TABLES),
                    self.dlc_access(*I.DLC_TABLES),
                    lambda card: card in self._off or card in self._gone)
        return self.mounts

    def open_camp(self, cancelled: Callable[[], bool] = lambda: False
                  ) -> bool:
        """Read who and what belongs to the camp, as :meth:`open_map` does
        the map. The Journal has the names, so that is read before. Says
        whether the comrades could be."""
        journal = self.open_journal(cancelled)
        with _one_reader(cancelled):
            crew = CR.load_crew(self._catalog, cancelled)
            houses = HO.load_houses(self._catalog, cancelled)
            if journal is None or journal.book.entries is None:
                return False
            if self.comrades is None and crew is not None:
                self.comrades = CR.ComradeEdits(
                    self._body, crew, self._edits,
                    self.dlc_access(*CR.DLC_TABLES), journal.is_known)
            if self.houses is None and houses is not None:
                self.houses = HO.HouseEdits(
                    self._body, houses, self._edits,
                    self.dlc_access(*HO.DLC_TABLES), journal.is_known)
        return self.comrades is not None

    def open_scene(self, name: str,
                   cancelled: Callable[[], bool] = lambda: False
                   ) -> CS.Scene | None:
        """A camp as it is in the game, or None when that can't be read."""
        with _one_reader(cancelled):
            return CS.load_scene(self._catalog, name, cancelled)

    def open_plan(self, cancelled: Callable[[], bool] = lambda: False,
                  drawn: bool = True) -> BD.BuildingEdits:
        """Read the camp's buildings and draw the camps, as :meth:`open_map`
        does the map; without the plans when they aren't ``drawn``."""
        with _one_reader(cancelled):
            if drawn:
                self.plans = CP.load_plans(self._catalog, cancelled)
            if self.buildings is None:
                self.buildings = BD.BuildingEdits(self._body, self._edits)
        return self.buildings

    def place_name(self, place: int) -> str:
        """What a place that the camp's people can work at is called."""
        know = self.comrades.crew.places.get(place, 0)
        entry = self.journal.book.entries.get(know)
        return entry.name if entry else tr("save.comrades.a_place")

    @property
    def _companions(self) -> int:
        """How many numbers new companions and their gear take."""
        return sum(x.new_numbers for x in (self.mounts, self.comrades)
                   if x is not None)

    def open_names(self, cancelled: Callable[[], bool] = lambda: False
                   ) -> None:
        """Read what gives the names in the notifications of the Journal,
        which are the people and the map."""
        self.open_people(cancelled)
        self.open_map(cancelled)

    def names(self, everything: bool = False) -> A.Later:
        """The names that were read. Who or what the player doesn't know yet
        is only named with ``everything``."""
        p, m = self.people, self.map
        return A.Later(
            p and (lambda key: p.called(key, everything)),
            m and (lambda key: m.place(key, everything)), m and m.thing)

    def twin(self, changes: tuple | None = None) -> OpenSave:
        """This save once more, to try things out on: nothing that is changed
        there changes anything here. It has the same changes, or those that
        :meth:`changes_now` gave before, and reads the same parts. Call it
        from the worker that read them."""
        out = OpenSave(self.slot, self._raw, self._lobby, self._body,
                       self._about, self._catalog)
        out._mod_room = self._mod_room      # what it says goes for both
        out.bring_back(self.changes_now() if changes is None else changes)
        for mine, read in ((self.map, out.open_map),
                           (self.people, out.open_people),
                           (self.journal, out.open_journal),
                           (self.mounts, out.open_mounts),
                           (self.comrades, out.open_camp)):
            if mine is not None:
                read()
        if self.journal is not None and self.journal.work is not None \
                and out.journal is not None:
            out.journal.work.everything = self.journal.work.everything
        return out

    def changes_now(self) -> tuple:
        """The changes there are, for :meth:`bring_back` and
        :meth:`twin`."""
        return (dict(self._edits), dict(self._added), dict(self._stored),
                dict(self._gone), dict(self._on), dict(self._off),
                dict(self._came_out))

    def take_over(self, changes: tuple) -> None:
        """Have the changes that a :meth:`twin` came to, in place of those
        there are now."""
        mine = dict(self._edits)
        self.bring_back(changes)
        if self.map is not None:
            self.map.remember(mine)

    def _new_level(self, know: int) -> int:
        """The level at which the changes put in a piece of knowledge."""
        return self.map is not None and self.map.adds(know) \
            or self.journal is not None and self.journal.new_level(know)

    def open_journal(self, cancelled: Callable[[], bool] = lambda: False
                     ) -> N.JournalEdits | None:
        """Read the Journal, which takes about ten seconds the first
        time: call it from a worker, like :meth:`open_map`."""
        with _one_reader(cancelled):
            book = J.load_journal(self._catalog, cancelled)
            if self.journal is None and book is not None:
                self.journal = N.JournalEdits(
                    self._body, book, self._edits,
                    self.dlc_access(*J.DLC_TABLES), self._no_number,
                    lambda edits: self.map.learned(edits) if self.map
                    else set(), self._catalog.item_title,
                    lambda know, edits: self.map and self.map.adds(
                        know, edits) or self.people and self.people.adds(
                        know, edits) or 0, self._bag_for_quests)
        return self.journal

    def _bag_for_quests(self, was: bool = False) -> Q.Bag | None:
        """What the player has with the changes, as the quests want to know
        it, or None when the game's tables don't say how big the bag is. The
        same one until something in it changes. ``was`` asks for what the
        save has without them."""
        if was:
            got = self._bag_for_quests()
            # the first six are what changes the bag itself
            if got is None or not any(self._had[0][:6]):
                return got
            count = Counter(self._quest_items[0])
            slots = Counter(self._quest_items[1])
            for it in self._bag:
                count[it.key] += it.count
                slots[it.key] += 1
            if self._money is not None:
                count[COPPER] = self._money.original
            return replace(
                got, count=count, slots=slots, room=sum(
                    n not in self._taken for n in range(
                        self._bag_size(True))),
                quest_room=self._quest_items[2],
                movable=len(self._movable(True)), chest=self._chest_free(True))
        work = self.journal.work if self.journal is not None else None
        # new mounts and their gear take numbers too
        taken_by_mounts = self._companions
        now = (tuple((k, v) for k, v in self._edits.items()
                     if k[0] in (MONEY, B.CARD) or k[0].startswith("bag/")),
               tuple(self._added.values()), tuple(self._stored.items()),
               tuple(self._gone), tuple(self._on), tuple(self._off.items()),
               work is not None and tuple(work.restarting),
               self._edits.get(_CAMP), taken_by_mounts)
        if self._had is not None and self._had[0] == now:
            return self._had[1]
        room = self._bag_size()
        if room is None:
            return None
        count, slots = Counter(self._quest_items[0]), Counter(
            self._quest_items[1])
        for it in self.bag:
            count[it.key] += it.count
            slots[it.key] += 1
        quest_room = self._quest_items[2]
        there, now_there = self.key_items_was, self.key_items
        if there != now_there:
            for things, sign in ((there, -1), (now_there, 1)):
                for it in things:
                    count[it.key] += sign * it.count
                    slots[it.key] += sign
            quest_room += len(there) - len(now_there)
        fixed = self._quick | self._stuck
        if self.money is None:
            fixed = fixed | {COPPER}
        else:
            count[COPPER] = self.money.value
        taken = self._taken_in(BAG)
        numbers = I.free_numbers(self._numbers | {
            a.number for a in self._added.values()}, self._about.counter)
        why = self.cant_add()
        # that many are far more than all quests together need
        left = 0 if why else max(0, sum(
            1 for _n in islice(numbers, 999 + taken_by_mounts))
            - taken_by_mounts)
        got = Q.Bag(count, slots, sum(n not in taken for n in range(room)),
                    quest_room, frozenset(fixed), left,
                    why or tr("save.save.quest_no_numbers"), why,
                    room if any(n >= room for n in taken) else 0,
                    movable=len(self._movable()), chest=self._chest_free(),
                    stores=self._gifts_stored())
        self._had = now, got
        return got

    # -- the Private Storage --------------------------------------------

    def _bag_size(self, was: bool = False) -> int | None:
        """The slots of the bag, None when the game's tables don't say.
        ``was`` leaves out the changes."""
        return None if self._room is None \
            else self.bag_size if was else self.bag_next

    @property
    def _room(self) -> tuple[int, int] | None:
        """The slots the bag starts with and its most, with a mod that is
        on."""
        return self._mod_room or I.bag_room(self._catalog)

    @property
    def bag_size(self) -> int:
        """The slots the game gives the bag of the save."""
        start, most = self._room
        return min(start + self._more_slots, most)

    @property
    def bag_next(self) -> int:
        """The same with the changes."""
        return self._edits.get(_SIZE, self.bag_size)

    @property
    def bag_most(self) -> int:
        """The most slots the bag can have here: what the game gives a save
        with all it adds itself."""
        (own, full), (start, most) = I.bag_room(self._catalog), self._room
        return min(start + full - own, most)

    @property
    def bag_own_most(self) -> int:
        """The most slots the game gives the bag without a mod."""
        return I.bag_room(self._catalog)[1]

    @property
    def bag_mod(self) -> bool:
        """Whether a mod that makes the bag bigger is on."""
        return self._mod_room is not None

    @property
    def bag_with_mod(self) -> int:
        """How many slots the bag has with the mod of ``save_bag``."""
        start, _most = self._room
        more = self.bag_next - start
        return min(I.bag_room(self._catalog)[0] + B.MORE + more, B.MOST)

    @property
    def bag_used(self) -> int:
        """How many slots of the bag are taken with the changes."""
        return len(self._taken_in(BAG))

    @property
    def bag_past(self) -> int:
        """How many of those are past what the game gives without a mod."""
        return sum(n >= self.bag_own_most for n in self._taken_in(BAG))

    @property
    def bag_change(self) -> bool:
        """Whether the changes give the bag another size."""
        return _SIZE in self._edits

    @property
    def bag_note(self) -> str:
        """Why nothing is known of the bag's size, or ""."""
        if self._catalog is None:
            return tr("save.save.bag_no_items")
        if not I.knows(self._body.types) \
                or self._room is None:
            return tr("save.save.bag_size_unknown")
        return ""

    def bag_setting(self) -> Setting:
        """The size of the bag to choose: never less than the save has, nor
        so few that something stands past the end when more would do. Raises
        :class:`SaveProblem` when there is nothing to choose."""
        if self.bag_note:
            raise SaveProblem(self.bag_note)
        size, hi = self.bag_size, self.bag_most
        if size >= hi:
            raise SaveProblem(tr("save.save.bag_at_most", slots=f"{size:,}"))
        # what moves to the storage may still come back
        far = 1 + max(self._taken | self._taken_in(BAG), default=0)
        lo = min(max(size, far), hi)
        return Setting(B.SLOTS, tr("save.save.bag_slots"),
                       max(self.bag_next, lo), size, lo, hi)

    def set_bag_size(self, slots: int) -> None:
        """Give the bag this many slots; what the save has takes the change
        back. Raises :class:`SaveProblem` or :class:`BadValue`."""
        if self.bag_note:
            raise SaveProblem(self.bag_note)
        if slots != self.bag_size:
            slots = check_value(self.bag_setting(), slots)
        for card, a in self._added.items():
            if a.place == BAG and a.slot >= slots and card not in self._on:
                raise SaveProblem(tr("save.save.bag_new_past_end",
                                     item=self.item(card).title))
        for card, (slot, _instead, place) in self._off.items():
            if slot >= slots and place == BAG:
                raise SaveProblem(tr("save.save.needs_its_slot",
                                     item=self.item(card).title))
        old = self.journal.problem() if self.journal is not None else ""
        was = self._edits.pop(_SIZE, None)
        if slots != self.bag_size:
            self._edits[_SIZE] = slots
        if self.journal is not None and was is not None and not old \
                and (why := self.journal.problem()):
            self._edits[_SIZE] = was
            raise SaveProblem(tr("save.save.bag_bigger_needed", why=why))

    def _place(self, card: str) -> int:
        """Where something is with the changes."""
        if card in self._added:
            return self._added[card].place
        return STORAGE if card in self._stored or card.startswith("store/") \
            else BAG

    def _taken_in(self, place: int) -> set[int]:
        """The slots that are taken with the changes."""
        return self._kept_in(place, self._stored) | {
            a.slot for c, a in self._added.items()
            if a.place == place and c not in self._on}

    def _kept_in(self, place: int, moves: dict[str, int]) -> set[int]:
        """The same without what is added; ``moves`` are the things that go
        from the bag to the storage."""
        off = {slot for slot, _i, to in self._off.values() if to == place}
        if place == STORAGE:
            return self._chest_taken - {
                self._slots[c] for c in (*self._gone, *self._on)
                if c.startswith("store/")
            } | set(moves.values()) | off
        if place != BAG:                    # the special ones
            return off | {slot for c, slot in self._shown_slots.items()
                          if self._home(c) == place
                          and c not in self._gone and c not in self._on}
        left = {self._slots[c] for c in (*moves, *self._on, *self._gone)
                if c.startswith("bag/")}
        return self._taken - left | off

    def _home(self, card: str) -> int:
        """The inventory that something in the save is in, or the one that
        the game puts it in when it is taken off. That is the storage when
        the bag has no room for it."""
        if card in self._off:
            return self._off[card][2]
        if card in self._added:
            return self._added[card].place
        if card.startswith(ON_SOMEBODY):
            return K.look(self._catalog, self._in_save(card).key).home
        return self._in_save(card).only_shown or (
            STORAGE if card.startswith("store/") else BAG)

    def _chest_slots(self) -> Iterator[int]:
        """The free slots of the storage, as the game fills it."""
        taken = self._taken_in(STORAGE)
        return (n for n in range(self.storage_fills or 0) if n not in taken)

    def _chest_free(self, was: bool = False) -> int:
        """How many slots of the storage may be used to make room in the
        bag. A few stay for the game itself."""
        if self.storage_note:
            return 0
        taken = self._chest_taken if was else self._taken_in(STORAGE)
        return max(0, sum(n not in taken
                          for n in range(self.storage_fills)) - R.KEPT)

    def _stores(self, key: int) -> tuple[bool, int, bool]:
        """Whether the storage takes an item, its biggest stack, and whether
        it can move there by itself."""
        if key not in self._goes:
            self._goes[key] = R.stores(self._catalog, key)
        return self._goes[key]

    def _in_chest(self, was: bool = False) -> set[int]:
        """The items that are in the storage."""
        return {it.key for it in (self._chest if was else self.storage)}

    def _gifts_stored(self) -> frozenset[int]:
        """Which of the things that the app hands out for quests may go to the
        storage: no second stack of what is there."""
        work = self.journal.work if self.journal is not None else None
        if self.storage_note or work is None or work.book.works is None:
            return frozenset()
        there = self._in_chest()
        return frozenset(k for k, t in work.book.works.things.items()
                         if t.gift and self._stores(k)[0]
                         and (t.stack == 1 or k not in there))

    def _movable(self, was: bool = False) -> list[str]:
        """The things in the bag that can move to the storage when rewards
        need their slots, the one that is there the longest first and those
        the player changed last. Nothing that something else still needs in
        the bag, and nothing that frees no slot."""
        kinds = self.journal.still_moves() \
            if self.journal is not None and not self.storage_note else None
        size = self._bag_size(was)
        if kinds is None or size is None:
            return []
        takes, gives = kinds
        mine = set() if was else {card for card, _name in self._edits}
        away = set() if was else {*self._stored, *self._gone, *self._on}
        no = takes | self._stuck | self._quick
        there = self._in_chest(was)
        out = []
        for it in self._bag:
            if it.id in away or it.key in no or self._slots[it.id] >= size:
                continue
            _goes, stack, moves = self._stores(it.key)
            if not moves or stack > 1 and (it.key in gives
                                          or it.key in there):
                continue
            there.add(it.key)
            out.append(it.id)
        return sorted(out, key=lambda c: (c in mine, self._since[c],
                                          self._slots[c]))

    def first_to_move(self, n: int) -> list[SavedItem]:
        """What moves to the storage when ``n`` things have to make room."""
        return [self.item(c) for c in self._movable()[:n]] if n else []

    def making_room(self) -> list[SavedItem]:
        """What moves there for the rewards of all that is completed with
        the changes."""
        return self.first_to_move(self.journal.space().moves) \
            if self.journal is not None else []

    def _moves(self) -> dict[str, int]:
        """All that moves there, and to which slot."""
        return self._stored | dict(zip(
            (it.id for it in self.making_room()), self._chest_slots(),
            strict=False))

    def why_not_move(self, card: str) -> str:
        """Why something in the bag can't be moved to the storage, or ""."""
        if card in self._added:
            return tr(_NOT_KEPT if self._home(card) in _SHOWN
                      else "save.save.move_is_new")
        it = next((it for it in self._bag if it.id == card), None)
        if it is None or card in self._stored or card in self._gone \
                or card in self._on:
            return tr("save.save.move_not_in_bag")
        if self.storage_note:
            return self.storage_note
        if it.key in self._stuck | self._quick:
            return tr("save.save.move_quick_or_worn")
        goes, stack, _moves = self._stores(it.key)
        if not goes:
            return tr(_NOT_KEPT)
        if stack > 1 and it.key in self._in_chest():
            return tr("save.save.move_second_stack", item=it.title)
        return self._why_chest_full()

    def _why_chest_full(self) -> str:
        """Why the storage has no room for one more, or ""."""
        free = sum(1 for _n in self._chest_slots())
        if not free:
            slots = f"{self.storage_fills:,}"
            return tr("save.save.storage_full", slots=slots) \
                if self.storage_fills == self.storage_size \
                else tr("save.save.storage_part_full", slots=slots)
        s = self.journal.space() if self.journal is not None else Q.Space()
        kept = R.KEPT + s.moves + s.gifts if s.moves or s.gifts else 0
        return "" if free > kept else tr("save.save.storage_kept")

    # -- the full-size camp ---------------------------------------------

    @property
    def storage_fills(self) -> int | None:
        """How many slots of the storage the app puts things in. Those of a camp
        it made bigger only count once the game has loaded that save and saved
        again."""
        return self._small_size if self._note_unread or self.camp_is_mine \
            and (self.camp_is_certain or _CAMP in self._edits) \
            else self.storage_size

    @property
    def storage_next(self) -> int | None:
        """How many slots it has once the changes are saved."""
        full = self._edits.get(_CAMP)
        return self.storage_size if full is None else \
            C.FULL_SIZE if full else self._small_size

    @property
    def storage_before(self) -> int | None:
        """How many it had before the app made the camp bigger."""
        return self._small_size

    @property
    def camp_change(self) -> bool | None:
        """Whether the changes make the camp the full-size one, or (False)
        take that back. None when they do neither."""
        got = self._edits.get(_CAMP)
        return None if got is None else bool(got)

    @property
    def camp_is_mine(self) -> bool:
        """Whether the app made the camp the full-size one, so it may be able
        to take that back. The player has to say so too when that isn't
        :attr:`camp_is_certain`."""
        return self._made_full is not None

    @property
    def camp_is_certain(self) -> bool:
        """Whether nobody but the app can have made it that."""
        return self._made_full is not None \
            and C.is_certain(self._made_full, self._about.when)

    @property
    def camp_doubt(self) -> str:
        """Why the app can't tell who made the camp bigger, or ""."""
        return self._whose

    def camp_jobs(self) -> tuple[C.Job, ...]:
        """The building jobs that the full-size camp skips."""
        return C.missing(self._body)

    def why_not_full(self) -> str:
        """Why the storage can't get all its slots, or ""."""
        if self.storage_note:
            return self.storage_note
        if self.storage_size >= C.FULL_SIZE:
            return tr("save.save.storage_has_all")
        if True not in self._camp_whys:
            self._camp_whys[True] = C.why_not_full(self._body, self._catalog)
        return self._camp_whys[True]

    def why_not_small(self) -> str:
        """Why a camp that the app made bigger can't go back, or ""."""
        if self._made_full is None:
            return self._whose or tr("save.save.camp_not_mine")
        if False not in self._camp_whys:
            self._camp_whys[False] = C.why_not_back(self._body,
                                                    self._made_full)
        if why := self._camp_whys[False]:
            return why
        far = [it.title for it in self.storage
               if self.slot_of(it.id) >= self._small_size]
        if not far:
            return ""
        some = in_a_row(far) if len(far) < 6 else tr(
            "save.save.list_more", names=in_a_row(far[:4]),
            n=f"{len(far) - 4:,}")
        return trn("save.save.storage_past_small", len(far),
                   slots=f"{self._small_size:,}", items=some)

    def set_camp(self, full: bool) -> None:
        """Make the camp the full-size one, or take back that the app did, now
        or before. Raises :class:`SaveProblem`."""
        if self._edits.get(_CAMP, full) != full:
            del self._edits[_CAMP]          # it wasn't saved yet
            return
        if why := self.why_not_full() if full else self.why_not_small():
            raise SaveProblem(why)
        was = self.journal.problem() if self.journal is not None else ""
        self._edits[_CAMP] = int(full)
        if self.journal is not None and not was \
                and (why := self.journal.problem()):
            del self._edits[_CAMP]
            raise SaveProblem(tr("save.save.storage_bigger_needed", why=why))

    # -- where the camp is ------------------------------------------------

    @property
    def camp_place(self) -> L.Camp:
        """Where the camp is once the changes are saved and the game has
        loaded them."""
        if (f"{QE.RESTART}{L.QUEST}", QE.ON) in self._edits:
            return L.Camp(why=L.UNKNOWN)
        if (f"{QE.FINISH}{L.QUEST}", QE.ON) in self._edits:
            return L.Camp(L.CITY, moves=True)
        return self._camp_was

    @property
    def _camp_was(self) -> L.Camp:
        """Where the save has the camp, without the changes."""
        if self._camp_at is None:
            self._camp_at = L.read(self._body, self._catalog)
        return self._camp_at

    @property
    def moves_camp(self) -> bool:
        """Whether the changes move the camp. Not when the save already waits
        for the game to do that."""
        return self.camp_place.moves and not self._camp_was.moves

    @property
    def goes_to_camp(self) -> bool:
        """Whether the changes put the character in the camp."""
        return _GO in self._edits

    def why_not_go(self) -> str:
        """Why the character can't be put in the camp, or ""."""
        camp = self.camp_place
        return camp.why if camp.spot is None else \
            L.why_not_go(self._body, camp.spot)

    def go_to_camp(self, on: bool) -> None:
        """Put the character in the camp, or leave its place alone. Raises
        :class:`SaveProblem`."""
        if not on:
            self._edits.pop(_GO, None)
            return
        if why := self.why_not_go():
            raise SaveProblem(why)
        self._edits[_GO] = 1

    # -- the time of day --------------------------------------------------

    @property
    def clock(self) -> TM.Clock:
        """The time in the save, without the changes."""
        if self._clock is None:
            self._clock = TM.read(self._body)
        return self._clock

    @property
    def time_next(self) -> int | None:
        """The hour that the changes move the time on to, or None."""
        return self._edits.get(_TIME)

    def move_time(self, hour: int | None) -> None:
        """Have the time move on to this hour, or for None stay as it is.
        Raises :class:`SaveProblem`."""
        if hour is None:
            self._edits.pop(_TIME, None)
            return
        if why := self.clock.why:
            raise SaveProblem(why)
        if not 0 <= hour < 24:
            raise ValueError("no such hour")
        self._edits[_TIME] = hour

    # -- the biggest catches ----------------------------------------------

    def _caught(self) -> dict[int, float]:
        """What the save says of them; it is only asked for when
        :meth:`catch` says that there is something."""
        if self._catches is None:
            self._catches = FI.read(self._body) or {}
        return self._catches

    def catch(self, know: int) -> int | None:
        """The size of the biggest catch of a fish with the changes, in
        tenths of a centimetre: 0 when there is none, and None when it isn't
        a fish or can't be written in this save."""
        book = self.journal and self.journal.book
        if not book or know not in book.fish or not self._caught():
            return None
        return self._edits.get((f"{FI.CARD}{know}", FI.SIZE),
                               FI.tenths(self._caught().get(know, 0)))

    def most_of(self, know: int) -> int:
        """The biggest size that can be typed in for a fish."""
        return max(FI.MOST, FI.tenths(self._caught().get(know, 0)))

    def set_catch(self, know: int, size: int) -> None:
        """Change the biggest catch of a fish that is known in the save.
        Raises :class:`SaveProblem`."""
        if self.catch(know) is None or not self.journal.is_known(know) \
                or self.journal.is_new(know):
            raise BadValue(tr("save.fish.cant"))
        if not 0 < size <= self.most_of(know):
            raise BadValue(tr("save.fish.limit", n=f"{FI.MOST // 10}"))
        at = f"{FI.CARD}{know}", FI.SIZE
        if size == FI.tenths(self._caught().get(know, 0)):
            self._edits.pop(at, None)
        else:
            self._edits[at] = size

    def move(self, card: str) -> None:
        """Move something from the bag to the storage, with all it has.
        Raises :class:`SaveProblem`."""
        if why := self.why_not_move(card):
            raise SaveProblem(why)
        self._stored[card] = next(self._chest_slots())

    def _move_back(self, card: str) -> None:
        """Take a move back."""
        if card in self._stored:
            if why := self._why_not_again(card):
                raise SaveProblem(why)
            self._make_way(card)
            del self._stored[card]

    def _make_way(self, card: str) -> None:
        """Free the old slot of something that comes back to the bag or the
        storage: what the changes put there gets another one, also in the
        storage when the bag has none for what is taken off. Raises
        :class:`SaveProblem` when there is none."""
        place = self._home(card)
        slot = self._slots[card] if card in self._slots \
            else self._shown_slots[card]
        other = next((c for c, a in self._added.items() if a.place == place
                      and a.slot == slot and c not in self._on), None)
        if other is None:
            other = next((c for c, n in self._stored.items() if n == slot),
                         None) if place == STORAGE else next(
                (c for c, (n, _i, to) in self._off.items()
                 if n == slot and to == place), None)
        if other is None and place == STORAGE:
            other = next((c for c, (n, _i, to) in self._off.items()
                          if n == slot and to == place), None)
        if other is None:
            return
        free = self._first_free(place)
        if free is None and place == BAG and other in self._off:
            slot, place = self._slot_off(other)
            self._off[other] = slot, self._off[other][1], place
            return
        if free is None:
            raise SaveProblem(tr(
                "save.save.move_back_no_slot" if other in self._added
                else "save.save.needs_its_slot", item=self.item(other).title))
        if other in self._added:
            self._added[other] = replace(self._added[other], slot=free)
            self._slots[other] = free
        elif other in self._stored:
            self._stored[other] = free
        else:
            self._off[other] = free, *self._off[other][1:]

    def _first_free(self, place: int) -> int | None:
        """The first empty slot of an inventory with the changes, or None."""
        if place == STORAGE:
            return next(self._chest_slots(), None)
        size = self._bag_size() if place == BAG else \
            (I.room_of(self._catalog, place) or (0, 0))[1]
        taken = self._taken_in(place)
        return next((n for n in range(size or 0) if n not in taken), None)

    # -- taking out -----------------------------------------------------

    def _in_save(self, card: str) -> SavedItem | None:
        """Something as the save has it, None when there is no such thing."""
        return next((it for it in (*self._bag, *self._chest, *self._worn,
                                   *self._ridden, *self.special_was,
                                   *self.key_items_was)
                     if it.id == card), None)

    def why_not_remove(self, card: str) -> str:
        """Why something can't be taken out of the save, or ""."""
        if card in self._added:
            return ""
        if self._in_save(card) is None or card in self._gone:
            return tr("save.save.not_there_now")
        if self._catalog is None:           # nobody knows what it is
            return tr("save.save.item_no_game_folder")
        # nothing worn is among them
        return "" if card.startswith(ON_SOMEBODY) \
            else self._why_with_quests(card)

    def asks_first(self, card: str) -> bool:
        """Whether something may be needed for a quest, or can't be got
        again, so that the player is asked before it is taken out."""
        it = self._in_save(card)
        if it is None:
            return False
        if self._home(card) in _SHOWN or card in self._rare:
            return True
        moves = self.journal.still_moves() \
            if self.journal is not None else None
        return moves is not None and it.key in moves[0]

    def _why_with_quests(self, card: str) -> str:
        """Why something can't leave the key items, or come there, in one go
        with the changes to the Journal, or "": they put things there and
        count what is there. Something new that is put on at once never gets
        among them."""
        return "" if card in self._added and card in self._on \
            or self._home(card) != K.KEY_ITEMS \
            else self._why_counted(self._key_of(card))

    def _key_of(self, card: str) -> int:
        a = self._added.get(card)
        return self._in_save(card).key if a is None else a.offer.key

    def _why_counted(self, key: int) -> str:
        """:meth:`_why_with_quests` for an item that is a key item."""
        return tr("save.save.remove_with_quests",
                  item=self._catalog.item_title(key)) if any(
            c.startswith(N.CARD) and not c.startswith(_KNOWS)
            for c, _name in self._edits) else ""

    def remove(self, card: str) -> None:
        """Take something out of the save for good, wherever it is. What was
        changed on it goes too. Raises :class:`SaveProblem`."""
        if why := self.why_not_remove(card):
            raise SaveProblem(why)
        with self._all_or_nothing():
            if card in self._added:
                self.undo(f"{card}|{ADDED}")
                return
            self._back_in_sockets(card)
            if card in self._on:
                self._unwear(card)
            self._stored.pop(card, None)
            self._off.pop(card, None)
            for mine in [k for k in self._edits if k[0] == card]:
                # what came out of its sockets stays in the bag
                if mine[1] != SOCKETS:
                    del self._edits[mine]
            self._gone[card] = None

    @property
    def leftovers(self) -> tuple[SavedItem, ...]:
        """The things that aren't in the game's list of items, most likely
        from a mod that isn't there any more. Empty when that can't be told:
        without the game, or without the DLC that the save was played
        with."""
        if self._catalog is None:
            return ()
        got = tuple(it for it in (
            *self.special, *self.key_items, *self.bag, *self.storage,
            *self.worn) if not it.added and not I.needs_dlc(
                self._catalog, it.key)
            and self._catalog.entry(ITEMS, it.key) is None)
        return () if got and self._maybe_dlc() else got

    def _maybe_dlc(self) -> bool:
        """Whether what isn't in the game's list may be the DLC's, which
        can't be read here."""
        return bool(self._about.dlcs) and not self.dlc_access().readable

    def _why_unknown(self) -> str:
        """Why nothing can be changed on what isn't in the game's list."""
        return tr("save.save.item_maybe_dlc",
                  dlc=self.dlc_access().name) if self._maybe_dlc() \
            else tr("save.save.item_not_in_game")

    # -- worn gear ------------------------------------------------------

    @property
    def worn(self) -> tuple[SavedItem, ...]:
        """What the characters wear with the changes. Where, is a spot of
        ``save_gear``."""
        return (*(self._edited(it) for it in self._worn
                  if it.id not in self._gone and it.id not in self._off),
                *(self._edited(it) for it in (
                    *self._bag, *self._chest, *self.special_was,
                    *self.key_items_was) if it.id in self._on),
                *(self._new(c) for c in self._added if c in self._on))

    @property
    def wearers(self) -> tuple[int, ...]:
        """The characters whose gear the save has: Kliff, and the others once
        they are with him."""
        return tuple(self._wearers)

    def worn_by(self, who: int, was: bool = False) -> list[SavedItem]:
        """What one of them wears, with the changes or as it ``was``."""
        return [it for it in (self._worn if was else self.worn)
                if G.who_of(it.worn_at) == who]

    def wearing(self, slot: int) -> SavedItem | None:
        """What is worn in this slot with the changes."""
        return next((it for it in self.worn if it.worn_at == slot), None)

    def taken(self, slot: int) -> bool:
        """Whether something is worn in this slot, or takes it too."""
        return any(slot == it.worn_at or slot in G.takes_too(
            self._catalog, it.key, it.worn_at) for it in self.worn)

    def _one_of_two(self, card: str) -> bool:
        """Whether something has no number of its own."""
        no = self._no_of(card)
        return no in (None, _NO_NUMBER) or self._owners[no] != 1

    def _no_of(self, card: str) -> int | None:
        x = _thing(self._body, self._at.get(card) or self._held_at[card])
        return x.int("_itemNo")

    def wear_slots(self, card: str, who: int = G.KLIFF,
                   but: Collection[int] = ()) -> tuple[int, ...]:
        """The slots of this character that something can be put on in, those
        with nothing in them first. What is worn in the slots ``but`` is in
        nobody's way."""
        if card in self._off:
            at = self._in_save(card).worn_at
            return (at,) if G.who_of(at) == who else ()
        if self.why_not_wear(card, who, but):
            return ()
        got = [s for s in G.fit(self._catalog, self.item(card).key, who).slots
               if not self._why_not_slot(card, s, but)]
        return tuple(sorted(got, key=lambda s: self.wearing(s) is not None))

    def why_not_wear(self, card: str, who: int = G.KLIFF,
                     but: Collection[int] = ()) -> str:
        """Why something new, in the bag or in the storage, a special good
        or a key item can't be put on by this character, or ""."""
        if card in self._off:
            at = self._in_save(card).worn_at
            return "" if G.who_of(at) == who else tr(
                "save.save.wear_save_first", who=G.NAMES[G.who_of(at)])
        new = card in self._added
        it = self.item(card) if new else self._in_save(card)
        if it is None or card in self._stored or card in self._gone \
                or card.startswith(ON_SOMEBODY):
            return tr("save.save.not_there_now")
        if self._catalog is None:
            return tr("save.save.item_no_game_folder")
        if I.needs_dlc(self._catalog, it.key) \
                and (why := self.dlc_access(*I.DLC_TABLES).why):
            return why
        if self._catalog.entry(ITEMS, it.key) is None:
            return self._why_unknown()
        got = G.fit(self._catalog, it.key, who)
        if got.why:
            return got.why
        if it.count != 1:
            return tr("save.save.wear_stack", n=f"{it.count:,}")
        if not new and self._one_of_two(card):
            return tr("save.save.item_twin")
        if not new and (why := self._why_with_quests(card)):
            return why
        whys = [self._why_not_slot(card, s, but) for s in got.slots]
        return whys[0] if all(whys) else ""

    def _why_not_slot(self, card: str, slot: int,
                      but: Collection[int] = (), key: int = 0) -> str:
        """Why this can't be put on in this slot, or "". ``key`` is the item
        when it isn't in the save yet."""
        it = self.item(card) if card else None
        key = key if it is None else it.key
        needs = {slot, *(G.takes_too(self._catalog, key, slot) if key
                         else ())}
        for it in self.worn_by(G.who_of(slot)):
            if it.worn_at in needs and it.id not in self._on \
                    and (why := self._why_stays_on(it)):
                return tr("save.save.wear_stays_on", item=it.title, why=why)
            if it.worn_at != slot and it.id != card \
                    and it.worn_at not in but and slot in G.takes_too(
                        self._catalog, it.key, it.worn_at):
                return tr("save.save.wear_slot_taken", item=it.title)
        return ""

    def _why_stays_on(self, it: SavedItem) -> str:
        """Why something worn can't go where the game puts it, if there is
        room, or ""."""
        if self._catalog is None:
            return tr("save.save.item_no_game_folder")
        if self._catalog.entry(ITEMS, it.key) is None:
            return self._why_unknown()
        if self._home(it.id) not in (BAG, *_SHOWN):
            return tr("save.save.off_not_in_bag")
        return tr("save.save.item_twin") if self._one_of_two(it.id) \
            else self._why_with_quests(it.id)

    def why_not_take_off(self, card: str) -> str:
        """Why something worn can't be taken off, or ""."""
        if card in self._on:
            return ""
        it = next((it for it in (*self.worn, *self._ridden)
                   if it.id == card and card not in self._off
                   and card not in self._gone), None)
        if it is None:
            return tr("save.save.not_there_now")
        if why := self._why_stays_on(it):
            return why
        try:
            self._slot_off(card)
        except SaveProblem as e:
            return str(e)
        return ""

    def _slot_off(self, card: str) -> tuple[int, int]:
        """The slot that something worn gets where it goes, and which
        inventory that is: the storage when the bag is full, also when it is
        so only by the way the game counts big stacks. Raises
        :class:`SaveProblem` when both are, so that nothing gets lost."""
        if (home := self._home(card)) != BAG:
            if (slot := self._first_free(home)) is None:
                raise SaveProblem(tr("save.save.off_not_in_bag"))
            return slot, home
        try:
            slot = self._free_slot()
            fill = self.fill()
            if fill.size is None or fill.split < fill.size:
                return slot, BAG
            full = tr("save.save.bag_over", used=f"{fill.split:,}",
                      size=f"{fill.size:,}")
        except SaveProblem as e:
            full = str(e)
        it = self._in_save(card)
        why = "" if self._stores(it.key)[0] else tr(_NOT_KEPT)
        try:
            if not why:
                return self._free_slot(STORAGE), STORAGE
        except SaveProblem as e:
            why = str(e)
        raise SaveProblem(" ".join((
            tr("save.save.off_no_room", item=it.title), full, why)))

    def comes_off(self, card: str) -> bool:
        """Whether something worn can be taken off as such, if there is
        room. Then there is no need to delete it while it is worn."""
        if card in self._on:
            return True
        it = self._in_save(card)
        return card.startswith(ON_SOMEBODY) and it is not None \
            and self._catalog is not None \
            and self._catalog.entry(ITEMS, it.key) is not None \
            and self._home(card) in (BAG, STORAGE, *_SHOWN) \
            and not self._one_of_two(card)

    def wear(self, card: str, slot: int | None = None, who: int = G.KLIFF
             ) -> None:
        """Put something on. What is worn in the slot goes where that was,
        or where else the game puts it, and so does what is in the other hand
        when it takes both. Without ``slot`` it is the first of
        this character's that :meth:`wear_slots` gives. Raises
        :class:`SaveProblem`."""
        who = who if slot is None else G.who_of(slot)
        if why := self.why_not_wear(card, who):
            raise SaveProblem(why)
        slots = self.wear_slots(card, who)
        slot = slots[0] if slot is None else slot
        if slot not in slots:
            raise SaveProblem(self._why_not_slot(card, slot)
                              or G.no_slot(who))
        with self._all_or_nothing():
            if card in self._off:
                self._put_back_on(card)
                return
            for other, at in list(self._on.items()):
                if other in self._on and (other == card or at == slot):
                    self._unwear(other, alone=at == slot)
            was = self.wearing(slot)
            self._on[card] = slot
            if was is not None:
                self._off[was.id] = self._instead(was.id, card)
            for it in self.worn_by(who):    # what came back just now
                if it.id not in self._on and slot in G.takes_too(
                        self._catalog, it.key, it.worn_at):
                    to, home = self._slot_off(it.id)
                    self._off[it.id] = to, card, home
            for at in G.takes_too(self._catalog, self.item(card).key, slot):
                for other in [c for c, s in self._on.items() if s == at]:
                    self._unwear(other, alone=True)
                if (was := self.wearing(at)) is not None:
                    to, home = self._slot_off(was.id)
                    self._off[was.id] = to, card, home

    def _instead(self, was: str, card: str) -> tuple[int, str, int]:
        """Where what is worn goes when ``card`` takes its place: to the
        slot of that, unless the bag of the game doesn't have it."""
        home, slot = self._home(card), (self._slots | self._shown_slots)[card]
        if self._home(was) == home and slot != _NO_SLOT and (
                home != BAG or slot < (self._bag_size() or 0)):
            return slot, card, home
        slot, home = self._slot_off(was)
        return slot, card, home

    def take_off(self, card: str) -> None:
        """Put something worn where the game puts it. Raises :class:`SaveProblem`."""
        if why := self.why_not_take_off(card):
            raise SaveProblem(why)
        with self._all_or_nothing():
            if card in self._on:
                self._unwear(card)
            else:
                slot, place = self._slot_off(card)
                self._off[card] = slot, "", place

    def _unwear(self, card: str, alone: bool = False) -> None:
        """Take back that something is put on. What it took the place of is
        worn again, and what was put on where that is too comes off, unless
        ``alone``: then something else goes there."""
        back = [c for c, (_n, instead, _to) in self._off.items()
                if instead == card]
        for c in back:
            del self._off[c]
        if (a := self._added.get(card)) is None:
            if card.startswith("store/") \
                    and (why := self._why_not_again(card)):
                raise SaveProblem(why)
            self._make_way(card)
        elif a.slot == _NO_SLOT or a.slot in self._taken_in(a.place) \
                or a.place not in _SHOWN and a.slot >= (
                self.storage_fills if a.place == STORAGE
                else self._bag_size()):
            # it was worn, so something else could have its slot
            place, free = a.place, self._first_free(a.place)
            if free is None and place == BAG and self._stores(a.offer.key)[0]:
                place = STORAGE
                with contextlib.suppress(SaveProblem):
                    free = self._free_slot(STORAGE)
            if free is None:
                raise SaveProblem(tr("save.save.move_back_no_slot",
                                     item=self.item(card).title))
            self._added[card] = replace(a, slot=free, place=place)
            self._slots[card] = free
        del self._on[card]
        for c in () if alone else back:
            self._clear(c)

    def _clear(self, card: str) -> None:
        """Take back what is put on in the slots that something takes which
        is worn in the save, and what takes its slot."""
        it = self._in_save(card)
        needs = {it.worn_at, *G.takes_too(self._catalog, it.key, it.worn_at)}
        for c, s in list(self._on.items()):
            if c in self._on and not needs.isdisjoint((s, *G.takes_too(
                    self._catalog, self._key_of(c), s))):
                self._unwear(c)

    def _put_back_on(self, card: str) -> None:
        """Take back that something worn is taken off or taken out, and what
        is worn there instead."""
        self._off.pop(card, None)           # its slot may be needed
        self._gone.pop(card, None)
        if card.startswith(H.RIDDEN):
            mount, slot = H.card_of(card)
            self._edits.pop((mount, f"{H.GEAR}{slot}"), None)
            return
        self._clear(card)

    # -- the mounts' ----------------------------------------------------

    def add_mount(self, key: int) -> str:
        """Add a horse or another mount; gives its card. Raises
        :class:`SaveProblem`."""
        if why := self.mounts.why_not_add(key) or self._no_number():
            raise SaveProblem(why)
        return self.mounts.add(key)

    def more_pet_places(self) -> None:
        """Give the places for pets that finished challenges give and the
        save doesn't have."""
        if self.mounts.lost_keys():
            self._edits[H.PLACES, H.NEW] = 1

    def add_comrade(self, card: str) -> None:
        """Put a lost comrade back, or add the machine. Raises
        :class:`SaveProblem`."""
        if why := self.comrades.why_not_add(card) or self._no_number():
            raise SaveProblem(why)
        self.comrades.add(card)

    def finish_job(self, card: str) -> None:
        """Have a job of the camp's people nearly done. Raises
        :class:`SaveProblem`."""
        if why := self.comrades.why_not_finish(card):
            raise SaveProblem(why)
        self.comrades.finish(card)

    def build_house(self, key: int, on: bool = True) -> None:
        """Have a house of the DLC's, or not after all. Raises
        :class:`SaveProblem`."""
        if on and (why := self.houses.why_not(key)):
            raise SaveProblem(why)
        self.houses.set(key, on)

    def why_not_building(self, name: str) -> str:
        """Why a building of the camp can't be built, or ""."""
        return self.buildings.why_not(name, self.camp_place, self.camp_change)

    def set_building(self, name: str, on: bool = True) -> None:
        """Have a building of the camp, or not after all. Raises
        :class:`SaveProblem`."""
        if on and (why := self.why_not_building(name)):
            raise SaveProblem(why)
        self.buildings.set(name, on)

    @property
    def house_stayed(self) -> bool:
        """Whether the camp is in the city and the player's house at it isn't,
        without the changes."""
        if self._house_stayed is None:
            self._house_stayed = self._camp_was.spot is L.CITY \
                and PL.stayed(self._body)
        return self._house_stayed

    @property
    def moves_house(self) -> bool:
        """Whether the changes move it, by themselves or along with the
        camp."""
        if self.camp_place.spot is not L.CITY:
            return False
        return _HOUSE in self._edits and self.house_stayed \
            or self.moves_camp and PL.stayed(self._body)

    def move_house(self, on: bool = True) -> None:
        """Have the house at the camp move to where the camp is. Raises
        :class:`SaveProblem`."""
        if not on:
            self._edits.pop(_HOUSE, None)
        elif not self.house_stayed or self.camp_place.spot is not L.CITY:
            raise SaveProblem(tr("save.save.not_there_now"))
        else:
            self._edits[_HOUSE] = 1

    def why_not_mount(self, card: str) -> str:
        """Why a mount can't be changed, or ""."""
        m = self.mounts.mount(card)
        if m is None:
            return tr("save.save.not_there_now")
        return self.mounts.note or (
            self.dlc_access(*H.DLC_TABLES).why if m.kind.dlc else "")

    def why_not_call(self, card: str, who: int) -> str:
        """Why a mount can't come when this character calls, or "". The one
        that comes now changes too."""
        had = self.mounts.called_by(card, who)
        return self.why_not_mount(card) \
            or self.mounts.why_not_call(card, who) \
            or (self.why_not_mount(had) if had not in ("", card) else "")

    def set_mount_rider(self, card: str, who: int) -> None:
        """Have a mount come when this character calls. Raises
        :class:`SaveProblem`."""
        if why := self.why_not_call(card, who):
            raise SaveProblem(why)
        self.mounts.set_rider(card, who)

    def set_mount_gear(self, card: str, slot: int, key: int) -> None:
        """Have a mount wear a new piece, or the one again that it wears in
        the save. That goes to the bag for a new one, or to the storage when
        the bag has no room. Raises :class:`SaveProblem`."""
        if why := self.why_not_mount(card):
            raise SaveProblem(why)
        name = f"{H.GEAR}{slot}"
        old = f"{H.RIDDEN}{card.removeprefix(H.CARD)}/{slot}"
        was = self._in_save(old)
        if was is not None and was.key == key:
            with self._all_or_nothing():
                self._put_back_on(old)
            return
        if why := self.mounts.fits(card, slot).get(
                key, tr("save.save.not_there_now")):
            raise SaveProblem(why)
        with self._all_or_nothing():
            if (card, name) not in self._edits:
                if why := self._no_number():
                    raise SaveProblem(why)
                if slot in self.mounts.mount(card).gear:
                    if why := self.why_not_take_off(old):
                        raise SaveProblem(why)
                    to, place = self._slot_off(old)
                    self._off[old] = to, f"{card}|{name}", place
            self._edits[card, name] = key

    def off_mount(self, card: str, slot: int) -> None:
        """Take off what a mount wears there: a new piece is gone again, and
        what the save has goes to the bag. Raises :class:`SaveProblem`."""
        if (card, name := f"{H.GEAR}{slot}") in self._edits:
            self.undo(f"{card}|{name}")
            return
        self.take_off(f"{H.RIDDEN}{card.removeprefix(H.CARD)}/{slot}")

    def off_a_mount(self, card: str, slot: int) -> SavedItem | None:
        """What the mount wears there in the save when it was taken off and
        nothing is worn instead."""
        old = f"{H.RIDDEN}{card.removeprefix(H.CARD)}/{slot}"
        if (old in self._off or old in self._gone) \
                and (card, f"{H.GEAR}{slot}") not in self._edits:
            return self._in_save(old)
        return None

    def _undo_mount(self, card: str, name: str) -> None:
        with self._all_or_nothing():
            if name in (H.RIDER, H.NEW):
                self.mounts.take_back_rider(card)
            for k in [k for k in self._edits if k[0] == card
                      and name in (k[1], H.NEW)]:
                del self._edits[k]
            for c in [c for c, (_n, instead, _to) in self._off.items()
                      if instead == f"{card}|{name}"]:
                del self._off[c]

    @contextmanager
    def _all_or_nothing(self) -> Iterator[None]:
        """Leave the changes as they were when one can't be made."""
        was = self.changes_now()
        try:
            yield
            self._check_worn()
        except Exception:
            self.bring_back(was)
            raise

    def _check_worn(self) -> None:
        """That nothing is in a slot that something else that is worn takes
        too, when one of them was put on: the other may have come back. Raises
        :class:`SaveProblem`."""
        worn = self.worn
        for it in worn:
            too = G.takes_too(self._catalog, it.key, it.worn_at)
            if any(o.worn_at in too and (it.id in self._on
                                         or o.id in self._on) for o in worn):
                raise SaveProblem(tr("save.save.wear_slot_taken",
                                     item=it.title))

    def _why_not_again(self, card: str) -> str:
        """Why something that was taken out can't come back, or ""."""
        it, place = self._in_save(card), self._home(card)
        if place == STORAGE and self._edits.get(_CAMP) == 0 \
                and self._slots[card] >= self._small_size:
            return trn("save.save.storage_past_small", 1,
                       slots=f"{self._small_size:,}", items=it.title)
        if place in (BAG, STORAGE) and self._stores(it.key)[1] > 1 and any(
                other.key == it.key and (other.added or other.moved)
                for other in self._things(place)):
            return tr("save.save.back_two_stacks", item=it.title)
        return ""

    def _quests_wait(self) -> bool:
        """Whether the save may have quests or challenges that were completed
        or reset here and that the game hasn't loaded yet, without reading
        its tables: :meth:`_quests_changed`, or some step began at the last
        moment there is, which may be a challenge."""
        if self._catalog is None:
            return False
        try:
            block = self._body.block("QuestSaveData")
            last = QE.newest(block)
            return self._quests_changed() or any(
                x.int("_state") == Q.RUNS
                and 0 < last == x.int("_branchedTime", 0)
                for x in block.list("_missionStateList"))
        except (F.UnknownSave, LookupError, AttributeError, TypeError):
            return False

    def _quests_changed(self) -> bool:
        """The same for quests alone: some step is finished and hasn't the
        mark the game gives such a one, or a quest waits for nothing but
        itself."""
        try:
            block = self._body.block("QuestSaveData")
            return any(
                x.int("_state") == Q.FINISHED and Q.OVER.to_bytes(4, "little")
                not in (x.raw("_usedTagList") or b"")
                for x in block.list("_missionStateList")) or any(
                x.int("_state") == Q.WAITS
                and x.int("_delayedFromQuestKey") == x.int("_questKey")
                for x in block.list("_questStateList"))
        except (F.UnknownSave, LookupError, AttributeError, TypeError):
            return False

    def read_ahead(self) -> None:
        """Read what the window would stop for when it asks for it."""
        _ = self._camp_was
        if self._catalog is not None:
            R.read(self._catalog)

    def danger(self, cancelled: Callable[[], bool] = lambda: False) -> str:
        """Why the save may not be loaded in the game as it is, or "": quests
        completed here may ask for another character, or nobody can tell. It
        takes as long as :meth:`open_journal` when there are such quests, and
        no time when there are none."""
        changed = self._quests_changed()
        if self.journal is None and changed and self._catalog is not None:
            try:
                self.open_journal(cancelled)
            except LoadCancelled:
                raise
            except Exception as e:  # noqa: BLE001 - then nobody can tell
                logger.warning("save: its quests not looked at: %s: %s",
                               type(e).__name__, e)
        work = self.journal.work if self.journal is not None else None
        if changed and (work is None or work.shut or not work.book.quests):
            return QE.UNSURE
        return work.danger if work is not None else ""

    def _with_handed(self, edits: dict[tuple[str, str], int],
                     added: list[_Added], plan: Q.Finish,
                     moves: dict[str, int]
                     ) -> tuple[dict[tuple[str, str], int], list[_Added]]:
        """These changes to the bag, and what the quests that are completed
        need in it. It isn't kept anywhere, so it goes when they do. When the
        bag is full, what no quest takes goes to the storage. ``moves`` are
        the things that go there from the bag."""
        edits, added = dict(edits), list(added)
        there = Counter(islice(plan.stray, self.journal.space().gifts))
        numbers = I.free_numbers(
            self._numbers | {a.number for a in added}, self._about.counter)
        for key, n in plan.added.items():
            thing = self.journal.work.book.works.things[key]
            if key == COPPER:
                edits[MONEY, MONEY] = self.money.value + n
                continue
            if thing.bag != I.BAG:
                continue                    # the Journal puts those in
            for it in self.bag:
                more = min(n, thing.stack - it.count) \
                    if it.key == key and thing.stack > 1 else 0
                if more > 0:
                    n -= more
                    if it.added:
                        at = added.index(self._added[it.id])
                        added[at] = replace(added[at], count=it.count + more)
                    else:
                        edits[it.id, COUNT] = it.count + more
            for i in range(0, n, thing.stack):
                place = STORAGE if there[key] > 0 else BAG
                there[key] -= 1
                taken, size = (
                    self._kept_in(place, moves),
                    self._room[1] if place == BAG
                    else self.storage_fills)
                taken = taken | {a.slot for a in added if a.place == place}
                added.append(_Added(
                    thing.offer, next(i for i in range(size)
                                      if i not in taken), next(numbers),
                    min(thing.stack, n - i), thing.offer.level, place))
        return edits, added

    def _title(self, x: F.Obj) -> str:
        key = x.int("_itemKey")
        return self._catalog.item_title(key) if self._catalog is not None \
            else tr("save.save.item_number", number=key)

    def _read_money(self, bag: F.Obj) -> tuple[Setting | None, str]:
        got = _coppers(bag)
        if len(got) != 1 or not got[0][1].has("_stackCount"):
            return None, tr("save.save.money_no_stack")
        i, x = got[0]
        self._at[MONEY] = (*self._path, i)
        now = x.int("_stackCount")
        return Setting(MONEY, tr("save.save.money"), now, now, 0,
                       max(MOST_COPPER, now), step=100,
                       unit=tr("save.save.money_unit"),
                       hint=tr("save.save.money_hint")), ""

    def _read_things(self, name: str, path: tuple, held: list[F.Obj],
                     numbers: Counter) -> tuple[SavedItem, ...]:
        """The things in the bag or in the storage. ``numbers`` are those of
        both."""
        things = [(i, x) for i, x in enumerate(held)
                  if x.type.name == "ItemSaveData" and x.has("_itemKey")]
        # quick slots can hold a whole copy of an item
        copies = {x.int("_itemNo") for b in self._body.blocks
                  if b.type.name in ("EquipmentSaveData",
                                     "MercenaryClanSaveData")
                  for x in _items(b.walk())}
        copies -= self._last_held.keys() - self._numbers_in_quick
        dlc = self.dlc_access(*I.DLC_TABLES) if any(
            I.needs_dlc(self._catalog, x.int("_itemKey"))
            for _i, x in things) else None
        out = []
        for i, x in things:
            key, no = x.int("_itemKey"), x.int("_itemNo")
            if key == COPPER:
                continue
            rule = I.rule(self._catalog, key, dlc)
            if rule.note and self._catalog is not None \
                    and self._catalog.entry(ITEMS, key) is None \
                    and not I.needs_dlc(self._catalog, key):
                rule = I.Rule(note=self._why_unknown())
            if not rule.note:
                if no in (None, _NO_NUMBER) or numbers[no] != 1:
                    rule = I.Rule(note=tr("save.save.item_twin"))
                elif no in copies:
                    rule = I.Rule(note=tr("save.save.item_in_quick_slot"))
            count, level = x.int("_stackCount", 1), x.int("_enchantLevel", 0)
            settings = []
            if rule.stack and x.has("_stackCount"):
                settings.append(Setting(
                    COUNT, tr("save.save.count"), count, count, 1,
                    max(rule.stack, count)))
            if rule.refine:
                settings.append(Setting(
                    REFINE, tr("save.save.refine_level"), level, level, 0,
                    max(rule.refine, level)))
            if name == "bag" and (no in (None, _NO_NUMBER)
                                  or numbers[no] != 1 or no in copies):
                self._stuck.add(key)
            card = f"{name}/{i}"
            self._at[card] = (*path, i)
            self._slots[card] = x.int("_slotNo", 0)
            self._since[card] = x.int("_timeWhenPushItem", 0)
            if rule.note in (tr("save.save.item_special"),
                             tr("save.save.item_adds_to_you")):
                self._rare.add(card)
            out.append(SavedItem(
                card, key, self._title(x), count, level,
                settings=tuple(settings), note=rule.note,
                stored=name == "store", **_extras(x)))
        return tuple(out)

    def _read_shown(self, kind: int, name: str, inventory: F.Obj, block: int
                    ) -> tuple[SavedItem, ...]:
        """The things of a place that can't be changed, by their slots.
        They get no place in ``_at`` or ``_slots``, so nothing that changes,
        moves or counts things can find them."""
        held = sorted(((x, (block, "_inventorylist", n, "_itemList", j))
                       for n, b in enumerate(inventory.list("_inventorylist"))
                       if b.int("_inventoryKey") == kind
                       for j, x in enumerate(b.list("_itemList"))
                       if any(_items((x,)))),
                      key=lambda at: at[0].int("_slotNo", 0))
        for i, (x, at) in enumerate(held):
            self._held_at[f"{name}/{i}"] = at
            self._shown_slots[f"{name}/{i}"] = x.int("_slotNo", 0)
        return tuple(SavedItem(
            f"{name}/{i}", x.int("_itemKey"), self._title(x),
            x.int("_stackCount", 1), x.int("_enchantLevel", 0),
            note=tr("save.save.item_only_shown"), only_shown=kind,
            **_extras(x)) for i, (x, _at) in enumerate(held))

    def _all_worn(self) -> Iterator[tuple[int, tuple, list]]:
        """Each character, the list of what they wear, and all that is in it
        with where it is."""
        block, gear = next((i, b) for i, b in enumerate(self._body.blocks)
                           if b.type.name == "EquipmentSaveData")
        yield G.KLIFF, (block, "_list"), [
            (x, (block, "_list", j)) for j, e in enumerate(gear.list("_list"))
            for x in _items((e.raw("_item"),))]
        for who, path in H.played(self._body, (G.DAMIANE, G.OONGKA)).items():
            yield who, path, [(x, (*path, j)) for j, x in enumerate(
                _part_at(self._body, path[:-1]).list(path[-1]))]

    def _read_last_held(self) -> dict[int, tuple]:
        """What the game only remembers: it is somewhere else too."""
        keys = {x.int("_itemNo"): x.int("_itemKey") for x in _items(
            _own(self._body.block("InventorySaveData")))}
        return {no: at for _who, _path, things in self._all_worn()
                for x, at in things if x.int("_slotNo", 0) in G.REMEMBERS
                and (no := x.int("_itemNo")) not in (None, _NO_NUMBER)
                and self._owners[no] == 2
                and keys.get(no) == x.int("_itemKey")}

    def _read_worn(self) -> tuple[SavedItem, ...]:
        out, last = [], set(self._last_held.values())
        for who, path, things in self._all_worn():
            self._wearers[who] = path
            fists = next((at for x, at in things
                          if x.int("_itemKey") == G.FISTS[who]), None) \
                or self._waiting_fists(who)
            if fists is not None:
                self._fists[who] = fists
            for i, (x, at) in enumerate(things):
                card = f"worn/{i + (who > G.KLIFF) * who * 1000}"
                self._held_at[card] = at
                if at != fists and at not in last:
                    out.append(replace(
                        self._refines(card, x), worn=True,
                        worn_at=G.spot(who, x.int("_slotNo", 0))))
        return tuple(out)

    def _waiting_fists(self, who: int) -> tuple | None:
        """Where the bare hands wait while there is a two-handed weapon."""
        block, bags = self._path[:2]
        return next((
            (block, bags, i, self._path[-1], j) for i, b in enumerate(
                self._body.blocks[block].list(bags))
            if b.int("_inventoryKey") == G.WAITING
            for j, x in enumerate(b.list("_itemList"))
            if x.type.name == "ItemSaveData"
            and x.int("_itemKey") == G.FISTS[who]), None)

    def _outdated(self, edits: Iterable[tuple[str, str]],
                  moves: Iterable[str]) -> list[tuple]:
        """Where the game remembers something that is changed or goes
        elsewhere. It is as well without that: when somebody has it in their
        hands again, it isn't there either."""
        cards = {card for card, _name in edits} | {
            *moves, *self._gone, *self._on, *self._off}
        return [at for no, at in self._last_held.items() if any(
            (card in self._at or card in self._held_at)
            and self._no_of(card) == no for card in cards)]

    def _bare_hands(self) -> list[tuple[tuple, int, int]]:
        """Where the bare hands are that go elsewhere with the changes, with
        the place they go to and the slot there. The game always has either
        them or a two-handed weapon on a character."""
        out, taken = [], set(self._waiting)
        for who, at in self._fists.items():
            slot = G.spot(who, G.TWO_HANDS)
            armed = self.wearing(slot) is not None
            if armed != (at[0] != self._path[0]):
                continue
            if not armed:
                out.append((at, WORN, slot))
                continue
            size = (I.room_of(self._catalog, G.WAITING) or (0, 0))[1]
            free = next((n for n in range(size) if n not in taken), None)
            if free is None:
                raise SaveProblem(tr("save.save.off_not_in_bag"))
            taken.add(free)
            out.append((at, G.WAITING, free))
        return out

    def _refines(self, card: str, x: F.Obj) -> SavedItem:
        """Something worn, of which only the refine level can be changed."""
        key, level = x.int("_itemKey"), x.int("_enchantLevel", 0)
        rule = I.rule(self._catalog, key, self.dlc_access(*I.DLC_TABLES)
                      if I.needs_dlc(self._catalog, key) else None,
                      worn=True)
        note = rule.note
        if note and self._catalog is not None \
                and self._catalog.entry(ITEMS, key) is None \
                and not I.needs_dlc(self._catalog, key):
            note = self._why_unknown()
        elif not note and self._one_of_two(card):
            note = tr("save.save.item_twin")
        elif not note and x.int("_itemNo") in self._numbers_in_quick:
            note = tr("save.save.item_in_quick_slot")
        settings = () if note or not rule.refine else (Setting(
            REFINE, tr("save.save.refine_level"), level, level, 0,
            max(rule.refine, level)),)
        return SavedItem(card, key, self._title(x), x.int("_stackCount", 1),
                         level, settings=settings, note=note, **_extras(x))

    def _read_ridden(self) -> tuple[SavedItem, ...]:
        played = {path[:-1] for path in self._wearers.values()}
        got = [x for x in H.ridden(self._body) if x[1][:3] not in played]
        self._held_at |= {card: at for card, at, _x in got}
        return tuple(SavedItem(
            card, x.int("_itemKey"), self._title(x), x.int("_stackCount", 1),
            x.int("_enchantLevel", 0), worn=True,
            note=tr("save.save.item_worn"), worn_at=x.int("_slotNo"),
            **_extras(x)) for card, _at, x in got)

    def _read_ammo(self) -> str | None:
        """The card of the stack in the bag that the slot of the arrows
        shows, or None. The save mostly names only a slot of the bag, and
        anything can lie there once the arrows are gone."""
        gear = self._body.block("EquipmentSaveData")
        at = next((x for x in (gear.list("_useItemSaveList")
                               if gear.has("_useItemSaveList") else ())
                   if x.int("_useItemReserveSlotKey") == _AMMO), None)
        if at is None or at.int("_inventoryType") != BAG:
            return None
        slot, key = at.int("_inventorySlotNo", 0), at.int("_itemKey")
        return next((it.id for it in self._bag if self._slots[it.id] == slot
                     and key in (None, it.key)
                     and K.look(self._catalog, it.key).ammo), None)

    # -- reading --------------------------------------------------------

    @property
    def money(self) -> Setting | None:
        """The money in Copper with the change in it, None when it can't be
        changed (``money_note`` says why)."""
        s = self._money
        return s and replace(s, value=self._edits.get((MONEY, MONEY),
                                                      s.value))

    @property
    def stock(self) -> dict[str, Setting]:
        """The camp's resources with the changes in them, by their cards."""
        return {card: replace(s, value=self._edits.get((card, COUNT),
                                                       s.value))
                for k, s in self._stock.settings.items()
                for card in (f"{U.CARD}{k}",)}

    @property
    def stock_note(self) -> str:
        """Why none of them can be changed, or ""."""
        return self._stock.note

    @property
    def stock_missing(self) -> tuple[tuple[str, str], ...]:
        """The ones that can't be changed, by name, and why."""
        return tuple((self._catalog.item_title(k), why)
                     for k, why in self._stock.whys.items())

    @property
    def stock_full(self) -> bool:
        """Whether :meth:`fill_stock` has nothing to do."""
        return all(s.value >= s.hi for s in self.stock.values())

    def fill_stock(self) -> None:
        """Set each of them to the most it may be."""
        for card, s in self.stock.items():
            self.set(card, COUNT, s.hi)

    @property
    def bag(self) -> tuple[SavedItem, ...]:
        """The things in the bag in its own order, without the money and
        with what was added. What moves out for rewards is still there."""
        got = [self._edited(it) for it in self._bag
               if it.id not in self._stored and it.id not in self._gone
               and it.id not in self._on]
        got += self._off_in(BAG)
        got += [self._new(card) for card, a in self._added.items()
                if a.place == BAG and card not in self._on]
        return tuple(sorted(got, key=lambda it: self.slot_of(it.id)))

    @property
    def storage(self) -> tuple[SavedItem, ...]:
        """The same of the Private Storage, with what the player moves
        there."""
        got = [self._edited(it) for it in self._chest
               if it.id not in self._gone and it.id not in self._on]
        got += [self._edited(it) for it in self._bag if it.id in self._stored]
        got += self._off_in(STORAGE)
        got += [self._new(card) for card, a in self._added.items()
                if a.place == STORAGE and card not in self._on]
        return tuple(sorted(got, key=lambda it: self.slot_of(it.id)))

    @property
    def storage_used(self) -> int:
        """How many slots of the storage are taken with the changes."""
        return len(self._taken_in(STORAGE))

    # -- as the game shows it -------------------------------------------

    @property
    def special(self) -> tuple[SavedItem, ...]:
        """The special goods with the changes. They can only be taken out or
        put on."""
        return self._shown_now(K.SPECIAL_GOODS)

    def _shown_now(self, kind: int) -> tuple[SavedItem, ...]:
        got = [self._edited(it) for it in self._shown_only[kind]
               if it.id not in self._gone and it.id not in self._on]
        got += [self._new(card) for card, a in self._added.items()
                if a.place == kind and card not in self._on]
        return tuple(sorted((*got, *self._off_in(kind)),
                            key=lambda it: self.slot_of(it.id)))

    def _off_in(self, place: int) -> list[SavedItem]:
        """What is taken off and goes to this inventory."""
        return [self._edited(it) for it in (*self._worn, *self._ridden)
                if it.id in self._off and self._home(it.id) == place]

    @property
    def special_was(self) -> tuple[SavedItem, ...]:
        """The same without the changes."""
        return self._shown_only[K.SPECIAL_GOODS]

    @property
    def key_items(self) -> tuple[SavedItem, ...]:
        """The key items, the same way."""
        return self._shown_now(K.KEY_ITEMS)

    @property
    def key_items_was(self) -> tuple[SavedItem, ...]:
        """The same without the changes."""
        return self._shown_only[K.KEY_ITEMS]

    def listed(self, place: int = BAG) -> tuple[SavedItem, ...]:
        """What the list of the bag or the storage shows, in the game's
        order: by price, and in the bag the special goods and the key items
        come first. Another count or refine level moves nothing."""
        def by_price(things: tuple[SavedItem, ...]) -> list[SavedItem]:
            return sorted(things, key=lambda it: K.look(
                self._catalog, it.key).rank)
        if place == STORAGE:
            return tuple(by_price(self.storage))
        return tuple(it for part in (self.special, self.key_items, self.bag)
                     for it in by_price(part))

    @property
    def ammo(self) -> SavedItem | None:
        """The stack that the slot of the arrows shows, None when there is
        none or it leaves the bag."""
        return None if self._ammo is None or self._ammo in self._stored \
            or self._ammo in self._on else self.item(self._ammo)

    def shown(self, it: SavedItem) -> K.Shown:
        """All that is drawn of one of this save's things."""
        of = K.look(self._catalog, it.key)
        look = K.Shown(
            K.colour(of, None if it.worn else it.only_shown or
                     (STORAGE if it.stored else BAG)),
            of.tabs, of.kind, refine=it.refine)
        if it.worn:
            return replace(look, sockets=it.sockets, uses=of.uses)
        return replace(
            look, count=it.count if of.stack > 1 or it.count > 1 else None,
            sign=of.sign, cage=of.cage, new=it.new and not self.seen,
            unread=bool(of.reads) and self._read.isdisjoint(of.reads),
            slots=K.slots_for(of.stack, it.count))

    @property
    def coins(self) -> int | None:
        """The money in the bag in Copper with the change in it, also when it
        can't be changed; None when there is none."""
        if self.money is not None:
            return self.money.value
        return sum(self._coins) if self._coins else None

    def shown_money(self) -> K.Shown:
        """All that is drawn of the money: the number is its Silver, or the
        Copper when that is all."""
        of, n = K.look(self._catalog, COPPER), self.coins or 0
        return K.Shown(K.colour(of, BAG), of.tabs, of.kind,
                       count=n // 100 or n, sign=of.sign, cage=of.cage,
                       slots=K.slots_for(of.stack, n))

    @property
    def seen(self) -> bool:
        """Whether the changes take the "!" from everything."""
        return _ALL_SEEN in self._edits

    @property
    def marked(self) -> int:
        """How many things have the "!" of a new one in the save."""
        return len(self._marked)

    def mark_seen(self) -> None:
        """Take the "!" from all things in the bag and the storage, what is
        added here too."""
        if self._marked or self._added:
            self._edits[_ALL_SEEN] = 1

    def fill(self) -> K.Fill:
        """The numbers under the bag with the changes."""
        coins = [self.money.value] if self.money else self._coins
        stack = K.look(self._catalog, COPPER).stack
        bag = self.bag
        return K.Fill(
            len(bag) + len(coins), len(self.key_items),
            None if self.bag_note else self._bag_size(),
            sum(self.shown(it).slots for it in bag)
            + sum(K.slots_for(stack, n) for n in coins))

    def money_slots(self) -> tuple[int, int]:
        """How many slots the game counts the money as, and how much of it
        goes in one, in Copper."""
        stack = K.look(self._catalog, COPPER).stack
        return (K.slots_for(stack, self.money.value) if self.money else 1,
                stack)

    def takes_most(self) -> list[tuple[str, int]]:
        """The three things in the bag that take the most slots, and how
        many. What takes only one isn't among them."""
        got = [(it.title, self.shown(it).slots) for it in self.bag]
        got.append((tr("save.save.money"), self.money_slots()[0]))
        return sorted((g for g in got if g[1] > 1),
                      key=lambda g: -g[1])[:3]

    def _new(self, card: str) -> SavedItem:
        """An added item as one of the bag's, or worn."""
        a = self._added[card]
        s = self._choice(a.offer, a.count, a.level)
        return SavedItem(card, a.offer.key,
                         self._catalog.item_title(a.offer.key), a.count,
                         a.level, settings=(self._hinted(a.offer.key, s),)
                         if s else (), added=True,
                         about=self._held(a.offer) if X.of_offer(a.offer)
                         == self._new_has(a.offer) else "",
                         stored=a.place == STORAGE and card not in self._on,
                         only_shown=a.place if a.place in _SHOWN
                         and card not in self._on else 0,
                         worn=card in self._on, worn_at=self._on.get(card),
                         new=card not in self._on,
                         sockets=X.of_offer(a.offer))

    def _new_has(self, offer: I.Offer) -> tuple[int, ...]:
        """What the game puts in the sockets of a new one."""
        return X.of_offer(I.offers(self._catalog).items[offer.key])

    def _held(self, offer: I.Offer) -> str:
        """The abyss gear a new one has, which the game puts in it."""
        held = [self._catalog.item_title(k) for k in offer.held if k]
        if not held:
            return ""
        return tr("save.save.new_has_gear", items=in_a_row(held)) \
            if len(held) > 1 else \
            tr("save.save.new_has_one_gear", item=held[0])

    @staticmethod
    def _choice(offer: I.Offer, count: int, level: int) -> Setting | None:
        """What can be chosen of a new item."""
        if offer.stack > 1:
            return Setting(COUNT, tr("save.save.count"), count, None, 1,
                           offer.stack)
        if offer.refine:
            return Setting(REFINE, tr("save.save.refine_level"), level, None,
                           0, offer.refine)
        return None

    def _edited(self, it: SavedItem) -> SavedItem:
        if (held := self._edits.get((it.id, SOCKETS))) is not None:
            it = replace(it, sockets=held)
        if (dyes := self._edits.get((it.id, DYES))) is not None:
            it = replace(it, dyes=dyes)
        mine = {s.name: v for s in it.settings
                if (v := self._edits.get((it.id, s.name))) is not None}
        if it.id in self._stored:
            it = replace(it, stored=True, moved=True)
        elif it.id in self._on:
            it = replace(it, worn=True, worn_at=self._on[it.id],
                         only_shown=0, stored=False)
        elif it.id in self._off:
            home = self._home(it.id)
            it = replace(it, worn=False, worn_at=None,
                         stored=home == STORAGE, note=tr(
                "save.save.item_only_shown") if home in _SHOWN else
                "" if it.settings else tr("save.save.item_taken_off"),
                only_shown=home if home in _SHOWN else 0)
        if not mine:
            return it
        it = replace(it, settings=tuple(
            self._hinted(it.key, replace(s, value=mine.get(s.name, s.value)))
            for s in it.settings))
        return replace(
            it, count=mine.get(COUNT, it.count),
            refine=mine.get(REFINE, it.refine))

    def _hinted(self, key: int, s: Setting) -> Setting:
        """This setting of the item ``key``. A count above what goes on one
        stack in the game says what that may mean."""
        stack = K.look(self._catalog, key).stack
        slots = K.slots_for(stack, s.value) if s.name == COUNT else 1
        return s if slots == 1 else replace(s, hint=tr(
            "save.save.count_takes_slots", stack=f"{stack:,}",
            slots=f"{slots:,}"))

    def item(self, card: str) -> SavedItem | None:
        if card in self._added:
            return self._new(card)
        it = self._in_save(card) if card not in self._gone else None
        return self._edited(it) if it is not None else None

    def slot_of(self, card: str) -> int | None:
        """The slot it is in, where it is not worn, with what the player
        chose."""
        if card in self._off:
            return self._off[card][0]
        return self._stored.get(card, self._slots.get(
            card, self._shown_slots.get(card)))

    def place_of(self, card: str) -> tuple[int, int] | None:
        """Where something is once the save is written: its slot, and WORN or
        the inventory. None when there is no such thing any more."""
        it = self.item(card)
        if it is None:
            return None
        if it.worn:
            return it.worn_at, WORN
        if (slot := self._moves().get(card)) is not None:
            return slot, STORAGE
        return self.slot_of(card), self._place(card) \
            if card in self._added else self._home(card)

    def in_slot(self, slot: int, place: int = BAG) -> str | None:
        """The card of what is in this slot of an inventory, or worn there."""
        return next((it.id for it in (
            self.worn if place == WORN else self.bag if place == BAG
            else self.storage if place == STORAGE
            else self._shown_now(place))
            if (it.worn_at if place == WORN else self.slot_of(it.id)) == slot),
            None)

    def search(self, text: str, only_shown: bool = False
               ) -> list[SavedItem]:
        """The bag's, the storage's and then the worn items whose name holds
        every word. With ``only_shown`` the special goods and the key items
        come before them, and the lists are in the game's order."""
        words = text.casefold().split()
        things = (*self.listed(), *self.listed(STORAGE)) if only_shown \
            else (*self.bag, *self.storage)
        return [it for it in (*things, *self.worn)
                if all(w in it.title.casefold() for w in words)]

    def _setting(self, card: str, name: str) -> Setting:
        if card == MONEY:
            s = self.money
        elif card.startswith(U.CARD):
            s = self.stock.get(card)
        else:
            it = self.item(card)
            s = next((s for s in it.settings if s.name == name), None) \
                if it is not None else None
        if s is None or s.name != name:
            raise SaveProblem(tr("save.save.cant_change"))
        return s

    def changes(self) -> list[Change]:
        """Every change as a sentence, in the order they were made, the
        items that were added last."""
        self.settle()
        out: list[Change] = []
        lines: set[str] = set()             # the skills' so far
        for (card, name), value in self._edits.items():
            if card.startswith(N.CARD):
                continue
            if card.startswith(T.CARD):
                line = self.skills.line_of(card, name)
                if line and line not in lines:
                    lines.add(line)
                    out.append(Change(f"{line}|{T.LEVEL}",
                                      self.skills.change_text(line), line))
                continue
            if card.startswith(M.CARD):
                if text := self.map.change_text(card):
                    out.append(Change(f"{card}|{name}", text, card))
                continue
            if card.startswith(H.CARD):
                out.append(Change(f"{card}|{name}", self.mounts.change_text(
                    card, name), card))
                continue
            if card.startswith(CR.CARD):
                out.append(Change(f"{card}|{name}", self.comrades.change_text(
                    card, self.place_name), card))
                continue
            if card.startswith(HO.CARD):
                house = self.houses.houses[int(card.removeprefix(HO.CARD))]
                out.append(Change(f"{card}|{name}", tr(
                    "save.houses.change", name=self.place_name(house.place)),
                    card))
                continue
            if card.startswith(BD.CARD):
                out.append(Change(f"{card}|{name}", tr(
                    "save.plan.change", name=tr(
                        CP.NAMES[card.removeprefix(BD.CARD)])), card))
                continue
            if card == PL.CARD:
                out.append(Change(f"{card}|{name}", tr(
                    "save.plot.change"), card))
                continue
            if card == H.PLACES:
                out.append(Change(f"{card}|{name}", trn(
                    "save.animals.change_places", self.mounts.lost_places()),
                    card))
                continue
            if card.startswith(P.CARD):
                if got := self.people.change(card, name):
                    out.append(Change(f"{got[0]}|{name}", got[1], got[0]))
                continue
            if card == C.CARD:
                out.append(Change(f"{card}|{name}", tr(
                    "save.save.change_camp_full" if value
                    else "save.save.change_camp_back",
                    before=f"{self.storage_size:,}",
                    after=f"{self.storage_next:,}"), card))
                continue
            if card == L.CARD:
                out.append(Change(f"{card}|{name}", tr(
                    _MOVED_TO[self.camp_place.spot.name]), card))
                continue
            if card == TM.CARD:
                clock = self.clock
                late = TM.to_clock(TM.next_at(clock.raw, value))[0] \
                    > TM.to_clock(clock.raw)[0]
                out.append(Change(f"{card}|{name}", tr(
                    "save.save.change_time_next_day" if late else
                    "save.save.change_time", before=clock.text,
                    after=f"{value:02d}:00"), card))
                continue
            if card.startswith(FI.CARD):
                know = int(card.removeprefix(FI.CARD))
                was = self._caught().get(know, 0)
                out.append(Change(f"{card}|{name}", tr(
                    "save.fish.change_line" if was else "save.fish.new_line",
                    fish=self.journal.book.entries[know].name,
                    before=f"{was:.1f}", after=f"{value / 10:.1f}"), card))
                continue
            if card == B.CARD:
                before, after = f"{self.bag_size:,}", f"{value:,}"
                out.append(Change(f"{card}|{name}", tr(
                    "save.save.change_bag", before=before, after=after),
                    card))
                continue
            if card == SEEN:
                out.append(Change(f"{card}|{name}", tr(
                    "save.save.change_seen"), card))
                continue
            if name == SOCKETS:
                if card not in self._gone:
                    out.append(self._sockets_change(
                        card, self._in_save(card).sockets, value))
                continue
            if name == DYES:
                if card not in self._gone:
                    out.append(Change(f"{card}|{DYES}", tr(
                        "save.save.change_dyes" if value else
                        "save.save.change_dyes_off",
                        item=self.item(card).title), card))
                continue
            s = self._setting(card, name)
            if card == MONEY:
                text = tr("save.save.change_money",
                          before=money_text(s.original),
                          after=money_text(s.value))
            elif card.startswith(U.CARD):
                text = tr("save.save.change_stock", item=s.label,
                          before=f"{s.original:,}", after=f"{s.value:,}")
            else:
                stored = self.item(card).stored
                text = tr({
                    (COUNT, False): "save.save.change_count",
                    (COUNT, True): "save.save.change_count_stored",
                    (REFINE, False): "save.save.change_refine",
                    (REFINE, True): "save.save.change_refine_stored",
                }[name, stored], item=self.item(card).title,
                    before=s.original_text, after=s.text)
            out.append(Change(f"{card}|{name}", text, card))
        if self.journal is not None:
            out += [Change(f"{card}|{N.ON}", text, card)
                    for card, text in self.journal.changes()]
        for card, a in self._added.items():
            title = self._catalog.item_title(a.offer.key)
            stored = a.place == STORAGE
            if a.offer.stack > 1:
                text = tr("save.save.change_added_count_stored" if stored
                          else "save.save.change_added_count", item=title,
                          count=f"{a.count:,}")
            elif a.offer.refine:
                text = tr("save.save.change_added_refine_stored" if stored
                          else "save.save.change_added_refine", item=title,
                          level=a.level)
            else:
                text = tr("save.save.change_added_stored" if stored
                          else "save.save.change_added", item=title)
            out.append(Change(f"{card}|{ADDED}", text, card))
            if (now := X.of_offer(a.offer)) != (new := self._new_has(a.offer)):
                out.append(self._sockets_change(card, new, now))
        out += [Change(f"{card}|{MOVED}", tr(
            "save.save.change_moved", item=self.item(card).title), card)
            for card in self._stored]
        for card in self._gone:
            it = self._in_save(card)
            out.append(Change(f"{card}|{REMOVED}", tr(
                "save.save.change_removed_count", item=it.title,
                count=f"{it.count:,}") if it.count > 1 else tr(
                "save.save.change_removed", item=it.title), card))
        out += [Change(f"{card}|{PUT_ON}", tr(
            "save.save.change_put_on", item=self.item(card).title), card)
            for card in self._on]
        out += [Change(f"{card}|{TAKEN_OFF}", tr(
            "save.save.change_off_to_storage" if to == STORAGE else
            "save.save.change_taken_off", item=self.item(card).title), card,
            bool(instead)) for card, (_n, instead, to) in self._off.items()]
        if n := len(self.making_room()):
            out.append(Change(f"{ROOM}|{MOVED}", trn(
                "save.save.change_room", n), ROOM, True))
        return out

    def settle(self) -> int:
        """Take out what can't be there without a change that was taken
        back: a quest still needs it to be found in the game then. Gives how
        many things went; :meth:`went` says which."""
        met = self.people.settle() if self.people is not None else 0
        found = self.journal.settle() if self.journal is not None else 0
        why = self.why_not_go() if self.goes_to_camp else ""
        if why:
            self.go_to_camp(False)
            self._stays = tr("save.save.went_place_unknown") \
                if self.camp_place.spot is None \
                else tr("save.save.went_place", why=why)
        self._went += Counter(met=met, found=found)
        camp = self._settle_camp()
        self._went_camp += camp
        return met + found + bool(why) + len(camp)

    def _settle_camp(self) -> list[str]:
        """Take out houses, the machine and pets that another change had
        made possible; gives what they are called."""
        out = []
        if _HOUSE in self._edits and not self.moves_house:
            out.append(tr("save.plot.title"))
            self.move_house(False)
        for card, name in list(self._edits):
            if name == BD.ON:
                what = card.removeprefix(BD.CARD)
                if self.why_not_building(what):
                    out.append(tr(CP.NAMES[what]))
                    self.buildings.set(what, False)
            elif name == HO.BUILD and self.houses is not None:
                key = int(card.removeprefix(HO.CARD))
                # save() says why when it is the DLC
                if not self.dlc_access(*HO.DLC_TABLES).why \
                        and self.houses.why_not(key):
                    out.append(self.place_name(self.houses.houses[key].place))
                    self.houses.set(key, False)
            elif name == CR.BACK and self.comrades is not None \
                    and self.comrades.lacks_research(card):
                out.append(self.comrades.comrade(card).who.name)
                del self._edits[card, name]
        if self.mounts is None:
            return out
        pets = [card for card, name in self._edits
                if name == H.NEW and card != H.PLACES
                and (m := self.mounts.mount(card)) is not None
                and m.kind.group == H.PETS and m.kind.counted]
        while pets:
            taken, most = self.mounts.room(H.PETS)
            if taken <= most:
                break
            card = pets.pop()               # the newest first
            out.append(self.mounts.mount(card).title)
            self._undo_mount(card, H.NEW)
        return out

    def went(self) -> str:
        """What :meth:`settle` took out since this was asked before, as a
        sentence, or ""."""
        met, found = self._went["met"], self._went["found"]
        stays, self._stays = self._stays, ""
        camp, self._went_camp = self._went_camp, []
        if camp:
            stays = " ".join(filter(None, (stays, tr(
                "save.save.went_camp", names=", ".join(camp)))))
        self._went.clear()
        if found and met:
            text = trn("save.save.went_one_known_and_met" if found == 1
                       else "save.save.went_known_and_met", met,
                       known=f"{found:,}")
        elif found:
            text = trn("save.save.went_known", found)
        else:
            text = trn("save.save.went_met", met) if met else ""
        return " ".join(filter(None, (text, stays)))

    # -- adding ---------------------------------------------------------

    def cant_add(self) -> str:
        """Why nothing at all can be added to this save, or ""."""
        if self._catalog is None:
            return tr("save.save.add_no_game_folder")
        if not I.knows(self._body.types) or not self._about.when \
                or not self._about.counter:
            return tr("save.save.add_save_unknown")
        return ""

    def read_offers(self, place: int = BAG) -> dict[int, str]:
        """Every item: "" when it can be added to this save as it is now,
        else why it can't, as :meth:`plan` says. The first time takes a few
        seconds: call it from a worker. Raises :class:`MakerError`."""
        known = I.offers(self._catalog)
        lock = self.dlc_access(*I.DLC_TABLES).why if any(
            o.dlc for o in known.items.values()) else ""
        full = self.no_room(place)
        got = known.whys | {
            k: (o.dlc and lock) or self._why_kind(k, place)
            or (full if place != BAG or o.place == BAG
                else self._why_counted(k) or self.no_room(o.place))
            for k, o in known.items.items()}
        # more of what is there needs no slot, but room on its stack
        bag: dict[int, list[SavedItem]] = {}
        for it in self._things(place):
            bag.setdefault(it.key, []).append(it)
        for key in bag.keys() | (self._quick if place == BAG else set()):
            offer = known.items.get(key)
            if offer is None or (offer.dlc and lock):
                continue
            try:
                if self._plan_stack(offer, bag.get(key, []), place) \
                        is not None:
                    got[key] = ""
            except SaveProblem as e:
                got[key] = str(e)
        return got

    def _things(self, place: int) -> tuple[SavedItem, ...]:
        return self.storage if place == STORAGE \
            else self._shown_now(place) if place in _SHOWN else self.bag

    def _why_kind(self, key: int, place: int) -> str:
        """Why an item never goes in a place, or ""."""
        return tr(_NOT_KEPT) if place == STORAGE \
            and not self._stores(key)[0] else ""

    def no_room(self, place: int = BAG) -> str:
        """Why the bag or the storage takes nothing new, only more on a
        stack it has, or "". What is put on at once (WORN) needs no slot.
        Raises :class:`MakerError`."""
        try:
            if place != WORN:
                self._free_slot(place)
            self._free_number()
        except SaveProblem as e:
            return str(e)
        return ""

    def _bag_uses_dlc(self) -> bool:
        """Whether a change is to an item that only the DLC has or gives."""
        cards = {card for card, _name in self._edits}
        return any(a.offer.dlc for a in self._added.values()) or any(
            it.id in cards and I.needs_dlc(self._catalog, it.key)
            for it in (*self._bag, *self._chest, *self._worn)) or any(
            I.needs_dlc(self._catalog, key)
            for (card, name), held in self._edits.items() if name == SOCKETS
            for key in X.comes_out(held, self._in_save(card).sockets))

    def plan(self, key: int, place: int = BAG) -> AddPlan:
        """What adding the item ``key`` to the bag or the storage means.
        Raises :class:`SaveProblem` when it can't be added. Needs
        ``save_items.offers`` to have been read, or it takes a few
        seconds."""
        why = self.cant_add()
        if why:
            raise SaveProblem(why)
        try:
            known = I.offers(self._catalog)
        except MakerError as e:
            raise SaveProblem(str(e)) from None
        offer = known.items.get(key)
        if offer is None:
            raise SaveProblem(known.whys.get(key)
                              or tr("save.save.add_no_such_item"))
        if offer.dlc and not (dlc := self.dlc_access(*I.DLC_TABLES)).open:
            raise SaveProblem(dlc.why)
        if why := self._why_kind(key, place):
            raise SaveProblem(why)
        if place == BAG:
            place = offer.place
        if place == K.KEY_ITEMS and (why := self._why_counted(key)):
            raise SaveProblem(why)
        if (more := self._plan_stack(
                offer, [it for it in self._things(place) if it.key == key],
                place)) is not None:
            return more
        if place != WORN:
            self._free_slot(place)
        self._free_number()
        note = " ".join(filter(None, (offer.origin, self._held(offer))))
        if offer.dlc:
            note = " ".join(filter(None, (
                tr("save.save.add_of_dlc", dlc=dlc.name), note)))
        return AddPlan(self._choice(offer, 1, offer.level), note,
                       warning=offer.warning)

    def _plan_stack(self, offer: I.Offer, same: list[SavedItem],
                    place: int) -> AddPlan | None:
        """:meth:`plan` for what goes on a stack; ``same`` are those that are
        there. None when it takes a slot of its own."""
        if offer.stack == 1:
            return None
        title = self._catalog.item_title(offer.key)
        if same:
            return self._plan_onto(title, offer, same, place)
        if place == BAG and offer.key in self._quick and not \
                self._leaves_quick(offer.key):
            raise SaveProblem(tr("save.save.add_quick_slot", item=title))
        return None

    def _leaves_quick(self, key: int) -> bool:
        """Whether all that quick slots have of an item is taken out."""
        gone = {(self._no_of(it.id), key) for it in self._bag
                if it.key == key and it.id in self._gone}
        return all(q in gone for q in self._in_quick if q[1] == key)

    def _plan_onto(self, title: str, offer: I.Offer, same: list[SavedItem],
                   place: int) -> AddPlan:
        """More of what a place has goes on the stack it has: no save shows
        two stacks of one thing in it."""
        stored = place == STORAGE
        for it in same:
            s = next((s for s in it.settings if s.name == COUNT), None)
            room = s.hi - s.value if s is not None else 0
            if room > 0:
                return AddPlan(
                    Setting(COUNT, tr("save.save.count"), 1, None, 1, room),
                    tr("save.save.add_onto_stored" if stored
                       else "save.save.add_onto", count=f"{it.count:,}"),
                    it.id)
        why = next((it.note for it in same if it.note), "")
        if why:
            raise SaveProblem(tr("save.save.add_stack_stuck_stored" if stored
                                 else "save.save.add_stack_stuck", item=title,
                                 why=why))
        most = max(it.count for it in same)
        raise SaveProblem(tr("save.save.add_stack_full_stored" if stored
                             else "save.save.add_stack_full", item=title,
                             count=f"{most:,}", most=f"{offer.stack:,}"))

    def _free_slot(self, place: int = BAG) -> int:
        """The first empty slot of the bag or the storage, as the game fills
        it."""
        if place == STORAGE:
            if why := self.storage_note or self._why_chest_full():
                raise SaveProblem(why)
            return next(self._chest_slots())
        if place in _SHOWN:
            if (got := self._first_free(place)) is None:
                raise SaveProblem(tr("save.save.off_not_in_bag"))
            return got
        room = self._bag_size()
        taken = self._taken_in(BAG)
        free = [n for n in range(room) if n not in taken]
        kept = self.journal.plan().slots + self.journal.pay_slots() \
            if self.journal is not None else 0
        if free and len(free) <= kept:
            raise SaveProblem(tr("save.save.bag_kept"))
        got = next(iter(free), None)
        if got is None:
            # A bag mod can give more slots than the game's table knows. What
            # is put there may be gone without the mod, so only these count.
            raise SaveProblem(" ".join((
                tr("save.save.bag_full", slots=room),
                *([tr("save.save.bag_things_past")]
                  if any(n >= room for n in taken) else ()))))
        return got

    def _free_number(self) -> int:
        """A number for a new item. Only one the game has gone past will
        do: it would give any other to something else later. What the Journal
        adds gets its numbers when the save is written, so this leaves as
        many as it needs."""
        mine = {a.number for a in self._added.values()}
        got = next(islice(
            I.free_numbers(self._numbers | mine, self._about.counter),
            (self.journal.new_items() if self.journal else 0)
            + self._companions, None), None)
        if got is None:
            raise SaveProblem(tr("save.save.add_no_numbers"))
        return got

    def _no_number(self) -> str:
        """Why the save can't take one more item, or ""."""
        why = self.cant_add()
        if not why:
            try:
                self._free_number()
            except SaveProblem as e:
                why = str(e)
        return why

    def add(self, key: int, value: int | None = None, place: int = BAG
            ) -> str:
        """Add the item ``key`` to the bag or the storage; ``value`` is the
        count or the refine level that :meth:`plan` offers, None for the one
        it shows. Returns the card it is on: a stack that is there already,
        or a new one. Raises :class:`SaveProblem` or :class:`BadValue`."""
        p = self.plan(key, place)
        if p.setting is not None:
            value = check_value(p.setting, p.setting.value
                                if value is None else value)
        if p.onto:
            self.set(p.onto, COUNT, self.item(p.onto).count + value)
            return p.onto
        offer = I.offers(self._catalog).items[key]
        place = offer.place if place == BAG else place
        self._made += 1
        card = f"new/{self._made}"
        self._added[card] = _Added(
            offer, self._free_slot(place), self._free_number(),
            value if offer.stack > 1 else 1,
            value if offer.stack == 1 and offer.refine else offer.level,
            place)
        self._slots[card] = self._added[card].slot
        return card

    def add_worn(self, key: int, value: int | None, slot: int) -> str:
        """Add the item ``key`` and put it on in this slot, also when the bag
        has no room for it. ``value`` is as for :meth:`add`. What is worn
        there goes to the bag, or to the storage. Returns its card. Raises
        :class:`SaveProblem` or :class:`BadValue`."""
        p = self.plan(key, WORN)
        offer = I.offers(self._catalog).items[key]
        if offer.stack != 1:
            raise SaveProblem(G.no_slot(G.who_of(slot)))
        if p.setting is not None:
            value = check_value(p.setting, p.setting.value
                                if value is None else value)
        with self._all_or_nothing():
            self._made += 1
            card = f"new/{self._made}"
            self._added[card] = _Added(
                offer, _NO_SLOT, self._free_number(), 1,
                value if offer.refine else offer.level, offer.place)
            self._slots[card] = _NO_SLOT
            self.wear(card, slot)
        return card

    # -- sets of gear ---------------------------------------------------

    def look_at_build(self, build: V.Build, who: int = G.KLIFF
                      ) -> list[V.Outcome]:
        """What comes of each piece of a set for this character: the player's
        own is taken where there is one, the most refined first. The slots
        are spots of ``save_gear``. Needs what :meth:`read_offers` reads."""
        now = self.changes_now()
        try:
            self._last_set_off(who)
            return self._look_at_build(build, who)
        finally:
            self.bring_back(now)

    def _last_set_off(self, who: int) -> None:
        """Take back the set that was put on last, if nothing was changed
        since: another one takes its place, and what was new in it is of no
        use."""
        if self._last_set is not None and self._last_set[0] == who \
                and self._last_set[2] == self.changes_now():
            self.bring_back(self._last_set[1])

    def _look_at_build(self, build: V.Build, who: int) -> list[V.Outcome]:
        whys = self.read_offers(WORN)
        used: set[str] = set()
        out = []
        pieces = self._where_worn(
            replace(p, slot=G.spot(who, p.slot)) for p in build.pieces)
        # these come off, with all that they take
        but = {p.slot for p in pieces}
        for p in pieces:
            now = self.wearing(p.slot)
            if now is not None and now.key == p.key:
                out.append(V.Outcome(p, V.WORN, card=now.id))
                used.add(now.id)
                continue
            own = [it for it in (*self.bag, *self.storage, *self.special,
                                 *self.key_items)
                   if it.key == p.key and it.id not in used
                   and p.slot in self.wear_slots(it.id, who, but)]
            if own:
                best = max(own, key=lambda it: it.refine)
                used.add(best.id)
                out.append(V.Outcome(p, V.HAS, card=best.id))
                continue
            why = whys.get(p.key, "") if p.key in whys \
                else tr("save.save.add_no_such_item")
            why = why or self._why_not_slot("", p.slot, but, p.key)
            out.append(V.Outcome(p, V.NOT if why else V.NEW, why))
        return out

    def _where_worn(self, pieces: Iterable[V.Piece]) -> list[V.Piece]:
        """The pieces of a set, with two earrings or two rings the other way
        round when that is how the player wears one of them."""
        out = {p.slot: p for p in pieces}
        who = next((G.who_of(at) for at in out), G.KLIFF)
        for a, b in ((G.spot(who, a), G.spot(who, b)) for a, b in (
                (V.EARRING, V.EARRING_2), (V.RING, V.RING_2))):
            def right(at: int, p: V.Piece | None) -> bool:
                now = self.wearing(at)
                return p is not None and now is not None and now.key == p.key
            one, two = out.get(a), out.get(b)
            if right(a, two) + right(b, one) > right(a, one) + right(b, two):
                for at, p in ((a, two), (b, one)):
                    out.pop(at, None)
                    if p is not None:
                        out[at] = replace(p, slot=at)
        return [out[at] for at in sorted(out)]

    def load_build(self, build: V.Build, refine: bool = True,
                   gear: bool = True, who: int = G.KLIFF) -> list[V.Outcome]:
        """Have this character put on all of a set that can be. ``refine``
        gives each piece its highest refine level, and ``gear`` the abyss gear
        of the set. What was worn goes to the bag, or to the storage. What
        comes back is each piece that isn't as asked, and why."""
        self._last_set_off(who)
        was, left = self.changes_now(), []

        def clears(o: V.Outcome) -> bool:
            """Whether other slots are free once this is on."""
            now = self.wearing(o.piece.slot)
            return now is not None and bool(G.takes_too(
                self._catalog, now.key, now.worn_at))
        for o in sorted(self._look_at_build(build, who), key=clears,
                        reverse=True):
            p, card = o.piece, o.card
            if o.state == V.NOT:
                left.append(o)
                continue
            try:
                if o.state == V.NEW:
                    most = self.plan(p.key, WORN).setting
                    card = self.add_worn(
                        p.key, most.hi if refine and most is not None
                        else None, p.slot)
                elif o.state == V.HAS and (
                        (now := self.wearing(p.slot)) is None
                        or now.id != card):
                    self.wear(card, p.slot)
            except SaveProblem as e:
                left.append(replace(o, state=V.NOT, why=str(e)))
                continue
            whys = self._make_like(card, p, refine, gear)
            if whys:
                left.append(replace(o, card=card, why=" ".join(whys)))
        self._last_set = who, was, self.changes_now()
        return left

    def _make_like(self, card: str, p: V.Piece, refine: bool, gear: bool
                   ) -> list[str]:
        """Refine something worn and fill its sockets as a set has it. What
        comes back says what couldn't be."""
        whys = []
        for s in self.item(card).settings:
            if refine and s.name == REFINE and s.value < s.hi:
                self.set(card, REFINE, s.hi)
        if gear and p.gear:
            can = self.for_sockets(card)
            whys += dict.fromkeys(filter(None, (can.get(k, tr(
                "save.save.socket_unfit", item=self.item(card).title,
                gear=self._catalog.item_title(k))) for k in p.gear)))
            held = [k for k in p.gear if can.get(k) == ""]
            held = held[:self.most_sockets(card)]
            now = self.item(card).sockets
            # what else is in there stays as far as there is room
            more = Counter(filter(None, now)) - Counter(held)
            held += [k for k in dict.fromkeys(now) if k
                     for _n in range(more[k])]
            held = held[:max(len(now), len(p.gear))]
            held += [0] * (len(now) - len(held))
            if Counter(held) == Counter(now):
                held = list(now)            # only in another order
            try:
                if tuple(held) != now:
                    self.set_sockets(card, tuple(held))
            except SaveProblem as e:
                whys.append(str(e))
        return whys

    # -- dyes -----------------------------------------------------------

    def dyeable(self, card: str) -> bool:
        """Whether something is of a kind that can be dyed."""
        it = self.item(card)
        return it is not None and not it.only_shown \
            and self._catalog is not None and Y.dyeable(self._catalog, it.key)

    def why_not_dye(self, card: str) -> str:
        """Why something can't be dyed, or "". Reads the game's dyes, which
        takes a moment the first time."""
        it = self.item(card)
        if it is None:
            return tr("save.save.not_there_now")
        none = tr("save.save.dyes_none", item=it.title)
        if not self.dyeable(card):
            return none
        if card in self._added:
            return tr("save.save.dyes_new", item=it.title)
        if not Y.knows(self._body.types):
            return tr("save.save.dyes_save_unknown")
        if I.needs_dlc(self._catalog, it.key) and not (
                dlc := self.dlc_access(*I.DLC_TABLES)).open:
            return dlc.why
        if self._one_of_two(card):
            return tr("save.save.item_twin")
        if self._no_of(card) in self._numbers_in_quick:
            return tr("save.save.item_in_quick_slot")
        if (book := Y.load_dyes(self._catalog)) is None:
            return tr("save.save.dyes_not_read")
        x = _thing(self._body, self._at.get(card) or self._held_at[card])
        return "" if book.parts(it.key) and Y.stored(x) else none

    @property
    def new_dyes(self) -> set[str]:
        """The cards of what the save has in other colours."""
        return {card for card, name in self._edits
                if name == DYES and card not in self._gone}

    def set_dyes(self, card: str, dyes: Mapping[int, Y.Colour]) -> None:
        """Have the parts of something in these colours, and the others in
        their own. Raises :class:`SaveProblem`."""
        if why := self.why_not_dye(card):
            raise SaveProblem(why)
        it, was = self.item(card), self._in_save(card).dyes
        book, now = Y.load_dyes(self._catalog), tuple(sorted(dyes.items()))
        parts = book.parts(it.key)
        for part, (key, colour) in now:
            # what somebody dyed in the game can always stay
            if (part, (key, colour)) not in was and (
                    part not in parts and part not in dict(was) or (dye := book.dye(key)) is None
                    or colour not in dye.colours):
                raise SaveProblem(tr("save.save.dyes_none", item=it.title))
        if now == was:
            self._edits.pop((card, DYES), None)
        else:
            self._edits[card, DYES] = now

    # -- sockets --------------------------------------------------------

    def _sockets_change(self, card: str, was: tuple[int, ...],
                        now: tuple[int, ...]) -> Change:
        return Change(f"{card}|{SOCKETS}", tr(
            "save.save.change_sockets", item=self.item(card).title,
            before=self._sockets_text(was), after=self._sockets_text(now)),
            card)

    def _sockets_text(self, held: tuple[int, ...]) -> str:
        return I.in_a_row(
            self._catalog.item_title(k) if k else tr("save.save.socket_empty")
            for k in held) or tr("save.save.sockets_closed")

    def most_sockets(self, card: str) -> int:
        """How many sockets something can have, 0 when it has none that can
        be changed."""
        it = self.item(card)
        return 0 if it is None or it.only_shown else X.most(
            self._catalog, it.key)

    def why_not_sockets(self, card: str) -> str:
        """Why the sockets of something can't be changed, or ""."""
        it = self.item(card)
        if it is None:
            return tr("save.save.not_there_now")
        if not self.most_sockets(card):
            return tr("save.save.sockets_none", item=it.title)
        if I.needs_dlc(self._catalog, it.key) and not (
                dlc := self.dlc_access(*I.DLC_TABLES)).open:
            return dlc.why
        if card in self._added:
            return ""
        if self._one_of_two(card):
            return tr("save.save.item_twin")
        if self._no_of(card) in self._numbers_in_quick:
            return tr("save.save.item_in_quick_slot")
        x = _thing(self._body, self._at.get(card) or self._held_at[card])
        # without the types nobody knows how the game writes one
        return "" if I.knows(self._body.types) and X.stored(x) \
            else tr("save.save.sockets_none", item=it.title)

    @cached_property
    def _numbers_in_quick(self) -> set[int | None]:
        """The numbers of what anybody's quick slots have a copy of."""
        return {x.int("_itemNo") for name in (
            "EquipmentSaveData", "MercenaryClanSaveData")
            for b in self._body.blocks if b.type.name == name
            for q in b.walk() if q.type.name == G.QUICK
            for x in _items(q.values)}

    @property
    def new_sockets(self) -> set[str]:
        """The cards of what the save has with something else in its
        sockets."""
        return {card for card, name in self._edits
                if name == SOCKETS and card not in self._gone}

    def leaves_sockets(self, card: str, held: tuple[int, ...]) -> list[int]:
        """What goes to the bag when these are in the open sockets."""
        return [] if card in self._added \
            else X.comes_out(self._in_save(card).sockets, held)

    def for_sockets(self, card: str) -> dict[int, str]:
        """The abyss gear that fits in something: "" when it can be put in,
        else why not. Needs what :meth:`read_offers` reads."""
        known = I.offers(self._catalog).items
        got = {k: known[k] for k in X.fits(
            self._catalog, self.item(card).key) if k in known}
        lock = self.dlc_access(*I.DLC_TABLES).why if any(
            o.dlc for o in got.values()) else ""
        return {k: (o.dlc and lock) or "" for k, o in got.items()}

    def set_sockets(self, card: str, held: tuple[int, ...]) -> None:
        """Have these in the open sockets of something, 0 for an empty one.
        No socket closes again. What the save has in one and that isn't among
        them goes to the bag, as a change of its own. Raises
        :class:`SaveProblem`."""
        if why := self.why_not_sockets(card):
            raise SaveProblem(why)
        it, held = self.item(card), tuple(held)
        was = it.sockets if card in self._added \
            else self._in_save(card).sockets
        first = I.offers(self._catalog).items[it.key].opened \
            if card in self._added else len(was)
        if not first <= len(held) <= max(first, self.most_sockets(card)):
            raise SaveProblem(tr("save.save.sockets_none", item=it.title))
        if new := X.comes_out(held, was):
            can = self.for_sockets(card)
            for key in new:
                if why := can.get(key, tr(
                        "save.save.socket_unfit", item=it.title,
                        gear=self._catalog.item_title(key))):
                    raise SaveProblem(why)
        if card in self._added:
            self._added[card] = replace(
                a := self._added[card], offer=self._with_gear(a.offer, held))
            return
        self._have_in_sockets(card, held)

    def _have_in_sockets(self, card: str, held: tuple[int, ...]) -> None:
        """:meth:`set_sockets` for something of the save, unchecked: what it
        had can always go back."""
        was = self._in_save(card).sockets
        with self._all_or_nothing():
            before = Counter(self.leaves_sockets(
                card, self._edits.get((card, SOCKETS), was)))
            if held == was:
                self._edits.pop((card, SOCKETS), None)
            else:
                self._edits[card, SOCKETS] = held
            after = Counter(self.leaves_sockets(card, held))
            for key, n in (before - after).items():
                self._out_of_bag(card, key, n)
                if not after[key]:
                    self._came_out = {k: v for k, v in self._came_out.items()
                                      if k[:2] != (card, key)}
            for key, n in (after - before).items():
                self._into_bag(card, key, n)

    def _back_in_sockets(self, stack: str) -> None:
        """Put back what came out of sockets and is on this stack, before the
        stack goes back to what it was: nobody would have it then."""
        for card in {k[0] for k in self._came_out if k[2] == stack}:
            self._have_in_sockets(card, self._in_save(card).sockets)

    def _with_gear(self, offer: I.Offer, held: tuple[int, ...]) -> I.Offer:
        """How a new item is stored with these in its open sockets."""
        known = I.offers(self._catalog).items
        wear = dict(zip(offer.held, offer.held_wear)) | {
            k: known[k].wear for k in held if k in known}
        return replace(
            offer, opened=len(held), held=held,
            held_wear=tuple(wear.get(k, 0) for k in held),
            dlc=known[offer.key].dlc or any(
                k in known and known[k].dlc for k in held))

    def _into_bag(self, card: str, key: int, n: int) -> None:
        """Put abyss gear that comes out of a socket of ``card`` in the bag,
        or in the storage when the bag is full. Raises :class:`SaveProblem`
        when it can't be, so that nothing gets lost."""
        try:
            while n > 0:
                place = BAG
                try:
                    setting = self.plan(key).setting
                except SaveProblem as e:
                    place = STORAGE
                    try:
                        setting = self.plan(key, place).setting
                    except SaveProblem:
                        raise e from None
                some = min(n, setting.hi) if setting is not None else 1
                stack = self.add(key, some if setting is not None else None,
                                 place)
                at = card, key, stack
                self._came_out[at] = self._came_out.get(at, 0) + some
                n -= some
        except (SaveProblem, BadValue) as e:
            raise SaveProblem(tr(
                "save.save.socket_stays",
                gear=self._catalog.item_title(key), why=e)) from None

    def _out_of_bag(self, card: str, key: int, n: int) -> None:
        """Take back what :meth:`_into_bag` did, wherever the stack is now.
        When the player took more off it since, what is left goes."""
        for at in reversed([k for k in self._came_out if k[:2] == (card, key)]):
            less = min(n, self._came_out[at])
            self._came_out[at] -= less
            n -= less
            stack = at[2]
            if a := self._added.get(stack):
                if a.count > less:
                    self._added[stack] = replace(a, count=a.count - less)
                else:
                    del self._added[stack], self._slots[stack]
                    self._came_out.update({
                        k: 0 for k in self._came_out if k[2] == stack})
            elif less:
                was = self._in_save(stack).count
                now = max(1, self._edits.pop((stack, COUNT), was) - less)
                if now != was:
                    self._edits[stack, COUNT] = now

    # -- changing -------------------------------------------------------

    def set(self, card: str, name: str, stored: int) -> None:
        """Set the money (``set(MONEY, MONEY, copper)``), an item's COUNT or
        REFINE, or the COUNT of one of the camp's resources. Raises :class:`BadValue` when the value isn't taken."""
        s = self._setting(card, name)
        stored = check_value(s, stored)
        if card in self._added:
            self._added[card] = replace(
                self._added[card],
                **{"count" if name == COUNT else "level": stored})
        elif stored == s.original:
            self._edits.pop((card, name), None)
        else:
            self._edits[card, name] = stored

    def set_text(self, card: str, name: str, text: str) -> None:
        """:meth:`set` from what the user typed."""
        self.set(card, name, parse_text(self._setting(card, name), text))

    def step(self, card: str, name: str, n: int) -> None:
        """The - and + buttons: ``n`` steps down or up, within limits."""
        s = self._setting(card, name)
        self.set(card, name, max(s.lo, min(s.hi, s.value + n * s.step)))

    def undo(self, change_id: str) -> None:
        """Take back one change (``Change.id``), and with a skill those
        that can't be without it. Raises :class:`SaveProblem` for something
        that has no slot to move back to."""
        card, _, name = change_id.partition("|")
        if card == ROOM:
            return                          # it goes with the others
        if card.startswith(T.CARD):
            self.skills.undo(card)
        elif card == B.CARD:
            self.set_bag_size(self.bag_size)
        elif name == MOVED:
            self._move_back(card)
        elif name == REMOVED:
            if card in self._gone:
                with self._all_or_nothing():
                    if card.startswith(ON_SOMEBODY):
                        self._put_back_on(card)
                        return
                    if why := self._why_not_again(card):
                        raise SaveProblem(why)
                    self._make_way(card)
                    del self._gone[card]
        elif name == PUT_ON:
            if card in self._on:
                with self._all_or_nothing():
                    self._unwear(card)
        elif name == TAKEN_OFF:
            if card in self._off:
                with self._all_or_nothing():
                    self._put_back_on(card)
        elif name == ADDED:
            with self._all_or_nothing():
                self._back_in_sockets(card)
                back = [c for c, (_n, instead, _to) in self._off.items()
                        if instead == card]
                for c in back:
                    del self._off[c]        # that is worn again
                self._on.pop(card, None)
                self._added.pop(card, None)
                self._slots.pop(card, None)
                for c in back:
                    self._clear(c)
        elif name == SOCKETS:
            if a := self._added.get(card):
                self._added[card] = replace(
                    a, offer=I.offers(self._catalog).items[a.offer.key])
            elif (card, name) in self._edits:
                self._have_in_sockets(card, self._in_save(card).sockets)
        elif card.startswith(M.CARD):
            self.map.set(card, False)
        elif card.startswith(H.CARD):
            self._undo_mount(card, name)
        elif card.startswith(P.CARD):
            self.people.undo(card)
        elif card.startswith(N.CARD):
            self.journal.set(card, False)
        else:
            with self._all_or_nothing():
                if name == COUNT:
                    self._back_in_sockets(card)
                self._edits.pop((card, name), None)

    def discard(self) -> tuple:
        """Take back every change. What comes back is for
        :meth:`bring_back`."""
        was = self.changes_now()
        for card in self._added:
            del self._slots[card]
        self._edits.clear()
        self._added.clear()
        for part in (self._stored, self._gone, self._on, self._off,
                     self._came_out):
            part.clear()
        return was

    def bring_back(self, was: tuple) -> None:
        """Have the changes that were there at :meth:`discard` again, in
        place of those there are now."""
        self.discard()
        edits, added, stored, gone, on, off, came_out = was
        self._edits.update(edits)
        self._added.update(added)
        self._stored.update(stored)
        self._gone.update(gone)
        self._on.update(on)
        self._off.update(off)
        self._came_out.update(came_out)
        self._slots.update({card: a.slot for card, a in added.items()})


def _open(slot: Slot, raw: bytes, lobby: bytes, catalog: Catalog | None
          ) -> OpenSave:
    with _plainly(LOBBY):
        about = _lobby_facts(F.decode(lobby))
    with _plainly(SAVE):
        data = F.decode(raw)
        body = F.parse(data)
        if body.to_bytes() != data:
            raise F.UnknownSave("the body doesn't come back the same")
        return OpenSave(slot, raw, lobby, body, about, catalog)


def open_save(slot: Slot, catalog: Catalog | None = None) -> OpenSave:
    """Read a slot (about a second). ``catalog`` is the mod maker's
    (``load_catalog``); without one items go by their number and only the
    money can be changed. Raises :class:`SaveProblem`."""
    return _open(slot, _read(slot.folder / SAVE), _read(slot.folder / LOBBY),
                 catalog)


# ── writing ────────────────────────────────────────────────────────────


def game_running() -> bool:
    """Whether the game is open, by both of the app's own checks: the second
    also sees a game started as administrator."""
    from cdse.engine.game_running import (
        NON_WINDOWS_GAME_EXE_NAMES,
        find_game_process,
        is_game_running,
    )
    return find_game_process() is not None or any(
        map(is_game_running, NON_WINDOWS_GAME_EXE_NAMES))


def _refuse_while_running() -> None:
    if game_running():
        raise GameRunning(tr("save.save.game_running"))


def _not_written(e: OSError) -> SaveProblem:
    logger.warning("save editor: not written: %s", _why(e))
    return SaveProblem(tr("save.save.write_failed"))


def _write_new(path: Path, data: bytes) -> None:
    with open(path, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())


def _replace(new: Path, path: Path) -> None:
    for last in _tries():
        try:
            os.replace(new, path)
            return
        except OSError:
            if last:
                raise


def _clear_new(path: Path) -> None:
    """Remove what a stopped :func:`_write_beside` left next to ``path``."""
    with contextlib.suppress(OSError):
        for p in path.parent.glob(f"{path.name}.*.cdse-new"):
            p.unlink(missing_ok=True)


def _refuse_read_only(*paths: Path) -> None:
    if any(p.exists() and not os.access(p, os.W_OK) for p in paths):
        raise SaveProblem(tr("save.save.write_read_only"))


def _write_beside(path: Path, data: bytes) -> Path:
    """``data`` in a file next to ``path``, read back from the disk. Its
    name is its own: a second app must not write into it."""
    _refuse_read_only(path)
    new = path.with_name(f"{path.name}.{secrets.token_hex(6)}.cdse-new")
    _write_new(new, data)
    with contextlib.suppress(OSError):
        shutil.copymode(path, new)
    if new.read_bytes() != data:
        logger.warning("save editor: %s did not read back", path.name)
        raise SaveProblem(tr("save.save.write_not_the_same"))
    return new


def _refuse_if_changed(slot: Slot, then: dict[str, bytes | None]) -> None:
    for name, data in then.items():
        path = slot.folder / name
        if (_read(path) if path.exists() else None) != data:
            raise SaveChanged(tr("save.save.write_changed_since"))


def _edited_body(doc: OpenSave, edits: dict[tuple[str, str], int],
                 added: list[_Added]) -> tuple[bytes, dict[tuple, tuple]]:
    """The body with the edits and the new items in it, and the differences
    there must be. The save is read again, so ``doc`` keeps the one it
    has."""
    body = F.parse(F.decode(doc._raw))
    plan = doc.journal.plan() if doc.journal is not None else Q.Finish()
    moves = doc._moves()
    puts_on = {doc._added[c].number: slot for c, slot in doc._on.items()
               if c in doc._added}
    added = [replace(a, place=WORN, slot=puts_on[a.number])
             if a.number in puts_on else a for a in added]
    if plan.added:
        edits, added = doc._with_handed(edits, added, plan, moves)
    wanted = {}
    # as they were, before anything in them is changed
    leaving = [_Leaving(path, G.copied(_part_at(body, path)), to, slot)
               for path, to, slot in (
        *((doc._at[c], STORAGE, slot) for c, slot in moves.items()),
        *((doc._at.get(c) or doc._held_at[c], None, 0) for c in doc._gone),
        *((doc._at.get(c) or doc._held_at[c], WORN, slot)
          for c, slot in doc._on.items() if c not in doc._added),
        *((doc._held_at[c], to, slot)
          for c, (slot, _i, to) in doc._off.items()),
        *doc._bare_hands())]
    leaving += [_Leaving(path, G.copied(_part_at(body, path)), None, 0, True)
                for path in doc._outdated(edits, moves)]
    gone = {x.path for x in leaving}        # these go as a whole
    for (card, name), value in edits.items():
        if card.startswith((T.CARD, M.CARD, P.CARD, N.CARD, H.CARD,
                            FI.CARD, CR.CARD, HO.CARD, BD.CARD)) \
                or card in (C.CARD, L.CARD, B.CARD, TM.CARD, SEEN,
                            H.PLACES, PL.CARD):
            continue
        if name == SOCKETS:
            path = doc._at.get(card) or doc._held_at[card]
            x = _thing(body, path)
            inside = () if x is _part_at(body, path) else ("_item",)
            wear = X.wear(x) | {
                k: o.wear for k in X.comes_out(value, X.opened(x))
                if (o := I.offers(doc._catalog).items.get(k))}
            wanted |= {(*path, *inside, *at): (old, new)
                       for at, old, new in X.put(x, value, wear)
                       if path not in gone}
            continue
        if name == DYES:
            path = doc._at.get(card) or doc._held_at[card]
            x = _thing(body, path)
            inside = () if x is _part_at(body, path) else ("_item",)
            wanted |= {(*path, *inside, *at): (old, new)
                       for at, old, new in Y.put(body.types, x, dict(value))
                       if path not in gone}
            continue
        path = doc._at.get(card) or doc._held_at[card]
        x = _thing(body, path)
        inside = () if x is _part_at(body, path) else ("_item",)
        stored = "_enchantLevel" if name == REFINE else "_stackCount"
        at = x.type.index[stored]
        old = x.values[at]
        # the game leaves the level out when it is 0
        new = None if name == REFINE and not value \
            else x.bytes_for(stored, value)
        x.values[at] = new
        if path not in gone:                # else it goes with the thing
            wanted[(*path, *inside, stored)] = old, new
    if _ALL_SEEN in edits:
        for path in doc._marked:
            block, bags, nth, items, i = path
            x = body.blocks[block].list(bags)[nth].list(items)[i]
            old = x.raw("_isNewMark")
            # the game leaves it out of what was seen
            x.values[x.type.index["_isNewMark"]] = None
            if path not in gone:
                wanted[(*path, "_isNewMark")] = old, None
    if added or leaving:
        wanted |= _put_things(
            doc, body, added, leaving, _ALL_SEEN in edits)
    if doc.mounts is not None:
        doc.mounts.write(body, edits, wanted, counter=doc._about.counter,
                         when=doc._about.when)
    if doc.comrades is not None:
        doc.comrades.write(body, edits, wanted, counter=doc._about.counter)
    if (slots := edits.get(_SIZE)) is not None:
        block, bags, nth, _ = doc._path
        x, at = body.blocks[block].list(bags)[nth], "_varyExpandSlotCount"
        old, new = x.raw(at), x.bytes_for(
            at, slots - doc._room[0])
        x.values[x.type.index[at]] = new
        wanted[block, bags, nth, at] = old, new
    if (full := edits.get(_CAMP)) is not None:
        wanted |= C.put_in(body, doc.camp_jobs()) if full \
            else C.take_out(body, doc._made_full)
    if (H.PLACES, H.NEW) in edits:
        wanted |= C.turn_on(body, doc.mounts.lost_keys())
    if doc.houses is not None:
        doc.houses.write(body, edits, wanted)
    if doc.buildings is not None:
        doc.buildings.write(body, edits, wanted)
    if doc.moves_house:
        # after what makes the list of the areas longer
        for at, (old, new) in PL.put(body).items():
            wanted[at] = wanted.get(at, (old,))[0], new
    if _GO in edits:
        wanted |= L.put(body, doc.camp_place.spot)
    skills = any(card.startswith(T.CARD) for card, _name in edits)
    if skills:
        wanted |= doc.skills.write(body, edits)
    if any(card.startswith(M.CARD) for card, _name in edits):
        wanted |= doc.map.write(body, edits)
    if any(card.startswith(P.CARD) for card, _name in edits):
        wanted |= doc.people.write(body, edits)
    if any(card.startswith(N.CARD) for card, _name in edits):
        # last: it goes by the item numbers and the knowledge that are new
        wanted |= doc.journal.write(
            body, edits, counter=doc._about.counter, when=doc._about.when,
            plan=plan)
    if sizes := {int(card.removeprefix(FI.CARD)): size
                 for (card, _name), size in edits.items()
                 if card.startswith(FI.CARD)}:
        wanted |= FI.put(body, sizes)
    if _TIME in edits:
        # after all that is written with the time of the save
        wanted |= TM.put(body, edits[_TIME])
    if skills:
        nth = next(i for i, b in enumerate(body.blocks)
                   if b.type.name == T.BLOCK)
        wanted |= {at: v for at, v in F.differences(
            doc._body, body, *_moved(wanted)).items() if at[0] == nth}
    return body.to_bytes(), wanted


def _part_at(body: F.Body, path: tuple) -> F.Obj:
    """The object at the end of a path like those in ``OpenSave._at``."""
    x = body.blocks[path[0]]
    for name, i in zip(path[1::2], path[2::2], strict=True):
        x = x.list(name)[i]
    return x


def _thing(body: F.Body, path: tuple) -> F.Obj:
    """The item there. One that is worn is inside another object."""
    x = _part_at(body, path)
    return x if x.type.name == "ItemSaveData" else x.raw("_item")


@dataclass(frozen=True)
class _Leaving:
    """Something that leaves its place in the save."""

    path: tuple
    #: it as it was, with nothing changed
    was: F.Obj
    #: an inventory, WORN, or None when it leaves for good
    to: int | None
    slot: int
    #: only what the game remembers of it leaves
    copy: bool = False


def _put_things(doc: OpenSave, body: F.Body, added: list[_Added],
                leaving: list[_Leaving], seen: bool
                ) -> dict[tuple, tuple]:
    """Take the things that are ``leaving`` out of their places and put them
    where they go, each with all it has, then put in what is ``added``.
    ``seen`` leaves the "!" off what is new. What comes back are the
    differences there must be."""
    out: dict[tuple, tuple] = {}
    block, bags = doc._path[:2]
    paths = {BAG: doc._path, STORAGE: doc._chest_path,
             **{kind: next(((block, bags, i, doc._path[-1]) for i, b in
                            enumerate(body.blocks[block].list(bags))
                            if b.int("_inventoryKey") == kind), None)
                for kind in (*_SHOWN, G.WAITING)}}

    def path_of(place: int, slot: int) -> tuple:
        path = doc._wearers.get(G.who_of(slot)) if place == WORN \
            else paths[place]
        if path is None:
            raise F.UnknownSave("there is no such inventory")
        return path
    lists: dict[tuple, list[F.Obj]] = {
        x.path[:-1]: None for x in leaving}
    for path in (doc._path, *(path_of(a.place, a.slot) for a in added), *(
            path_of(x.to, x.slot) for x in leaving if x.to is not None)):
        lists[path] = None
    for path in lists:
        holder, items = body.blocks[path[0]], path[-1]
        if len(path) > 2:
            holder = _part_at(body, path[:-1])
        if holder.raw(items) is None:       # it was never used
            new = holder.values[holder.type.index[items]] = F.ObjList([])
            out[path] = None, new
        lists[path] = holder.raw(items).items

    def worn_piece(slot: int, thing: F.Obj) -> F.Obj:
        """It as the list of who wears it has it."""
        return G.new_piece(body.types, thing) \
            if G.who_of(slot) == G.KLIFF else thing
    numbers = I.used_numbers(body) if added else set()
    put: list[tuple[int, int, F.Obj]] = []
    touched: set[tuple[int, int]] = set()
    parts = [_part_at(body, x.path) for x in leaving]
    for x, part in zip(leaving, parts, strict=True):
        out[(*x.path, F.GONE)] = x.was, None
        thing = part if part.type.name == "ItemSaveData" \
            else part.raw("_item")
        if not x.copy and (x.to != STORAGE
                           or part is not thing):   # that was worn
            touched.add((thing.int("_itemNo"), thing.int("_itemKey")))
        if x.to is not None:
            thing.values[thing.type.index["_slotNo"]] = thing.bytes_for(
                "_slotNo", G.slot_of(x.slot) if x.to == WORN else x.slot)
            put.append((x.to, x.slot, worn_piece(x.slot, thing)
                        if x.to == WORN else thing))
    gone = {id(part) for part in parts}
    for things in lists.values():
        things[:] = [x for x in things if id(x) not in gone]
    for a in added:
        if a.number in numbers:
            raise F.UnknownSave("a new item's number is taken")
        numbers.add(a.number)
        x = I.new_item(
            body.types, a.offer, number=a.number,
            slot=G.slot_of(a.slot) if a.place == WORN else a.slot,
            count=a.count, level=a.level, when=doc._about.when)
        if seen or a.place == WORN:
            x.values[x.type.index["_isNewMark"]] = None
        put.append((a.place, a.slot, worn_piece(a.slot, x)
                    if a.place == WORN else x))
    for place, slot, x in put:
        things = lists[path_of(place, slot)]
        slot = G.slot_of(slot) if place == WORN else slot
        slots = [_slot_in(y) for y in things]
        known = [n for n in slots if n is not None]
        if slot in known or place == STORAGE and slot >= doc.storage_fills:
            raise F.UnknownSave("the slot of an item is taken or not there")
        # The game keeps the list in the order of the slots. That of the worn
        # gear only has one once the player has got far enough.
        at = len(things) if place == WORN and known != sorted(known) \
            else next((i for i, n in enumerate(slots)
                       if n is not None and n > slot), len(things))
        things.insert(at, x)
    mine = {id(x) for _place, _slot, x in put}
    for path, things in lists.items():
        if path not in out:                 # else the whole list is new
            out |= {(*path, i, F.NEW): (None, x)
                    for i, x in enumerate(things) if id(x) in mine}
    for who, path in doc._wearers.items():
        of = _part_at(body, path[:-1]) if len(path) > 2 \
            else body.blocks[path[0]]
        if who != G.KLIFF and lists.get(path) == [] and path not in out:
            # no companion in a save has a list with nothing in it
            for k in [k for k in out if k[:len(path)] == path]:
                del out[k]
            of.values[of.type.index[path[-1]]] = None
            out[path] = _part_at(doc._body, path[:-1]).raw(path[-1]), None
        out |= G.empty_quick_slots(
            of, path[:-1], "_useItemSaveList" if who == G.KLIFF
            else "_useItemReserveSlotSaveList", touched)
    return out


def _slot_in(x: F.Obj) -> int | None:
    """The slot of something in an inventory or worn, None for an empty
    place."""
    if x.type.name != G.PIECE:
        return x.int("_slotNo")
    thing = next(_items((x.raw("_item"),)), None)
    return None if thing is None else thing.int("_slotNo", 0)


def _moved(wanted: Iterable[tuple]) -> tuple[set[tuple], set[tuple]]:
    """Where these differences put new objects in a list, and where they
    take one out."""
    return tuple({p[:-1] for p in wanted if p[-1] == what}
                 for what in (F.NEW, F.GONE))


def _as_asked(doc: OpenSave, done: OpenSave, wanted: dict[tuple, tuple],
              edits: dict[tuple[str, str], int]) -> bool:
    """Whether the written save, read again, has the changes and no
    others."""
    if F.differences(doc._body, done._body, *_moved(wanted)) != wanted \
            or not F.same_header(doc._raw, done._raw):
        return False
    learned: set[int] = set()
    for part in filter(None, (doc.map, doc.people, doc.journal)):
        learned |= part.learned(edits)
    for part in filter(None, (doc.map, doc.people, doc.journal)):
        if not part.came_out(done._body, edits):
            return False
    if doc.mounts is not None and (done.mounts is None or
                                   not doc.mounts.came_out(done.mounts,
                                                           edits)):
        return False
    return doc.skills is None or bool(doc.skills.note) \
        or doc.skills.came_out(done._body, edits, learned)


def save(doc: OpenSave) -> tuple[OpenSave, Backup]:
    """Write the changes, after backing the slot up. The save as it is now
    comes back, open and without changes, with the backup made. Raises
    :class:`SaveProblem` with the old save still in place (and the changes
    still in ``doc``)."""
    if doc.settle():
        # nobody has seen the changes without it
        raise SaveProblem(tr("save.save.save_look_again", what=doc.went()))
    edits, added = dict(doc._edits), list(doc._added.values())
    if not (edits or added or doc._stored or doc._gone or doc._on
            or doc._off):
        raise SaveProblem(tr("save.save.save_no_changes"))
    if edits.get(_CAMP) == 0 and (why := doc.why_not_small()):
        raise SaveProblem(why)
    if why := next(filter(None, map(
            doc._why_with_quests, (*(
                c for c in doc._gone if not c.startswith(ON_SOMEBODY)),
                *doc._added, *doc._on, *doc._off))), ""):
        raise SaveProblem(why)
    if doc.journal is None and doc._quests_wait():
        # it knows what these quests still take, and which of them the game
        # may not load
        doc.open_journal()
    if doc._quests_changed() and (why := doc.danger()):
        raise SaveProblem(why)
    if doc.journal is not None and (why := doc.journal.problem()):
        raise SaveProblem(why)
    slot, path = doc.slot, doc.slot.folder / SAVE
    then: dict[str, bytes | None] = {SAVE: doc._raw, LOBBY: doc._lobby}
    _refuse_while_running()
    _refuse_if_changed(slot, then)
    _refuse_read_only(path)             # before a backup is made for nothing
    if doc._bag_uses_dlc() \
            and not (dlc := doc.dlc_access(*I.DLC_TABLES)).open:
        raise SaveProblem(tr("save.save.save_bag_uses_dlc", why=dlc.why))
    if doc.skills is not None and doc.skills.uses_dlc() \
            and not (dlc := doc.dlc_access()).open:
        raise SaveProblem(tr("save.save.save_skills_use_dlc", why=dlc.why))
    if doc.map is not None and doc.map.uses_dlc() \
            and not (dlc := doc.dlc_access(*W.DLC_TABLES)).open:
        raise SaveProblem(tr("save.save.save_map_uses_dlc", why=dlc.why))
    if doc.people is not None and doc.people.uses_dlc() \
            and not (dlc := doc.dlc_access(*PT.DLC_TABLES)).open:
        raise SaveProblem(tr("save.save.save_people_uses_dlc", why=dlc.why))
    if doc.mounts is not None and (
            doc.mounts.uses_dlc() and (why := doc.dlc_access(
                *H.DLC_TABLES).why) or doc.mounts.uses_dlc_gear() and (
            why := doc.dlc_access(*I.DLC_TABLES).why)):
        raise SaveProblem(tr("save.save.save_mounts_use_dlc", why=why))
    if doc.comrades is not None and doc.comrades.uses_dlc() \
            and not (dlc := doc.dlc_access(*CR.DLC_TABLES)).open or any(
            card.startswith(HO.CARD) for card, _name in edits) \
            and not (dlc := doc.dlc_access(*HO.DLC_TABLES)).open:
        raise SaveProblem(tr("save.comrades.save_uses_dlc", why=dlc.why))
    if doc.journal is not None and doc.journal.uses_dlc() \
            and not (dlc := doc.dlc_access(*J.DLC_TABLES)).open:
        raise SaveProblem(tr("save.save.save_journal_uses_dlc", why=dlc.why))
    with _plainly(SAVE):
        body, wanted = _edited_body(doc, edits, added)
        raw = F.encode(doc._raw, body)
    backup = _back_up(slot, then, _BEFORE_SAVE)
    if edits.get(_CAMP):
        _keep_camp(slot, C.made_now(doc._body, doc._about.when))
    try:
        new = _write_beside(path, raw)
        done = _open(slot, _read(new), doc._lobby, doc._catalog)
        if doc.map is not None:
            done.open_map()
        if doc.people is not None:
            done.open_people()
        if doc.journal is not None:
            done.open_journal()
        if doc.mounts is not None:
            done.open_mounts()
        if not _as_asked(doc, done, wanted, edits):
            logger.error("save editor: the new save has other differences")
            raise SaveProblem(tr("save.save.write_not_as_asked"))
        _refuse_while_running()
        _refuse_if_changed(slot, then)
        _replace(new, path)
    except OSError as e:
        raise _not_written(e) from None
    finally:
        _clear_new(path)
    with contextlib.suppress(OSError):
        if path.read_bytes() != raw:
            logger.warning("save editor: the save was written over")
            raise SaveChanged(tr("save.save.write_overwritten"))
    logger.info("save editor: %d changes saved, %d of them new items, "
                "%d things deleted, %d put on, %d taken off", len(edits)
                + len(added) + len(doc._stored) + len(doc._gone)
                + len(doc._on) + len(doc._off), len(added), len(doc._gone),
                len(doc._on), len(doc._off))
    return done, backup


# ── backups ────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Backup:
    """The files of a slot as they were at one moment."""

    made: datetime
    #: why it was made, for the user
    why: str
    #: the save's own name, date and money, and what's wrong with it
    about: Summary
    folder: Path = field(repr=False)


def backups_folder() -> Path:
    return app_data_dir() / "save_backups"


def _tag(folder: Path) -> str:
    """A name for a folder that doesn't have the account's number in it."""
    place = os.path.normcase(folder.resolve())
    return hashlib.sha256(place.encode("utf-8", "surrogatepass")
                          ).hexdigest()[:16]


def _backups_of(slot: Slot) -> Path:
    """The slot's own folder of backups. Two accounts have the same slots,
    so its name tells them apart, without the account's number in it."""
    m = _SLOT.fullmatch(slot.folder.name)
    return backups_folder() / f"{'slot' + m[1] if m else 'save'}-" \
                              f"{_tag(slot.folder)}"


def _camp_file(slot: Slot) -> Path:
    """What the app did to the camps of an account. The game takes a camp along
    when it saves in another slot, so all of its slots share this."""
    return backups_folder() / f"camp-{_tag(slot.folder.parent)}.json"


def _camps_made(slot: Slot) -> list[C.Made]:
    """Raises ``OSError`` when the file is there and can't be read, and
    ``ValueError`` when it isn't what the app wrote."""
    for last in _tries():
        try:
            return C.parse(_camp_file(slot).read_bytes())
        except FileNotFoundError:
            return []
        except OSError as e:
            if last:
                logger.warning("save editor: what was done to the camp isn't "
                               "read: %s", _why(e))
                raise
        except (ValueError, LookupError, TypeError, RecursionError):
            logger.warning("save editor: what was done to the camp isn't "
                           "understood")
            raise ValueError("not what was kept") from None
    raise AssertionError("not reached")


def _keep_camp(slot: Slot, made: C.Made) -> None:
    """Write down what is put in the camp, before it is. Without that it
    couldn't be taken back. What is there and can't be read now stays as it
    is, and a damaged one is put aside."""
    path = _camp_file(slot)
    new = path.with_name(f"{path.name}.{secrets.token_hex(6)}.part")
    try:
        try:
            before = _camps_made(slot)
        except ValueError:
            before = []
            _replace(path, new.with_suffix(".damaged"))
        _write_new(new, C.text_of([
            *(m for m in before if m != made), made]))
        _replace(new, path)
    except OSError as e:
        logger.warning("save editor: the camp wasn't noted: %s", _why(e))
        raise SaveProblem(tr("save.save.camp_note_failed")) from None
    finally:
        with contextlib.suppress(OSError):
            new.unlink(missing_ok=True)


_INFO = "about.json"
#: why a backup was made, as it is written in that file in every language, and
#: the texts for it
_BEFORE_SAVE = "Before saving your changes"
_BEFORE_RESTORE = "Before restoring a backup"
_WHYS = {_BEFORE_SAVE: "save.save.backup_before_saving",
         _BEFORE_RESTORE: "save.save.backup_before_restoring"}
#: a backup being made is given so many seconds before it counts as left over:
#: it can be another copy of the app's
_LEFT_OVER = 3600


def _back_up(slot: Slot, files: dict[str, bytes | None], why: str) -> Backup:
    """Keep these files. They are listed as a backup only once all of them
    are on the disk; the app never deletes one."""
    now, mine = time.time(), None
    held = {n: d for n, d in files.items() if d is not None}
    # The place is for finding a save that is gone (_backed_up). It holds
    # the account's number, so it is never shown or logged.
    info = {"made": now, "why": why, "place": str(slot.folder.resolve()),
            "files": {n: hashlib.sha256(d).hexdigest()
                      for n, d in held.items()}}
    try:
        home = _backups_of(slot)
        home.mkdir(parents=True, exist_ok=True)
        stem = time.strftime("%Y-%m-%d %H-%M-%S", time.localtime(now))
        name, n = stem, 1
        while (home / name).exists() or (home / f"{name}.part").exists():
            n += 1
            name = f"{stem} ({n})"
        part = home / f"{name}.part"
        part.mkdir()
        mine = part
        for file, data in held.items():
            _write_new(part / file, data)
            if (part / file).read_bytes() != data:
                raise OSError("did not read back")
        _write_new(part / _INFO, json.dumps(info).encode("utf-8"))
        _replace(part, home / name)
    except OSError as e:
        logger.warning("save editor: no backup made: %s", _why(e))
        raise SaveProblem(tr("save.save.backup_not_made")) from None
    finally:
        if mine is not None:            # gone by now if all went well
            shutil.rmtree(mine, ignore_errors=True)
    got = _read_backup(slot, home / name)
    if got is None:
        raise SaveProblem(tr("save.save.backup_not_read_back"))
    _clear_parts(home, now)
    return got


def _clear_parts(home: Path, now: float) -> None:
    """Remove the backups in ``home`` that were never finished."""
    for p in _folders(home):
        with contextlib.suppress(OSError):
            if p.suffix == ".part" and now - p.stat().st_mtime > _LEFT_OVER:
                shutil.rmtree(p)


def _read_backup(slot: Slot, folder: Path) -> Backup | None:
    try:
        info = json.loads((folder / _INFO).read_bytes())
        made = datetime.fromtimestamp(info["made"]).astimezone()
        about = summary(Slot(slot.label, folder))
        why = str(info["why"])
        return Backup(made, tr(_WHYS[why]) if why in _WHYS else why, about,
                      folder)
    except (OSError, ValueError, LookupError, TypeError, OverflowError,
            RecursionError):
        logger.info("save editor: a backup isn't complete")
        return None


def _backed_up(top: Path, here: set[Path]) -> list[Path]:
    """Where the saves were that have backups but are gone from ``top``;
    ``here`` are the folders of backups of those still there."""
    out = []
    for home in _folders(backups_folder()):
        if home in here:
            continue
        for b in reversed(_folders(home)):
            if b.suffix == ".part":
                continue
            try:
                place = Path(json.loads((b / _INFO).read_bytes())["place"])
                if _backups_of(Slot("", place)) == home \
                        and place.is_relative_to(top) \
                        and not (place / SAVE).is_file():
                    out.append(place)
                break
            except (OSError, ValueError, LookupError, TypeError,
                    RecursionError):
                continue
    return out


def list_backups(slot: Slot) -> list[Backup]:
    """The slot's backups, the newest first."""
    got = [_read_backup(slot, p) for p in _folders(_backups_of(slot))
           if p.suffix != ".part"]
    return sorted((b for b in got if b is not None),
                  key=lambda b: (b.made, b.folder.name), reverse=True)


def _counter(raw: bytes | None) -> int:
    """How far the lobby's count of item numbers has come."""
    try:
        return _only_block(F.decode(raw or b""), "LobbySaveData").int(
            "_generateNo", 0) or 0
    except (ValueError, LookupError, struct.error, RecursionError,
            TypeError, AttributeError):
        return 0


def _files_of(backup: Backup) -> dict[str, bytes | None]:
    """A backup's files, when they are still the ones that were kept; None
    for one the slot didn't have then."""
    try:
        sums = json.loads((backup.folder / _INFO).read_bytes())["files"]
        out = {n: (backup.folder / n).read_bytes() if n in sums else None
               for n in (SAVE, LOBBY)}
        if sums and all(hashlib.sha256(d).hexdigest() == sums[n]
                        for n, d in out.items() if d is not None):
            return out
    except (OSError, ValueError, LookupError, TypeError):
        pass
    raise SaveProblem(tr("save.save.backup_damaged"))


def restore(slot: Slot, backup: Backup) -> Backup | None:
    """Put a backup's files back in its slot, after backing up the ones
    there now. Returns that new backup (None when the slot was empty).
    Raises :class:`SaveProblem` with the files there now still in place."""
    if backup.folder.parent != _backups_of(slot):
        raise SaveProblem(tr("save.save.backup_of_another"))
    _refuse_while_running()
    old = _files_of(backup)
    _refuse_read_only(*(slot.folder / n for n in (SAVE, LOBBY)))
    now = {n: _read(slot.folder / n) if (slot.folder / n).exists() else None
           for n in (SAVE, LOBBY)}
    kept = _back_up(slot, now, _BEFORE_RESTORE) \
        if any(d is not None for d in now.values()) else None
    # Two files can't be replaced at one moment. Should the app be stopped in
    # between, the higher count of item numbers is the harmless one to have.
    order = [LOBBY, SAVE] if _counter(old[LOBBY]) >= _counter(now[LOBBY]) \
        else [SAVE, LOBBY]
    done: list[str] = []
    try:
        slot.folder.mkdir(parents=True, exist_ok=True)
        new = {n: _write_beside(slot.folder / n, d)
               for n in order if (d := old[n]) is not None}
        _refuse_while_running()
        _refuse_if_changed(slot, now)
        for n in order:
            if n in new:
                _replace(new[n], slot.folder / n)
            else:                           # it is in the backup just made
                (slot.folder / n).unlink(missing_ok=True)
            done.append(n)
    except OSError as e:
        problem = _not_written(e)
        if not _put_back(slot, now, done):
            problem = SaveProblem(tr("save.save.restore_half"))
        raise problem from None
    finally:
        for n in order:
            _clear_new(slot.folder / n)
    with contextlib.suppress(OSError):
        for n in order:
            path = slot.folder / n
            if (path.read_bytes() if path.exists() else None) != old[n]:
                logger.warning("save editor: a restored save was written over")
                raise SaveChanged(tr("save.save.restore_overwritten"))
    logger.info("save editor: a backup was restored")
    return kept


def _put_back(slot: Slot, files: dict[str, bytes | None], names: list[str]
              ) -> bool:
    """Undo a restore that stopped half way."""
    try:
        for n in names:
            path, data = slot.folder / n, files[n]
            if data is None:
                path.unlink(missing_ok=True)
            else:
                _replace(_write_beside(path, data), path)
    except (OSError, SaveProblem):
        logger.error("save editor: a restore stopped half way")
        return False
    return True
