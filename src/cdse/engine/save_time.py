"""The time of day in a save, and moving it on to an hour the player picks.

Qt-free; ``save_editor`` does the rest. Only the one number of the clock is
written.

WHAT IS KNOWN (game 2.07.03, 12 saves of three games)
-----------------------------------------------------
The clock is ``_fieldTimeRaw`` of the one place a save has
(``save_place``), in thousandths of a second. A day has 21 hours of those, not
24: from 21:00 to 03:00 the time runs twice as fast. The day it is then is the
one in ``_currentFarmUpdateDay`` in all 12 saves, and the times that knowledge
was learned at, turned into times of day this way, are those of the quests that
taught it.

The game moves the clock on by itself when the player waits or sleeps, by up to
12 hours, and two saves of one game are more than a day apart after eleven
minutes. So what goes by it (shops, animals, the people's jobs, steps of a quest
that wait) is used to a jump. Going back would put all of those times in the
future, which no save has. So the clock only moves on, and by less than a day:
no more than one midnight goes by.

``_currentFarmUpdateDay`` stays as it is, so that the game does what it does
once a day. While it is behind, the clock isn't moved again.

NOT KNOWN: nobody has loaded such a save in the game yet. The weather isn't
kept in a save.
"""
from __future__ import annotations

from dataclasses import dataclass

from cdse.engine import save_file as F
from cdse.i18n import tr

__all__ = ["CARD", "HOUR", "HOURS", "Clock", "next_at", "put", "read",
           "to_clock", "to_raw"]

#: the change that moves the time on; its value is the hour
CARD, HOUR = "time", "hour"
#: morning, noon, evening and night
HOURS = (6, 12, 18, 22)

_H = 3_600_000
_DAY = 21 * _H
_BLOCK, _ROWS, _RAW = "TransformSaveData", "_fieldSaveDataList", "_fieldTimeRaw"
_MAIN = 1


@dataclass(frozen=True)
class Clock:
    """What a save says of the time."""

    raw: int = 0
    #: why it can't be changed, or ""
    why: str = ""

    @property
    def text(self) -> str:
        """The time of day, "" when it isn't known."""
        hours, minutes = divmod(to_clock(self.raw)[1] // 60_000, 60)
        return f"{hours:02d}:{minutes:02d}" \
            if self.raw else ""


def to_clock(raw: int) -> tuple[int, int]:
    """The day, and the thousandths of a second since its midnight."""
    day, m = divmod(raw, _DAY)
    if 2 * m < 3 * _H:
        return day, 2 * m
    if 2 * m <= 39 * _H:
        return day, m + 3 * _H // 2
    return day, 21 * _H + 2 * (m - 39 * _H // 2)


def to_raw(day: int, ms: int) -> int:
    """The same the other way."""
    if ms < 3 * _H:
        m = ms // 2
    elif ms <= 21 * _H:
        m = ms - 3 * _H // 2
    else:
        m = 39 * _H // 2 + (ms - 21 * _H) // 2
    return day * _DAY + m


def next_at(raw: int, hour: int) -> int:
    """The clock when it is this hour next, which is never now."""
    day, ms = to_clock(raw)
    return to_raw(day + (hour * _H <= ms), hour * _H)


def _row(body: F.Body) -> tuple[int, F.Obj] | None:
    found = [(i, b) for i, b in enumerate(body.blocks)
             if b.type.name == _BLOCK]
    if len(found) != 1 or not found[0][1].has(_ROWS):
        return None
    rows = found[0][1].list(_ROWS)
    return (found[0][0], rows[0]) if len(rows) == 1 else None


def read(body: F.Body) -> Clock:
    """The time in the save, and why it can't be moved on."""
    odd = tr("save.save.time_unknown")
    if (got := _row(body)) is None:
        return Clock(why=odd)
    block, row = got
    of = {f.name: (f.type, f.kind, f.size) for f in row.type.fields}
    raw = row.int(_RAW) if _RAW in of else None
    if not raw or of[_RAW] != ("uint64", 0, 8) \
            or row.int("_fieldInfoKey") != _MAIN \
            or body.blocks[block].int("_lastfieldInfoKey") != _MAIN:
        return Clock(why=odd)
    days = [b.int("_currentFarmUpdateDay", 0) for b in body.blocks
            if b.type.name == "MercenaryClanSaveData"
            and "_currentFarmUpdateDay" in b.type.index]
    day = to_clock(raw)[0]
    if days == [day - 1]:
        return Clock(raw, tr("save.save.time_load_first"))
    if days != [day]:
        return Clock(raw, odd)
    try:
        scene = body.block("QuestSaveData").int("_loadingTargetStageKey")
    except (F.UnknownSave, LookupError):
        return Clock(raw, odd)
    return Clock(raw, tr("save.save.time_in_scene") if scene else "")


def put(body: F.Body, hour: int) -> dict[tuple, tuple]:
    """Move the clock on to this hour. Gives the difference that makes."""
    block, row = _row(body)
    old, at = row.raw(_RAW), row.type.index[_RAW]
    new = row.bytes_for(_RAW, next_at(row.int(_RAW), hour))
    row.values[at] = new
    return {(block, _ROWS, 0, _RAW): (old, new)}
