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
bag has 190 there. So up to 240 the save alone is enough. A save that asks for
more should get 240. That the game then writes 190 back is only inferred, from
the saves below.

Past 240 the table has to say more too, which takes a mod (:func:`mod`). The
program has no other limit for the bag alone: it is the code that gives the
Private Storage up to 1,000 slots, and the list of the bag is the one the
storage has. All places for items end at 1,460 (``save_storage.HARD_END``).
CDUMM stops at 1,000, the most the game itself has anywhere.

MORE THINGS THAN SLOTS
----------------------
A player's saves have 201 added slots and about 320 things, up to slot 332. A
later one of the same game has 190 added, and all things past slot 240 are
still there, with 5 new ones among them. What made that bag bigger isn't in
the saves: more than 190 added points to a mod, and how many slots it really
had depends on that mod's table. So that things past the end stay is inferred
from one player.

New things mostly don't fit then, but some can. What puts things in a bag
(0x277c030 in the program) stops at the bag's size, unless who calls it asks
for up to so many slots more. Then only the end of all places counts. At
least one caller always asks for that and another sometimes does; which things
in the game those are wasn't found out. That may be where the 5 came from, or
a mod was on at that time.

Nobody has tried CDUMM's mod in the running game yet.

BACKPACKS
---------
What makes the bag bigger in the game (``save_items.SPACE``) adds to the same
number, and stops at the table's most. At 240 they add nothing any more, and
one that is used then is probably used up (inferred). With the mod they go on
adding up to 1,000.
"""
from __future__ import annotations

import json
import logging
from pathlib import Path

from cdse import APP_NAME
from cdse.engine.game_data import MakerError
from cdse.engine.save_items import BAG
from cdse.i18n import tr

__all__ = ["CARD", "MOD_FILE", "MOD_NAME", "MOST", "SLOTS", "mod", "save_mod"]

logger = logging.getLogger(__name__)

#: the change of the bag's size, and what is set
CARD, SLOTS = "bagsize", "slots"
#: the most slots CDUMM gives the bag
MOST = 1000
MOD_NAME = "Bigger bag"
MOD_FILE = "Bigger bag.field.json"


def mod() -> dict:
    """The mod, as Format 3. It is the same for every save: it only says how
    big a bag may get, and the save how big it is. So a second save, or a
    bigger number, needs no other."""
    return {
        "modinfo": {
            "title": MOD_NAME, "version": "1.0", "author": APP_NAME,
            "description":
                f"Lets the bag have up to {MOST:,} slots instead of 240. It "
                f"goes with a bag that {APP_NAME} made bigger than 240. By "
                f"itself it adds no slots, but backpacks can then take the "
                f"bag past 240. Take what is past slot 240 out of the bag "
                f"before you turn this off. Nobody has tried it in the "
                f"running game yet."},
        "format": 3, "format_minor": 1,
        "targets": [{"file": "inventory.pabgb", "intents": [{
            "entry": "Character", "key": BAG, "op": "set",
            "field": "_maxSlotCount", "new": MOST}]}]}


def save_mod(path: Path) -> None:
    """Write the mod to a file. Raises :class:`MakerError`."""
    try:
        path.write_text(json.dumps(mod(), indent=2, ensure_ascii=False),
                        "utf-8")
    except OSError as e:
        logger.warning("bag mod: not written: %s", e)
        raise MakerError(tr("save.save.bag_mod_not_saved")) from None
