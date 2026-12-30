"""The size of the bag on the Save Editor page: its line and button by the
list, the question with a number and Max, and the mod that goes with more than
240 slots. On made-up saves, headless (offscreen); the engine has its own
tests in ``test_save_bag``.
"""
from __future__ import annotations

import json
import re
from types import SimpleNamespace

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("qfluentwidgets")

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QLabel

from cdse.engine import save_bag as B
from cdse.gui.pages import bag_dialog as V
from cdse.gui.pages import save_editor_page as P
from tests import save_editor_synthetic as Y
from tests.test_journal_view import (  # noqa: F401 - fixtures
    _qapp,
    changes,
    click,
    make,
    wait,
)
from tests.test_save_storage import with_chest

pytestmark = pytest.mark.save_editor

#: what is in the bag, when some of its stacks are too big
STACKS = ("{} of {} slots used. "
          "The game counts large stacks as several slots.")

SIZE = "Change bag size\u2026"


def words(w) -> str:
    return "\n".join(x.text() for x in w.findChildren(QLabel)
                     if x.isVisibleTo(w))


@pytest.fixture
def ask(monkeypatch):
    """Answers the question: ``do(box)`` uses it and says whether it is
    accepted. Gives what each said then."""
    said: list[str] = []

    def use(do) -> list[str]:
        def exec_(box) -> int:
            box.show()
            yes = bool(do(box))
            said.append(words(box))
            if yes:
                assert box.yesButton.isEnabled() and box.validate()
            box.done(int(yes))
            return int(yes)
        monkeypatch.setattr(V.BagDialog, "exec", exec_)
        return said
    return use


@pytest.fixture
def mods(monkeypatch, tmp_path):
    """The question where to save the mod: how often it was asked, and the
    answer, a file or "" for none."""
    got = SimpleNamespace(asked=0, answer=tmp_path / B.MOD_FILE, shown=[])

    def pick(_parent, title, name, _filters):
        assert "Bigger bag 1000" in title and name == B.MOD_FILE
        got.asked += 1
        return str(got.answer) if got.answer else ""
    monkeypatch.setattr(P, "pick_new_file", pick)
    monkeypatch.setattr(V, "open_path", got.shown.append)
    monkeypatch.setattr(P, "is_mac_game", lambda _g: False)
    return got


def typed(text: str):
    def do(box) -> bool:
        edit = box.field.edit
        edit.selectAll()
        QTest.keyClicks(edit, text)
        return True
    return do


def test_a_number_up_to_240(make, ask, mods):  # noqa: F811
    p = make("bag")
    assert p._room.text() == STACKS.format(23, 50)
    assert p._size.isVisible() and p._size.text() == SIZE
    said = ask(typed("120"))
    click(p._size)
    assert "needs no mod" in said[0]
    assert "when you use them later, up to 240" in said[0]
    assert "nobody has tried this" in said[0]
    assert changes(p) == ["Bag: 50 \u2192 120 slots"]
    assert p._room.text() == \
        STACKS.format(23, 50) + " 120 slots once you save."
    assert "120 slots are in your changes" in p._said.text()
    # undone like every other change
    p._undo(p._doc.changes()[0].id)
    assert not changes(p) and p._room.text() == STACKS.format(23, 50)
    assert not mods.asked


def test_max_goes_to_240(make, ask, mods):  # noqa: F811
    p = make("bag")
    seen = []

    def do(box) -> bool:
        assert box.most.text() == "Max (240)"
        seen.append(words(box))
        click(box.most)
        seen.append(words(box))
        assert box.slots == 240 and not box.most.isEnabled()
        return False
    ask(do)
    click(p._size)
    # what the mod gives goes by the number that is chosen
    for text, now in zip(seen, ("810", "1,000"), strict=True):
        assert "Up to 1,000 slots" in text
        assert ("The mod Bigger bag 1000 gives your bag 760 more slots. This "
                f"bag then has {now}. Nothing in your save changes") in text
        assert "turn the mod on there and click Apply" in text
        assert "take out what is past slot 240" in text
    assert "add none any more" in seen[1]
    assert "one you use may be gone for nothing" in seen[1]
    assert not changes(p) and not mods.asked


def test_the_mod_is_saved_from_there(make, ask, mods):  # noqa: F811
    p = make("bag")

    def do(box) -> bool:
        assert box.get_mod.text() == "Save the mod Bigger bag 1000 as a file"
        click(box.get_mod)
        assert json.loads(mods.answer.read_text(encoding="utf-8")) == B.mod()
        assert "The mod is saved. Now add the file to CDUMM" in words(box)
        assert box.get_mod.text() == "Open folder"
        click(box.get_mod)
        assert mods.shown == [mods.answer.parent] and mods.asked == 1
        return False
    ask(do)
    click(p._size)
    # the save needs nothing for it
    assert not changes(p) and not p._save.isEnabled()


def test_a_full_size_bag_still_gets_the_mod(make, ask, mods):  # noqa: F811
    p = make("bag")
    ask(typed("240"))
    click(p._size)
    click(p._save)
    wait(lambda: not p._tasks)
    assert p._size.isVisible() and p._size.text() == SIZE

    def do(box) -> bool:
        assert not box.yesButton.isVisible()
        assert box.cancelButton.text() == "Close" and not box.validate()
        assert "already has 240 slots" in words(box)
        assert "This bag then has 1,000." in words(box)
        click(box.get_mod)
        return False
    ask(do)
    click(p._size)
    assert mods.asked == 1 and mods.answer.is_file() and not changes(p)


def test_while_the_mod_is_on(make, ask, mods):  # noqa: F811
    p = make("bag", counter_items=[Y.item(Y.GEM, 400, 1, 299)])
    p._doc._mod_room = 810, 1000
    p._after_edit()
    assert p._room.text() == STACKS.format(24, 810) + (
        " 1 thing is past slot 240. Take it out in the game before you turn "
        "such a mod off.")

    def do(box) -> bool:
        assert not box.get_mod.isVisible()
        text = words(box)
        assert "A mod that makes the bag bigger is on" in text
        assert "take out what is past slot 240" in text
        assert "needs no mod" not in text and "Bigger bag" not in text
        assert "Up to" not in text
        return typed("900")(box)
    ask(do)
    click(p._size)
    assert changes(p) == ["Bag: 810 \u2192 900 slots"]


def test_nothing_is_cut_in_a_low_window(make, ask, mods):  # noqa: F811
    """The text by the list keeps its start, and the rest can be scrolled
    to; with room there is nothing to scroll."""
    p = make("bag", counter_items=[Y.item(Y.GEM, 400, 1, 299)])
    ask(typed("240"))
    click(p._size)
    wait(lambda: not p._tasks)
    room, text = p._room, p._room._label
    p.resize(1230, 900)
    wait(lambda: room.height() == text.heightForWidth(text.width()))
    assert not room.verticalScrollBar().maximum()
    p.resize(940, 560)
    p._show_changes(True)
    # whatever font there is, this is too much for the room
    room.setText(" ".join([text.text()] * 6))
    bar = room.verticalScrollBar()
    wait(lambda: bar.maximum() > 0
         and text.height() >= text.heightForWidth(text.width()))
    assert not bar.value() and text.y() == 0
    assert room.height() >= 2 * text.fontMetrics().lineSpacing()
    assert bar.maximum() + room.viewport().height() >= text.height()


def test_a_mod_that_isnt_saved(make, ask, mods, tmp_path):  # noqa: F811
    p = make("bag")

    def do(box) -> bool:
        mods.answer = ""                    # nowhere to save it to
        click(box.get_mod)
        assert mods.asked == 1 and "mod is saved" not in words(box)
        mods.answer = tmp_path / "not there" / B.MOD_FILE
        click(box.get_mod)
        assert "couldn't be written. Try another folder" in words(box)
        assert "not there" not in words(box)
        mods.answer = tmp_path / B.MOD_FILE
        click(box.get_mod)
        assert "couldn't be written" not in words(box)
        return False
    ask(do)
    click(p._size)
    assert not changes(p) and mods.answer.is_file()


def test_no_mod_for_the_games_mac_version(make, ask, mods, monkeypatch):  # noqa: F811
    p = make("bag")
    monkeypatch.setattr(P, "is_mac_game", lambda _g: True)
    game = p.game()
    p.game = lambda: (game[0] or tmp, *game[1:])
    tmp = mods.answer.parent

    def do(box) -> bool:
        assert not box.get_mod.isVisible()
        assert "Up to 1,000" not in words(box)
        click(box.most)
        return True                             # 240 needs none
    said = ask(do)
    click(p._size)
    assert "no way to use it on a Mac yet" in said[0]
    assert changes(p) == ["Bag: 50 \u2192 240 slots"]


def test_a_number_that_isnt_taken(make, ask, mods):  # noqa: F811
    p = make("bag")

    def do(box) -> bool:
        typed("20")(box)
        assert box.field.bad and not box.yesButton.isEnabled()
        assert not box.validate()
        # the message below the number doesn't move the button
        assert box.field.message.isVisible()
        assert box.most.geometry().center().y() == \
            box.field.edit.geometry().center().y()
        click(box.most)                     # Max clears it
        assert not box.field.bad and box.slots == 240
        assert box.field.edit.text() == "240"
        return True
    ask(do)
    click(p._size)
    assert changes(p) == ["Bag: 50 \u2192 240 slots"]


def test_things_past_the_games_slots_are_told(make, ask, mods):  # noqa: F811
    p = make("bag", counter_items=[Y.item(Y.GEM, 400, 1, 299)])
    assert p._room.text() == (
        STACKS.format(24, 50) + " 1 thing is past those. Most new things won't "
        "fit before fewer than 50 slots are used.")
    ask(lambda box: box.slots == 240 and not box.most.isEnabled())
    click(p._size)
    wait(lambda: not p._tasks)
    assert p._doc.bag_next == 240


def test_more_things_than_slots(make):  # noqa: F811
    p = make("bag", counter_items=[Y.item(Y.GEM, 400 + i, 1, 240 + i)
                                   for i in range(40)])
    assert p._doc.bag_used > p._doc.bag_size
    assert p._doc.bag_past == 40
    # it says once that nothing new fits
    assert re.fullmatch(
        r"63 slots are taken, but the bag only has 50\. The game counts large "
        r"stacks as several slots\. These take the most: .+ \(\d+\)\. In the "
        r"game you can't pick up new items until enough slots are free\.",
        p._room.text())


def test_the_change_leads_to_the_bag(make, ask, mods):  # noqa: F811
    p = make("bag", **with_chest())
    ask(typed("100"))
    click(p._size)
    click(p._place_buttons["storage"])
    assert p._size.text() != SIZE           # the storage has its own
    p._go_to(p._doc.changes()[0].card)
    assert p._kind == "bag" and p._size.text() == SIZE


def test_enter_takes_what_was_typed(make, ask, mods):  # noqa: F811
    p = make("bag")

    def do(box) -> bool:
        typed("77")(box)
        QTest.keyClick(box.field.edit, Qt.Key.Key_Return)
        return True
    ask(do)
    click(p._size)
    assert p._doc.bag_next == 77
