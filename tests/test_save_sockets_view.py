"""The window with the sockets of something, and the button that opens it.
Headless, on made-up saves."""
from __future__ import annotations

import pytest

from cdse.engine import save_editor as S
from cdse.gui.pages import socket_dialog as V
from tests import save_editor_synthetic as Y
from tests.test_save_editor_bag_look import (  # noqa: F401 - fixtures
    _qapp,
    make,
    spin,
    wait,
)
from tests.test_save_gear import worn
from tests.test_save_gear_page import (  # noqa: F401 - fixtures
    ask,
    page,
    pick,
    said,
)
from tests.test_save_sockets import FANG, places, sword

pytestmark = pytest.mark.save_editor


def dialog(p, card: str) -> V.SocketDialog:
    return V.SocketDialog(p._doc, p._catalog, p._pictures, card, p.window())


def whats(d) -> list[str]:
    return [row.what.text() for row in d.rows]


def test_only_what_has_sockets_has_the_button(page):  # noqa: F811
    p = page(bag=[sword(21, 0, FANG), Y.item(Y.OATS, 22, 5, 1)],
             gear=[worn(Y.SPIKED, 11, 0, **places(FANG))])
    for card, there in (("bag/0", True), ("bag/1", False), ("worn/0", True)):
        pick(p, card)
        assert p._sockets.isHidden() != there, card


def test_sockets_open_and_fill_and_empty(page, monkeypatch):  # noqa: F811
    p = page(bag=[sword(21, 0, FANG)], gear=())
    d = dialog(p, "bag/0")
    assert whats(d) == ["Fang I", "Closed", "Closed"]
    assert not d.yesButton.isEnabled() and not d.open_all.isHidden()
    d.rows[1].buttons[0].click()
    assert d.held == [FANG, 0] and d.open_all.isHidden()
    monkeypatch.setattr(V.GearPicker, "exec",
                        lambda self: setattr(self, "item", FANG))
    d.rows[1].buttons[0].click()
    d.rows[0].buttons[1].click()
    assert whats(d) == ["Empty", "Fang I", "Closed"]
    assert d._out.isHidden()                # it has as many as before
    d.rows[1].buttons[1].click()
    assert "Fang I" in d._out.text() and not d._out.isHidden()
    assert not p._doc.changes()             # nothing before it is accepted
    assert d.yesButton.isEnabled() and d.validate()
    assert p._doc.item("bag/0").sockets == (0, 0)
    d.deleteLater()


def test_why_it_can_not_be_is_said_in_the_window(page):  # noqa: F811
    p = page(bag=[sword(21, 0, Y.RIDDLE)], gear=())
    d = dialog(p, "bag/0")
    d.rows[0].buttons[1].click()
    assert not d.validate()
    assert "Riddle Mask" in d.bad.text() and not d.bad.isHidden()
    d.rows[1].buttons[0].click()
    assert d.bad.isHidden()
    d.deleteLater()


def test_the_picker_lists_what_fits(page):  # noqa: F811
    p = page(bag=[sword(21, 0, FANG)], gear=())
    g = V.GearPicker(p._doc, p._catalog, p._pictures, "bag/0", p.window())
    assert g.list.entries.keys() == [FANG]
    assert "Spiked Sword" in g.viewLayout.itemAt(0).widget().text()
    g.list.select(FANG)
    assert g.validate() and g.item == FANG
    g.deleteLater()


def test_from_the_button_to_the_changes(page, monkeypatch):  # noqa: F811
    p = page(bag=[], gear=[worn(Y.SPIKED, 11, 0, **places(FANG))])
    pick(p, "worn/0")

    def use(d):
        d.open_to(2)
        return d.validate()
    monkeypatch.setattr(V.SocketDialog, "exec", use)
    p._sockets.click()
    wait(lambda: p._doc.changes())
    spin()
    assert p._doc.worn[0].sockets == (FANG, 0, 0)
    assert "Spiked Sword" in said(p) and p._card() == "worn/0"
    p._undo(f"worn/0|{S.SOCKETS}")
    assert not p._doc.changes()
