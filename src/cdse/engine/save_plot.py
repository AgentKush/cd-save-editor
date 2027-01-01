"""The player's house at the camp, which has to move along when the camp does.

Qt-free; ``save_editor`` does the rest, and ``save_place`` knows where the
camp is.

WHAT IS KNOWN (game 2.07.03)
----------------------------
The plot of that house is an area of the game's: :data:`HILL` at Howling Hill,
:data:`CITY` in the City of Pailune. The one that works is in a list of the
save. A record of the save has the area and which house stands there, and each
thing that was placed in the house has the area too, and where it is in the
world.

One goal of the quest that moves the camp puts the new area in the list and
takes the old one out. The game does that when the goal starts. It never
starts when the app completes the quest: the game only ends it then. The camp
is in the city after that, and the house stays behind. The game's tables ask
for the quest not to be over at the old plot, and for the record of the new
area at the new one, so there is no house to build in at either.

:func:`put` does what is missing. The two plots are the same, one turned round
by half: the nine things that everybody starts with stand in the saves of
players who moved in the game where :func:`_turned` puts them, to 2 mm and
with the same direction. Things that hang on others go along.

Tried in the running game on 2027-01-01: after this the camp can be built. The
saves of players who moved have no such record for the city, but the tables
ask for it.
"""
from __future__ import annotations

import struct

from cdse.engine import save_file as F

__all__ = ["CARD", "CITY", "HILL", "MOVE", "put", "stayed"]

#: the change that moves the house
CARD, MOVE = "plot", "move"
#: GamePlayTriggerInfoKey of the two plots
HILL, CITY = 1000257, 1000258

_MISC, _WORKING, _HOUSES, _AREA = (
    "ContentsMiscSaveData", "_activatedContentsPhaseGamePlayTriggerInfoKeyList",
    "_playerHouseList", "_gamePlayTriggerInfoKey")
_FIELD, _THINGS, _KEY, _ROOT, _PLACED, _WHERE = (
    "FieldSaveData", "_fieldGimmickSaveDataList", "_fieldGimmickSaveDataKey",
    "_saveRootFieldGimmickSaveDataKey", "_housingPlacedGamePlayTriggerInfoKey",
    "_transform")
#: scale, rotation (x, y, z, w) and position
_TEN = struct.Struct("<10f")
#: what the places of a thing in the two plots add up to, and how much higher
#: the new one is
_X, _UP, _Z = -20354.41, 54.67, -4197.20


def _turned(where: bytes) -> bytes:
    """The place in the new plot for one in the old."""
    a, b, c, i, j, k, w, x, y, z = _TEN.unpack(where)
    return _TEN.pack(a, b, c, -k, -w, i, j, _X - x, y + _UP, _Z - z)


def _list(body: F.Body) -> tuple[int, F.Obj, list[int]] | None:
    """The block with the areas that work, and these; None when a save keeps
    them in another way."""
    found = [(n, b) for n, b in enumerate(body.blocks)
             if b.type.name == _MISC]
    if len(found) != 1 or _WORKING not in found[0][1].type.index:
        return None
    n, misc = found[0]
    field = misc.type.fields[misc.type.index[_WORKING]]
    if (field.kind, field.size) != (3, 4):
        return None
    return n, misc, [k for k, in struct.iter_unpack(
        "<I", misc.raw(_WORKING) or b"")]


def _things(body: F.Body) -> list[tuple[int, int, F.Obj]] | None:
    """All that belongs to the old house: the number of its block, its own
    there, and it. None when one of them has no place that can be read."""
    out = []
    for n, b in enumerate(body.blocks):
        if b.type.name != _FIELD or not b.has(_THINGS):
            continue
        rows = b.list(_THINGS)
        keys = {x.int(_KEY) for x in rows if x.int(_PLACED, 0) == HILL}
        out += [(n, i, x) for i, x in enumerate(rows)
                if x.int(_PLACED, 0) == HILL or x.int(_ROOT) in keys]
    return out if all(x.has(_WHERE) and len(x.raw(_WHERE)) == _TEN.size
                      for _n, _i, x in out) else None


def stayed(body: F.Body) -> bool:
    """Whether the house is still at Howling Hill, as far as the save says.
    Whether the camp is, is for ``save_place`` to say."""
    got = _list(body)
    return got is not None and got[2].count(HILL) == 1 \
        and CITY not in got[2] and _things(body) is not None


def put(body: F.Body) -> dict[tuple, tuple]:
    """Move the house, which :func:`stayed`, to the city. Gives the
    differences that makes."""
    out: dict[tuple, tuple] = {}

    def change(x: F.Obj, path: tuple, name: str, new: bytes) -> None:
        at = x.type.index[name]
        out[*path, name] = x.values[at], new
        x.values[at] = new

    n, misc, works = _list(body)
    change(misc, (n,), _WORKING, struct.pack(
        f"<{len(works)}I", *(CITY if k == HILL else k for k in works)))
    if misc.has(_HOUSES):
        for i, x in enumerate(misc.list(_HOUSES)):
            if x.int(_AREA) == HILL:
                change(x, (n, _HOUSES, i), _AREA, x.bytes_for(_AREA, CITY))
    for n, i, x in _things(body):
        path = n, _THINGS, i
        if x.int(_PLACED, 0) == HILL:
            change(x, path, _PLACED, x.bytes_for(_PLACED, CITY))
        change(x, path, _WHERE, _turned(x.raw(_WHERE)))
    return out
