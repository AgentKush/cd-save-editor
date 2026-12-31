"""What Damiane and Oongka wear: on made-up saves, and on real ones with the
game's own tables (skipped without ``CDSE_TEST_SAVES`` and ``CDSE_GAME_DIR``;
see ``test_save_editor_real``).
"""
from __future__ import annotations

from collections import Counter

import pytest

from cdse.engine import save_builds as V
from cdse.engine import save_editor as S
from cdse.engine import save_gear as G
from cdse.engine import save_look as K
from cdse.engine import save_mounts as H
from cdse.gui.pages import save_editor_page as SP
from tests import save_editor_synthetic as Y
from tests import test_save_editor_bag_look as look
from tests import test_save_look as L
from tests.test_save_editor_bag_look import (  # noqa: F401 - fixtures
    WIDE,
    _qapp,
    make,
    spin,
)
from tests.test_save_editor_real import cat, slot  # noqa: F401 - fixtures
from tests.test_save_gear import (  # noqa: F401 - a fixture among them
    FULL,
    NO_SLOT,
    STORE,
    STRAY,
    folder,
    has_dlc,
    quick,
    worn,
)
from tests.test_save_mounts import TYPES as MOUNTS

pytestmark = pytest.mark.save_editor
D, O = G.DAMIANE, G.OONGKA                                
TYPES = [(name, [*fields, ("_useItemReserveSlotSaveList", Y.OBJ, 6, 0)])
         if name == "MercenarySaveData" else (name, fields)
         for name, fields in MOUNTS]
#: a greataxe, which takes the slot of the shield too, and his big hammer
GREAT, HAMMER, AXES, HEAVY = 960, 961, 9006, 9007
ALL = (Y.HIS, Y.HERS, 2278589063)


class Tables(L.Catalog):
    """The made-up game with the slots of all three."""

    def __init__(self):
        self.records = self.records | {
            key: (*self.records[key][:2], self.records[key][2] | {
                "_prefabDataList": [{"m4": list(ALL)}]})
            for key in (Y.SWORD, Y.SPIKED)} | {
            GREAT: Y._record("Great Axe", stack=1, levels=11, gear=AXES,
                             tribes=ALL, too=(V.SHIELD,)),
            HAMMER: Y._record("Great Hammer", stack=1, levels=11, gear=HEAVY,
                              tribes=ALL),
            **{key: Y._record("Ordinary Gloves", stack=1, gear=HEAVY,
                              bag=G.WAITING, tribes=ALL)
               for key in G.FISTS.values()}}

    def other_fields(self, stem, key, names):
        if stem == "inventory" and key == G.WAITING:
            return dict.fromkeys(names, 5)
        if stem != "equipslotinfo":
            return super().other_fields(stem, key, names)
        slots = {k: list(v) for k, v in Y.GEAR_SLOTS.items()}
        slots[G.TWO_HANDS] = [HEAVY]
        if key == O:
            slots[0] = [Y.BLADE, AXES]
            slots[1] = [Y.BLADE]
            slots[22] = [AXES]
        return {"_list": [{"m0": {"m0": kinds, "m2": at}}
                          for at, kinds in slots.items()]}


CATALOG = Tables()


def member(who: int, *gear, no: int = 500, held=()) -> tuple[str, dict]:
    return "MercenarySaveData", {
        "_characterKey": who, "_mercenaryNo": no + who, "_currentHp": 1650,
        **({"_equipItemList": list(gear)} if gear else {}),
        **({"_useItemReserveSlotSaveList": list(held)} if held else {})}


HER = (Y.item(Y.SWORD, 60, 1, 0, 2), Y.item(Y.RING, 61, 1, 10))
AXE = (Y.item(Y.SWORD, 70, 1, 0), Y.item(Y.SWORD, 71, 1, 1),
       Y.item(GREAT, 72, 1, 22), Y.item(G.FISTS[O], 73, 1, G.TWO_HANDS))


def body(party, bag=(), gear=(), waiting=(), chest=None) -> bytes:
    def place(n: int, things, **more) -> tuple[str, dict]:
        return "InventoryElementSaveData", {"_inventoryKey": n,
                                            "_itemList": list(things), **more}
    return Y.body([
        ("EquipmentSaveData", {"_list": list(gear), "_useItemSaveList": []}),
        ("InventorySaveData", {"_platformUniqueId": 1, "_inventorylist": [
            place(G.WAITING, waiting),
            *([Y.chest(chest)] if chest is not None else []),
            place(2, bag, _varyExpandSlotCount=0)]}),
        ("StoreSaveData", {"_flags": b"\1\0\2\0"}), Y.camp(lv0=1),
        ("MercenaryClanSaveData", {H.LIST: list(party)})], TYPES)


def made(folder, party, *a, **k) -> S.OpenSave:  # noqa: F811
    Y.write_slot(folder, save=body(party, *a, **k))
    return S.open_save(S.Slot("Slot 0", folder), CATALOG)


def everything(doc: S.OpenSave) -> dict[int, int]:
    """Number -> item of all that is in the save, also what companions
    wear."""
    return {x.int("_itemNo"): x.int("_itemKey")
            for b in doc._body.blocks for x in b.walk()
            if x.type.name == "ItemSaveData" and x.has("_itemKey")
            and x.int("_itemNo") not in (None, (1 << 64) - 1)}


def on(doc: S.OpenSave, who: int) -> list[tuple[int, int]]:
    return sorted((G.slot_of(it.worn_at), it.key)
                  for it in doc.worn_by(who))


def test_spots():
    for who in G.NAMES:
        for n in (0, 13, 24):
            at = G.spot(who, n)
            assert (G.who_of(at), G.slot_of(at)) == (who, n)
    assert G.spot(G.KLIFF, 13) == 13
    # the slot of the arrows is Kliff's
    assert (G.who_of(K.AMMO), G.slot_of(K.AMMO)) == (G.KLIFF, K.AMMO)


def test_who_is_there(folder):  # noqa: F811
    assert made(folder, []).wearers == (1,)
    doc = made(folder, [member(O, *AXE), member(D, *HER), member(77)],
               gear=[worn(Y.SWORD, 11, 0)])
    assert set(doc.wearers) == {1, D, O}
    assert on(doc, 1) == [(0, Y.SWORD)]
    assert on(doc, D) == [(0, Y.SWORD), (10, Y.RING)]
    # without the bare hands
    assert on(doc, O) == [(0, Y.SWORD), (1, Y.SWORD), (22, GREAT)]
    assert doc.wearing(G.spot(O, 22)).key == GREAT and not doc._ridden
    # one that can't be told apart isn't touched
    assert made(folder, [member(D, *HER), member(D, no=600)]).wearers == (1,)
    assert made(folder, [member(D, HER[0], Y.item(Y.RING, 62, 1, 0))]
                ).wearers == (1,)


def test_each_puts_on_and_takes_off(folder):  # noqa: F811
    doc = made(folder, [member(D, *HER), member(O, *AXE)], [
        Y.item(Y.SWORD, 21, 1, 0, 4), Y.item(Y.RING, 22, 1, 1)],
        [worn(Y.SWORD, 11, 0)])
    was = everything(doc)
    ring = doc.wear_slots("bag/1", D)
    assert ring == (G.spot(D, 11), G.spot(D, 10))
    doc.wear("bag/1", who=D)
    doc.wear("bag/0", G.spot(D, 0))
    assert doc.wearing(0).id == "worn/0"    # Kliff keeps his
    done = S.save(doc)[0]
    assert everything(done) == was
    assert on(done, D) == [(0, Y.SWORD), (10, Y.RING), (11, Y.RING)]
    assert done.wearing(G.spot(D, 0)).refine == 4
    assert on(done, 1) == [(0, Y.SWORD)] and len(on(done, O)) == 3
    assert [(it.key, it.refine) for it in done.bag] == [(Y.SWORD, 2)]
    # the list is in the order of the slots
    path = done._wearers[D]
    assert [x.int("_slotNo") for x in S._part_at(
        done._body, path[:-1]).list(path[-1])] == [0, 10, 11]


def test_the_last_piece_can_come_off(folder):  # noqa: F811
    doc = made(folder, [member(D, HER[0]), member(O, *AXE)])
    was = everything(doc)
    doc.take_off(doc.wearing(G.spot(D, 0)).id)
    done = S.save(doc)[0]
    assert everything(done) == was and on(done, D) == []
    assert done.wearers == (1, D, O)
    path = done._wearers[D]
    assert S._part_at(done._body, path[:-1]).raw(path[-1]) is None
    # and there is a list again once something is on
    done.wear("bag/0", who=D)
    last = S.save(done)[0]
    assert on(last, D) == [(0, Y.SWORD)] and everything(last) == was


def test_something_of_anothers_has_to_come_off_first(folder):  # noqa: F811
    doc = made(folder, [member(D, *HER), member(O)])
    card = doc.wearing(G.spot(D, 0)).id
    doc.take_off(card)
    assert doc.wear_slots(card, O) == ()
    assert "Damiane" in doc.why_not_wear(card, O)
    with pytest.raises(S.SaveProblem, match="Save first"):
        doc.wear(card, G.spot(O, 0))
    doc.wear(card, who=D)                   # that is as it was
    assert not doc.changes()
    doc.take_off(card)
    done = S.save(doc)[0]
    done.wear("bag/0", who=O)
    assert on(S.save(done)[0], O) == [(0, Y.SWORD)]


def test_what_fits_whom(folder):  # noqa: F811
    assert G.fit(CATALOG, GREAT, O).slots == (G.spot(O, 22),)
    assert not G.fit(CATALOG, GREAT).slots
    assert G.fit(CATALOG, Y.SWORD, O).slots == (G.spot(O, 0), G.spot(O, 1))
    assert G.fit(CATALOG, Y.SWORD, D).slots == (G.spot(D, 0),)
    # the cap is only made for her
    assert G.goes_in(CATALOG, Y.HELM, G.spot(D, 3))
    assert "Oongka" in G.fit(CATALOG, Y.HELM, O).why
    # his greataxe takes no slot of what is in his hands
    assert not G.takes_too(CATALOG, GREAT, G.spot(O, 22))
    assert G.takes_too(CATALOG, GREAT, G.spot(O, 0)) == {G.spot(O, 1)}


def test_bare_hands_are_each_ones_own(folder):  # noqa: F811
    doc = made(folder, [
        member(O, *AXE), member(D, *HER, Y.item(G.FISTS[D], 63, 1, 13))],
        [Y.item(HAMMER, 21, 1, 0), Y.item(HAMMER, 22, 1, 1)],
        waiting=[Y.item(G.FISTS[1], 13, 1, 0)])
    was = everything(doc)
    doc.wear("bag/0", who=O)
    doc.wear("bag/1", who=D)
    done = S.save(doc)[0]
    assert everything(done) == was
    waits = {w: at[0] == done._path[0] for w, at in done._fists.items()}
    # Kliff has nothing in both hands, so his come out
    assert waits == {1: False, D: True, O: True}
    done.take_off(done.wearing(G.spot(O, 13)).id)
    last = S.save(done)[0]
    assert everything(last) == was and not last._bare_hands()
    assert last._fists[O][0] != last._path[0]
    assert last._fists[D][0] == last._path[0]


def test_their_quick_slots_and_what_a_mod_left(folder, monkeypatch):  # noqa: F811
    has_dlc(monkeypatch, True)
    doc = made(folder, [member(D, *HER, Y.item(STRAY, 64, 1, 3), held=[
        quick(1000026, Y.RING, 61, _equipSlotNo=10)])])
    assert [it.key for it in doc.leftovers] == [STRAY]
    doc.remove(doc.leftovers[0].id)
    doc.take_off(doc.wearing(G.spot(D, 10)).id)
    done = S.save(doc)[0]
    assert STRAY not in everything(done).values()
    path = done._wearers[D]
    q, = S._part_at(done._body, path[:-1]).list(
        "_useItemReserveSlotSaveList")
    assert not q.has("_itemKey") and q.int("_equipSlotNo") == NO_SLOT


def test_a_set_takes_the_place_of_the_last_one(folder):  # noqa: F811
    def build(*pieces: V.Piece) -> V.Build:
        return V.Build("mine", "Me", 2026, 12, "https://x", pieces, (O,))
    doc = made(folder, [member(O, *AXE)], FULL, chest=STORE)
    one = build(V.Piece(G.GREATAXE, GREAT), V.Piece(V.TWO_HANDS, HAMMER))
    two = build(V.Piece(V.WEAPON, Y.SPIKED), V.Piece(V.SHIELD, Y.SWORD))
    seen = doc.look_at_build(one, O)
    assert [(o.piece.slot, o.state) for o in seen] == [
        (G.spot(O, 13), V.NEW), (G.spot(O, 22), V.WORN)]
    assert not doc.changes()
    assert not doc.load_build(one, who=O)
    assert doc.wearing(G.spot(O, 13)).refine == 10
    now = doc.changes_now()
    doc.look_at_build(two, O)
    assert doc.changes_now() == now         # looking changes nothing
    assert not doc.load_build(two, who=O)
    # what the first one brought is gone, what was worn is there
    assert not doc.wearing(G.spot(O, 13)) and len(doc._added) == 1
    assert not doc.worn_by(1)
    done = S.save(doc)[0]
    assert everything(doc).items() <= everything(done).items()
    assert on(done, O) == [(0, Y.SPIKED), (1, Y.SWORD), (22, GREAT)]


def test_a_second_set_after_another_change(folder):  # noqa: F811
    """With a full bag, what the first one brought goes to the storage."""
    doc = made(folder, [member(O)], FULL, chest=STORE)
    build = V.Build("mine", "Me", 2026, 12, "https://x",
                    (V.Piece(V.WEAPON, Y.SPIKED),), (O,))
    doc.load_build(build, who=O)
    doc.add_worn(Y.RING, None, G.spot(O, 10))
    other = V.Build("other", "Me", 2026, 12, "https://x",
                    (V.Piece(V.WEAPON, Y.SWORD),), (O,))
    assert not doc.load_build(other, who=O)
    assert [it.key for it in doc.storage] == [Y.HIDE, Y.SPIKED]
    done = S.save(doc)[0]
    assert on(done, O) == [(0, Y.SWORD), (10, Y.RING)]
    assert [it.key for it in done.storage] == [Y.HIDE, Y.SPIKED]


# ── the page ───────────────────────────────────────────────────────────


@pytest.fixture
def page(make, monkeypatch):  # noqa: F811
    has_dlc(monkeypatch, True)
    monkeypatch.setattr(look, "Catalog", Tables)

    def page(*party):
        monkeypatch.setattr(L, "_body", lambda _items: body(
            party, [Y.item(Y.HELM, 24, 1, 0), Y.item(Y.SHIELD, 25, 1, 1)],
            [worn(Y.SWORD, 11, 0)], chest=[]))
        return make(WIDE)
    return page


def test_whose_gear_is_shown_can_be_chosen(page):
    p = page(member(D, *HER))
    w = p._worn
    assert w._people.isHidden() is False
    assert [who for who, b in w.people.items() if not b.isHidden()] == [1, D]
    assert w.who == 1 and len(p._doc.worn) == 3
    w.people[D].click()
    spin()
    assert w.who == D
    assert {s.item.key for s in w.ring.slots if s.item} == {Y.SWORD, Y.RING}
    # no arrows of hers
    assert all(s.place.slot != K.AMMO for s in w.ring.slots)
    # an empty slot of hers: the bag shows what fits her
    helm = next(s for s in w.ring.slots if s.place.slot == G.spot(D, 3))
    helm.click()
    spin()
    rows = [e.title for e in p._entries()[SP.BAG]]
    assert p._for == G.spot(D, 3) and len(rows) == 1
    p._list.setCurrentIndex(p._list.entries.index(0))
    spin()
    p._wear.click()
    assert p._doc.wearing(G.spot(D, 3)).key == Y.HELM
    assert not p._doc.wearing(3)
    # and a change of Kliff's leads to him
    p._go_to("worn/0")
    spin()
    assert w.who == 1


def test_another_language_keeps_whose_slot_it_is(page):
    p = page(member(D, *HER))
    p._worn.people[D].click()
    spin()
    at = G.spot(D, 3)
    next(s for s in p._worn.ring.slots if s.place.slot == at).click()
    spin()
    p.retranslate_ui()
    spin()
    assert p._for == at and p._worn.who == D and p._worn.people[D].isChecked()
    p._list.setCurrentIndex(p._list.entries.index(0))
    spin()
    p._wear.click()
    assert p._doc.wearing(at).key == Y.HELM and not p._doc.wearing(3)
    p._worn.show_side(1)
    p.retranslate_ui()
    spin()
    assert p._worn.on_stats and p._worn.who == D


def test_what_does_not_fit_is_no_longer_chosen(page):
    p = page(member(D, *HER))
    for row in range(2):                    # the cap and the shield
        p._list.setCurrentIndex(p._list.entries.index(row))
        spin()
        at = p._at[SP.BAG]
        key = p._doc.item(SP._card_of(at)).key
        p._at[SP.STORAGE] = at
        p._look_for(G.spot(D, 3))
        fits = at if key == Y.HELM else None
        assert p._at[SP.BAG] == p._at[SP.STORAGE] == fits
        p._look_for(None)


def test_alone_there_is_nothing_to_choose(page):
    assert page()._worn._people.isHidden()


def test_his_greataxe_has_a_line_when_it_is_off(page):
    p = page(member(O, *AXE))
    p._worn.people[O].click()
    spin()
    axe = next(s for s in p._worn.ring.slots
               if s.place.slot == G.spot(O, 22))
    assert axe.listed and axe.item.key == GREAT
    p._doc.take_off(axe.item.id)
    p._after_edit()
    p._fill_list()
    spin()
    axe = next(s for s in p._worn.ring.slots
               if s.place.slot == G.spot(O, 22))
    assert axe.listed and axe.item is None
    p.grab()                                # it can be drawn


# ── real saves ─────────────────────────────────────────────────────────


def test_every_piece_of_their_sets_fits(cat):  # noqa: F811
    for b in V.BUILDS:
        for who in b.who:
            for p in b.pieces:
                assert G.goes_in(cat, p.key, G.spot(who, p.slot)), (b.id, p)


def test_what_they_wear_is_known(cat, slot):  # noqa: F811
    doc = S.open_save(slot, cat)
    for who in doc.wearers:
        for it in doc.worn_by(who):
            at = G.slot_of(it.worn_at)
            assert at in (21, 24) or it.worn_at in G.fit(
                cat, it.key, who).slots, (who, at, it.key)
        assert who in doc._fists
    assert not doc._bare_hands()


@pytest.mark.parametrize(("build", "who"), [
    (b, who) for b in V.BUILDS for who in b.who if who != G.KLIFF],
    ids=lambda x: x.id if isinstance(x, V.Build) else str(x))
def test_their_sets_in_a_real_save(cat, slot, build, who):  # noqa: F811
    doc = S.open_save(slot, cat)
    if who not in doc.wearers:
        pytest.skip("not with Kliff yet")
    told = {o.piece.key for o in doc.look_at_build(build, who)
            if o.state == V.NOT}
    left = doc.load_build(build, who=who)
    assert {o.piece.key for o in left} == told, [o.why for o in left]
    if not doc.changes():
        return
    others = {w: on(doc, w) for w in doc.wearers}
    done = S.save(doc)[0]
    assert everything(doc).items() <= everything(done).items()
    assert {w: on(done, w) for w in done.wearers} == others
    assert not done._bare_hands()
    for p in build.pieces:                  # two earrings may be swapped
        assert p.key in told or any(
            it.key == p.key and not Counter(p.gear) - Counter(it.sockets)
            for it in done.worn_by(who)), p


def test_they_can_bare_all_in_a_real_save(cat, slot):  # noqa: F811
    doc = S.open_save(slot, cat)
    for who in doc.wearers[1:]:
        for it in doc.worn_by(who):
            if not doc.why_not_take_off(it.id):
                doc.take_off(it.id)
    if not doc.changes():
        pytest.skip("nobody is with Kliff yet")
    done = S.save(doc)[0]
    assert everything(done) == everything(doc)
    assert not done._bare_hands()
