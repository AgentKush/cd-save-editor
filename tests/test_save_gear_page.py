"""The buttons that take something out of the save, put gear on and take it
off. Headless, on made-up saves."""
from __future__ import annotations

import pytest
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QMenu

from cdse.engine import save_editor as S
from cdse.engine import save_look as K
from cdse.gui.pages import save_editor_page as SP
from cdse.gui.pages.save_editor_page import AddPicker
from tests import save_editor_synthetic as Y
from tests import test_save_look as L
from tests.test_save_editor_bag_look import (  # noqa: F401 - fixtures
    NARROW,
    WIDE,
    _qapp,
    make,
    spin,
    thing,
    wait,
    words,
)
from tests.test_save_gear import BAG, GEAR, STRAY, has_dlc, worn

pytestmark = pytest.mark.save_editor


REAL_ASK = SP.SaveEditorPage._ask


@pytest.fixture
def page(make, monkeypatch, ask):  # noqa: F811
    has_dlc(monkeypatch, True)

    def page(width: int = WIDE, bag=BAG, gear=GEAR, key=()):
        monkeypatch.setattr(L, "_body", lambda _items: Y.body([
            ("EquipmentSaveData", {"_list": list(gear),
                                   "_useItemSaveList": []}),
            ("InventorySaveData", {"_platformUniqueId": 1, "_inventorylist": [
                ("InventoryElementSaveData", {
                    "_inventoryKey": 5, "_itemList": list(key)}),
                Y.chest([Y.item(Y.HIDE, 34, 9, 6)]),
                ("InventoryElementSaveData", {
                    "_inventoryKey": 2, "_varyExpandSlotCount": 0,
                    "_itemList": list(bag)})]})]))
        return make(width)
    return page


@pytest.fixture
def ask(monkeypatch):
    """What the page asked, and what it is told."""
    asked, says = [], [True]

    def answer(_self, title, text, yes):
        asked.append((title, text, yes))
        return says[0]
    monkeypatch.setattr(SP.SaveEditorPage, "_ask", answer)
    return asked, says


def pick(p, card: str) -> None:
    p._go_to(card)
    spin()


def said(p) -> str:
    return p._said.text()


def test_something_is_removed_and_can_be_taken_back(page):
    p = page()
    pick(p, "bag/2")
    assert not p._remove.isHidden() and p._wear.isHidden()
    p._remove.click()
    assert p._doc.item("bag/2") is None and "Oats" in said(p)
    assert "bag/2" not in [it.id for it in p._doc.bag]
    assert not p._card() and p._remove.isHidden()
    p._undo(f"bag/2|{S.REMOVED}")
    assert p._doc.item("bag/2") is not None and not p._doc.changes()


def test_a_key_item_is_only_removed_after_a_question(page, ask):
    asked, says = ask
    p = page(key=[Y.item(Y.QUEST, 31, 1, 2)])
    card = p._doc.key_items[0].id
    pick(p, card)
    says[0] = False
    p._remove.click()
    assert len(asked) == 1 and "quest" in asked[0][1]
    assert not p._doc.changes()
    says[0] = True
    p._remove.click()
    assert [c.id for c in p._doc.changes()] == [f"{card}|{S.REMOVED}"]


def test_what_mods_left_goes_with_one_button(page, ask):
    asked, says = ask
    p = page(bag=[*BAG, Y.item(STRAY, 41, 1, 7)],
             gear=[*GEAR, worn(STRAY, 42, 3)])
    assert p._leftovers.text() == "Left by mods: 2"
    pick(p, "bag/6")
    says[0] = False
    p._leftovers.click()
    assert f"Item {STRAY}" in asked[0][1] and not p._doc.changes()
    says[0] = True
    p._leftovers.click()
    assert len(p._doc.changes()) == 2 and p._leftovers.isHidden()
    assert not p._card()
    p._undo(f"worn/2|{S.REMOVED}")
    assert p._leftovers.text() == "Left by mods: 1"


def test_there_is_no_such_button_when_there_is_nothing(page):
    assert page()._leftovers.isHidden()


@pytest.mark.parametrize("width", [WIDE, NARROW])
def test_gear_is_put_on_and_taken_off(page, width):
    p = page(width)
    pick(p, "bag/0")
    assert p._wear.text() == "Put on" and not p._wear.isHidden()
    p._wear.click()
    assert p._doc.wearing(0).id == "bag/0" and "Sydmon Sword" in said(p)
    assert p._doc.wearing(0).worn
    p._go_to("bag/0")
    spin()
    assert p._card() == "bag/0" and p._wear.text() == "Take off"
    assert "You wear this once you save" in words(p._editor)
    p._go_to("worn/0")
    spin()
    assert p._card() == "worn/0" and p._wear.text() == "Put on"
    assert "Goes to your bag once you save" in words(p._editor)
    p._wear.click()                         # as it was
    assert not p._doc.changes()


def test_a_slot_is_asked_for_when_there_is_more_than_one(page):
    p = page()
    pick(p, "bag/1")
    p._wear.click()
    menu = p.findChild(QMenu)
    names = [a.text() for a in menu.actions()]
    assert len(names) == 2 and "Old Ring" in names[1]
    menu.actions()[1].trigger()
    menu.close()
    assert p._doc.wearing(10).id == "bag/1"
    assert [c.follows for c in p._doc.changes()] == [False, True]


def test_the_page_says_why_something_cannot_be_put_on(page):
    p = page()
    pick(p, "bag/5")                        # it takes two slots
    p._wear.click()
    assert "more than one slot" in said(p) and not p._doc.changes()


def test_the_drawing_shows_what_is_worn_with_the_changes(page):
    p = page()

    def shown(slot: int):
        return next(s.item for s in p._worn.ring.slots
                    if s.place.slot == slot)
    pick(p, "bag/0")
    p._wear.click()
    assert shown(0).id == "bag/0"
    pick(p, "worn/1")
    p._wear.click()
    assert shown(10) is None and p._doc.slot_of("worn/1") == 6
    next(s for s in p._worn.ring.slots if s.place.slot == 0).click()
    assert p._card() == "bag/0"


def test_saving_keeps_the_page_on_what_is_there(page):
    p = page()
    pick(p, "bag/0")
    p._wear.click()
    p._go_to("bag/0")
    p._doc.remove("bag/2")
    p.save()
    wait(lambda: not p._tasks)
    assert not p._doc.changes() and p._doc.wearing(0).refine == 3
    assert len(p._doc.bag) == len(BAG) - 1
    assert not p._card() or p._doc.item(p._card()) is not None


def test_the_question_can_be_answered(page, monkeypatch):
    monkeypatch.setattr(SP.SaveEditorPage, "_ask", REAL_ASK)
    p = page(key=[Y.item(Y.QUEST, 31, 1, 2)])
    pick(p, p._doc.key_items[0].id)

    def close() -> None:
        box = p.window().findChild(SP.MessageBox)
        assert box.yesButton.text() == "Delete"
        box.yesButton.click()
    QTimer.singleShot(200, close)
    p._remove.click()
    assert len(p._doc.changes()) == 1


def test_removing_leaves_nothing_chosen(page):
    p = page()
    p._choose_worn(SP._row("worn/0"))
    p._choose(SP._row("bag/2"))
    p._remove.click()
    assert not p._card() and p._remove.isHidden()


def test_a_worn_thing_that_went_is_not_chosen_any_more(page):
    p = page()
    pick(p, "worn/0")
    p._remove.click()
    p.discard()
    p._go_to("worn/0")
    p._bring_back() if hasattr(p, "_bring_back") else p._said_button.click()
    spin()
    assert p._doc.item("worn/0") is None and not p._card()


def test_undoing_shows_the_thing_where_it_is(page):
    p = page()
    pick(p, "bag/0")
    p._wear.click()
    p._go_to("bag/0")
    p._undo(f"bag/0|{S.PUT_ON}")
    spin()
    assert p._card() == "bag/0" and p._part() == "bag"
    assert p._list.current_key() == 0


def test_saving_keeps_the_same_key_item(page, ask):
    p = page(key=[Y.item(Y.QUEST, 31 + i, i + 1, i) for i in range(3)])
    p._doc.remove("key/0")
    p._after_edit()
    pick(p, "key/1")
    p.save()
    wait(lambda: not p._tasks)
    assert p._doc.item(p._card()).count == 2 and p._card() == "key/0"


def test_the_numbers_and_the_search_go_along(page):
    p = page(bag=[*BAG, Y.item(STRAY, 41, 1, 7)])
    p._search.setText("ring")
    p._fill_list()
    p._go_to("worn/1")
    p._remove.click()
    assert "Worn gear: 1" not in p._found.text()
    p._search.setText("")
    p._fill_list()
    p._doc.remove("store/0")
    p._after_edit()
    assert p._place_buttons["storage"].text().endswith("(0)")


def test_a_wider_window_forgets_the_worn_gear_of_before(page):
    p = page()
    p.resize(1000, 800)
    spin()
    p.show_kind("worn")
    p._choose_worn(SP._row("worn/0"))
    p.show_kind("bag")
    p._choose(SP._row("bag/2"))
    p.resize(1300, 800)
    spin()
    assert p._wide and p._card() == "bag/2"
    p._remove.click()
    assert not p._card() and p._doc.item("worn/0")


def test_what_is_said_is_where_it_goes(page, monkeypatch):
    told = []
    p = page()
    monkeypatch.setattr(p, "_say", lambda text, *_a, **_k: told.append(text))
    pick(p, "bag/0")
    p._wear.click()
    p._go_to("bag/0")
    p._wear.click()                         # nothing is left to save
    assert not p._doc.changes()
    assert "once you save" in told[0]
    assert told[1] == "Sydmon Sword is back where the save has it."
    pick(p, "worn/0")
    p._wear.click()
    assert "goes to your bag when you save" in told[2]


def test_gear_of_the_story_is_said_to_go_to_the_key_items(page, monkeypatch):
    monkeypatch.setitem(L.Catalog.records, 9101, Y._record(
        "Sword of the Wolf", stack=1, bag=5, gear=Y.BLADE))
    p = page(gear=[worn(9101, 11, 0)])
    pick(p, "worn/0")
    p._wear.click()
    assert said(p).startswith(
        "When you save, Sword of the Wolf goes here: Key Items.")
    assert p._doc.place_of("worn/0")[1] == 5


def test_what_is_worn_has_no_button_to_delete_it(page, ask):
    asked, says = ask
    p = page(gear=[*GEAR, worn(STRAY, 13, 15)])
    pick(p, "worn/0")
    assert p._remove.isHidden() and p._wear.text() == "Take off"
    pick(p, f"worn/{len(GEAR)}")            # that can't come off
    assert not p._remove.isHidden()
    pick(p, "bag/0")
    p._wear.click()
    p._go_to("bag/0")
    assert p._remove.isHidden()
    p.discard()
    pick(p, "bag/0")
    says[0] = False
    p._remove.click()
    assert p._remove.text() == "Delete" and not p._doc.changes()
    assert "for good" in asked[0][1] and "quest" not in asked[0][1]


def test_a_full_bag_says_that_it_goes_to_the_storage(page):
    p = page(bag=[Y.item(Y.GEM, 100 + i, 1, i) for i in range(50)])
    pick(p, "worn/0")
    p._wear.click()
    assert "no room for Sydmon Sword in your bag" in said(p)
    assert p._part() == "storage" and p._card() == "worn/0"
    assert not p._wear.isHidden() and p._move.isHidden()
    p._wear.click()
    assert not p._doc.changes()


def test_what_comes_off_is_shown_where_it_went(page):
    p = page()
    p._search.setText("ring")
    pick(p, "worn/0")
    p._wear.click()
    assert p._part() == "bag" and p._card() == "worn/0"
    assert "goes to your bag when you save" in said(p)
    row = p._list.entries.index_of(SP._row("worn/0"))
    assert row.row() >= 0 and row == p._list.currentIndex()


def test_a_swap_says_what_goes_to_the_storage(page):
    p = page(bag=[*(Y.item(Y.GEM, 100 + i, 1, i) for i in range(50)),
                  Y.item(Y.SWORD, 21, 1, 300)])
    pick(p, "bag/50")
    p._wear.click()
    assert "is on" in said(p) or "Sydmon Sword" in said(p)
    assert "no room for Sydmon Sword in your bag" in said(p)


# ── an empty slot ──────────────────────────────────────────────────────

#: that of the other ring
EMPTY = 11


def slot_of(p, slot: int):
    return next(s for s in p._worn.ring.slots if s.place.slot == slot)


def look_for(p, slot: int = EMPTY) -> None:
    slot_of(p, slot).click()
    spin()


def shown(p) -> list[str]:
    m = p._list.entries
    return [SP._card_of(m.index(i).data(m.EntryRole).key)
            for i in range(m.rowCount())]


def test_an_empty_slot_shows_only_what_fits(page):
    p = page()
    everything = shown(p)
    assert p._fits_row.isHidden() and p._add_for.isHidden()
    look_for(p)
    assert shown(p) == ["bag/1"] and slot_of(p, EMPTY).isChecked()
    assert not p._fits_row.isHidden() and p._groups.isHidden()
    assert not p._add_for.isHidden() and p._see_fits.isHidden()
    assert not p._list.free()
    # choosing one keeps the slot in sight, and a double click puts it on
    p._list.setCurrentIndex(p._list.entries.index(0))
    assert p._card() == "bag/1" and slot_of(p, EMPTY).isChecked()
    p._list.doubleClicked.emit(p._list.entries.index(0))
    assert p._doc.wearing(EMPTY).id == "bag/1"
    assert p._doc.wearing(10).id == "worn/1"    # not that one's place
    assert p._fits_row.isHidden() and p._card() == "bag/1"
    assert "wear" in said(p)
    p._doc.undo(f"bag/1|{S.PUT_ON}")
    p._after_edit()
    assert shown(p) == everything


def test_all_there_is_comes_back(page):
    p = page()
    everything = shown(p)
    for back in (p._show_all.click,
                 lambda: slot_of(p, 0).click(),
                 lambda: p._go_to("bag/2"),
                 lambda: (p.show_kind("money"), p.show_kind("bag"))):
        look_for(p)
        assert shown(p) == ["bag/1"]
        back()
        spin()
        assert shown(p) == everything and p._for is None
        assert p._fits_row.isHidden() and not p._groups.isHidden()
        assert not slot_of(p, EMPTY).isChecked()


def test_nothing_that_fits_is_said(page):
    p = page(bag=[Y.item(Y.OATS, 23, 40, 2)])
    look_for(p)
    assert not shown(p) and "fits here" in p._found.text()
    assert not p._add_for.isHidden()
    p._list.doubleClicked.emit(p._list.entries.index(0))
    assert not p._doc.changes()


def test_a_narrow_window_goes_to_the_bag_for_it(page):
    p = page(NARROW)
    p.show_kind("worn")
    look_for(p)
    assert not p._see_fits.isHidden() and not p._add_for.isHidden()
    p._see_fits.click()
    spin()
    assert p._kind == "bag" and shown(p) == ["bag/1"]
    p._list.setCurrentIndex(p._list.entries.index(0))
    p._wear.click()
    assert p._doc.wearing(EMPTY).id == "bag/1"
    assert p._kind == "worn" and p._card() == "bag/1"


def test_something_new_for_the_slot_is_worn_at_once(page):
    p = page()
    look_for(p)
    p._add_for.click()
    seen = []

    def pick():
        box = p.window().findChild(AddPicker)
        if box is None or not box.isVisible():
            QTimer.singleShot(50, pick)
            return
        rows = box.list.entries
        seen.extend(rows.index(i).data(rows.EntryRole).key
                    for i in range(rows.rowCount()))
        box.search.setText("sword")
        assert not rows.rowCount()          # it doesn't go there
        box.search.setText("old ring")
        box.accept()
    QTimer.singleShot(50, pick)
    wait(lambda: p._doc.changes())
    assert seen and all(SP.G.goes_in(p._catalog, k, EMPTY) for k in seen)
    it = p._doc.wearing(EMPTY)
    assert it.added and it.key == Y.RING and p._card() == it.id
    assert p._for is None and "added" in said(p)
    p._wear.click()                         # and it comes off like any
    assert not p._doc.item(it.id).worn and p._doc.wearing(EMPTY) is None


def test_the_slot_of_the_arrows_has_no_list_of_its_own(page):
    p = page()
    slot_of(p, K.AMMO).click()
    assert p._for is None and p._add_for.isHidden()


def test_a_new_language_keeps_what_is_looked_for(page):
    p = page()
    look_for(p)
    p.retranslate_ui()
    spin()
    assert shown(p) == ["bag/1"] and not p._fits_row.isHidden()
    assert slot_of(p, EMPTY).isChecked()
