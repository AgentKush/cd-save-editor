"""What the worn gear gives (``cdse.engine.save_stats``): how it is added up,
the worn part's "Stats", and with ``CDSE_GAME_DIR`` the game's own numbers
against those that players publish."""
from __future__ import annotations

from collections import Counter
from typing import ClassVar

import pytest
from PySide6.QtWidgets import QLabel

from cdse.engine import game_data as D
from cdse.engine import save_builds as V
from cdse.engine import save_editor as S
from cdse.engine import save_stats as Z
from cdse.gui.pages.build_dialog import _TEXTS, BuildDialog
from cdse.gui.pages.slot_art import SlotArt
from cdse.gui.pages.stats_view import PieceStats, told
from tests import save_editor_synthetic as Y
from tests.test_save_editor_bag_look import (  # noqa: F401 - fixtures
    _qapp,
    make,
    spin,
    wait,
    words,
)
from tests.test_save_editor_real import cat  # noqa: F401 - a fixture
from tests.test_save_gear_page import ask, page  # noqa: F401 - fixtures

pytestmark = pytest.mark.save_editor

SWORD, SHIELD, HAT, GLOVES, RING, GEM = range(1, 7)
FIRE, FOOD = 1000012, 77
HAND = {Z.ATTACK, Z.GUARD, Z.CRITICAL, Z.ATTACK_SPEED}


class FakeBook(Z.Book):
    """A game with a few things in it. ``of`` has each at refine level 0;
    a refine level is one more attack."""

    THINGS: ClassVar = {
        SWORD: ({Z.ATTACK: 30_000}, {Z.CRITICAL: 2}, {}),
        SHIELD: ({Z.DEFENSE: 5_000, Z.GUARD: 9_000}, {Z.SPEED: 2}, {}),
        HAT: ({Z.DEFENSE: 8_000}, {Z.SPEED: 14}, {(FIRE, 5): 9}),
        GLOVES: ({Z.ATTACK: 10_000, Z.DEFENSE: 2_000},
                 {Z.ATTACK_SPEED: 1}, {(FIRE, 5): 9}),
        RING: ({Z.ATTACK: 3_000}, {Z.CRITICAL: 1}, {(FOOD, 0): 2}),
        GEM: ({Z.ATTACK: 1_000}, {}, {(FOOD, 0): 3}),
    }

    def __init__(self):
        pass

    def of(self, key, refine=0):
        flat, levels, buffs = self.THINGS.get(key, ({}, {}, {}))
        out = Z._Sum(Counter(flat), Counter(levels), Counter(buffs))
        if refine:
            out.flat[Z.ATTACK] += refine * 1000
        return out

    def only_in_hand(self, key):
        return {SWORD: frozenset(HAND), SHIELD: frozenset(HAND),
                GLOVES: frozenset(HAND - {Z.ATTACK_SPEED})}.get(
                    key, frozenset())

    def name(self, key):
        return f"stat {key}"

    def title(self, key):
        return f"thing {key}"

    def tells(self, key):
        return key in self.THINGS

    def _stat(self, key):
        return {"_usePercent": int(key in Z.LEVELS),
                "_statLevelData": [n * 10**7 for n in range(16)]}

    def _buff(self, key):
        return {"_maxLevel": 15, "_buffDataList": (),
                "_buffLevelCalculateType": 2 if key == FOOD else 1}

    def body(self, who, level):
        return {}

    def _effects(self, held):
        return (f"effect {b} {n}" for (b, _s), n in held.buffs.items()
                if b not in Z.RESISTANCES)


def of(stats):
    return {s.key: s.value if s.level is None else s.level for s in stats}


def test_each_weapon_counts_by_itself():
    got = Z.sheet(FakeBook(), [
        Z.Piece(RING, 0, 10), Z.Piece(SWORD, 0, 0, (GEM, 0)),
        Z.Piece(SHIELD, 0, 1), Z.Piece(HAT, 0, 3), Z.Piece(GLOVES, 0, 5)])
    held = {h.piece.key: of(h.stats) for h in got.held}
    # the ring is in both, and neither has the other's
    assert held[SWORD] == {Z.ATTACK: 34, Z.CRITICAL: 3, Z.ATTACK_SPEED: 1}
    assert held[GLOVES] == {Z.ATTACK: 13, Z.CRITICAL: 1, Z.ATTACK_SPEED: 1}
    assert held[SHIELD] == {Z.GUARD: 9}
    always = of(got.always)
    # their defense counts whatever is in the hand, and levels end somewhere
    assert always[Z.DEFENSE] == 15 and always[Z.ATTACK] == 3
    assert always[Z.SPEED] == 15 and always[Z.CRITICAL] == 1
    assert always[Z.RESISTANCES[FIRE]] == 15
    # of some effects only the highest level counts
    assert got.effects == (f"effect {FOOD} 3",)


def test_the_attack_without_a_weapon_is_said_too():
    # also with one, as on the game's own screen
    for more in ([], [Z.Piece(SWORD, 0, 0)]):
        got = Z.sheet(FakeBook(), [Z.Piece(RING, 2, 10), *more])
        assert len(got.held) == len(more)
        assert of(got.always)[Z.ATTACK] == 5
        assert Z.HEALTH not in of(got.always)


def test_what_the_character_has_is_added():
    body = {Z.HEALTH: 300_000, Z.ATTACK: 5_000}
    got = Z.sheet(FakeBook(), [Z.Piece(RING, 0, 10), Z.Piece(SWORD, 0, 0)],
                  body)
    always = of(got.always)
    assert [s.key for s in got.always][:3] == [
        Z.HEALTH, Z.ATTACK, Z.DEFENSE]
    assert always[Z.HEALTH] == 300 and always[Z.ATTACK] == 8
    assert of(got.held[0].stats)[Z.ATTACK] == 38
    assert body == {Z.HEALTH: 300_000, Z.ATTACK: 5_000}


def test_a_gear_without_a_sentence_is_named():
    got = Z.sheet(FakeBook(), [Z.Piece(HAT, 0, 3, (99,))])
    assert got.always
    book = FakeBook()
    book._effects = lambda held: iter(held.texts)
    assert Z.sheet(book, [Z.Piece(HAT, 0, 3, (99,))]).effects == ("thing 99",)


def test_what_one_thing_gives():
    got = Z.own(FakeBook(), HAT)
    assert of(got.stats) == {
        Z.DEFENSE: 8, Z.SPEED: 14, Z.RESISTANCES[FIRE]: 9}
    # nothing that is zero, and the level it has counts
    assert of(Z.own(FakeBook(), RING, 4).stats) == {
        Z.ATTACK: 7, Z.CRITICAL: 1}
    assert Z.own(FakeBook(), RING).effects == (f"effect {FOOD} 2",)
    assert Z.own(FakeBook(), 99) == Z.Own()


# -- the page -----------------------------------------------------------

@pytest.fixture
def book(monkeypatch):
    out = FakeBook()
    out.THINGS = {Y.SWORD: out.THINGS[SWORD], Y.RING: out.THINGS[RING]}
    out.only_in_hand = lambda key: frozenset(
        HAND if key == Y.SWORD else ())
    monkeypatch.setattr(Z, "load", lambda _catalog: out)
    return out


def test_the_stats_follow_the_changes(page, book):  # noqa: F811
    p = page()
    p._worn.stats_tab.click()
    wait(lambda: p._worn.stats.sheet is not None)
    view = p._worn.stats
    assert not p._tasks and f"thing {Y.SWORD}" in view.lines
    before = list(view.lines)
    assert not any("(+1)" in x for x in before)
    now = p._doc.item("worn/0").refine
    p._doc.set("worn/0", S.REFINE, now + 1)
    p._after_edit()
    assert any("(+1)" in x for x in view.lines)
    p._doc.discard()
    p._after_edit()
    assert view.lines == before
    # what is left without the sword was there before
    p._doc.take_off("worn/0")
    p._after_edit()
    attack = next(x for x in view.lines if x.startswith(f"stat {Z.ATTACK}:"))
    assert "(" not in attack
    p._doc.discard()
    p._after_edit()
    # and back to the slots
    p._worn.gear_tab.click()
    assert not p._worn.on_stats and not p._worn._area.isHidden()


def test_the_rows_follow_the_width_after_a_change(page, book):  # noqa: F811
    p = page()
    p._worn.stats_tab.click()
    wait(lambda: p._worn.stats.sheet is not None)
    view = p._worn.stats
    for n in (1, 2):
        p._doc.set("worn/0", S.REFINE, p._doc.item("worn/0").refine + 1)
        p._after_edit()
        rows = [r for r in view.rows if r.tall is not None]
        assert len(view.rows) == len(set(view.rows)) and rows
        m = view._col.contentsMargins()
        room = view.viewport().width() - m.left() - m.right()
        assert {r.tall for r in rows} == {
            any(r.wide > room for r in view.rows)}, n
    for width in (200, 2000, 200):
        view.resize(width, 400)
        assert {r.tall for r in rows} == {width == 200}


def test_a_weapon_in_an_empty_hand(page, book):  # noqa: F811
    """It is compared with what the rest gave before."""
    p = page()
    p._worn.stats_tab.click()
    wait(lambda: p._worn.stats.sheet is not None)
    view = p._worn.stats
    view._base = [x for x in view._base if x.key != Y.SWORD]
    view._now = None
    view.show_worn()
    now = next(h for h in view.sheet.held if h.piece.key == Y.SWORD)
    was = Z.sheet(book, view._base, {})
    level = of(now.stats)[Z.CRITICAL]
    more = level - of(was.always)[Z.CRITICAL]
    line = [x for x in view.lines if x.startswith(f"stat {Z.CRITICAL}:")][-1]
    assert f"(+{more:g})" in line


def test_what_is_chosen_says_what_it_gives(page, book):  # noqa: F811
    p = page()
    p._go_to("worn/0")
    spin()
    stats = p._editor.stats
    attack = f"stat {Z.ATTACK}: "
    now = p._doc.item("worn/0").refine
    assert not stats.isHidden()
    assert stats.lines[0] == f"{attack}{30 + now}"
    # it follows a change, and says by how much
    p._on_step(D.ITEM_CARD, S.REFINE, 1)
    assert p._editor.stats is stats
    assert stats.lines[0] == f"{attack}{31 + now} (+1)"
    p._doc.discard()
    p._after_edit()
    assert stats.lines[0] == f"{attack}{30 + now}"
    # what is in the bag too, and nothing for what gives nothing
    ring = next(it for it in p._doc.bag if it.key == Y.SWORD)
    p._go_to(ring.id)
    spin()
    assert p._editor.stats.lines[0].startswith(attack)
    p._go_to(next(it.id for it in p._doc.bag if it.key == Y.OATS))
    spin()
    assert p._editor.stats.isHidden() and not p._editor.stats.lines


def test_what_is_in_the_sockets_is_told_too():
    it = S.SavedItem("worn/0", RING, "Ring", 1, 2, sockets=(GEM, 0, 99))
    mine, was, held = told(FakeBook(), it)
    assert mine == was and [name for name, _own in held] == [
        f"thing {GEM}", "thing 99"]
    w = PieceStats(SlotArt())
    w.tell((mine, was, held))
    assert w.lines == [
        f"stat {Z.ATTACK}: 5", f"stat {Z.CRITICAL}: Lv 1 (+1%)",
        f"effect {FOOD} 2", f"thing {GEM}", f"stat {Z.ATTACK}: 1",
        f"effect {FOOD} 3", "thing 99"]
    # what a lower refine level takes away is said too
    lost = Z.Stat(Z.CRITICAL, "Critical", 5, 2, 15)
    w.tell((Z.Own(), Z.Own((lost,), ("Warm",)), ()))
    assert w.lines == ["Critical: Lv 0 (\u22122)", "\u2212 Warm"]
    assert told(None, it) is None
    assert told(FakeBook(), S.SavedItem("bag/0", 99, "Oats", 1, 0)) is None


def test_a_game_without_stats_says_so(page, monkeypatch):  # noqa: F811
    monkeypatch.setattr(Z, "load", lambda _catalog: None)
    p = page()
    p._worn.stats_tab.click()
    wait(lambda: not p._tasks and p._worn.stats.ready)
    assert "couldn't be read" in " ".join(words(p._worn.stats))


def test_a_build_is_put_on(page, monkeypatch):  # noqa: F811
    mine = V.Build("starter", "Me", 2026, 5, "https://example.com", (
        V.Piece(V.SHIELD, Y.SHIELD), V.Piece(V.HELM, Y.PEARL_HAT)))
    monkeypatch.setattr(V, "BUILDS", (mine,))
    seen = []

    def answer(box):
        seen.append(" ".join(x.text() for x in box.findChildren(QLabel)))
        box._refine.setChecked(False)
        return True
    monkeypatch.setattr(BuildDialog, "exec", answer)
    p = page()
    p._worn.build.click()
    wait(lambda: seen and not p._tasks)
    spin()
    assert "Me, May 2026" in seen[0] and "You have it" in seen[0]
    assert "Can't be added" in seen[0]
    assert p._doc.wearing(V.SHIELD).key == Y.SHIELD
    assert "Starter sword and shield" in p._said.text()
    assert "Not as in the build" in p._said.text()


def test_each_build_has_its_texts():
    assert set(_TEXTS) == {b.id for b in V.BUILDS}
    assert all(_TEXTS[i] == (f"save.build.{i}", f"save.build.{i}_about")
               for i in _TEXTS)


# -- the game's own numbers ---------------------------------------------

def test_as_players_publish_them(cat):  # noqa: F811
    """From VULKK, Gamer Guides and The Games Wiki, at refine level 10."""
    book = Z.load(cat)
    assert book is not None and Z.load(cat) is book

    def flat(key, refine=10):
        return {k: n / 1000 for k, n in book.of(key, refine).flat.items()
                if n}

    def levels(key, refine=10):
        return {k: n for k, n in book.of(key, refine).levels.items() if n}
    assert flat(1000083) == {Z.ATTACK: 39} and flat(1000083, 0) == {
        Z.ATTACK: 14}
    assert flat(1001422) == {Z.DEFENSE: 14, Z.GUARD: 25}
    assert flat(2111103) == {Z.DEFENSE: 41}
    assert flat(124067) == {Z.ATTACK: 30, Z.DEFENSE: 12}
    assert levels(124067) == {Z.ATTACK_SPEED: 1}
    got = Z.sheet(book, [Z.Piece(1000276, 10, 16), Z.Piece(8509, 10, 7)])
    assert of(got.always)[Z.RESISTANCES[FIRE]] == 5
    assert got.effects == ("Health: +0.4 every 1 sec",)


def test_long_names_go_above_the_steps(qapp):
    """In a narrow column the level is still there."""
    name = "Bewegungsgeschwindigkeit"
    own = Z.Own((Z.Stat(1, "Tempo", 8, 8, 15), Z.Stat(2, name, 4, 4, 15),
                 Z.Stat(3, "Angriff", 10)))
    v = PieceStats(SlotArt())
    v.tell((own, Z.Own(), ()))
    v.setMaximumWidth(9999)                 # a test has another font
    wide, least = (max(getattr(r, k) for r in v.rows)
                   for k in ("wide", "_least"))
    assert least < wide - 100
    for width, tall in ((least, True), (wide, False), (least, True)):
        v.resize(width, 400)
        qapp.processEvents()
        assert [r.tall for r in v.rows] == [tall, tall, None]
        assert v.layout().minimumSize().width() <= least
        for r in v.rows[:2]:
            assert r.x() + r._steps.geometry().right() < width
            assert r._steps.width() >= r._steps.sizeHint().width()


def test_a_level_above_the_highest(cat):  # noqa: F811
    book = Z.load(cat)
    top = book.body(1, lambda _k: 18)
    assert book.body(1, lambda _k: 19)[Z.ATTACK] == top[Z.ATTACK]
    assert book.body(1, lambda _k: 99)[Z.HEALTH] == \
        max(book.body(1, lambda _k, n=n: n)[Z.HEALTH] for n in range(30))

    def broken(know):
        if know == Z.VITALS[1][Z.HEALTH]:
            raise ValueError
        return 1
    got = book.body(1, broken)
    assert Z.HEALTH not in got and {Z.STAMINA, Z.ATTACK} <= got.keys()


def test_what_each_character_has(cat):  # noqa: F811
    book = Z.load(cat)
    # as the game's own screen has it with all levels learned
    all_ = {Z.HEALTH: 18, Z.STAMINA: 14, Z.SPIRIT: 12}
    for who, knows in Z.VITALS.items():
        most = {k: all_[stat] for stat, k in knows.items()}
        assert book.body(who, most.get) == {
            Z.HEALTH: 1650_000, Z.STAMINA: 400_000, Z.SPIRIT: 150_000,
            Z.ATTACK: 5_000}
        assert book.body(who, lambda _k: 0) == {
            Z.HEALTH: 300_000, Z.STAMINA: 120_000, Z.SPIRIT: 30_000,
            Z.ATTACK: 5_000}
        assert book.body(who, None) == {Z.ATTACK: 5_000}
    assert book.body(99, None) == {}
    assert all(map(book.name, (Z.HEALTH, Z.STAMINA, Z.SPIRIT)))


def test_every_thing_worn_can_be_read(cat):  # noqa: F811
    book = Z.load(cat)
    # his greataxe of the story, and one that everybody can have
    for key, attack, critical in ((250995, 43, 1), (250021, 40, 3)):
        assert of(Z.own(book, key, 10).stats) == {
            Z.ATTACK: attack, Z.CRITICAL: critical}
    for b in V.BUILDS:
        got = Z.sheet(book, [Z.Piece(p.key, 10, p.slot, p.gear)
                             for p in b.pieces])
        assert got.always and all(s.name for s in got.always)
        assert not any("{" in x or "<" in x for x in got.effects), b.id
        assert b.id == "thief" or got.held
