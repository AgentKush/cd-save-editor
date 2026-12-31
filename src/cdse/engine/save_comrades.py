"""The player's comrades in a save: who is with them, who works where, and the
jobs that run.

Qt-free; ``save_editor`` does the rest. A comrade is a companion like a mount
(see ``save_mounts``), of kinds of their own.

WHAT IS KNOWN (game 2.07.03, twelve saves)
------------------------------------------
Each of them comes with a goal of a quest: ``missioninfo._resultDataList``
names a drop set, and that a character. They are in the save exactly when the
goal is finished; 660 times out of 660. They have no levels, and nothing about
being hurt or dead. The seven who carry a lantern come with it.

One, a machine, is built in a job that the camp's research opens.

A job that runs is in the row of its place, ``FactionNodeElementSaveData``.
Its progress goes up to the job's work. Who works there is in a list there,
and has the place in ``_workPlaceFactionNodeKey``.

ONLY THE GAME CAN SHOW that it pays a job whose progress was raised, and that
somebody who was put back is as before. What is shown says so.
"""
from __future__ import annotations

import logging
import math
import struct
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass
from typing import Any

from cdse.engine import save_file as F
from cdse.engine import save_items as I
from cdse.engine import save_mounts as H
from cdse.engine.dlc_gate import DlcAccess
from cdse.engine.game_data import Catalog, LoadCancelled, go_on, stoppable
from cdse.engine.map_tables import _records
from cdse.engine.people_tables import _bare
from cdse.engine.skill_tree import _Rows, game_texts
from cdse.i18n import tr

__all__ = ["AWAY", "BACK", "CARD", "DLC_TABLES", "DONE", "GONE", "HERE", "JOB", "NOT_YET",
           "SHOP", "Comrade", "ComradeEdits", "Crew", "Job", "Person",
           "load_crew"]

logger = logging.getLogger(__name__)

#: the changes: this and the character's key, or JOB and the place's
CARD, JOB = "comrades/", "comrades/job/"
#: what they are about
BACK, DONE = "back", "done"
#: how it is with somebody: with the player, on a job, in the shop at the
#: camp, not there although the quest gave them, and not there yet
HERE, AWAY, SHOP, GONE, NOT_YET = "here", "away", "shop", "gone", "not yet"

#: the kinds of companions they are, and how they are called
DLC_TABLES = ("factionnode",)
_KINDS = {70: "save.comrades.kind_fighter", 71: "save.comrades.kind_marksman",
          72: "save.comrades.kind_worker", 74: "save.comrades.kind_trader"}
#: the machine, the research that opens the job that builds it, and what the
#: job teaches
MACHINE, RESEARCH, TAUGHT = 1000006, 1002955, 2147483092
#: the place where the game builds it
FACTORY = 1000218
_REWARDS = "_factionStoredOperationRewardList"
_FINISHED = 5
#: this much is left of a job that is finished, for the game to do
_LEFT = .05
#: field -> its type, kind and size, as this module needs them
_PLACE = {"_ownerFactionKey": ("FactionNodeKey", 0, 4),
          "_operationKey": ("FactionOperationKey", 0, 4),
          "_operationCurrentProgress": ("float", 0, 4),
          "_operationStateType": ("FactionOperationStateType", 2, 1),
          "_operatorMercenaryList": ("ReflectObject", 6, 0)}


@dataclass(frozen=True)
class Person:
    """Somebody who can be with the player, as the game's tables have them."""

    key: int
    name: str
    kind: int
    picture: str = ""
    #: the goal of a quest that brings them, and the quest; 0 for none
    goal: int = 0
    quest: int = 0

    @property
    def role(self) -> str:
        return tr(_KINDS[self.kind])


@dataclass(frozen=True)
class Job:
    #: how much work it is
    total: int
    #: only the DLC has it
    dlc: bool = False


@dataclass(frozen=True)
class Crew:
    """What the tables say of the comrades and their jobs."""

    people: Mapping[int, Person]
    jobs: Mapping[int, Job]
    #: a place -> the knowledge that has its name
    places: Mapping[int, int]


@dataclass(frozen=True)
class Comrade:
    """Somebody with the changes."""

    card: str
    who: Person
    how: str
    #: where they work, 0 for nowhere
    place: int = 0
    #: they are put back or added with the changes
    new: bool = False


@dataclass(frozen=True)
class Running:
    """A job that runs."""

    card: str
    place: int
    key: int
    #: what it is in the tables, None when they don't have it
    job: Job | None
    progress: float
    people: tuple[int, ...]
    repeats: bool
    #: it is finished with the changes
    done: bool = False

    @property
    def percent(self) -> int:
        if self.job is None:
            return 0
        return max(0, min(100, int(self.progress * 100 / self.job.total)))


# ── the game's tables ──────────────────────────────────────────────────


def _read(catalog: Catalog) -> Crew:
    names = game_texts(catalog, "character.paloc")["character.paloc"]
    if catalog._strings is None:
        catalog._strings = catalog._read_strings()
    chars = _Rows(catalog, "characterinfo")
    fields = ("_mercenaryInfo", "_characterName", "_uiPortraitPath")
    # those that only the DLC has keep its castles and never come along
    found = {k: r for k, r in _records(chars.base, fields)
             if _bare(r["_mercenaryInfo"]) in _KINDS}
    drops, missions = (_Rows(catalog, n) for n in ("dropsetinfo",
                                                   "missioninfo"))
    gives: dict[int, tuple[int, ...]] = {}

    def who(drop: int) -> tuple[int, ...]:
        """The comrades in a drop set."""
        if drop not in gives:
            r = drops.get(drop, ("_list",))
            gives[drop] = tuple(k for k in _characters(r["_list"])
                                if k in found) if r else ()
        return gives[drop]
    comes: dict[int, tuple[int, int]] = {}
    for table in filter(None, (missions.base, missions.dlc)):
        for goal, r in _records(table, ("_resultDataList", "_parentQuest",
                                        "_parentMissionInfo")):
            for x in _bare(r["_resultDataList"]):
                x = _bare(x["m0"])
                if x["m0"] != 0:
                    continue
                for k in who(x["m2"]):
                    comes.setdefault(k, (goal, _quest_of(missions, r)))
    people = {}
    for key, r in found.items():
        if key not in comes and key != MACHINE:
            continue                    # nothing brings them
        said = _bare(r["_characterName"]) or {}
        people[key] = Person(
            key, " ".join(names.get(said.get("index", 0), "").split()),
            _bare(r["_mercenaryInfo"]),
            catalog._strings.get(_bare(r["_uiPortraitPath"]), ""),
            *comes.get(key, ()))
    jobs, places = _jobs(catalog)
    return Crew(people, jobs, places)


def _quest_of(missions: _Rows, r: dict) -> int:
    """The quest of a goal, which only its step may name."""
    for _n in range(6):
        if quest := _bare(r["_parentQuest"]):
            return quest
        if not (above := _bare(r["_parentMissionInfo"])):
            break
        r = missions.get(above, ("_parentQuest", "_parentMissionInfo"))
        if r is None:
            break
    return 0


def _characters(rows: Any) -> Iterator[int]:
    """The characters that a drop set gives."""
    for row in _bare(rows):
        what = _bare(_bare(row["m0"]).get("value"))
        if what and what["m1"]["tag"] == 1:
            yield what["m0"]


def _jobs(catalog: Catalog) -> tuple[dict[int, Job], dict[int, int]]:
    nodes, jobs, places = _Rows(catalog, "factionnode"), {}, {}
    for table in filter(None, (nodes.base, nodes.dlc)):
        for key, r in _records(table, ("_knowledgeInfo",
                                       "_factionScheduleInfoList")):
            places.setdefault(key, _bare(r["_knowledgeInfo"]))
            for x in map(_bare, _bare(r["_factionScheduleInfoList"])):
                go_on()
                number, = struct.unpack_from("<I", _bare(x["m7"]), 14)
                steps = _bare(x["m1"])
                if number in jobs or len(steps) < 2:
                    continue
                total, = struct.unpack_from(
                    "<I", _bare(_bare(steps[1])["m0"]), 5)
                if 0 < total <= 10000:
                    jobs[number] = Job(total, table is not nodes.base)
    return jobs, places


def load_crew(catalog: Catalog | None,
              cancelled: Callable[[], bool] = lambda: False) -> Crew | None:
    """The comrades of the catalog's game; None when there is no game or its
    files don't hold them the way it is known. Raises
    :class:`LoadCancelled` soon after ``cancelled`` says so."""
    if catalog is None:
        return None
    try:
        return catalog._crew
    except AttributeError:
        pass
    crew = None
    try:
        with stoppable(cancelled):
            crew = _read(catalog)
        if not crew.people:
            raise ValueError("nobody found")
    except LoadCancelled:
        raise
    except Exception as e:  # noqa: BLE001 - the rest of a save still works
        logger.warning("save comrades: not read: %s: %s", type(e).__name__, e)
        crew = None
    catalog._crew = crew
    return crew


# ── the save ───────────────────────────────────────────────────────────


class ComradeEdits:
    """The comrades of a save, and the changes to them, which are in
    ``edits``. ``knows`` says whether the player knows something."""

    def __init__(self, body: F.Body, crew: Crew,
                 edits: dict[tuple[str, str], int], dlc: DlcAccess,
                 knows: Callable[[int], bool]):
        self.crew, self._edits, self._dlc, self._knows = \
            crew, edits, dlc, knows
        #: why nobody can be added, or ""
        self.note = "" if H.writes(body) else tr("save.comrades.save_unknown")
        self._there: dict[int, F.Obj] = {}
        self._by_number: dict[int, int] = {}
        for x in H._rows_of(body, "MercenarySaveData"):
            key = x.int("_characterKey")
            if key in crew.people:
                self._there[key] = x
                self._by_number[x.int("_mercenaryNo")] = key
        self._done = {x.int("_key") for x in H._rows_of(
            body, "MissionStateData") if x.int("_state") == _FINISHED}
        self._shop = {
            y.int("_mercenaryNo") for x in H._rows_of(
                body, "FactionElementSaveData") for y in x.walk()
            if "_mercenaryNo" in y.type.index}
        self._rows = {
            x.int("_ownerFactionKey"): (path, x)
            for path, x in _places(body) if x.int("_operationKey")}
        #: whether what a job brought still waits for the player
        self._rewards = any(
            b.list(_REWARDS) for b in body.blocks
            if b.type.name == "FactionSaveData" and _REWARDS in b.type.index)
        types = {t.name: {f.name: (f.type, f.kind, f.size) for f in t.fields}
                 for t in body.types}
        #: why no job can be finished, or ""
        self.jobs_note = "" if all(
            types.get("FactionNodeElementSaveData", {}).get(n) == want
            for n, want in _PLACE.items()) else tr(
            "save.comrades.jobs_unknown")

    # -- who ------------------------------------------------------------

    def comrades(self) -> list[Comrade]:
        """Everybody, by their name."""
        return sorted((self.comrade(f"{CARD}{k}") for k in self.crew.people),
                      key=lambda c: (c.who.key == MACHINE,
                                     c.who.name.casefold()))

    def comrade(self, card: str) -> Comrade | None:
        key = card.removeprefix(CARD)
        who = self.crew.people.get(int(key)) if key.isdigit() else None
        if who is None:
            return None
        x = self._there.get(who.key)
        if x is None:
            return Comrade(card, who, GONE if who.goal in self._done
                           else NOT_YET, new=(card, BACK) in self._edits)
        place = x.int("_workPlaceFactionNodeKey", 0) \
            if "_workPlaceFactionNodeKey" in x.type.index else 0
        return Comrade(card, who, AWAY if place else SHOP
                       if x.int("_mercenaryNo") in self._shop else HERE,
                       place)

    @property
    def count(self) -> tuple[int, int]:
        """How many are there, and how many the quests bring."""
        brought = [k for k, p in self.crew.people.items() if p.goal]
        return sum(k in self._there for k in brought), len(brought)

    def why_not_add(self, card: str) -> str:
        """Why somebody can't be put back, or ""."""
        c = self.comrade(card)
        if c is None or c.how not in (GONE, NOT_YET):
            return tr("save.comrades.is_there")
        if c.how == NOT_YET:
            if c.who.key != MACHINE:
                return tr("save.comrades.quest_first")
            if not self._knows(RESEARCH):
                return tr("save.comrades.research_first")
            if FACTORY in self._rows or self._rewards:
                # or there may be two of it
                return tr("save.comrades.machine_at_work")
        return self.note

    def lacks_research(self, card: str) -> bool:
        """Whether this is the machine, and what is needed to build it isn't
        known (any more)."""
        return card == f"{CARD}{MACHINE}" and not self._knows(RESEARCH)

    def add(self, card: str) -> None:
        """``why_not_add`` says why not."""
        self._edits[card, BACK] = 1

    # -- jobs -----------------------------------------------------------

    def jobs(self) -> list[Running]:
        return [self._running(place) for place in self._rows]

    def _running(self, place: int) -> Running:
        _path, x = self._rows[place]
        key, card = x.int("_operationKey"), f"{JOB}{place}"
        job = self.crew.jobs.get(key)
        done = (card, DONE) in self._edits
        raw = x.raw("_operationCurrentProgress")
        now = struct.unpack("<f", raw)[0] if raw else 0.
        return Running(
            card, place, key, job, _nearly(job) if done and job else now,
            tuple(self._by_number.get(y.int("_mercenaryNo"), 0)
                  for y in x.list("_operatorMercenaryList")),
            bool(x.int("_operationShouldRepeat", 0)), done)

    def why_not_finish(self, card: str) -> str:
        """Why a job can't be finished, or ""."""
        place = card.removeprefix(JOB)
        if not place.isdigit() or int(place) not in self._rows:
            return tr("save.comrades.no_job")
        if self.jobs_note:
            return self.jobs_note
        x, j = self._rows[int(place)][1], self._running(int(place))
        if j.done:
            return ""
        if j.job is None or x.int("_operationStateType") != 1 \
                or not math.isfinite(j.progress) or not j.people \
                or 0 in j.people or any(
                self.comrade(f"{CARD}{k}").place != j.place
                for k in j.people):
            return tr("save.comrades.job_unknown")
        if j.progress >= _nearly(j.job):
            return tr("save.comrades.job_ends")
        return self._dlc.why if j.job.dlc else ""

    def finish(self, card: str) -> None:
        """``why_not_finish`` says why not."""
        self._edits[card, DONE] = 1

    # -- the changes ----------------------------------------------------

    def change_text(self, card: str, place: Callable[[int], str]) -> str:
        """A change as a sentence; ``place`` gives a place's name."""
        if card.startswith(JOB):
            return tr("save.comrades.change_job", place=place(
                int(card.removeprefix(JOB))))
        c = self.comrade(card)
        return tr("save.comrades.change_machine" if c.who.key == MACHINE
                  else "save.comrades.change_back", name=c.who.name)

    def uses_dlc(self) -> bool:
        return any(card.startswith(JOB) and (j := self._running(int(
            card.removeprefix(JOB))).job) is not None and j.dlc
            for card, _name in self._edits)

    @property
    def new_numbers(self) -> int:
        """How many numbers the changes take when the save is written."""
        return sum(c.startswith(CARD) and name == BACK
                   for c, name in self._edits)

    def write(self, body: F.Body, edits: Mapping[tuple[str, str], int],
              wanted: dict[tuple, tuple], *, counter: int) -> None:
        """Put the changes in ``body``, and the differences they make in
        ``wanted``."""
        numbers = I.free_numbers(I.used_numbers(body), counter)
        H.put_among(body, [
            H.companion(body, int(card.removeprefix(CARD)), next(numbers))
            for card, name in edits if card.startswith(CARD)
            and name == BACK], wanted)
        rows = None
        for card, name in edits:
            if not card.startswith(JOB) or name != DONE:
                continue
            rows = rows or {x.int("_ownerFactionKey"): (path, x)
                            for path, x in _places(body)
                            if x.int("_operationKey")}
            path, x = rows[int(card.removeprefix(JOB))]
            field = "_operationCurrentProgress"
            old, new = x.raw(field), struct.pack("<f", _nearly(
                self.crew.jobs[x.int("_operationKey")]))
            x.values[x.type.index[field]] = new
            wanted[(*path, field)] = old, new


def _nearly(job: Job) -> float:
    return job.total - _LEFT


def _places(body: F.Body) -> Iterator[tuple[tuple, F.Obj]]:
    """The places of the save that the player's people can work at."""
    name = "_factionNodeElementSaveDataList"
    for nth, b in enumerate(body.blocks):
        if b.type.name == "FactionSaveData" and name in b.type.index:
            for i, x in enumerate(b.list(name)):
                if x.type.name == "FactionNodeElementSaveData" \
                        and "_operationKey" in x.type.index:
                    yield (nth, name, i), x
