"""The biggest catch of each kind of fish: reading it from a save, and
writing another size.

Qt-free. The changes live in the save editor's own list, one for each fish,
as tenths of a centimetre.

MEASURED ON GAME 2.07.03
------------------------
* ``ContentsMiscSaveData`` has a list, ``_miniGameRecords``, with a row for
  each kind of fish that was caught: the number of its knowledge, and the
  size in centimetres as a float. The Journal shows it as "Biggest caught".
* A save from before the first catch has no such list, or not the type of
  its rows. The app can't add a type, so nothing can be written there.
* No quest, challenge or reward in the game's files asks for a size, so it is
  only for show. How big a fish can get isn't in the tables that were read:
  the biggest that was seen is 126.2 cm, so :data:`MOST` is the app's own.

Nobody has looked at a size that was written here in the running game yet.
"""
from __future__ import annotations

import math
import struct
from collections.abc import Mapping

from cdse.engine import save_file as F

__all__ = ["CARD", "MOST", "SIZE", "put", "read", "tenths"]

#: the card of a fish's change, before the number of its knowledge, and the
#: field
CARD, SIZE = "fishing/", "size"
#: the biggest size that can be typed in, in tenths of a centimetre
MOST = 1300

_BLOCK, _ROWS, _ROW = ("ContentsMiscSaveData", "_miniGameRecords",
                       "MiniGameRecordSaveData")
_KEY, _RECORD = "_key", "_record"
#: the fields of a row, as they have to be
_FIELDS = {_KEY: ("KnowledgeKey", 0, 4), _RECORD: ("float", 0, 4)}
_FLOAT = struct.Struct("<f")


def tenths(cm: float) -> int:
    return round(cm * 10)


def _rows(body: F.Body) -> tuple[int, F.Obj, F.TypeDef] | None:
    """Where the block is, itself and the type of a row; None when the save
    has no records or keeps them in another way."""
    found = [(i, b) for i, b in enumerate(body.blocks)
             if b.type.name == _BLOCK]
    kind = [t for t in body.types if t.name == _ROW]
    if len(found) != 1 or len(kind) != 1 or not found[0][1].has(_ROWS) \
            or {f.name: (f.type, f.kind, f.size)
                for f in kind[0].fields} != _FIELDS:
        return None
    return *found[0], kind[0]


def read(body: F.Body) -> dict[int, float] | None:
    """The knowledge of a fish -> its biggest catch in centimetres; None when
    this save can't have any."""
    if (got := _rows(body)) is None:
        return None
    out: dict[int, float] = {}
    for x in got[1].list(_ROWS):
        key, raw = x.int(_KEY), x.raw(_RECORD)
        if not key or raw is None or key in out \
                or not math.isfinite(cm := _FLOAT.unpack(raw)[0]):
            return None
        out[key] = cm
    return out


def put(body: F.Body, sizes: Mapping[int, int]) -> dict[tuple, tuple]:
    """Write these sizes, in tenths. Gives the differences there must be."""
    if (got := _rows(body)) is None:
        raise F.UnknownSave("the catches aren't stored as it is known")
    nth, block, kind = got
    rows, out = block.raw(_ROWS).items, {}
    at = {x.int(_KEY): i for i, x in enumerate(rows)}
    for key, size in sizes.items():
        new = _FLOAT.pack(size / 10)
        if (i := at.get(key)) is not None:
            old = rows[i].raw(_RECORD)
            if old != new:
                rows[i].values[kind.index[_RECORD]] = new
                out[nth, _ROWS, i, _RECORD] = old, new
            continue
        x = F.Obj(kind, [None] * len(kind.fields))
        x.values[kind.index[_KEY]] = x.bytes_for(_KEY, key)
        x.values[kind.index[_RECORD]] = new
        out[nth, _ROWS, len(rows), F.NEW] = None, x
        rows.append(x)
    return out
