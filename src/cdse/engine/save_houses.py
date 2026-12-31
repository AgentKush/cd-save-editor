"""The extra houses of the DLC's in a save: which the player has, and building
one.

Qt-free; ``save_editor`` does the rest.

WHAT IS KNOWN (game 2.07.03)
----------------------------
The player's people build seventeen houses as jobs. Such a job pays nothing.
When it is done, one of the game's variables is on, and the trigger that waits
for that variable is in a list of those that work. A finished house has
nothing else in the save, and a new one is empty. In all of the game's tables
only a house's own trigger asks for its variable, and no quest waits for its
job.

The two castles are built in the same way, but there the job is a step of a
quest, so they are never offered.

NOT TRIED in the running game yet. What is shown says so.
"""
from __future__ import annotations

import logging
import struct
from collections.abc import Callable, Collection, Iterator, Mapping
from dataclasses import dataclass

from cdse.engine import save_camp as C
from cdse.engine import save_file as F
from cdse.engine.dlc_gate import DlcAccess
from cdse.engine.game_data import Catalog, LoadCancelled, stoppable
from cdse.engine.map_tables import _records
from cdse.engine.people_tables import _bare
from cdse.engine.save_storage import levels_on
from cdse.engine.skill_tree import _Rows
from cdse.i18n import tr

__all__ = ["BUILD", "CARD", "DLC_TABLES", "House", "HouseEdits", "furniture", "load_houses"]

logger = logging.getLogger(__name__)

#: the changes: this and the house's variable
CARD, BUILD = "houses/", "build"
#: the tables that only have them with the DLC
DLC_TABLES = ("factionnode", "gameplaytrigger")

#: the variable -> the trigger and the place
_HOUSES = {
    1000095: (1000463, 1001270),
    1000096: (1000464, 1001271),
    1000097: (1000465, 1001272),
    1000098: (1000466, 1001273),
    1000099: (1000467, 1001274),
    1000100: (1000468, 1001275),
    1000101: (1000469, 1001276),
    1000102: (1000470, 1001277),
    1000103: (1000471, 1001278),
    1000104: (1000472, 1001279),
    1000105: (1000473, 1001280),
    1000106: (1000474, 1001281),
    1000107: (1000475, 1001282),
    1000108: (1000476, 1001283),
    1000109: (1000477, 1001284),
    1000110: (1000485, 1001302),
    1000111: (1000486, 1001303)}
#: the houses on an island that has to be ready first
_ISLANDS = {1000110: 1000083, 1000111: 1000088}
#: the camp is there
_CAMP = 1000005
_MISC, _WORKING = ("ContentsMiscSaveData",
                   "_activatedContentsPhaseGamePlayTriggerInfoKeyList")


@dataclass(frozen=True)
class House:
    """One of them, as the game's tables have it."""

    key: int
    trigger: int
    place: int
    #: the knowledge that has its name and picture
    know: int


def _read(catalog: Catalog) -> dict[int, House]:
    triggers, conditions, variables, nodes = (_Rows(catalog, n) for n in (
        "gameplaytrigger", "conditioninfo", "gameplayvariableinfo",
        "factionnode"))
    out = {}
    if triggers.dlc is None or nodes.dlc is None:
        return out
    for key, (trigger, place) in _HOUSES.items():
        # only while the game still has it as it was measured
        name = variables.get(key, ())
        t = triggers._of(triggers.dlc, trigger, ("_playerConditionInfo",))
        node = nodes._of(nodes.dlc, place, ("_knowledgeInfo",))
        asks = t and conditions._of(conditions.dlc, _bare(
            t["_playerConditionInfo"]), ("_originalString",))
        text = asks["_originalString"] if asks else b""
        text = text.decode("utf-8", "replace") if isinstance(text, bytes) \
            else text
        if name is None or node is None \
                or not name[""].startswith("House_Construction_") \
                or text != f"CheckGamePlayVariable({name['']})":
            raise ValueError(f"house {key} isn't as it was")
        out[key] = House(key, trigger, place, _bare(node["_knowledgeInfo"]))
    return out


def load_houses(catalog: Catalog | None,
                cancelled: Callable[[], bool] = lambda: False
                ) -> dict[int, House] | None:
    """The houses of the catalog's game, none without the DLC's files; None
    when they aren't as they are known. Raises :class:`LoadCancelled` soon
    after ``cancelled`` says so."""
    if catalog is None:
        return None
    try:
        return catalog._houses
    except AttributeError:
        pass
    got = None
    try:
        with stoppable(cancelled):
            got = _read(catalog)
    except LoadCancelled:
        raise
    except Exception as e:  # noqa: BLE001 - the rest of a save still works
        logger.warning("save houses: not read: %s: %s", type(e).__name__, e)
    catalog._houses = got
    return got


def furniture(catalog: Catalog) -> frozenset[int]:
    """The items that can be placed in a house, none when the game's tables
    don't say."""
    try:
        return catalog._furniture
    except AttributeError:
        pass
    got = frozenset()
    try:
        def held(stem: str) -> Iterator[tuple[int, int]]:
            rows = _Rows(catalog, stem)
            for table in filter(None, (rows.base, rows.dlc)):
                for key, r in _records(table, ("_gimmickInfo",)):
                    yield key, _bare(r["_gimmickInfo"])
        things = {g for _key, g in held("housingobjectinfo") if g}
        got = frozenset(k for k, g in held("iteminfo") if g in things)
    except Exception as e:  # noqa: BLE001 - the items are still there
        logger.warning("save furniture: not read: %s: %s",
                       type(e).__name__, e)
    catalog._furniture = got
    return got


class HouseEdits:
    """The houses of a save, and those that are built with the changes,
    which are in ``edits``. ``knows`` says whether the player knows
    something."""

    def __init__(self, body: F.Body, houses: Mapping[int, House],
                 edits: dict[tuple[str, str], int], dlc: DlcAccess,
                 knows: Callable[[int], bool]):
        self.houses, self._edits, self._dlc, self._knows = \
            houses, edits, dlc, knows
        self._rows = [(x.int("_gamePlayVariableKey"),
                       bool(x.int("_currentVariable", 0)))
                      for b in body.blocks
                      if b.type.name == "GamePlayVariableSaveData"
                      for x in b.list("_gamePlayVariableElementSaveData")]
        self._on = levels_on(body, [k for k, _on in self._rows]) or set()
        misc = [b for b in body.blocks if b.type.name == _MISC]
        field = misc[0].type.fields[misc[0].type.index[_WORKING]] \
            if len(misc) == 1 and _WORKING in misc[0].type.index else None
        self._works: set[int] = set()
        #: why none can be built, or ""
        self.note = "" if field is not None \
            and (field.kind, field.size) == (3, 4) and self._rows else tr(
            "save.houses.save_unknown")
        if not self.note:
            raw = misc[0].raw(_WORKING) or b""
            self._works = {k for k, in struct.iter_unpack("<I", raw)}
        self._busy = {
            x.int("_ownerFactionKey") for b in body.blocks
            if b.type.name == "FactionSaveData"
            and "_factionNodeElementSaveDataList" in b.type.index
            for x in b.list("_factionNodeElementSaveDataList")
            if "_operationKey" in x.type.index and x.int("_operationKey")}

    def has(self, key: int) -> bool:
        return key in self._on

    def builds(self, key: int) -> bool:
        return (f"{CARD}{key}", BUILD) in self._edits

    def working(self, key: int) -> bool:
        """Whether the player's people build it now."""
        return not self.has(key) and self.houses[key].place in self._busy

    def why_not(self, key: int) -> str:
        """Why a house can't be built, or ""."""
        h = self.houses.get(key)
        if h is None:
            return tr("save.houses.save_unknown")
        if self._dlc.why:
            return self._dlc.why
        if self.has(key):
            return tr("save.houses.have_it")
        if _CAMP not in self._on:
            return tr("save.houses.no_camp")
        if self.note:
            return self.note
        if key in {k for k, _on in self._rows} or h.trigger in self._works:
            return tr("save.houses.kept_oddly")
        if (island := _ISLANDS.get(key)) and island not in self._on:
            return tr("save.houses.no_island")
        if self.working(key):
            return tr("save.houses.at_work")
        return "" if self._knows(h.know) else tr("save.houses.not_found")

    def set(self, key: int, on: bool) -> None:
        """``why_not`` says why it can't be built."""
        if on:
            self._edits[f"{CARD}{key}", BUILD] = 1
        else:
            self._edits.pop((f"{CARD}{key}", BUILD), None)

    def open(self) -> list[int]:
        """Those that can be built and aren't yet."""
        return [k for k in self.houses
                if not self.builds(k) and not self.why_not(k)]

    def write(self, body: F.Body, edits: Collection[tuple[str, str]],
              wanted: dict[tuple, tuple]) -> None:
        """Put the changes in ``body``, and the differences they make in
        ``wanted``."""
        keys = [int(card.removeprefix(CARD)) for card, _name in edits
                if card.startswith(CARD)]
        if not keys:
            return
        wanted |= C.turn_on(body, keys)
        nth, misc = next((i, b) for i, b in enumerate(body.blocks)
                         if b.type.name == _MISC)
        old = misc.raw(_WORKING)
        new = (old or b"") + struct.pack(
            f"<{len(keys)}I", *(self.houses[k].trigger for k in keys))
        misc.values[misc.type.index[_WORKING]] = new
        wanted[nth, _WORKING] = old, new
