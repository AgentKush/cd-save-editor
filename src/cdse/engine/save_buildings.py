"""The buildings of the camp in a save: the farm, the ranch, the pond, the
insect storage and the farm of the second camp.

Qt-free; ``save_editor`` does the rest. What they look like and where they are
is in ``camp_plan``.

HOW THE GAME KEEPS THEM (game 2.07.03)
--------------------------------------
Each is one of the game's variables, on or not there, as the levels of the camp
are (``save_camp``). The player's people build it: a job of theirs turns the
variable on and pays contribution. The game offers that job only while the
variable isn't there. So what is built by the app can't be built by them any
more, and what the job pays is missed. All the rest that shows a building, what
can be done there and what it looks like, asks for the variable only. Saves of
players who came that far have all five on.

The pond and the insect storage are at either camp with the same variable: they
are wherever the camp is by then. A building can't be moved, as the save has no
place of it.
"""
from __future__ import annotations

from collections.abc import Collection, Mapping
from dataclasses import dataclass
from typing import Any

from cdse.engine import save_camp as C
from cdse.engine import save_file as F
from cdse.engine import save_place as L
from cdse.engine import save_storage as R
from cdse.i18n import tr

__all__ = ["BUILDINGS", "CARD", "ON", "Building", "BuildingEdits"]

#: the change that a building is there; its card is this and its name
CARD, ON = "building-", "built"
#: the levels of the camp, the lowest first
LEVELS = (1000005, 1000006, 1000007, 1000008, 1000009)
_THIRD = 1000007
_DONE = 5


@dataclass(frozen=True)
class Building:
    """What the camp's people can build."""

    #: GamePlayVariableInfoKey
    key: int
    #: the camps it can be at -> the job that builds it there and the
    #: Greymane Contribution that pays
    jobs: Mapping[str, tuple[int, int]]
    #: the mission or quest that has to be over before the game offers it
    mission: int = 0
    quest: int = 0


_HILL, _CITY = L.HILL.name, L.CITY.name
BUILDINGS = {
    "farm": Building(1000002, {_HILL: (0x9F009A66, 150)}, mission=1001061),
    "ranch": Building(1000001, {_HILL: (0x82285CEF, 150)}, mission=1001064),
    "pond": Building(1000045, {_HILL: (0x5AE730CB, 150),
                               _CITY: (0x6F178BC9, 150)}),
    "insects": Building(1000058, {_HILL: (0xA272C3DD, 150),
                                  _CITY: (0xF4525D9E, 100)}),
    "farm2": Building(1000046, {_CITY: (0xB0C58598, 150)}, quest=1000867)}


class BuildingEdits:
    """The buildings of a save, and those that are there with the changes,
    which are in ``edits``."""

    def __init__(self, body: F.Body, edits: dict[tuple[str, str], int]):
        self._edits = edits
        #: why none can be built, or ""
        self.note = ""
        self._on: set[int] = set()
        self._there: set[int] = set()
        self._at_work: set[int] = set()
        self._over: set[tuple[str, int]] = set()
        on = R.levels_on(body, {*LEVELS, *(b.key for b in
                                           BUILDINGS.values())})
        if on is None:
            self.note = C.UNKNOWN
            return
        self._on = on
        try:
            self._there = set(C.variables(body))
            self._at_work = C.at_work(body)
            self.note = C.why_reward_waits(body)
            quests = body.block("QuestSaveData")
            self._over = {
                (what, x.int(key)) for what, rows, key in (
                    ("mission", "_missionStateList", "_key"),
                    ("quest", "_questStateList", "_questKey"))
                for x in quests.list(rows) if x.int("_state") == _DONE}
        except (F.UnknownSave, LookupError):
            self.note = C.UNKNOWN

    def has(self, name: str) -> bool:
        return BUILDINGS[name].key in self._on

    def builds(self, name: str) -> bool:
        """Whether it is there with the changes only."""
        return (f"{CARD}{name}", ON) in self._edits

    def working(self, name: str) -> bool:
        """Whether the player's people build it now."""
        return not self.has(name) and any(
            job in self._at_work for job, _pays in
            BUILDINGS[name].jobs.values())

    def level(self) -> int:
        """The level of the first camp, 0 before it has one."""
        return max((i for i, k in enumerate(LEVELS, 1) if k in self._on),
                   default=0)

    def pays(self, name: str, camp: str) -> int:
        """What the job for it pays at this camp."""
        return BUILDINGS[name].jobs.get(camp, (0, 0))[1]

    def why_not(self, name: str, camp: L.Camp, full: bool | None = None
                ) -> str:
        """Why it can't be built, or "". ``camp`` is where the camp is with
        the changes, and ``full`` whether they make it the full-size one, or
        (False) take that back."""
        b = BUILDINGS[name]
        if self.has(name):
            return tr("save.plan.have_it")
        if camp.spot is None:
            return camp.why
        if self.note:
            return self.note
        if b.key in self._there:            # there, and off
            return C.UNKNOWN
        if self.working(name):
            return tr("save.save.camp_job_running")
        if camp.spot.name not in b.jobs and _HILL not in b.jobs:
            return tr("save.plan.why_city")
        third = full or full is None and _THIRD in self._on
        if not third and (camp.spot is L.HILL or _CITY not in b.jobs):
            return tr("save.plan.why_level", n=LEVELS.index(_THIRD) + 1)
        if b.mission and ("mission", b.mission) not in self._over \
                or b.quest and ("quest", b.quest) not in self._over:
            return tr("save.plan.why_quests")
        return ""

    def set(self, name: str, on: bool) -> None:
        """``why_not`` says why it can't be built."""
        if on:
            self._edits[f"{CARD}{name}", ON] = 1
        else:
            self._edits.pop((f"{CARD}{name}", ON), None)

    def write(self, body: F.Body, edits: Collection[tuple[str, str]],
              wanted: dict[tuple, Any]) -> None:
        """Put the changes in ``body``, and the differences they make in
        ``wanted``."""
        keys = [BUILDINGS[card.removeprefix(CARD)].key for card, _name
                in edits if card.startswith(CARD)]
        if keys:
            wanted |= C.turn_on(body, keys)
