"""Sets of gear that players recommend, to put on in one go.

Each is what a guide on the web lists for Kliff, Damiane or Oongka: which item
goes in which slot and the abyss gear in it. Only those facts are here, with where they are from.
What a guide only describes, or names from a preorder or a store, is left
out, and such a slot keeps what is in it. ``OpenSave.load_build`` puts one
on.
"""
from __future__ import annotations

from dataclasses import dataclass

from cdse.engine.save_gear import DAMIANE, GREATAXE, KLIFF, OONGKA

__all__ = ["BUILDS", "Build", "Outcome", "Piece", "builds_for"]

WEAPON, SHIELD, BOW, HELM, CHEST, GLOVES, BOOTS = range(7)
EARRING, EARRING_2, NECKLACE, RING, RING_2, DAGGER, TWO_HANDS = range(7, 14)
CLOAK, MASK = 16, 18


@dataclass(frozen=True)
class Piece:
    """What goes in a slot, and the abyss gear in its first sockets."""

    slot: int
    key: int
    gear: tuple[int, ...] = ()


@dataclass(frozen=True)
class Build:
    """A set, whose texts are ``save.build.<id>`` and
    ``save.build.<id>_about``."""

    id: str
    #: who published it, and when it was written or last looked over
    source: str
    year: int
    month: int
    url: str
    pieces: tuple[Piece, ...]
    #: the characters it is for
    who: tuple[int, ...] = (KLIFF,)


@dataclass(frozen=True)
class Outcome:
    """What comes of a piece: the player has it (WORN, HAS), it is NEW, or
    NOT there because of ``why``."""

    piece: Piece
    state: str
    why: str = ""
    #: the card of the one the player has
    card: str = ""


WORN, HAS, NEW, NOT = "worn", "has", "new", "not"

# the abyss gear that several of them use
_INSIGHT, _DESTRUCTION, _SWIFT = 1002793, 1002787, 1002812
_VIGOR, _AEGIS, _FORTIFICATION, _GOURMET = 1002751, 1002799, 1002796, 1002928
_RELENTLESS, _MOMENTUM, _ARROWS = 1001067, 1002867, 1002925
_CROW, _ERUPTION, _JUDGMENT = 1002539, 1002766, 1000121

#: What the guides list, without what fits no slot or socket of theirs. The
#: last two aren't for a fight or need the DLC.
BUILDS = (
    Build("capped", "VULKK", 2026, 6,
          "https://vulkk.com/2026/06/18/how-to-min-max-kliffs-equipment-"
          "crimson-desert-build-guide/", (
              Piece(WEAPON, 221000, (_INSIGHT, _INSIGHT, 1002858)),
              Piece(TWO_HANDS, 15700, (_INSIGHT, _INSIGHT, _RELENTLESS,
                                       1004205, 1003702)),
              Piece(BOW, 1000796, (_ARROWS, _ARROWS, _INSIGHT, _INSIGHT,
                                   _DESTRUCTION)),
              Piece(DAGGER, 1000756),
              Piece(HELM, 104132, (1002542,)),
              Piece(CHEST, 1002286, (1002554,)),
              Piece(GLOVES, 9302, (_MOMENTUM, _SWIFT)),
              Piece(BOOTS, 9201, (_SWIFT, 1002754)),
              Piece(CLOAK, 1000300),
              Piece(NECKLACE, 1003221),
              Piece(EARRING, 391518544), Piece(EARRING_2, 391518544),
              Piece(RING, 391518536), Piece(RING_2, 8506))),
    Build("greatsword", "Game8", 2026, 5,
          "https://game8.co/games/Crimson-Desert/archives/587755", (
              Piece(TWO_HANDS, 240030, (_CROW, _DESTRUCTION, _INSIGHT,
                                        _INSIGHT)),
              Piece(HELM, 14415, (_GOURMET,)),
              Piece(CHEST, 1000057, (_VIGOR, _VIGOR, _FORTIFICATION)),
              Piece(GLOVES, 1000058, (_AEGIS, _AEGIS)),
              Piece(BOOTS, 1000059, (_SWIFT, _SWIFT)),
              Piece(CLOAK, 1000383),
              Piece(NECKLACE, 1001097),
              Piece(EARRING, 1001936), Piece(EARRING_2, 1000412),
              Piece(RING, 391518536), Piece(RING_2, 795053))),
    Build("lightning", "Console Pulse", 2026, 9,
          "https://consolepulse.com/multiplatform/crimson-desert/guides/"
          "crimson-desert-electro-mecha-lightning-build", (
              Piece(TWO_HANDS, 1001062, (_INSIGHT, _INSIGHT, _CROW,
                                         _DESTRUCTION)),
              Piece(GLOVES, 1004882, (_SWIFT, _SWIFT)),
              Piece(EARRING, 600003), Piece(EARRING_2, 600003),
              Piece(RING, 1000251), Piece(RING_2, 1001166))),
    Build("halberd", "Game Rant", 2026, 4,
          "https://gamerant.com/crimson-desert-critical-rate-op-boss-build/",
          (
              Piece(TWO_HANDS, 1000379, (1002858, _CROW, 1003699,
                                         _RELENTLESS, 1002910)),
              Piece(SHIELD, 1000394, (_AEGIS, _AEGIS)),
              Piece(HELM, 1000380, (_FORTIFICATION,)),
              Piece(CHEST, 1000225, (_VIGOR, _ERUPTION, _MOMENTUM)),
              Piece(GLOVES, 1000381, (_SWIFT, _SWIFT)),
              Piece(BOOTS, 1000382, (_VIGOR, _VIGOR)),
              Piece(NECKLACE, 1003221),
              Piece(EARRING, 391518521), Piece(EARRING_2, 391518540),
              Piece(RING, 1000251), Piece(RING_2, 8506))),
    Build("spear", "Console Pulse", 2026, 9,
          "https://consolepulse.com/multiplatform/crimson-desert/guides/"
          "best-crimson-desert-spear-build", (
              Piece(TWO_HANDS, 15707, (1002592, 1002509, _INSIGHT)),
              Piece(SHIELD, 1001211),
              Piece(HELM, 1000380),
              Piece(CHEST, 1000225, (_JUDGMENT, _MOMENTUM, _ERUPTION)),
              Piece(GLOVES, 9302), Piece(BOOTS, 9201),
              Piece(CLOAK, 1000383),
              Piece(NECKLACE, 391518523),
              Piece(RING, 391518536), Piece(RING_2, 8506))),
    Build("fists", "Console Pulse", 2026, 11,
          "https://consolepulse.com/multiplatform/crimson-desert/guides/"
          "best-unarmed-build-in-crimson-desert", (
              Piece(SHIELD, 290020),
              Piece(BOW, 1000796, (_INSIGHT, _INSIGHT, _DESTRUCTION,
                                   1002924, _ARROWS)),
              Piece(CHEST, 1002286),
              Piece(GLOVES, 1001949, (1002510, _ERUPTION)),
              Piece(BOOTS, 12306, (_SWIFT, _SWIFT)),
              Piece(NECKLACE, 391518523),
              Piece(EARRING, 391518544), Piece(EARRING_2, 391518544),
              Piece(RING, 391518536), Piece(RING_2, 8506))),
    Build("arrows", "Game8", 2026, 5,
          "https://game8.co/games/Crimson-Desert/archives/594007", (
              Piece(BOW, 12702, (_DESTRUCTION, _DESTRUCTION, _DESTRUCTION,
                                 _ARROWS, _ARROWS)),
              Piece(HELM, 9401, (_GOURMET,)),
              Piece(CHEST, 2113206, (_AEGIS, _FORTIFICATION)),
              Piece(GLOVES, 124067, (_VIGOR, _VIGOR)),
              Piece(BOOTS, 1000059, (_VIGOR, _VIGOR)),
              Piece(CLOAK, 1000383),
              Piece(NECKLACE, 8505),
              Piece(EARRING, 391518521), Piece(EARRING_2, 1000412),
              Piece(RING, 795053), Piece(RING_2, 391518536))),
    Build("starter", "Game8", 2026, 5,
          "https://game8.co/games/Crimson-Desert/archives/583797", (
              Piece(WEAPON, 200914, (_CROW, 1003291, 1002569)),
              Piece(SHIELD, 290026, (1002794, 1002797)),
              Piece(HELM, 103023, (_GOURMET,)),
              Piece(CHEST, 111165, (1002747, 1002813, 1002167)),
              Piece(GLOVES, 12406, (1002810, 1002908)),
              Piece(BOOTS, 1000054, (1002810, 1002810)),
              Piece(CLOAK, 1000290),
              Piece(EARRING, 600003))),
    Build("musket", "Game8", 2026, 5,
          "https://game8.co/games/Crimson-Desert/archives/592463", (
        Piece(BOW, 13304, (_DESTRUCTION, _DESTRUCTION, _DESTRUCTION,
                           _INSIGHT, 1002910)),
        Piece(SHIELD, 1001064, (_AEGIS, _AEGIS)),
        Piece(HELM, 2600045, (1002754,)),
        Piece(CHEST, 2600012, (_ERUPTION, _JUDGMENT, _GOURMET)),
        Piece(GLOVES, 1000010, (1002754,)),
        Piece(BOOTS, 1000012, (1002754,)),
        Piece(CLOAK, 1000127),
        Piece(NECKLACE, 1003221),
        Piece(EARRING, 391518540),
        Piece(RING, 1003220), Piece(RING_2, 8501)), (DAMIANE,)),
    Build("laser", "Console Pulse", 2026, 9,
          "https://consolepulse.com/multiplatform/crimson-desert/guides/"
          "crimson-desert-best-damiane-spear-build", (
        Piece(TWO_HANDS, 1002179, (_INSIGHT, _INSIGHT, 1002592, 1003715)),
        Piece(HELM, 1000802, (_GOURMET,)),
        Piece(CHEST, 1000013, (_MOMENTUM, _VIGOR, _FORTIFICATION)),
        Piece(NECKLACE, 610002),
        Piece(EARRING, 600003), Piece(EARRING_2, 600003),
        Piece(RING, 1000251), Piece(RING_2, 1001166)), (DAMIANE,)),
    Build("marni", "Console Pulse", 2026, 9,
          "https://consolepulse.com/multiplatform/crimson-desert/guides/"
          "damiane-marni-musket-build-crimson-desert", (
        Piece(BOW, 13301, (_INSIGHT, _DESTRUCTION, _DESTRUCTION,
                           _DESTRUCTION, 1002979)),
        Piece(HELM, 1000805, (_GOURMET,)),
        Piece(CHEST, 2600012, (_VIGOR, _FORTIFICATION, _AEGIS)),
        Piece(GLOVES, 2600032, (_SWIFT, _SWIFT)),
        Piece(BOOTS, 1000255),
        Piece(NECKLACE, 391518523),
        Piece(EARRING, 600003), Piece(EARRING_2, 391518544),
        Piece(RING, 8506), Piece(RING_2, 391518536)), (DAMIANE,)),
    Build("whirlwind", "Game8", 2026, 5,
          "https://game8.co/games/Crimson-Desert/archives/591811", (
        Piece(GREATAXE, 500005, (_DESTRUCTION, _SWIFT, 1003291, _RELENTLESS,
                                 1002592)),
        Piece(TWO_HANDS, 400000, (_DESTRUCTION, _SWIFT, _INSIGHT, 1003291,
                                  1003699)),
        Piece(HELM, 101101, (_GOURMET,)),
        Piece(CHEST, 111169, (_AEGIS, _AEGIS, _AEGIS)),
        Piece(GLOVES, 1000840, (_FORTIFICATION, _FORTIFICATION)),
        Piece(BOOTS, 131024, (1002815, _VIGOR)),
        Piece(CLOAK, 1000678),
        Piece(NECKLACE, 1003221),
        Piece(EARRING, 391518521), Piece(EARRING_2, 1000412),
        Piece(RING, 391518536), Piece(RING_2, 795053)), (OONGKA,)),
    Build("cannon", "Console Pulse", 2026, 9,
          "https://consolepulse.com/multiplatform/crimson-desert/guides/"
          "crimson-desert-best-oongka-hand-cannon-build", (
        # his own from the start, which can't be added
        Piece(BOW, 1675016612, (_INSIGHT, _INSIGHT, _INSIGHT, 1002924,
                                _ARROWS)),
        Piece(GREATAXE, 250021, (_INSIGHT, _INSIGHT, 1002592, 1003291,
                                 _CROW)),
        Piece(HELM, 1000992, (_GOURMET,)),
        Piece(CHEST, 1000953, (_ERUPTION, _JUDGMENT, _VIGOR)),
        Piece(GLOVES, 1000985, (_SWIFT, _SWIFT)),
        Piece(BOOTS, 1000872, (_RELENTLESS, _RELENTLESS)),
        Piece(CLOAK, 1000981),
        Piece(NECKLACE, 610002),
        Piece(EARRING, 600003), Piece(EARRING_2, 600003),
        Piece(RING, 1000251), Piece(RING_2, 1001166)), (OONGKA,)),
    Build("thief", "The Games Wiki", 2026, 3,
          "https://thegameswiki.com/crimson-desert/wiki/great-thiefs-gloves",
          (Piece(GLOVES, 1001250, (1002934, 1002934)),
           Piece(MASK, 1000806)), (KLIFF, OONGKA)),
    Build("void", "Game8", 2026, 11,
          "https://game8.co/games/Crimson-Desert/archives/638120", (
              Piece(TWO_HANDS, 1004884, (1006112,)),
              Piece(HELM, 1004783), Piece(CHEST, 1004784),
              Piece(GLOVES, 1004786), Piece(BOOTS, 1004787),
              Piece(CLOAK, 1004785)), (KLIFF, OONGKA)),
)


def builds_for(who: int) -> tuple[Build, ...]:
    """The sets for this character."""
    return tuple(b for b in BUILDS if who in b.who)
