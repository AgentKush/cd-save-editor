"""The mounts in the Save Editor page, through its own widgets. Headless, on
made-up saves."""
from __future__ import annotations

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QLabel, QPushButton

from cdse.engine import save_editor as S
from cdse.engine import save_mounts as H
from cdse.gui.pages import mounts_view as V
from cdse.gui.pages import people_canvas
from cdse.gui.pages import save_editor_page as SP
from tests import save_editor_synthetic as Y
from tests import test_save_look as L
from tests.test_people_view import Source
from tests.test_save_editor_bag_look import (  # noqa: F401 - fixtures
    WIDE,
    _qapp,
    make,
    spin,
    wait,
)
from tests.test_save_gear import has_dlc
from tests.test_save_mounts import (
    BEAR,
    BETTER,
    HORSE,
    NOW,
    ROAN,
    SADDLE,
    TYPES,
    WAGON,
    Tables,
    horse,
    mount,
)

pytestmark = pytest.mark.save_editor


@pytest.fixture
def page(make, monkeypatch):  # noqa: F811
    has_dlc(monkeypatch, True)
    monkeypatch.setattr(people_canvas, "GamePictures", Source)
    monkeypatch.setattr(people_canvas, "game_language", lambda _c: "eng")
    monkeypatch.setattr(H, "load_mounts", lambda c, _stop=None: Tables(c))

    def page(*mounts, width: int = WIDE, more=()):
        monkeypatch.setattr(L, "_body", lambda _items: Y.body([
            ("EquipmentSaveData", {"_list": [], "_useItemSaveList": []}),
            ("InventorySaveData", {"_platformUniqueId": 1, "_inventorylist": [
                Y.chest([Y.item(Y.HIDE, 34, 9, 6)]),
                ("InventoryElementSaveData", {
                    "_inventoryKey": 2, "_varyExpandSlotCount": 0,
                    "_itemList": [Y.item(Y.OATS, 1, 5)]})]}),
            ("MercenaryClanSaveData", {H.LIST: list(mounts)}), *more,
            ("TransformSaveData", {"_field": (
                "TransformFieldSaveData", {"_fieldTimeRaw": NOW})})], TYPES))
        p = make(width)
        p.show_kind(SP.MOUNTS)
        wait(lambda: p._mounts.loading is None)
        spin()
        return p
    return page


def names(v) -> list[str]:
    return [r.face.name for r in v.list.rows.rows]


def words(v) -> str:
    spin()
    return "\n".join(lb.text() for lb in v._scroll.widget()
                     .findChildren(QLabel) if not lb.isHidden())


def picks(monkeypatch, dialog, **what) -> None:
    def use(self):
        for name, value in what.items():
            setattr(self, name, value)
        return True
    monkeypatch.setattr(dialog, "exec", use)


def test_what_is_shown(page):
    v = page(horse(exp=4), mount(WAGON, 14))._mounts
    assert names(v) == ["Herspia 1", "Worn Wagon"]
    assert "Health: 375" in words(v) and "Shadow Helm" in words(v)
    assert "Experience: 4 of 8" in v.level.about.text()
    assert [b.isChecked() for b in v.level.buttons] == [True] + [False] * 4
    v.list.setCurrentIndex(v.list.rows.index(1))
    assert v.level is None and not v.rows and "Wagon" in words(v)


def test_a_save_without_any(page):
    v = page()._mounts
    assert "no mounts yet" in words(v) and not v.top_all.isEnabled()
    assert v.add_one.isEnabled()


def test_who_calls_a_horse(page):
    p = page(mount(6, 5), horse(_ownedCharacterKey=1, _isMainMercenary=1),
             mount(ROAN, 15, _ownedCharacterKey=6),
             mount(BEAR, 16, _ownedCharacterKey=1, _isMainMercenary=1),
             mount(BEAR, 17))
    v = p._mounts

    def shown() -> list[tuple[str, bool, bool]]:
        return [(b.text(), b.isChecked(), b.isEnabled())
                for b in v.calls.buttons]
    assert shown() == [("Kliff", True, True), ("Oongka", False, True)]
    assert "Kliff" in v.list.rows.rows[0].about
    v.calls.buttons[1].click()
    assert len(p._doc.changes()) == 2
    assert shown() == [("Kliff", False, True), ("Oongka", True, True)]
    assert "Oongka" in v.list.rows.rows[0].about
    # what is chosen already stays so
    v.calls.buttons[1].click()
    assert [x[1] for x in shown()] == [False, True]
    assert len(p._doc.changes()) == 2
    # one button for what all of them share
    v.list.setCurrentIndex(v.list.rows.index(3))
    assert shown() == [("Have this one come", False, True)]
    v.calls.buttons[0].click()
    assert shown() == [("Comes when called", True, True)]
    v.list.setCurrentIndex(v.list.rows.index(2))
    assert shown() == [("Have this one come", False, True)]


def test_the_buttons_follow_the_other_horses(page):
    p = page(mount(6, 5), horse(_ownedCharacterKey=1, _isMainMercenary=1))
    v, doc = p._mounts, p._doc
    assert not v.calls.buttons[1].isEnabled()   # Kliff would have none
    new = doc.add_mount(ROAN)
    p._after_edit()
    doc.set_mount_rider(new, 6)
    p._after_edit()
    v.list.setCurrentIndex(v.list.rows.index(0))
    assert v._card == "mounts/12" and v.calls.buttons[1].isEnabled()
    doc.undo(f"{new}|new")
    p._after_edit()
    assert not v.calls.buttons[1].isEnabled()


def test_levels(page):
    p = page(horse(exp=4), mount(ROAN, 15))
    v = p._mounts
    v.level.buttons[2].click()
    assert [c.text for c in p._doc.changes()] == ["Herspia 1: level 1 → 3"]
    assert v.level.buttons[2].isChecked() and "Health: 415" in words(v)
    v.top_all.click()
    assert {m.level for m in v.edits.mounts()} == {5}
    assert not v.top_all.isEnabled() and "2 mounts" in p._said.text()
    p._undo(f"mounts/12|{H.LEVEL}")
    assert v.level.buttons[0].isChecked() and v.top_all.isEnabled()


def test_gear_is_changed_and_taken_off(page, monkeypatch):
    p = page(horse())
    v = p._mounts
    row = next(r for r in v.rows if r.slot == 2)
    assert len(row.buttons) == 2
    picks(monkeypatch, V.GearPicker, item=BETTER)
    row.buttons[0].click()
    spin()
    assert "Old Axe" in words(v)
    assert [it.key for it in p._doc.bag] == [Y.OATS, SADDLE]
    row = next(r for r in v.rows if r.slot == 2)
    row.buttons[1].click()                  # undo
    assert not p._doc.changes() and "Shadow Helm" in words(v)
    next(r for r in v.rows if r.slot == 2).buttons[1].click()
    # the piece can come back right here
    row = next(r for r in v.rows if r.slot == 2)
    assert [b.text() for b in row.buttons] == ["Put on", "Undo"]
    assert "Shadow Helm goes to your bag" in words(v)
    row.buttons[1].click()
    assert not p._doc.changes() and "Shadow Helm" in words(v)
    next(r for r in v.rows if r.slot == 2).buttons[1].click()
    # it is in the bag's page too, and can be put back from the changes
    change, = p._doc.changes()
    p._go_to(change.card)
    spin()
    assert p._kind == SP.BAG and p._doc.item(change.card).title == \
        "Shadow Helm"
    p._undo(change.id)
    p.show_kind(SP.MOUNTS)
    assert "Shadow Helm" in words(v) and not p._doc.changes()


def test_the_picker_of_gear(page):
    v = page(horse())._mounts
    g = V.GearPicker(v, "mounts/12", 2, v.window())
    assert g.list.entries.keys() == [BETTER, SADDLE]
    g.list.select(SADDLE)                       # it wears this one
    assert not g.validate() and "already" in g.message.text()
    g.list.select(BETTER)
    assert g.validate() and g.item == BETTER
    g.deleteLater()


def test_what_nothing_else_fits_can_come_back(page):
    p = page(mount(BEAR, 12, Y.item(BETTER, 50, 1)))
    v = p._mounts
    v.edits.book.kind(BEAR).slots[0] = (1,)
    v._built = ()
    v.refresh()
    row, = v.rows
    v.window().activateWindow()
    row.buttons[0].setFocus()
    row.buttons[0].click()                      # take off
    row, = v.rows
    assert [b.text() for b in row.buttons] == ["Undo"]
    row.buttons[0].click()
    assert not p._doc.changes()


def test_the_level_it_has_stays_marked(page):
    v = page(horse(level=3))._mounts
    v.level.buttons[2].click()
    assert [b.isChecked() for b in v.level.buttons] == [
        False, False, True, False, False]


def test_the_keyboard_stays_in_the_mounts(page, monkeypatch):
    p = page(horse())
    v = p._mounts
    picks(monkeypatch, V.MountPicker, key=BEAR)
    v.add_one.click()
    v.window().activateWindow()
    b = next(b for b in v._scroll.widget().findChildren(QPushButton)
             if b.text() == "Don't add it")
    b.setFocus()
    b.click()
    assert v.focusWidget() is v.list


def test_the_picker_of_mounts_by_keys(page):
    v = page(horse())._mounts
    d = V.MountPicker(v, v.window())
    d.show()
    kids = len(v.findChildren(V._Paint))
    d.search.setText("bear")
    d.search.setFocus()
    QTest.keyClick(d.search, Qt.Key.Key_Down)
    assert d.focusWidget() is d.list and d.yesButton.isEnabled()
    QTest.keyClick(d.list, Qt.Key.Key_Return)
    assert d.key == BEAR and kids == 1          # its own list has the other
    v.portraits.arrived.disconnect(d._arrived)
    d.close()
    d.deleteLater()


def test_what_is_deleted_goes_nowhere(page):
    p = page(horse())
    v = p._mounts
    p._doc.off_mount("mounts/12", 2)
    p._after_edit()
    v.refresh()
    assert "goes to your bag" in words(v)
    p._doc.remove("ridden/12/2")
    p._after_edit()
    v.refresh()
    assert not v.where_to("mounts/12", 2)
    assert not [lb for r in v.rows for lb in r.findChildren(QLabel)
                if "goes to your bag" in lb.text()]


def test_the_keyboard_comes_back_from_the_pickers(page, monkeypatch):
    v = page(horse())._mounts
    v.window().activateWindow()
    monkeypatch.setattr(V.MountPicker, "exec", lambda _d: False)
    monkeypatch.setattr(V.GearPicker, "exec", lambda _d: False)
    v.add_one.click()
    assert v.focusWidget() is v.add_one
    v.pick_gear(2)
    assert v.focusWidget() is next(
        r for r in v.rows if r.slot == 2).buttons[0]


def test_what_was_added_is_still_shown_after_saving(page, monkeypatch):
    p = page(horse(), mount(WAGON, 14))
    picks(monkeypatch, V.MountPicker, key=BEAR)
    p._mounts.add_one.click()
    done, _backup = S.save(p._doc)
    done.open_mounts()
    p._mounts.show_mounts(done, p._catalog)
    wait(lambda: p._mounts.loading is None)
    assert "White Bear" in words(p._mounts)


def test_a_mount_is_added(page, monkeypatch):
    p = page(horse())
    v = p._mounts
    d = V.MountPicker(v, v.window())
    assert [r.id for r in d.list.rows.rows][-1] == HORSE   # it is there
    assert not d.yesButton.isEnabled() and not d.validate()
    d.list.setCurrentIndex(d.list.rows.index_of(HORSE))
    assert "already" in d.message.text() and not d.validate()
    d.search.setText("bear")
    assert [r.id for r in d.list.rows.rows] == [BEAR]
    d.list.setCurrentIndex(d.list.rows.index(0))
    assert d.validate() and d.key == BEAR
    d.search.setText("nothing like it")
    assert not d.validate() and not d.message.isHidden()
    v.portraits.arrived.disconnect(d._arrived)
    d.deleteLater()
    picks(monkeypatch, V.MountPicker, key=BEAR)
    v.add_one.click()
    assert names(v) == ["Herspia 1", "White Bear"]
    assert "once you save" in words(v) and "White Bear" in p._said.text()
    p._go_to(p._doc.changes()[0].card)
    assert v._card == f"mounts/new/{BEAR}"
    p._undo(f"mounts/new/{BEAR}|{H.NEW}")
    assert names(v) == ["Herspia 1"] and v._card == "mounts/12"


def test_a_save_that_is_not_known_can_only_be_looked_at(page):
    v = page(horse(20), mount(ROAN, 12))._mounts
    assert names(v) and "none can be changed" in words(v)
    assert not v.add_one.isEnabled() and not v.top_all.isEnabled()
    assert not any(b.isEnabled() for b in v.level.buttons)
    assert not any(b.isEnabled() for r in v.rows for b in r.buttons)


def test_why_something_can_not_be_is_said(page, monkeypatch):
    p = page(horse())
    monkeypatch.setattr(S.OpenSave, "off_mount", lambda *_a: (
        _ for _ in ()).throw(S.SaveProblem("No room.")))
    next(r for r in p._mounts.rows if r.slot == 2).buttons[1].click()
    assert p._said.text() == "No room."


def test_without_the_game(page, monkeypatch):
    p = page(horse())
    p._mounts.show_mounts(p._doc, None)
    assert p._mounts._pages.currentIndex() == 0
    assert "files of your game" in p._mounts._wait_text.text()
    # and when it can't be read
    monkeypatch.setattr(H, "load_mounts", lambda c, _stop=None: None)
    p._mounts.forget()
    p._doc.mounts = None
    p._mounts.show_mounts(p._doc, p._catalog)
    wait(lambda: p._mounts.loading is None)
    assert "couldn't be read" in p._mounts._wait_text.text()
