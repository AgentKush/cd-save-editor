"""The window with the dyes of something, and the button that opens it.
Headless, on made-up saves."""
from __future__ import annotations

import pytest
from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QKeyEvent, QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from cdse.engine import save_editor as S
from cdse.gui.pages import dye_dialog as V
from tests import save_editor_synthetic as Y
from tests import test_save_look as L
from tests.test_save_dyes import (  # noqa: F401 - fixtures
    _COLOURS,
    BLUE,
    RED,
    Paints,
    body,
    helm,
    paints,
    row,
)
from tests.test_save_editor_bag_look import (  # noqa: F401 - fixtures
    WIDE,
    _qapp,
    make,
    spin,
    wait,
)
from tests.test_save_gear_page import pick, said

pytestmark = pytest.mark.save_editor


@pytest.fixture
def page(make, monkeypatch, paints):  # noqa: F811
    def page(*bag, **more):
        monkeypatch.setattr(L, "_body", lambda _items: body(bag, **more))
        return make(WIDE)
    return page


def dialog(p, card: str) -> V.DyeDialog:
    return V.DyeDialog(p._doc, p._catalog, card, p.window())


def test_only_what_can_be_dyed_has_the_button(page):
    p = page(helm(21, 0), Y.item(Y.OATS, 22, 5, 1))
    for card, there in (("bag/0", True), ("bag/1", False)):
        pick(p, card)
        assert p._dyes.isHidden() != there, card


def test_all_parts_and_one_of_them(page):
    p = page(helm(21, 0, row(1, _COLOURS[30])))
    d = dialog(p, "bag/0")
    assert [b.text() for b in d.parts.values()] == [
        "All parts", "Part 1: metal", "Part 2: cloth", "Part 3"]
    assert "Red Dye, colour 31" in d.parts[1].accessibleName()
    assert "Its own colour" in d.parts[0].accessibleName()
    assert not d.yesButton.isEnabled() and d.off.isEnabled()
    d.palette_of.picked.emit(12)
    assert d.now == dict.fromkeys((0, 1, 4), (RED, _COLOURS[12]))
    assert d.palette_of.chosen == 12
    d.parts[4].click()
    d.dyes.setCurrentIndex(1)
    assert d.palette_of.chosen == -1        # it is one of the other dye
    d.palette_of.picked.emit(2)
    blue = Paints.dyes[1].colours[2]
    assert d.now[4] == (BLUE, blue) and d.now[0] == (RED, _COLOURS[12])
    d.parts[0].click()
    assert d.dyes.currentIndex() == 0 and d.palette_of.chosen == 12
    d.off.click()
    assert 0 not in d.now and not d.off.isEnabled()
    assert not p._doc.changes()             # nothing before it is accepted
    assert d.yesButton.isEnabled() and d.validate()
    assert dict(p._doc.item("bag/0").dyes) == d.now
    d.deleteLater()


def test_every_dyed_part_is_there(page):
    p = page(helm(21, 0, row(7, _COLOURS[3])))
    d = dialog(p, "bag/0")
    assert list(d.parts) == [None, 0, 1, 4, 7] and d.off.isEnabled()
    d.take_off()
    assert not d.now and d.yesButton.isEnabled()
    d.deleteLater()


def test_the_keyboard_stays_in_the_window(page):
    p = page(helm(21, 0, row(1, _COLOURS[3])))
    p.window().activateWindow()
    d = dialog(p, "bag/0")
    d.show()
    assert d.focusWidget() is d.parts[None]
    # the parts are one stop, and the arrow keys go through them
    round_ = [d.dyes, d.palette_of, d.off, d.cancelButton, d.parts[None]]
    for w in round_ * 2:
        QTest.keyClick(d.focusWidget(), Qt.Key.Key_Tab)
        assert d.focusWidget() is w
    QTest.keyClick(d.parts[None], Qt.Key.Key_Right)
    assert d.focusWidget() is d.parts[0] and d.slot == 0
    d.choose(None)
    d.off.setFocus()
    QTest.keyClick(d.off, Qt.Key.Key_Space)
    assert not d.now and d.focusWidget() is d.parts[None]
    d.close()
    d.deleteLater()


def test_the_colours_by_mouse_and_by_keys(_qapp):  # noqa: F811
    c, got = V.Palette(), []
    c.show_dye(Paints.dyes[0])
    c.picked.connect(got.append)
    c.show()
    c.resize(400, 10)
    assert c.height() == c.heightForWidth(400) == 128
    cells = [c.cell(i) for i in range(109)]
    assert all(c.colour_at(r.center()) == i for i, r in enumerate(cells))
    assert max(r.right() for r in cells) < 400
    assert max(r.bottom() for r in cells) < 128
    at = QPointF(cells[40].center())
    QApplication.sendEvent(c, QMouseEvent(
        QEvent.Type.MouseButtonPress, at, c.mapToGlobal(at),
        Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton,
        Qt.KeyboardModifier.NoModifier))
    for key in (Qt.Key.Key_Down, Qt.Key.Key_Right, Qt.Key.Key_Return):
        QApplication.sendEvent(c, QKeyEvent(
            QEvent.Type.KeyPress, key, Qt.KeyboardModifier.NoModifier))
    assert got == [40, 61] and "colour 62" in c.accessibleName()
    c.grab()
    c.close()
    c.deleteLater()


def test_from_the_button_to_the_changes(page, monkeypatch):
    p = page(helm(21, 0))
    pick(p, "bag/0")

    def use(d):
        d.dye(5)
        return d.validate()
    monkeypatch.setattr(V.DyeDialog, "exec", use)
    p._dyes.click()
    wait(lambda: p._doc.changes())
    spin()
    assert "Shadow Helm" in said(p) and p._card() == "bag/0"
    assert p._changed_rows()
    p._undo(f"bag/0|{S.DYES}")
    assert not p._doc.changes()


def test_why_not_is_said(page):
    p = page(helm(21, 0), of=None)
    pick(p, "bag/0")
    p._dyes.click()
    wait(lambda: "at a dyer" in said(p))
