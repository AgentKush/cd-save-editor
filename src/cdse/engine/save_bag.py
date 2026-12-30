"""How many slots the bag has: what the save says of it, and the mod that lets
the game give more than 240.

Qt-free; ``save_editor`` changes the save.

HOW THE GAME WORKS IT OUT (2.07.03)
-----------------------------------
The save only holds what was added to the slots a bag starts with
(``_varyExpandSlotCount``). When the game loads it, the bag gets

    the smaller of (start + added) and the table's most

with both from the game's ``inventory`` table: 50 and 240 for the bag, the same
on Windows and on the Mac. The DLC has a copy of that record, which counts when
the DLC is there. This was read in the program, and saves agree with it: a full
bag has 190 there. So up to 240 the save alone is enough, and the app never
puts more than those 190 in it.

Past 240 the table has to say more, which takes a mod (:func:`mod`). A mod that
only raises the most, with the rest asked for in the save, did nothing for the
player who tried it. This one raises both numbers of the table by 760 and needs
nothing in the save: a full bag had 1,000 slots in the running game with it
(2026-12-30). The program has no other limit for the bag alone. All places for
items end at 1,460 (``save_storage.HARD_END``), and 1,000 is the most the game
itself has anywhere.

WHETHER IT IS ON
----------------
The mod manager CDUMM puts the changed table in the game's folder, and
``Catalog.served_fields`` reads it there. With it the app uses all slots the
game gives (:func:`with_mods`).

MORE THINGS THAN SLOTS
----------------------
A player's saves have 201 added slots and about 320 things, up to slot 332. A
later one of the same game has 190 added, and all things past slot 240 are
still there, with 5 new ones among them. So that things past the end stay is
inferred from one player.

New things mostly don't fit then, but some can. What puts things in a bag
(0x277c030 in the program) stops at the bag's size, unless who calls it asks
for up to so many slots more. Then only the end of all places counts.

BACKPACKS
---------
What makes the bag bigger in the game (``save_items.SPACE``) adds to the same
number, and stops at the table's most. At the most they add nothing any more,
and one that is used then is probably used up (inferred).
"""
from __future__ import annotations

import json
import logging
from pathlib import Path

from cdse import APP_NAME
from cdse.engine.game_data import Catalog, MakerError
from cdse.engine.save_items import BAG, ROOM_FIELDS, bag_room
from cdse.i18n import tr

__all__ = ["CARD", "MOD_FILE", "MOD_NAME", "MORE", "MOST", "SLOTS", "mod",
           "save_mod", "with_mods"]

logger = logging.getLogger(__name__)

#: the change of the bag's size, and what is set
CARD, SLOTS = "bagsize", "slots"
#: the most slots the mod gives the bag, and how many more that is
MOST, MORE = 1000, 760
#: what the game's own table has: the slots at the start, and the most
_START, _MOST = 50, 240
MOD_NAME = "Bigger bag 1000"
MOD_FILE = "Bigger bag 1000.field.json"


def mod() -> dict:
    """The mod, as Format 3. It is the same for every save."""
    return {
        "modinfo": {
            "title": MOD_NAME, "version": "2.0", "author": APP_NAME,
            "description":
                f"Gives the bag {MORE} more slots, up to {MOST:,}. It works "
                f"by itself: nothing has to be changed in the save. A bag "
                f"that has all {_MOST} slots of the game becomes {MOST:,}. "
                f"Backpacks still add slots as ever. Use it instead of the "
                f"older \"Bigger bag\", not with it. Before you turn it off, "
                f"take out what is past slot {_MOST}. For game version "
                f"2.07.03."},
        "format": 3, "format_minor": 1,
        "targets": [{"file": "inventory.pabgb", "intents": [{
            "entry": "Character", "key": BAG, "op": "set",
            "field": field, "new": new} for field, new in zip(
                ROOM_FIELDS, (_START + MORE, _MOST + MORE), strict=True)]}]}


def save_mod(path: Path) -> None:
    """Write the mod to a file. Raises :class:`MakerError`."""
    try:
        path.write_text(json.dumps(mod(), indent=2, ensure_ascii=False),
                        "utf-8")
    except OSError as e:
        logger.warning("bag mod: not written: %s", e)
        raise MakerError(tr("save.save.bag_mod_not_saved")) from None


def with_mods(catalog: Catalog | None) -> tuple[int, int] | None:
    """The slots the bag starts with and its most while a mod that makes it
    bigger is on, or None when none is."""
    if catalog is None or (own := bag_room(catalog)) is None:
        return None
    r = catalog.served_fields("inventory", BAG, ROOM_FIELDS)
    if r is None:
        return None
    start, most = (r[name] for name in ROOM_FIELDS)
    return (start, most) if most > own[1] else None
