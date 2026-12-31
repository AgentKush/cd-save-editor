"""Taking things out of a save, and putting gear on and taking it off. On
made-up saves, and on real ones with the game's own tables (skipped without
``CDSE_TEST_SAVES`` and ``CDSE_GAME_DIR``; see ``test_save_editor_real``).
"""
from __future__ import annotations

import pytest

from cdse.engine import item_origins as O
from cdse.engine import save_editor as S
from cdse.engine import save_file as F
from cdse.engine import save_gear as G
from cdse.engine import save_items as I
from cdse.engine import save_journal as N
from cdse.engine import save_look as K
from tests import save_editor_synthetic as Y
from tests.test_save_editor_real import cat, slot  # noqa: F401 - fixtures

pytestmark = pytest.mark.save_editor
CATALOG = Y.FakeCatalog()
#: an item that no table has: a mod's
STRAY = 77_000_001
NO_SLOT = 0xFFFF


@pytest.fixture
def folder(tmp_path, monkeypatch):
    monkeypatch.setattr(S, "backups_folder", lambda: tmp_path / "backups")
    monkeypatch.setattr(S, "game_running", lambda: False)
    return tmp_path / "save" / "slot0"


def has_dlc(monkeypatch, yes: bool) -> None:
    """Whether the DLC's tables can be read; the made-up saves have it."""
    monkeypatch.setattr(S.dlc_gate, "access", lambda *_a, **_k:
                        S.dlc_gate.DlcAccess(1, "DLC", "", yes))


def worn(key: int, no: int, at: int, **more) -> tuple[str, dict]:
    return "EquipSlotElementSaveData", {"_item": Y.item(key, no, 1, at,
                                                        **more)}


def quick(at: int, key: int, no: int, **more) -> tuple[str, dict]:
    return G.QUICK, {"_useItemReserveSlotKey": at, "_reserveItemNo": no,
                     "_itemKey": key, "_reserveItem": Y.item(key, no),
                     **more}


def made(folder, bag=(), gear=(), held=(), key=(), chest=None, goods=(),
         catalog=CATALOG, waiting=()) -> S.OpenSave:
    def place(n: int, things) -> tuple[str, dict]:
        return "InventoryElementSaveData", {"_inventoryKey": n,
                                            "_itemList": list(things)}
    body = Y.body([
        ("EquipmentSaveData", {"_list": list(gear),
                               "_useItemSaveList": list(held)}),
        ("InventorySaveData", {"_platformUniqueId": 1, "_inventorylist": [
            place(5, key), place(4, goods),
            *([place(G.WAITING, waiting)] if waiting else []),
            *([Y.chest(chest)] if chest is not None else []),
            ("InventoryElementSaveData", {
                "_inventoryKey": 2, "_varyExpandSlotCount": 0,
                "_itemList": list(bag)})]}),
        ("StoreSaveData", {"_flags": b"\1\0\2\0"}), Y.camp(lv0=1)])
    Y.write_slot(folder, save=body)
    return S.open_save(S.Slot("Slot 0", folder), catalog)


def state(doc: S.OpenSave) -> tuple:
    """(item, slot) of all that is there."""
    return ([(it.key, doc.slot_of(it.id)) for it in doc.bag],
            [(it.key, it.worn_at) for it in doc.worn])


def by_slot(doc: S.OpenSave) -> tuple:
    """The same with what is worn in the order of its slots."""
    bag, gear = state(doc)
    return bag, sorted(gear, key=lambda x: x[1])


def stored(doc: S.OpenSave) -> list[F.Obj]:
    return [x for b in doc._body.blocks if b.type.name in (
        "InventorySaveData", "EquipmentSaveData") for x in S._items(S._own(b))]


def but_its_slot(x: F.Obj) -> list:
    return [v for f, v in zip(x.type.fields, x.values, strict=True)
            if f.name != "_slotNo"]


def by_number(doc: S.OpenSave) -> dict[int, F.Obj]:
    return {x.int("_itemNo"): x for x in stored(doc)}


BAG = [Y.item(Y.SWORD, 21, 1, 0, 3), Y.item(Y.RING, 22, 1, 1),
       Y.item(Y.OATS, 23, 40, 2), Y.item(Y.HELM, 24, 1, 3),
       Y.item(Y.SHIELD, 25, 1, 4), Y.item(Y.DAGGER, 26, 1, 5)]
GEAR = [worn(Y.SWORD, 11, 0, _enchantLevel=2), worn(Y.RING, 12, 10)]


# ── taking out ─────────────────────────────────────────────────────────


def test_anything_can_be_taken_out(folder):
    doc = made(folder, BAG, GEAR, key=[
        Y.item(Y.QUEST, 31, 1, 2), Y.item(STRAY, 32, 1, 0)],
        goods=[Y.item(Y.SPOON, 33, 1, 0)], chest=[Y.item(Y.HIDE, 34, 9, 6)])
    gone = [doc.bag[2].id, doc.worn[1].id, doc.key_items[0].id,
            doc.special[0].id, doc.storage[0].id]
    numbers = {23, 12, 32, 33, 34}
    before = {n: x.values for n, x in by_number(doc).items()}
    for card in gone:
        assert not doc.why_not_remove(card)
        doc.remove(card)
        assert doc.item(card) is None and doc.why_not_remove(card)
        with pytest.raises(S.SaveProblem):
            doc.remove(card)
    assert [c.text for c in doc.changes()] == [
        "Oats: 40 deleted", "Old Ring: deleted", f"Item {STRAY}: deleted",
        "Silver Spoon: deleted", "Long Hair Hide: 9 deleted"]
    assert doc.bag_used == 5 and not doc.storage_used
    done, backup = S.save(doc)
    after = by_number(done)
    assert after.keys() == before.keys() - numbers
    assert all(x.values == before[n] for n, x in after.items())
    assert (backup.folder / S.SAVE).read_bytes() == doc._raw


def test_what_a_mod_left_is_found_and_goes_from_everywhere(
        folder, monkeypatch):
    has_dlc(monkeypatch, True)
    things = [Y.item(STRAY, 41, 1, 7), *BAG]
    doc = made(folder, things, [*GEAR, worn(STRAY, 42, 3)],
               [quick(5, STRAY, 41)], chest=[Y.item(STRAY + 1, 43, 2, 0)],
               key=[Y.item(STRAY, 44, 1, 0), Y.item(Y.QUEST, 45, 1, 1)])
    left = doc.leftovers
    assert [it.key for it in left] == [STRAY, STRAY, STRAY + 1, STRAY]
    for it in left:
        doc.remove(it.id)
    assert not doc.leftovers
    done = S.save(doc)[0]
    assert not {STRAY, STRAY + 1} & {
        x.int("_itemKey") for b in done._body.blocks for x in b.walk()}


def test_without_the_dlc_its_things_are_no_leftovers(folder, monkeypatch):
    doc = made(folder, [Y.item(STRAY, 41), Y.item(Y.DLC, 42, 1, 1)])
    has_dlc(monkeypatch, True)
    assert [it.key for it in doc.leftovers] == [STRAY]
    has_dlc(monkeypatch, False)
    assert doc.leftovers == ()          # they may be the DLC's
    doc.remove("bag/0")                 # but it can go
    assert [it.key for it in S.save(doc)[0].bag] == [Y.DLC]
    assert made(folder, [Y.item(STRAY, 41)], catalog=None).leftovers == ()


def test_a_quick_slot_is_emptied_with_what_it_held(folder):
    doc = made(folder, BAG, GEAR, [
        quick(1000028, Y.OATS, 23, _inventoryType=2, _inventorySlotNo=2,
              _equipSlotNo=NO_SLOT),
        quick(1000000, Y.OATS, 23, _inventoryType=2, _inventorySlotNo=2,
              _equipSlotNo=NO_SLOT),
        quick(1000026, Y.RING, 12, _inventorySlotNo=NO_SLOT,
              _equipSlotNo=10)])
    doc.remove(doc.bag[2].id)
    done = S.save(doc)[0]
    food, arrows, ring = done._body.block("EquipmentSaveData").list(
        "_useItemSaveList")
    for q in (food, arrows):
        x = q.raw("_reserveItem")
        assert not q.has("_reserveItemNo") and not q.has("_itemKey")
        assert q.int("_equipSlotNo") == NO_SLOT
        assert {f.name: x.int(f.name) for f, v in zip(
            x.type.fields, x.values, strict=True) if v is not None} == {
            "_saveVersion": 1, "_itemNo": (1 << 64) - 1,
            "_chargedUseableCount": 0}
    assert (food.has("_inventoryType"), food.int("_inventorySlotNo")) == (
        False, NO_SLOT)
    assert (arrows.int("_inventoryType"), arrows.has("_inventorySlotNo")) \
        == (2, False)
    assert ring.int("_reserveItemNo") == 12


def test_taking_out_can_be_taken_back(folder):
    doc = made(folder, BAG, GEAR)
    sword, ring = doc.bag[0].id, doc.worn[1].id
    was = state(doc)
    doc.set(sword, S.REFINE, 7)
    doc.remove(sword)
    doc.remove(ring)
    assert [c.id for c in doc.changes()] == [
        f"{sword}|{S.REMOVED}", f"{ring}|{S.REMOVED}"]
    I.offers(CATALOG)
    new = doc.add(Y.BRICK)
    assert doc.slot_of(new) == 0            # its slot was free
    doc.undo(f"{sword}|{S.REMOVED}")
    assert doc.slot_of(sword) == 0 and doc.slot_of(new) == 6
    assert doc.item(sword).refine == 3
    doc.undo(f"{ring}|{S.REMOVED}")
    doc.remove(new)                         # that was never there
    assert state(doc) == was and not doc.changes()


def test_no_key_item_goes_together_with_the_quests(folder):
    doc = made(folder, BAG, key=[Y.item(Y.QUEST, 31, 1, 2)])
    card = doc.key_items[0].id
    doc.remove(card)
    doc._edits[f"{N.CARD}5", N.ON] = 1
    with pytest.raises(S.SaveProblem, match="Replenishing Arrows"):
        S.save(doc)
    doc._gone.clear()
    with pytest.raises(S.SaveProblem, match="quests"):
        doc.remove(card)
    assert not doc.why_not_remove(doc.bag[0].id)


# ── worn gear ──────────────────────────────────────────────────────────


def test_putting_on_swaps_with_what_is_worn(folder):
    doc = made(folder, BAG, GEAR)
    mine, old = doc.bag[0].id, doc.worn[0].id
    before = by_number(doc)
    assert doc.wear_slots(mine) == (0,)     # not in the shield's
    doc.set(mine, S.REFINE, 5)
    doc.wear(mine)
    assert doc.item(mine).worn_at == 0 and doc.item(mine).worn
    assert not doc.item(old).worn and doc.slot_of(old) == 0
    assert doc.in_slot(0) == old and doc.place_of(mine) == (0, S.WORN)
    text = {c.text: c.follows for c in doc.changes()}
    assert text["Sydmon Sword: put on"] is False
    assert text["Sydmon Sword: taken off"] is True
    assert doc.bag_used == 6
    done = S.save(doc)[0]
    after = by_number(done)
    assert after.keys() == before.keys()
    for no, x in after.items():
        if no != 21:
            assert but_its_slot(x) == but_its_slot(before[no])
    assert after[21].int("_enchantLevel") == 5
    assert [(x.raw("_item").int("_itemNo"), x.raw("_item").int("_slotNo"))
            for x in done._body.block("EquipmentSaveData").list("_list")] \
        == [(21, 0), (12, 10)]
    assert done.bag[0].refine == 2 and done.worn[0].refine == 5


def test_a_free_slot_goes_first_and_another_can_be_chosen(folder):
    doc = made(folder, BAG, GEAR)
    ring = doc.bag[1].id
    assert doc.wear_slots(ring) == (11, 10)
    doc.wear(ring, 10)
    assert [it.worn_at for it in doc.worn] == [0, 10]
    doc.wear(ring, 11)                      # it moves, and the old one
    assert sorted(it.worn_at for it in doc.worn) == [0, 10, 11]     # is back
    assert len(doc.changes()) == 1
    done = S.save(doc)[0]
    assert [(it.key, it.worn_at) for it in done.worn] == [
        (Y.SWORD, 0), (Y.RING, 10), (Y.RING, 11)]
    with pytest.raises(S.SaveProblem):
        made(folder, BAG, GEAR).wear("bag/1", 3)


def test_taking_off_goes_to_the_first_free_slot(folder):
    doc = made(folder, BAG, GEAR)
    sword = doc.worn[0].id
    was = state(doc)
    doc.take_off(sword)
    assert doc.slot_of(sword) == 6 and doc.item(sword).settings
    mine = doc.bag[0].id
    doc.wear(mine)                          # into the empty slot
    assert doc.slot_of(sword) == 6
    doc.undo(f"{sword}|{S.TAKEN_OFF}")      # it can't be with the other
    assert state(doc) == was and not doc.changes()
    doc.take_off(sword)
    assert [it.id for it in S.save(doc)[0].worn] == ["worn/0"]


def test_what_was_taken_off_can_be_put_on_again(folder):
    doc = made(folder, BAG, GEAR)
    was = state(doc)
    doc.wear(doc.bag[0].id)
    old = next(it.id for it in doc.bag if it.id.startswith("worn/"))
    assert doc.wear_slots(old) == (0,)
    doc.wear(old)
    assert state(doc) == was and not doc.changes()


def test_what_took_the_slot_makes_way(folder):
    doc = made(folder, BAG, GEAR[1:])
    sword = doc.bag[0].id
    doc.wear(sword)
    new = doc.add(Y.BRICK)
    doc.take_off(doc.worn[0].id)
    assert (doc.slot_of(new), doc.slot_of("worn/0")) == (0, 6)
    doc.undo(f"{sword}|{S.PUT_ON}")
    assert (doc.slot_of(sword), doc.slot_of(new)) == (0, 7)
    S.save(doc)


def test_nothing_changes_when_there_is_no_way(folder):
    full = [Y.item(Y.GEM, 100 + i, 1, i) for i in range(1, 50)]
    doc = made(folder, [BAG[0], *full], GEAR[1:])
    with pytest.raises(S.SaveProblem):
        doc.take_off("worn/0")
    doc.wear("bag/0")
    doc.take_off("worn/0")                  # there is a slot now
    was = doc.changes_now()
    with pytest.raises(S.SaveProblem, match="Old Ring"):
        doc.undo(f"bag/0|{S.PUT_ON}")
    assert doc.changes_now() == was


@pytest.mark.parametrize(("key", "why"), [
    (Y.HELM, "size"), (Y.OATS, "no slot"), (Y.DAGGER, "more than one"),
    (STRAY, "item list"), (Y.DLC, "isn't installed")])
def test_what_cannot_be_put_on(folder, key, why):
    doc = made(folder, [Y.item(key, 21)])
    assert why in doc.why_not_wear("bag/0")
    assert doc.wear_slots("bag/0") == ()
    with pytest.raises(S.SaveProblem):
        doc.wear("bag/0")


def test_what_cannot_be_put_on_because_of_the_save(folder):
    doc = made(folder, [Y.item(Y.SWORD, 21), Y.item(Y.SWORD, 21, 1, 1),
                        Y.item(Y.SHIELD, 22, 1, 2)],
               [worn(Y.DAGGER, 23, 0)], chest=[Y.item(Y.RING, 24)])
    assert "apart" in doc.why_not_wear("bag/0")
    assert "Worn Dagger" in doc.why_not_wear("bag/2")
    assert not doc.why_not_wear("store/0") and doc.why_not_wear("worn/0")
    new = doc.add(Y.BRICK)
    assert "no slot" in doc.why_not_wear(new)
    doc.take_off("worn/0")
    assert not doc.why_not_wear("bag/2")
    # what isn't known stays on, but can be taken out
    doc = made(folder, BAG, [worn(STRAY, 11, 0), GEAR[1]])
    assert "item list" in doc.why_not_take_off("worn/0")
    assert f"Item {STRAY}" in doc.why_not_wear("bag/0")
    doc.remove("worn/0")
    doc.wear("bag/0")
    doc.undo(f"worn/0|{S.REMOVED}")
    assert [it.id for it in doc.worn] == ["worn/0", "worn/1"]


def test_something_new_can_be_put_on(folder):
    doc = made(folder, BAG, GEAR)
    new = doc.add(Y.SWORD, 5)
    at = doc.slot_of(new)
    doc.wear(new)
    it = doc.wearing(0)
    assert (it.id, it.refine, it.worn, it.new) == (new, 5, True, False)
    assert new not in [b.id for b in doc.bag]
    # what was worn has its slot in the bag, and it can still be changed
    assert doc.place_of("worn/0") == (at, S.BAG)
    doc.set(new, S.REFINE, 7)
    assert doc.why_not_move(new)
    done = S.save(doc)[0]
    assert by_slot(done) == by_slot(doc)
    x = by_number(done)[doc._added[new].number]
    assert x.int("_enchantLevel") == 7 and x.int("_slotNo") == 0
    assert x.raw("_isNewMark") is None
    assert done.wearing(0).key == Y.SWORD


def test_something_new_comes_off_and_goes(folder):
    doc = made(folder, BAG, GEAR)
    new = doc.add(Y.RING)
    free = doc.wear_slots(new)[0]
    assert doc.wearing(free) is None        # an empty one goes first
    doc.wear(new, 10)
    doc.wear(new, free)                     # from the one to the other
    assert doc.wearing(10).id == "worn/1" and doc.wearing(free).id == new
    doc.take_off(new)
    assert new in [it.id for it in doc.bag] and doc.wearing(free) is None
    doc.wear(new, 10)
    doc.undo(f"{new}|{S.ADDED}")
    assert doc.wearing(10).id == "worn/1" and not doc.changes()


def test_something_new_gets_another_slot_when_its_own_is_taken(folder):
    doc = made(folder, BAG, GEAR)
    doc.remove("bag/0")
    new = doc.add(Y.RING)
    assert doc.slot_of(new) == 0            # that of what was removed
    doc.wear(new, doc.wear_slots(new)[0])
    doc.undo(f"bag/0|{S.REMOVED}")
    doc.take_off(new)
    slots = [doc.slot_of(it.id) for it in doc.bag]
    assert len(set(slots)) == len(slots) and doc.slot_of("bag/0") == 0
    assert by_slot(S.save(doc)[0]) == by_slot(doc)


def test_something_new_is_worn_with_a_full_bag(folder):
    doc = made(folder, FULL, GEAR, chest=STORE)
    with pytest.raises(S.SaveProblem, match="full"):
        doc.add(Y.RING)
    assert doc.no_room() and not doc.no_room(S.WORN)
    assert doc.read_offers()[Y.RING] and not doc.read_offers(S.WORN)[Y.RING]
    new = doc.add_worn(Y.RING, 1, 11)
    # what is worn already has no room in the bag
    other = doc.add_worn(Y.SWORD, None, 0)
    assert doc.wearing(11).id == new and doc.wearing(0).id == other
    assert doc.place_of("worn/0") == (1, S.STORAGE)
    was = doc.changes_now()
    doc.take_off(new)                       # it goes there too
    assert doc.place_of(new) == (2, S.STORAGE)
    doc.bring_back(was)
    assert by_slot(S.save(doc)[0]) == by_slot(doc)
    doc.remove("bag/2")
    doc.take_off(new)
    assert doc.slot_of(new) == 2
    was = doc.changes_now()
    for bad in ((Y.RING, None, 0), (Y.OATS, None, 0), (Y.HELM, None, 3)):
        with pytest.raises(S.SaveProblem):
            doc.add_worn(*bad)
    assert doc.changes_now() == was


def test_the_refine_level_of_worn_gear_can_be_changed(folder):
    held = [quick(5, Y.RING, 12)]
    doc = made(folder, BAG, GEAR, held)
    assert doc.item("worn/0").refine == 2 and not doc.item("worn/0").note
    assert not doc.item("worn/1").settings      # it is in a quick slot
    doc.set("worn/0", S.REFINE, 6)
    assert [c.text for c in doc.changes()] == [
        "Sydmon Sword: refine level 2 → 6"]
    done = S.save(doc)[0]
    assert done.item("worn/0").refine == 6 and state(done) == state(doc)
    was, now = by_number(doc), by_number(done)
    assert {n for n in was if was[n].values != now[n].values} == {11}
    # and it goes along to the bag
    done.set("worn/0", S.REFINE, 0)
    done.take_off("worn/0")
    last = S.save(done)[0]
    assert not last.wearing(0) and by_number(last)[11].raw(
        "_enchantLevel") is None


def test_what_is_in_the_storage_can_be_put_on(folder):
    doc = made(folder, BAG, GEAR, chest=[Y.item(Y.SWORD, 34, 1, 6, 9),
                                         Y.item(Y.HIDE, 35, 9, 7)])
    doc.wear("store/0")
    assert doc.wearing(0).id == "store/0" and not doc.wearing(0).stored
    assert [it.id for it in doc.storage] == ["store/1"]
    assert doc.place_of("worn/0")[1] == S.BAG
    done = S.save(doc)[0]
    assert by_slot(done) == by_slot(doc)
    assert [it.key for it in done.storage] == [Y.HIDE]
    was, now = by_number(doc), by_number(done)
    assert was.keys() == now.keys()
    assert but_its_slot(was[34]) == but_its_slot(now[34])
    doc = made(folder / "2", BAG, GEAR, chest=[Y.item(Y.SWORD, 34, 1, 6, 9)])
    doc.wear("store/0")
    doc.take_off("store/0")
    assert not doc.changes() and doc.slot_of("store/0") == 6


def test_what_is_put_on_can_be_taken_out(folder):
    doc = made(folder, BAG, GEAR)
    doc.wear("bag/0")
    doc.remove("bag/0")                     # the old one is worn again
    assert [it.id for it in doc.worn] == ["worn/0", "worn/1"]
    doc.undo(f"bag/0|{S.REMOVED}")
    doc.wear("bag/0")
    doc.remove("worn/0")
    done = S.save(doc)[0]
    assert (sorted(by_number(done))) == [12, 21, 22, 23, 24, 25, 26]


def test_all_of_it_comes_back(folder):
    doc = made(folder, BAG, GEAR)
    doc.wear("bag/0")
    doc.take_off("worn/1")
    doc.remove("bag/2")
    was, texts = state(doc), [c.text for c in doc.changes()]
    twin = doc.twin()
    assert state(twin) == was
    before = doc.discard()
    assert not doc.changes() and len(doc.bag) == 6
    doc.bring_back(before)
    assert state(doc) == was and [c.text for c in doc.changes()] == texts


def test_the_bag_keeps_what_was_taken_off(folder):
    doc = made(folder, BAG, GEAR)
    doc.set_bag_size(60)
    full = {n for n in range(50)}
    doc._taken |= full
    doc.take_off("worn/0")
    assert doc.slot_of("worn/0") == 50
    with pytest.raises(S.SaveProblem, match="Sydmon Sword"):
        doc.set_bag_size(doc.bag_size)


def test_a_list_out_of_order_gets_the_new_one_at_its_end(folder):
    doc = made(folder, [Y.item(Y.SHIELD, 25, 1, 4)],
               [worn(Y.RING, 12, 10), worn(Y.SWORD, 11, 0)])
    doc.wear("bag/0")
    assert [it.worn_at for it in S.save(doc)[0].worn] == [10, 0, 1]
    doc = made(folder, [Y.item(Y.SHIELD, 25, 1, 4)], GEAR)
    doc.wear("bag/0")
    assert [it.worn_at for it in S.save(doc)[0].worn] == [0, 1, 10]


def test_the_stack_of_arrows_and_the_storage_do_not_come_back(folder):
    doc = made(folder, BAG, chest=[Y.item(Y.HIDE, 34, 9, 0)])
    doc.remove("store/0")
    doc.move("bag/3")
    assert doc.slot_of("bag/3") == 0
    doc.undo(f"store/0|{S.REMOVED}")        # the other one makes way
    assert (doc.slot_of("store/0"), doc.slot_of("bag/3")) == (0, 1)
    S.save(doc)


# ── gear among the special goods and the key items ─────────────────────


@pytest.fixture
def story(monkeypatch):
    """Gear of the story, which the game keeps among the key items."""
    monkeypatch.setitem(Y.FakeCatalog.records, STORY, Y._record(
        "Sword of the Wolf", stack=1, bag=5, gear=Y.BLADE, tribes=(Y.HIS,),
        levels=11, group=5))
    monkeypatch.setitem(Y.FakeCatalog.records, GIFT, Y._record(
        "Balgran Shield", stack=1, bag=4, gear=Y.GUARD))
    monkeypatch.setitem(Y.FakeCatalog.records, MITT, Y._record(
        "Ordinary Gloves", stack=1, bag=14, gear=Y.HAT))
    return Y.FakeCatalog()


STORY, GIFT, MITT = 9101, 9102, 9103


def test_story_gear_goes_to_the_key_items_and_back(folder, story):
    keys = [Y.item(Y.QUEST, 31, 1, 0), Y.item(Y.QUEST, 32, 1, 2)]
    doc = made(folder, BAG, [worn(STORY, 11, 0), worn(MITT, 12, 3)],
               key=keys, goods=[Y.item(GIFT, 33, 1, 0)], catalog=story)
    assert "bag" in doc.why_not_take_off("worn/1")
    mine = doc.bag[0].id
    doc.wear(mine)
    assert [(it.id, doc.slot_of(it.id)) for it in doc.key_items] == [
        ("key/0", 0), ("worn/0", 1), ("key/1", 2)]
    assert doc.item("worn/0").only_shown and doc.bag_used == len(BAG) - 1
    doc.wear("special/0")
    assert not doc.special and doc.wearing(1).id == "special/0"
    assert not doc.wearing(1).only_shown
    done = S.save(doc)[0]
    assert [(it.key, it.worn_at) for it in done.worn] == [
        (Y.SWORD, 0), (GIFT, 1), (MITT, 3)]
    assert [it.key for it in done.key_items] == [Y.QUEST, STORY, Y.QUEST]
    assert not done.special and len(done.bag) == len(BAG) - 1
    # and the other way round
    done.wear("key/1")
    done.take_off("worn/1")
    assert done.place_of("worn/0") == (0, 2)
    assert done.place_of("worn/1") == (0, K.SPECIAL_GOODS)
    assert done.in_slot(0, K.SPECIAL_GOODS) == "worn/1"
    again = S.save(done)[0]
    assert [it.key for it in again.key_items] == [Y.QUEST, Y.QUEST]
    assert by_number(again).keys() == by_number(doc).keys()
    assert [it.key for it in again.special] == [GIFT]


def test_story_gear_is_added(folder, story, monkeypatch):
    monkeypatch.setattr(O, "read", lambda *_a: O.Origins())
    offer = I.offers(story).items[STORY]
    assert offer.place == I.QUEST_BAG and "story" in offer.origin
    assert GIFT not in I.offers(story).items    # came with an edition
    doc = made(folder, BAG, [worn(Y.SWORD, 11, 0)], chest=[], key=[
        Y.item(Y.QUEST, 31, 1, 0), Y.item(Y.QUEST, 32, 1, 2)], catalog=story)
    assert doc.read_offers()[STORY] == ""
    with pytest.raises(S.SaveProblem):      # the game keeps it elsewhere
        doc.add(STORY, place=S.STORAGE)
    bag = doc.bag
    one = doc.add(STORY, 4)
    two = doc.add_worn(STORY, 6, 0)
    assert doc.bag[-1].id == "worn/0" and len(doc.bag) == len(bag) + 1
    assert [(it.key, doc.slot_of(it.id)) for it in doc.key_items] == [
        (Y.QUEST, 0), (STORY, 1), (Y.QUEST, 2)]
    assert "storage" in doc.why_not_move(one).lower()
    assert "take it back" not in doc.why_not_move(one).lower()
    assert doc.item(one).only_shown and not doc.item(two).only_shown
    doc.take_off(two)                       # and it goes there from there
    assert doc.slot_of(two) == 3 and len(doc.key_items) == 4
    doc.wear(one)
    done = S.save(doc)[0]
    assert [(it.key, it.refine) for it in done.worn] == [(STORY, 4)]
    assert [(it.key, it.refine) for it in done.key_items] == [
        (Y.QUEST, 0), (Y.QUEST, 0), (STORY, 6)]
    doc = S.open_save(done.slot, story)
    card = doc.add(STORY)
    doc.undo(f"{card}|{S.ADDED}")
    assert not doc.changes() and len(doc.key_items) == 3


def test_new_story_gear_and_the_quests(folder, story, monkeypatch):
    """The Journal counts the key items, so one at a time. What is put on at
    once never gets there."""
    monkeypatch.setattr(O, "read", lambda *_a: O.Origins())
    doc = made(folder, BAG, [worn(Y.SWORD, 11, 0)], chest=[], key=[
        Y.item(Y.QUEST, 31, 1, 0)], catalog=story)
    quest = f"{N.OPEN}5", N.ON
    card = doc.add(STORY)
    doc._edits[quest] = 1                   # after it
    with pytest.raises(S.SaveProblem, match=r"Sword of the Wolf.*added"):
        S.save(doc)
    assert not doc.why_not_wear(card)
    doc.discard()
    doc._edits[quest] = 1                   # and before it
    assert "Sword of the Wolf" in doc.read_offers()[STORY]
    with pytest.raises(S.SaveProblem, match="Sword of the Wolf"):
        doc.add(STORY)
    assert doc.read_offers(S.WORN)[STORY] == ""
    card = doc.add_worn(STORY, 6, 0)
    assert doc.item(card).worn
    assert not doc._why_with_quests(card)
    doc.take_off(card)
    assert doc._why_with_quests(card)


def test_nothing_is_left_of_what_went_wrong(folder, story, monkeypatch):
    monkeypatch.setattr(O, "read", lambda *_a: O.Origins())
    doc = made(folder, BAG, [worn(Y.SWORD, 11, 0)], chest=[], key=[],
               catalog=story)

    def broken(*_a, **_k):
        raise AttributeError
    monkeypatch.setattr(doc, "why_not_wear", broken)
    with pytest.raises(AttributeError):
        doc.add_worn(STORY, 6, 0)
    assert not doc.changes() and not doc._added


def test_what_contribution_gives_is_added(folder, monkeypatch):
    monkeypatch.setattr(O, "read", lambda *_a: O.Origins())
    doc = made(folder, [], catalog=Y.FakeCatalog())
    assert "contribution" in doc.plan(Y.HONOR).note
    doc.add(Y.HONOR)
    assert [it.key for it in S.save(doc)[0].bag] == [Y.HONOR]


def test_story_gear_does_not_move_with_the_quests(folder, story):
    doc = made(folder, BAG, [worn(STORY, 11, 0)], key=[
        Y.item(Y.QUEST, 31, 1, 0)], goods=[Y.item(GIFT, 33)], catalog=story)
    doc._edits[f"{N.KNOW}5", N.ON] = 1      # that has nothing to do with it
    assert not doc.why_not_take_off("worn/0")
    doc._edits[f"{N.OPEN}5", N.ON] = 1
    assert "quests" in doc.why_not_take_off("worn/0")
    assert "Sword of the Wolf" in doc.why_not_wear("bag/0")
    assert not doc.why_not_wear("special/0")
    assert not doc.why_not_remove("worn/0")


def test_what_is_asked_first(folder, story):
    doc = made(folder, [Y.item(Y.OATS, 21), Y.item(Y.PEARL_HAT, 22, 1, 1),
                        Y.item(STRAY, 23, 1, 2)],
               [worn(STORY, 11, 0)], key=[Y.item(Y.QUEST, 31)], catalog=story)
    assert [doc.asks_first(c) for c in (
        "bag/0", "bag/1", "bag/2", "worn/0", "key/0")] == [
        False, True, False, True, True]


# ── what a review found ────────────────────────────────────────────────


def test_two_pieces_never_share_a_slot(folder):
    """What comes back takes the other hand too: what was put on there goes
    back to the bag."""
    def doc():
        return made(folder, BAG, [worn(Y.DAGGER, 11, 0)])
    for back in (lambda d: d.undo(f"worn/0|{S.TAKEN_OFF}"),
                 lambda d: d.wear("worn/0")):
        d = doc()
        d.take_off("worn/0")
        d.wear("bag/4")
        back(d)
        assert not d.changes() and [it.id for it in d.worn] == ["worn/0"]
    d = doc()
    d.remove("worn/0")
    d.wear("bag/4")
    d.undo(f"worn/0|{S.REMOVED}")
    assert not d.changes() and [it.id for it in d.worn] == ["worn/0"]
    for back in (lambda d: d.undo(f"bag/0|{S.PUT_ON}"),
                 lambda d: d.take_off("bag/0"),
                 lambda d: d.remove("bag/0")):
        d = doc()
        d.wear("bag/0")
        d.wear("bag/4")
        assert len(d.worn) == 2
        back(d)
        assert [it.id for it in d.worn] == ["worn/0"]
        assert "bag/4" in {it.id for it in d.bag}
        assert not d._on and not d._off


def test_a_stack_does_not_come_back_beside_another(folder):
    I.offers(CATALOG)
    doc = made(folder, BAG, [], [quick(5, Y.OATS, 23)])
    doc.remove("bag/2")
    new = doc.add(Y.OATS, 7)                # its quick slot is emptied
    with pytest.raises(S.SaveProblem, match="Oats"):
        doc.undo(f"bag/2|{S.REMOVED}")
    doc.undo(f"{new}|{S.ADDED}")
    doc.undo(f"bag/2|{S.REMOVED}")
    assert not doc.changes()
    with pytest.raises(S.SaveProblem, match="stack"):
        made(folder, [], [], [quick(5, Y.OATS, 23)]).add(Y.OATS, 7)


def test_a_moved_stack_does_not_come_back_beside_another(folder):
    doc = made(folder, [Y.item(Y.OATS, 23, 40, 2)],
               chest=[Y.item(Y.HIDE, 34, 9, 6)])
    doc.move("bag/0")
    new = doc.add(Y.OATS, 7)
    with pytest.raises(S.SaveProblem, match="Oats"):
        doc.undo(f"bag/0|{S.MOVED}")
    doc.undo(f"{new}|{S.ADDED}")
    doc.undo(f"bag/0|{S.MOVED}")
    assert not doc.changes()


def test_the_slot_of_what_comes_back_is_free_for_the_other(folder):
    fill = [Y.item(STRAY, 100 + i, 1, i) for i in range(1, 49)]
    doc = made(folder, [Y.item(Y.SWORD, 21, 1, 0), *fill],
               [worn(Y.SWORD, 11, 0), worn(Y.SHIELD, 12, 1)])
    doc.take_off("worn/0")                  # to the last free slot
    doc.wear("bag/0")
    doc.take_off("worn/1")                  # to the slot of that
    assert doc.bag_used == doc.bag_size
    doc.undo(f"worn/0|{S.TAKEN_OFF}")
    assert doc.wearing(0).id == "worn/0"
    assert sorted(doc.slot_of(it.id) for it in doc.bag) == list(range(50))


def test_nothing_is_removed_without_the_items_of_the_game(folder):
    doc = made(folder, BAG, GEAR, key=[Y.item(Y.QUEST, 31)], catalog=None)
    for card in ("bag/0", "worn/0", "key/0"):
        assert "game folder" in doc.why_not_remove(card)
        with pytest.raises(S.SaveProblem):
            doc.remove(card)
    assert doc.asks_first("key/0")


def test_what_the_save_has_is_told_apart_from_the_changes(folder):
    doc = made(folder, BAG, key=[Y.item(Y.QUEST, 31, 2, 0)])
    doc.remove("bag/2")
    doc.remove("key/0")
    now, before = doc._bag_for_quests(), doc._bag_for_quests(True)
    assert (now.count[Y.OATS], before.count[Y.OATS]) == (0, 40)
    assert (now.count[Y.QUEST], before.count[Y.QUEST]) == (0, 2)
    assert now.quest_room == before.quest_room + 1


def test_an_empty_place_among_the_worn_gear_is_no_slot(folder):
    nothing = "EquipSlotElementSaveData", {
        "_item": ("ItemSaveData", {"_itemNo": (1 << 64) - 1})}
    doc = made(folder, BAG, [nothing, *GEAR[1:]])
    doc.wear("bag/0")
    assert [it.worn_at for it in S.save(doc)[0].worn] == [0, 10]


# ── a bag without room ─────────────────────────────────────────────────

FULL = [Y.item(Y.GEM, 100 + i, 1, i) for i in range(50)]
STORE = [Y.item(Y.HIDE, 34, 9, 0)]


def test_what_comes_off_goes_to_the_storage_when_the_bag_is_full(folder):
    doc = made(folder, FULL, GEAR, [quick(5, Y.SWORD, 11)], chest=STORE)
    doc.take_off("worn/0")
    it = doc.item("worn/0")
    assert it.stored and not it.worn and not it.moved
    assert doc.place_of("worn/0") == (1, S.STORAGE)
    assert doc.in_slot(1, S.STORAGE) == "worn/0"
    assert it.id in [x.id for x in doc.storage]
    assert it.id not in [x.id for x in doc.bag]
    assert doc.storage_used == 2 and doc.bag_used == 50
    was = by_number(doc).keys()
    done, _backup = S.save(doc)
    assert [(x.key, done.slot_of(x.id)) for x in done.storage] == [
        (Y.HIDE, 0), (Y.SWORD, 1)]
    assert by_number(done).keys() == was and len(done.worn) == len(GEAR) - 1
    # and it can be taken back
    doc = made(folder, FULL, GEAR, chest=STORE)
    doc.take_off("worn/0")
    assert doc.wear_slots("worn/0") == (0,)
    doc.wear("worn/0")
    assert not doc.changes()


def test_a_bag_that_big_stacks_fill_counts_as_full(folder):
    doc = made(folder, [Y.item(Y.OATS, 21, 100 * 60, 0)], GEAR, chest=STORE)
    assert doc.bag_used == 1 and doc.fill().split > doc.bag_size
    doc.take_off("worn/0")
    assert doc.place_of("worn/0")[1] == S.STORAGE
    doc = made(folder, [Y.item(Y.OATS, 21, 100 * 60, 0)], GEAR)
    assert "the game counts" in doc.why_not_take_off("worn/0")


def test_nothing_comes_off_when_there_is_no_room_at_all(folder, monkeypatch):
    doc = made(folder, FULL, GEAR)          # and there is no storage
    why = doc.why_not_take_off("worn/0")
    assert "stays on" in why and "bag is full" in why
    with pytest.raises(S.SaveProblem, match="stays on"):
        doc.take_off("worn/0")
    assert not doc.changes() and doc.wearing(0)
    doc = made(folder, FULL, GEAR, chest=STORE)
    monkeypatch.setattr(S.OpenSave, "storage_fills", 1)
    assert "first 1 slots" in doc.why_not_take_off("worn/0")
    monkeypatch.setattr(S.OpenSave, "_stores", lambda *_a: (False, 1, False))
    assert doc.why_not_take_off("worn/0")


def test_a_swap_does_not_put_gear_past_the_end_of_the_bag(folder):
    bag = [*FULL, Y.item(Y.SWORD, 21, 1, 300)]
    doc = made(folder, bag, GEAR, chest=STORE)
    doc.wear("bag/50")
    assert doc.place_of("worn/0") == (1, S.STORAGE)
    doc = made(folder, bag[1:], GEAR, chest=STORE)
    doc.wear("bag/49")
    assert doc.place_of("worn/0") == (0, S.BAG)
    assert S.save(doc)[0].wearing(0).key == Y.SWORD


def test_what_comes_back_to_the_storage_has_its_slot(folder):
    doc = made(folder, FULL, GEAR, chest=STORE)
    doc.remove("store/0")
    doc.take_off("worn/0")
    assert doc.place_of("worn/0") == (0, S.STORAGE)
    doc.undo(f"store/0|{S.REMOVED}")
    assert doc.place_of("worn/0") == (1, S.STORAGE)
    assert doc.place_of("store/0") == (0, S.STORAGE)
    doc.move("bag/3")
    assert doc.place_of("bag/3") == (2, S.STORAGE)
    was = doc.discard()
    doc.bring_back(was)
    assert len(S.save(doc)[0].storage) == 3


def test_a_smaller_bag_leaves_nothing_past_its_end(folder):
    doc = made(folder, [Y.item(Y.SWORD, 21, 1, 70)], GEAR, chest=STORE)
    doc.set_bag_size(100)
    doc.wear("bag/0")
    assert doc.place_of("worn/0") == (70, S.BAG)
    with pytest.raises(S.SaveProblem, match="Sydmon Sword"):
        doc.set_bag_size(doc.bag_size)


def test_what_was_put_on_can_come_off_with_a_full_bag(folder):
    doc = made(folder, [Y.item(Y.SWORD, 21), *FULL[1:]], GEAR[1:],
               chest=STORE)
    doc.wear("bag/0")
    doc.take_off("worn/0")
    assert doc.place_of("worn/0") == (0, S.BAG)
    doc.take_off("bag/0")
    assert doc.place_of("bag/0") == (0, S.BAG)
    assert doc.place_of("worn/0") == (1, S.STORAGE)
    assert [c.text for c in doc.changes()] == [
        "Old Ring: taken off, to your Private Storage"]
    assert len(S.save(doc)[0].storage) == 2


def test_only_what_cannot_come_off_is_deleted_while_worn(folder):
    doc = made(folder, FULL, [*GEAR, worn(STRAY, 13, 15)])
    assert doc.comes_off("worn/0")          # even if there is no room now
    assert not doc.comes_off(f"worn/{len(GEAR)}")
    assert not doc.comes_off("bag/0")


# ── the player's own saves ─────────────────────────────────────────────


def test_every_slot_of_a_real_save(cat, slot):  # noqa: F811
    doc = S.open_save(slot, cat)
    assert doc.leftovers == ()
    for it in doc.worn:                     # what is worn fits where it is
        got = G.fit(cat, it.key, G.who_of(it.worn_at))
        assert G.slot_of(it.worn_at) == 21 or it.worn_at in got.slots or got.why, it.title
    can = [[it for it in part if doc.wear_slots(it.id)]
           for part in (doc.storage, doc.bag, doc.key_items, doc.special)]
    for it in (it for part in can for it in part[:4]):
        for at in doc.wear_slots(it.id):
            doc.wear(it.id, at)
    for it in doc.worn[:2]:
        if not doc.why_not_take_off(it.id):
            doc.take_off(it.id)
    for part in (doc.bag, doc.key_items, doc.special, doc.storage):
        for it in part[:2]:
            doc.remove(it.id)
    assert K.PLACES and doc.changes()
    done = S.save(doc)[0]
    was, now = by_number(doc), by_number(done)
    assert len(stored(done)) == len(stored(doc)) - len(doc._gone)
    assert now.keys() <= was.keys()
    assert state(done)[0] == state(doc)[0]
    assert sorted(state(done)[1]) == sorted(state(doc)[1])
