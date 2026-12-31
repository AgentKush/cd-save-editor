"""What the worn gear gives: attack, defense, the stats with levels and what
else each piece does.

The numbers of a piece at each refine level are in its own record,
``_enchantDataList``; abyss gear has them the same way. Attack and Defense
are in thousandths. Critical Rate, Attack Speed and Movement Speed are levels,
and ``statusinfo`` says what each level is worth. What else a piece does it
gets from ``buffinfo``, by itself or through a passive ``skill``; the game's
own sentence for it is in ``patterndescriptioninfo``.

A weapon's attack only counts while it is in the hand, and that of gloves and
boots for punches and kicks: ``equiptypeinfo`` lists which stats that is so
for. The game's own screen has a line for each of them too. Levels of the same
thing add up to the highest there is. What the character has without gear,
food and the grindstone are not in any of this.
"""
from __future__ import annotations

import logging
import struct
import threading
import weakref
from collections import Counter
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from typing import Any

from cdse.engine import save_items as I
from cdse.engine.game_data import Catalog, LoadCancelled, MakerError

logger = logging.getLogger(__name__)

__all__ = ["ATTACK", "DEFENSE", "GUARD", "LEVELS", "RESISTANCES", "Book",
           "Held", "Own", "Piece", "Sheet", "Stat", "load", "own", "sheet"]

ATTACK, DEFENSE, GUARD = 1000002, 1000003, 1000043
CRITICAL, ATTACK_SPEED, SPEED = 1000007, 1000010, 1000011
#: The stats with levels, as the game's own screen has them. The resistances
#: get theirs from ``buffinfo``.
LEVELS = CRITICAL, ATTACK_SPEED, SPEED
RESISTANCES = {1000012: 1000016, 1000013: 1000017, 1000014: 1000018}
_SHIELD = 1

#: kinds of effects in ``buffinfo`` and ``skill``: another one by its key and
#: level; an amount of a stat; that every few seconds; a whole number; and
#: those with a chance or a share in ten-thousandths of a percent
_LINK, _OVER_TIME, _WHOLE = 79, 5, 104
_AMOUNTS, _SHARES = {3, 12}, {2, 105, 115}
_LISTED = 103


@dataclass(frozen=True)
class Piece:
    """Something worn, as far as its stats go."""

    key: int
    refine: int = 0
    slot: int = -1
    gear: tuple[int, ...] = ()


@dataclass(frozen=True)
class Stat:
    """A stat. ``level`` is None for a plain number, else ``value`` is what
    the level is worth in percent."""

    key: int
    name: str
    value: float
    level: int | None = None
    most: int = 0


@dataclass(frozen=True)
class Held:
    """The stats with a weapon in the hand, or with bare hands."""

    piece: Piece
    stats: tuple[Stat, ...]


@dataclass(frozen=True)
class Sheet:
    """All that the gear gives."""

    #: what counts whatever is in the hand
    always: tuple[Stat, ...] = ()
    held: tuple[Held, ...] = ()
    #: what else it does, in the game's words
    effects: tuple[str, ...] = ()
    #: the attack without a weapon, which ``always`` only has when nothing is
    #: in the hand
    attack: tuple[Stat, ...] = ()


@dataclass(frozen=True)
class Own:
    """What one item gives by itself, only what isn't zero."""

    stats: tuple[Stat, ...] = ()
    #: what else it does, in the game's words
    effects: tuple[str, ...] = ()


@dataclass
class _Sum:
    flat: Counter = field(default_factory=Counter)
    levels: Counter = field(default_factory=Counter)
    #: (buff, the sentence it is shown with) -> level
    buffs: Counter = field(default_factory=Counter)
    texts: dict[str, None] = field(default_factory=dict)

    def add(self, other: _Sum, only: Any = None) -> None:
        """Add another's stats, with ``only`` those that it says yes to."""
        for mine, more in ((self.flat, other.flat),
                           (self.levels, other.levels)):
            for k, n in more.items():
                if only is None or only(k):
                    mine[k] += n

    def add_effects(self, other: _Sum, highest: Any) -> None:
        """Levels add up, but for some buffs only the highest counts."""
        for at, level in other.buffs.items():
            self.buffs[at] = max(self.buffs[at], level) if highest(at[0]) \
                else self.buffs[at] + level
        self.texts |= other.texts


def _whole(x: Any) -> Any:
    """What is in a value that is wrapped."""
    while isinstance(x, dict) and set(x) in ({"v"}, {"m0"}):
        x = next(iter(x.values()))
    return x


def _parts(rows: Iterable[Any]) -> Iterator[tuple[int, int, int, Any]]:
    """Each effect in a list: its kind, the key of its sentence, how often it
    comes in milliseconds, and its value."""
    for row in rows:
        row = _whole(row)
        if row.get("tag") != 0:
            continue
        row = row["value"]
        pre = row["pre"]
        if isinstance(pre["m0"], bytes):
            tick = struct.unpack("<IIBBqqq", pre["m0"])[6]
            said = struct.unpack_from("<I", pre["m2"])[0]
        else:
            tick, said = pre["m6"], pre["m8"]
        yield row["tag"], said, tick, _whole(row.get("value"))


def _link(value: Any) -> tuple[int, int]:
    """The key and the level that a link has."""
    if isinstance(value, bytes):
        value = int.from_bytes(value, "little")
    return value & 0xFFFFFFFF, value >> 32


class Book:
    """What is needed of the game's tables, read when it is asked for."""

    def __init__(self, catalog: Catalog):
        from cdse.engine.skill_tree import _key_names, game_texts
        self._catalog = catalog
        #: the tables that were read, None for one that isn't there
        self._tables: dict[str, Any] = {}
        got = game_texts(catalog, "knowledge.paloc",
                         "patterndescription.paloc")
        self._knows = got["knowledge.paloc"]
        self._texts = got["patterndescription.paloc"]
        self._keys = _key_names(catalog)
        self._stats: dict[int, dict] = {}
        self._pieces: dict[tuple[int, int], _Sum] = {}
        self._buffs: dict[int, dict] = {}
        self._said: dict[int, str] = {}
        self._in_hand: dict[int, frozenset[int]] = {}
        #: the game's name of a stat -> what players read
        self._names = {
            f"{kind}:{name}": said
            for kind, stem, knows in (
                ("Status", "statusinfo", "_activeKnowledgeInfo"),
                ("SubLevel", "sublevelinfo", "_knowledgeInfo"))
            for key, name in catalog.record_names(stem).items()
            if (said := self._name_in(stem, key, knows))}
        if not self._stat(ATTACK) or not self.name(ATTACK):
            raise LookupError("no stats")

    def _fields(self, stem: str, key: int, *names: str) -> dict:
        if stem not in self._tables:
            from cdse.engine.skill_tree import _Rows
            try:
                self._tables[stem] = _Rows(self._catalog, stem)
            except LookupError as e:
                logger.info("stats: %s", e)
                self._tables[stem] = None
        table = self._tables[stem]
        return table is not None and table.get(key, names) or {}

    def _name_in(self, stem: str, key: int, at: str) -> str:
        know = self._fields(stem, key, at).get(at)
        if not know:
            return ""
        levels = self._fields("knowledgeinfo", know,
                              "_knowledgeLevelDataList").get(
            "_knowledgeLevelDataList")
        return self._knows.get(levels[0]["m10"].get("index"), "") \
            if levels else ""

    # -- stats ----------------------------------------------------------

    def _stat(self, key: int) -> dict:
        if key not in self._stats:
            self._stats[key] = self._fields(
                "statusinfo", key, "_usePercent", "_statLevelData",
                "_activeKnowledgeInfo")
        return self._stats[key]

    def name(self, key: int) -> str:
        return self._name_in("statusinfo", key, "_activeKnowledgeInfo")

    def _amount(self, key: int, raw: int) -> float:
        """An amount of a stat as it is shown."""
        return raw / (1e7 if self._stat(key).get("_usePercent") else 1000)

    def flat(self, key: int, raw: int) -> Stat:
        return Stat(key, self.name(key), self._amount(key, raw))

    def level(self, key: int, level: int) -> Stat:
        worth = self._stat(key).get("_statLevelData") or (0,)
        level = min(level, len(worth) - 1)
        return Stat(key, self.name(key), worth[max(0, level)] / 1e7, level,
                    len(worth) - 1)

    def resistance(self, buff: int, level: int) -> Stat:
        most = self._buff(buff)["_maxLevel"]
        level = min(level, most)
        worth = next((struct.unpack_from("<Iq", v)[1] / 1e7
                      for kind, _s, _t, v in self._at(buff, level)
                      if kind in _AMOUNTS), 0.)
        key = RESISTANCES[buff]
        return Stat(key, self.name(key), worth, level, most)

    # -- effects --------------------------------------------------------

    def _buff(self, key: int) -> dict:
        if key not in self._buffs:
            self._buffs[key] = self._fields(
                "buffinfo", key, "_maxLevel", "_buffDataList",
                "_buffLevelCalculateType") or {
                    "_maxLevel": 0, "_buffDataList": (),
                    "_buffLevelCalculateType": 0}
        return self._buffs[key]

    def highest_only(self, buff: int) -> bool:
        return self._buff(buff)["_buffLevelCalculateType"] == 2

    def _at(self, buff: int, level: int
            ) -> Iterator[tuple[int, int, int, Any]]:
        return _parts(x["m1"] for x in self._buff(buff)["_buffDataList"]
                      if x["m0"] == level)

    def _sentence(self, key: int) -> str:
        """The game's sentence with the places for its numbers."""
        if key not in self._said:
            text = self._fields("patterndescriptioninfo", key,
                                "_stringFormat").get("_stringFormat") or {}
            self._said[key] = self._texts.get(text.get("index"), "")
        return self._said[key]

    def _add_buff(self, out: _Sum, buff: int, level: int, said: int) -> None:
        """Add a buff, or the one that it only stands for."""
        parts = list(self._at(buff, level))
        if len(parts) == 1 and parts[0][0] == _LINK:
            _k, more, _t, value = parts[0]
            self._add_buff(out, *_link(value), more or said)
        elif parts:
            out.buffs[buff, said] += level

    def _filled(self, said: int, kind: int, tick: int, value: Any,
                level: int) -> str:
        """The sentence with the numbers in it, "" when they can't be
        told."""
        from cdse.engine.skill_tree import readable
        text = self._sentence(said)
        if not text:
            return ""
        first = second = None
        if kind == _LINK:
            first = level
        elif kind in _AMOUNTS and len(value) >= 12:
            key, raw = struct.unpack_from("<Iq", value)
            first = self._amount(key, raw)
        elif kind == _OVER_TIME and len(value) >= 12:
            first = struct.unpack_from("<Iq", value)[1] / 1000
        elif kind == _WHOLE and len(value) == 5:
            first = struct.unpack_from("<I", value, 1)[0]
        elif kind in _SHARES and len(value) == 12:
            first = second = struct.unpack_from("<q", value, 4)[0] / 10_000
        elif kind == _LISTED:
            first = value["m1"] / 10_000
        for name, n in (("{Param1}", first), ("{Param2}", second),
                        ("{|Param1|}", None if first is None
                         else abs(first)),
                        ("{RepeatTick}", tick / 1000 or None)):
            if name in text:
                if n is None:
                    return ""
                text = text.replace(name, f"{round(n, 2):g}")
        for name, words in self._names.items():
            text = text.replace(f"{{Staticinfo:{name}}}", words)
        return "" if "{Staticinfo" in text else \
            " ".join(readable(text, self._keys, {}).split())

    def _effects(self, held: _Sum) -> Iterator[str]:
        for (buff, said), level in held.buffs.items():
            if buff in RESISTANCES:
                continue
            level = min(level, self._buff(buff)["_maxLevel"] or level)
            if said:                        # it was only a link
                yield self._filled(said, _LINK, 0, None, level)
                continue
            for kind, words, tick, value in self._at(buff, level):
                more = _link(value)[1] if kind == _LINK else level
                yield self._filled(words, kind, tick, value, more)
        yield from held.texts

    def tells(self, key: int) -> bool:
        """Whether anything can be said of what an item does."""
        s = self.of(key)
        return bool(any(s.flat.values()) or any(s.levels.values())
                    or any(b in RESISTANCES for b, _said in s.buffs)
                    or any(self._effects(s)))

    # -- a piece --------------------------------------------------------

    def title(self, key: int) -> str:
        return self._catalog.item_title(key)

    def of(self, key: int, refine: int = 0) -> _Sum:
        """What one item gives at this refine level, without its sockets."""
        if (key, refine) not in self._pieces:
            try:
                self._pieces[key, refine] = self._read(key, refine)
            except (MakerError, LookupError, TypeError, ValueError,
                    struct.error) as e:
                logger.info("stats of %d not read: %s", key, e)
                self._pieces[key, refine] = _Sum()
        return self._pieces[key, refine]

    def _read(self, key: int, refine: int) -> _Sum:
        out = _Sum()
        r = self._catalog.item_fields(
            key, ("_enchantDataList", "_equipPassiveSkillList"),
            dlc=I.comes_with_dlc(self._catalog, key))
        if r is None:
            return out
        if levels := r["_enchantDataList"].get("value"):
            at = levels[min(refine, len(levels) - 1)]["m0"]
            for name in ("m0", "m2"):
                for x in at["m1"][name]:
                    stat, raw = struct.unpack("<Iq", x)
                    out.flat[stat] += raw
            for x in at["m1"]["m3"]:
                stat, level = struct.unpack("<Ib", x)
                out.levels[stat] += level
            for x in at["m3"]:
                buff, level = _link(x)
                if level:
                    self._add_buff(out, buff, level, 0)
        for x in r["_equipPassiveSkillList"].get("value") or ():
            skill, level = _link(x)
            rows = self._fields("skill", skill, "_buffLevelList").get(
                "_buffLevelList") or ()
            if not 0 < level <= len(rows):
                continue
            for kind, said, tick, value in _parts(_whole(rows[level - 1])):
                if kind == _LINK:
                    self._add_buff(out, *_link(value), said)
                elif text := self._filled(said, kind, tick, value, level):
                    out.texts[text] = None
        return out

    def only_in_hand(self, key: int) -> frozenset[int]:
        """The stats of an item that only count while it is used."""
        if key not in self._in_hand:
            r = self._catalog.item_fields(
                key, ("_equipTypeInfo",),
                dlc=I.comes_with_dlc(self._catalog, key)) or {}
            group = self._fields(
                "equiptypeinfo", r.get("_equipTypeInfo", 0),
                "_applyStatusGroupInfoOnActivate").get(
                "_applyStatusGroupInfoOnActivate")
            self._in_hand[key] = frozenset(self._fields(
                "statusgroupinfo", group, "_statusInfoList").get(
                "_statusInfoList") or ()) if group else frozenset()
        return self._in_hand[key]


_LOCK = threading.Lock()
_KNOWN: weakref.WeakKeyDictionary[Catalog, Book | None] = \
    weakref.WeakKeyDictionary()


def load(catalog: Catalog | None) -> Book | None:
    """The stats of this game, None when they couldn't be read. The first
    time takes a moment."""
    if catalog is None:
        return None
    with _LOCK:
        if catalog not in _KNOWN:
            try:
                _KNOWN[catalog] = Book(catalog)
            except LoadCancelled:
                raise
            except Exception as e:  # noqa: BLE001 - the gear works without
                logger.warning("stats: not read: %s: %s",
                               type(e).__name__, e)
                _KNOWN[catalog] = None
        return _KNOWN[catalog]


def own(book: Book, key: int, refine: int = 0) -> Own:
    """What one item gives at this refine level, without its sockets."""
    s = book.of(key, refine)
    first = ATTACK, DEFENSE, GUARD
    return Own(
        (*(x for x in _stats(book, s, (
            *first, *sorted(s.flat.keys() - {*first, *LEVELS}), *LEVELS))
            if x.value and x.name),
         *(book.resistance(buff, sum(n for (b, _s), n in s.buffs.items()
                                     if b == buff))
           for buff in RESISTANCES if any(b == buff for b, _s in s.buffs))),
        tuple(dict.fromkeys(filter(None, book._effects(s)))))


def sheet(book: Book, worn: Iterable[Piece]) -> Sheet:
    """What all of this gives when it is worn together."""
    worn = sorted(worn, key=lambda p: p.slot)
    always, sums = _Sum(), []
    for p in worn:
        mine = _Sum()
        for one in (book.of(p.key, p.refine),
                    *(book.of(k) for k in p.gear if k)):
            mine.add(one)
            always.add_effects(one, book.highest_only)
        for k in p.gear:                    # some have no sentence
            if k and not book.tells(k):
                always.texts[book.title(k)] = None
        used = book.only_in_hand(p.key)
        always.add(mine, lambda k, used=used: k not in used)
        hand = _Sum()
        hand.add(mine, lambda k, used=used: k in used)
        sums.append((p, hand))
    held = []
    for p, hand in sums:
        total = hand
        if hand.flat[ATTACK]:
            total = _Sum()
            total.add(always)
            total.add(hand)
        # a shield only says what it has itself: whether that counts for the
        # weapon in the other hand isn't known
        stats = tuple(s for s in _stats(book, total, (
            ATTACK, GUARD, CRITICAL, ATTACK_SPEED)) if s.value)
        if stats and (hand.flat[ATTACK] or p.slot == _SHIELD):
            held.append(Held(p, stats))
    general = (DEFENSE, *LEVELS) if held else (ATTACK, DEFENSE, *LEVELS)
    return Sheet(
        (*_stats(book, always, general),
         *(book.resistance(buff, sum(n for (b, _s), n in
                                     always.buffs.items() if b == buff))
           for buff in RESISTANCES)),
        tuple(held), tuple(dict.fromkeys(filter(
            None, book._effects(always)))),
        tuple(_stats(book, always, (ATTACK,))))


def _stats(book: Book, total: _Sum, keys: Iterable[int]) -> Iterator[Stat]:
    for k in keys:
        if k in LEVELS:
            yield book.level(k, total.levels[k])
        else:
            yield book.flat(k, total.flat[k])
