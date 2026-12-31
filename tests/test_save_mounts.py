"""The horses and other mounts: levels, gear and new ones. On made-up saves,
and on real ones with the game's own tables (skipped without
``CDSE_TEST_SAVES`` and ``CDSE_GAME_DIR``; see ``test_save_editor_real``).
"""
from __future__ import annotations

import pytest

from cdse.engine import save_editor as S
from cdse.engine import save_file as F
from cdse.engine import save_items as I
from cdse.engine import save_mounts as H
from cdse.engine.game_data import LoadCancelled
from tests import save_editor_synthetic as Y
from tests.test_save_editor_real import cat, slot  # noqa: F401 - fixtures
from tests.test_save_gear import folder, has_dlc  # noqa: F401 - fixture

pytestmark = pytest.mark.save_editor

HORSE, ROAN, WAGON, BEAR, SHIP = 31357, 32501, 1001108, 1003917, 1004537
#: kinds of gear for them, and a build
SADDLES, HELMS, BUILD = 9101, 9102, 9201
#: what the made-up game has as gear for them, and one of a mod
SADDLE, BETTER, CHAMPRON, STRAY = Y.HELM, Y.AXE, Y.SHIELD, 77_000_002
NOW = 123456
#: a character that the tables don't have
GONE = 99_999_999

_COUNT = [("_count", "uint32", 0, 4)]
TYPES = [*Y.TYPES,
         ("MercenaryClanSaveData", [(H.LIST, Y.OBJ, 6, 0)]),
         ("MercenarySaveData", [
             ("_characterKey", "CharacterKey", 0, 4),
             ("_mercenaryNo", "MercenaryNo", 0, 8),
             ("_ownedCharacterKey", "CharacterKey", 0, 4),
             ("_mercenaryName", "staticstringA", 1, 1),
             ("_levelData", Y.OBJ, 4, 8), ("_lastPaidTime", "uint64", 0, 8),
             ("_lastBreedingTime", "uint64", 0, 8),
             ("_isMainMercenary", "bool", 0, 1),
             ("_isInitialize", "bool", 0, 1),
             ("_equipItemList", Y.OBJ, 6, 0), ("_currentHp", "TStat", 0, 8),
             ("_lastSummoned", "bool", 0, 1)]),
         ("ExperienceLevelSaveData", [
             ("_level", "TLevel", 0, 4), ("_exp", "TExperience", 0, 8),
             *((name, Y.OBJ, 4, 8) for name in H._DAILY)]),
         ("FriendlyDailyCountSaveData", _COUNT),
         ("TransformSaveData", [("_field", Y.OBJ, 4, 8)]),
         ("TransformFieldSaveData", [("_fieldTimeRaw", "uint64", 0, 8)])]
_FIVE = ((8, 350000), (14, 370000), (29, 390000), (97, 420000), (0, 470000))
_SLOTS = {0: (HELMS,), 2: (SADDLES,)}


class Tables(H.Book):
    """The mounts of a made-up game."""

    def __init__(self, catalog):
        self.catalog = catalog
        self._kinds = {k.key: k for k in (
            H.Kind(HORSE, "Herspia", 78, _FIVE, _SLOTS, BUILD),
            H.Kind(ROAN, "Herspia", 78, _FIVE, _SLOTS, BUILD),
            H.Kind(WAGON, "Worn Wagon", 66, ((0, 1000000),), {}, 5),
            H.Kind(BEAR, "White Bear", 81, ((0, 1500000),), {}, 6),
            H.Kind(SHIP, "Small Ship", 85, ((0, 5000000),), {}, 7,
                   dlc=True))}
        self._pieces = {
            SADDLE: H.Piece(SADDLE, SADDLES, frozenset(), 25000, True),
            BETTER: H.Piece(BETTER, SADDLES, frozenset({BUILD}), 50000, True),
            CHAMPRON: H.Piece(CHAMPRON, HELMS, frozenset(), 0, True)}
        self.gear = {SADDLES: [self._pieces[SADDLE], self._pieces[BETTER]],
                     HELMS: [self._pieces[CHAMPRON]]}
        self.most = 100

    def kind(self, key):
        return self._kinds.get(key)

    def knows(self, key):
        return key != GONE

    def piece(self, key):
        return self._pieces.get(key)

    def limit(self, _kind):
        return self.most

    def read_gear(self):
        pass


def mount(key: int, no: int, *gear, level: int = 1, exp: int = 0, **more
          ) -> tuple[str, dict]:
    has = {**({"_level": level} if level > 1 else {}),
           **({"_exp": exp} if exp else {}),
           **{n: ("FriendlyDailyCountSaveData", {}) for n in H._DAILY}}
    return "MercenarySaveData", {
        "_characterKey": key, "_mercenaryNo": no,
        "_levelData": ("ExperienceLevelSaveData", has), "_isInitialize": 1,
        **({"_equipItemList": list(gear)} if gear else {}), **more}


def made(folder, *mounts, bag=(), size: int = 0, chest=None,  # noqa: F811
         types=TYPES, clock: bool = True) -> S.OpenSave:
    def place(n: int, things, **more) -> tuple[str, dict]:
        return "InventoryElementSaveData", {
            "_inventoryKey": n, "_itemList": list(things), **more}
    body = Y.body([
        ("EquipmentSaveData", {"_list": [], "_useItemSaveList": []}),
        ("InventorySaveData", {"_platformUniqueId": 1, "_inventorylist": [
            *([Y.chest(chest)] if chest is not None else []),
            place(2, bag, _varyExpandSlotCount=size)]}),
        ("StoreSaveData", {"_flags": b"\1\0\2\0"}), Y.camp(lv0=1),
        ("MercenaryClanSaveData", {H.LIST: list(mounts)}),
        *([("TransformSaveData", {"_field": (
            "TransformFieldSaveData", {"_fieldTimeRaw": NOW})})]
          if clock else [])], types)
    Y.write_slot(folder, save=body)
    catalog = Y.FakeCatalog()
    catalog._mounts_book = Tables(catalog)
    doc = S.open_save(S.Slot("Slot 0", folder), catalog)
    doc.open_mounts()
    return doc


def horse(no: int = 12, *gear, **more) -> tuple[str, dict]:
    return mount(HORSE, no, *(gear or (Y.item(SADDLE, 50, 1, 2),)), **more)


def saved(doc: S.OpenSave) -> list[F.Obj]:
    """The mounts of the file, read again."""
    got, _backup = S.save(doc)
    return next(b for b in got._body.blocks
                if b.type.name == H.BLOCK).list(H.LIST)


def texts(doc: S.OpenSave) -> list[str]:
    return [c.text for c in doc.changes()]


def test_what_a_save_has(folder):  # noqa: F811
    doc = made(folder, horse(exp=4, _isMainMercenary=1),
               mount(1, 13), mount(WAGON, 14),
               mount(ROAN, 15, level=5, _mercenaryName=b"Comet"))
    a, b, c = doc.mounts.mounts()
    assert (a.card, a.title, a.level, a.exp, a.health, a.gear, a.main) == (
        "mounts/12", "Herspia 1", 1, 4, 375, {2: SADDLE}, True)
    assert (b.title, b.kind_name, b.health) == ("Worn Wagon", "wagon", 1000)
    assert (c.title, c.level, c.health) == ("Comet (Herspia 2)", 5, 470)
    assert not doc.mounts.note and not doc.mounts.unknown
    assert not doc.changes()


def test_a_level(folder):  # noqa: F811
    doc = made(folder, horse(exp=4, _currentHp=300), mount(WAGON, 14))
    doc.mounts.set_level("mounts/12", 4)
    assert texts(doc) == ["Herspia 1: level 1 → 4"]
    now = doc.mounts.mount("mounts/12")
    assert (now.level, now.exp, now.health, now.changed) == (4, 4, 445, True)
    with pytest.raises(ValueError, match="no such level"):
        doc.mounts.set_level("mounts/12", 6)
    x, wagon = saved(doc)
    assert x.raw("_levelData").int("_level") == 4
    assert x.raw("_levelData").int("_exp") == 4
    # 75 were missing before too
    assert x.int("_currentHp") == 370 and not wagon.has("_currentHp")


def test_experience_is_kept_where_the_level_has_room(folder):  # noqa: F811
    doc = made(folder, horse(level=4, exp=50))
    for level, exp in ((3, 28), (1, 7), (5, 0), (4, 50)):
        doc.mounts.set_level("mounts/12", level)
        assert doc.mounts.mount("mounts/12").exp == exp
    assert not doc.changes()


def test_gear_without_health_leaves_a_hurt_horse_hurt(folder):  # noqa: F811
    doc = made(folder, horse(_currentHp=300))
    doc.set_mount_gear("mounts/12", 0, CHAMPRON)
    x, = saved(doc)
    assert x.int("_currentHp") == 300 and len(x.list("_equipItemList")) == 2


def test_mounts_that_can_not_be_shown_still_count(folder):  # noqa: F811
    bear, first = mount(BEAR, 13), horse(12, _isMainMercenary=1)
    del bear[1]["_levelData"], first[1]["_levelData"]
    doc = made(folder, first, bear, mount(GONE, 14), mount(1, 15))
    assert not doc.mounts.mounts() and doc.mounts.unknown == 3
    assert "already" in doc.mounts.why_not_add(BEAR)
    doc.add_mount(ROAN)
    *_, new = saved(doc)
    assert new.int("_characterKey") == ROAN
    assert not new.has("_isMainMercenary")


def test_back_to_the_first_level(folder):  # noqa: F811
    doc = made(folder, horse(level=3))
    doc.mounts.set_level("mounts/12", 1)
    x, = saved(doc)
    assert not x.raw("_levelData").has("_level") and not x.has("_currentHp")


def test_all_levels_and_back(folder):  # noqa: F811
    doc = made(folder, horse(exp=4), mount(ROAN, 13, level=5),
               mount(WAGON, 14))
    assert doc.mounts.all_levels() == 1 and not doc.mounts.all_levels()
    assert doc.mounts.mount("mounts/12").level == 5
    doc.mounts.set_level("mounts/12", 1)
    assert not doc.changes() and doc.mounts.mount("mounts/12").exp == 4


def test_new_gear_sends_the_old_one_to_the_bag(folder):  # noqa: F811
    old = Y.item(SADDLE, 50, 1, 2, 3)
    doc = made(folder, horse(12, old), bag=[Y.item(Y.OATS, 1, 5)])
    doc.set_mount_gear("mounts/12", 2, BETTER)
    assert doc.mounts.mount("mounts/12").gear == {2: BETTER}
    assert doc.mounts.mount("mounts/12").health == 400
    assert [it.key for it in doc.bag] == [Y.OATS, SADDLE]
    x, = saved(doc)
    piece, = x.list("_equipItemList")
    assert (piece.int("_itemKey"), piece.int("_slotNo")) == (BETTER, 2)
    assert piece.int("_itemNo") not in (1, 50)
    assert not piece.has("_isNewMark")
    done = S.open_save(doc.slot, doc._catalog)
    assert [(it.key, it.refine) for it in done.bag] == [
        (Y.OATS, 0), (SADDLE, 3)]


def test_without_room_in_the_bag_it_goes_to_the_storage(
        folder, monkeypatch):  # noqa: F811
    monkeypatch.setattr(Y.FakeCatalog, "slots", 1)
    bag = [Y.item(Y.OATS, 1, 5)]
    doc = made(folder, horse(), bag=bag, chest=[Y.item(Y.HIDE, 2)])
    doc.set_mount_gear("mounts/12", 2, BETTER)
    assert SADDLE in [it.key for it in doc.storage]
    assert "Private Storage" in "".join(texts(doc))
    S.save(doc)
    doc = made(folder, horse(), bag=bag)     # and with nowhere to go, not
    with pytest.raises(S.SaveProblem):
        doc.set_mount_gear("mounts/12", 2, BETTER)
    assert not doc.changes()
    assert doc.mounts.mount("mounts/12").gear == {2: SADDLE}


def test_taking_off_leaves_no_empty_list(folder):  # noqa: F811
    doc = made(folder, horse())
    doc.off_mount("mounts/12", 2)
    assert doc.mounts.mount("mounts/12").gear == {}
    assert doc.mounts.mount("mounts/12").health == 350
    x, = saved(doc)
    assert x.raw("_equipItemList") is None
    assert [it.key for it in S.open_save(doc.slot, doc._catalog).bag] == [
        SADDLE]


def test_gear_for_an_empty_slot(folder):  # noqa: F811
    doc = made(folder, mount(HORSE, 12))
    doc.set_mount_gear("mounts/12", 2, SADDLE)
    doc.set_mount_gear("mounts/12", 0, CHAMPRON)
    assert not doc.bag
    x, = saved(doc)
    assert [(y.int("_slotNo"), y.int("_itemKey"))
            for y in x.list("_equipItemList")] == [(0, CHAMPRON), (2, SADDLE)]


def test_undo_in_any_order(folder):  # noqa: F811
    doc = made(folder, horse())
    doc.set_mount_gear("mounts/12", 2, BETTER)
    doc.undo("mounts/12|gear/2")
    assert not doc.changes() and not doc.bag
    assert doc.mounts.mount("mounts/12").gear == {2: SADDLE}
    # by the old piece: the new one goes with it
    doc.set_mount_gear("mounts/12", 2, BETTER)
    card = next(it.id for it in doc.bag)
    assert card == "ridden/12/2"
    doc.undo(next(c.id for c in doc.changes() if c.card == card))
    assert not doc.changes()
    assert doc.mounts.mount("mounts/12").gear == {2: SADDLE}
    # another piece in the same slot moves the old one no further
    doc.off_mount("mounts/12", 2)
    doc.set_mount_gear("mounts/12", 2, BETTER)
    doc.set_mount_gear("mounts/12", 2, BETTER)
    assert len(doc.bag) == 1
    S.save(doc)


def test_what_does_not_fit_is_refused(folder):  # noqa: F811
    doc = made(folder, horse())
    for at, key in ((0, SADDLE), (2, CHAMPRON), (5, SADDLE), (2, STRAY)):
        with pytest.raises(S.SaveProblem):
            doc.set_mount_gear("mounts/12", at, key)
    with pytest.raises(S.SaveProblem):
        doc.set_mount_gear("mounts/99", 2, SADDLE)
    assert not doc.changes()


def test_a_new_mount(folder):  # noqa: F811
    doc = made(folder, horse(), bag=[Y.item(Y.OATS, 1, 5)])
    card = doc.add_mount(BEAR)
    roan = doc.add_mount(ROAN)
    doc.mounts.set_level(roan, 5)
    doc.set_mount_gear(roan, 2, BETTER)
    assert texts(doc)[:2] == ["White Bear: added to your mounts",
                              "Herspia 2: added to your mounts"]
    assert doc.mounts.mount(card).main and not doc.mounts.mount(roan).main
    all_of = saved(doc)
    numbers = [x.int("_mercenaryNo") for x in all_of]
    assert numbers == sorted(set(numbers)) and numbers[0] == 12
    bear, new = (next(x for x in all_of if x.int("_characterKey") == k)
                 for k in (BEAR, ROAN))
    assert (bear.int("_isMainMercenary"), bear.int("_ownedCharacterKey")) \
        == (1, 1)
    assert not new.has("_isMainMercenary")
    for x in (bear, new):
        assert (x.int("_lastPaidTime"), x.int("_lastBreedingTime"),
                x.int("_isInitialize")) == (NOW, NOW, 1)
        assert all(x.raw("_levelData").has(n) for n in H._DAILY)
        assert not x.has("_currentHp")
    assert new.raw("_levelData").int("_level") == 5
    assert [y.int("_itemKey") for y in new.list("_equipItemList")] == [BETTER]
    assert not {y.int("_itemNo") for y in new.list("_equipItemList")} & {
        *numbers}


def owned(who: int, **more) -> dict:
    return {"_ownedCharacterKey": who, **({"_isMainMercenary": 1}
                                          if who == 1 else {}), **more}


def riders(doc: S.OpenSave) -> dict[str, int]:
    return {m.card: m.rider for m in doc.mounts.mounts()}


def flags(all_of) -> list[tuple]:
    return [(x.int("_mercenaryNo"), x.int("_ownedCharacterKey", 0),
             x.int("_isMainMercenary", 0), x.int("_lastSummoned", 0))
            for x in all_of if x.int("_characterKey") > 6]


def test_each_character_has_a_horse(folder):  # noqa: F811
    doc = made(folder, mount(6, 5), horse(12, **owned(1, _lastSummoned=1)),
               mount(ROAN, 13, **owned(6)), mount(HORSE, 14))
    a, b, c = (f"mounts/{n}" for n in (12, 13, 14))
    assert doc.mounts.callers(a) == (1, 6)
    assert riders(doc) == {a: 1, b: 6, c: 0}
    # what somebody rides is swapped, so nobody is left without
    doc.set_mount_rider(a, 6)
    assert riders(doc) == {a: 6, b: 1, c: 0}
    assert texts(doc) == ["Herspia 1: now the horse of Oongka",
                          "Herspia 2: now the horse of Kliff"]
    assert doc.mounts.mount(b).main and not doc.mounts.mount(a).main
    # one that nobody rides can be had without that
    doc.set_mount_rider(c, 1)
    assert riders(doc) == {a: 6, b: 0, c: 1}
    # nobody has an own one of Damiane's here
    with pytest.raises(S.SaveProblem):
        doc.set_mount_rider(c, 4)
    assert flags(saved(doc)) == [(12, 6, 0, 0), (13, 0, 0, 0), (14, 1, 1, 0)]


def test_a_swap_is_taken_back_as_one(folder):  # noqa: F811
    doc = made(folder, mount(6, 5), horse(12, **owned(1)),
               mount(ROAN, 13, **owned(6)))
    was = riders(doc)
    doc.set_mount_rider("mounts/13", 1)
    assert len(doc.changes()) == 2
    doc.undo(f"mounts/12|{H.RIDER}")
    assert not doc.changes() and riders(doc) == was
    # and doing the opposite leaves nothing behind
    doc.set_mount_rider("mounts/13", 1)
    doc.set_mount_rider("mounts/12", 1)
    assert not doc.changes() and riders(doc) == was


def test_what_has_nothing_to_do_with_it_stays(folder):  # noqa: F811
    doc = made(folder, mount(6, 5), mount(4, 6), horse(12, **owned(1)),
               mount(ROAN, 13, **owned(4)), mount(HORSE, 14, **owned(6)),
               mount(HORSE, 15), mount(HORSE, 16))
    doc.set_mount_rider("mounts/15", 4)
    doc.set_mount_rider("mounts/16", 6)
    doc.undo(f"mounts/15|{H.RIDER}")
    got = riders(doc)
    assert (got["mounts/13"], got["mounts/15"]) == (4, 0)
    assert (got["mounts/14"], got["mounts/16"]) == (0, 6)
    # a ring of three goes together
    doc.undo(f"mounts/16|{H.RIDER}")
    assert not doc.changes()
    doc.set_mount_rider("mounts/12", 4)
    doc.set_mount_rider("mounts/12", 6)
    assert len(doc.changes()) >= 2
    doc.undo(doc.changes()[0].id)
    assert not doc.changes()


def test_the_other_one_may_be_the_dlcs(folder, monkeypatch):  # noqa: F811
    doc = made(folder, mount(6, 5), horse(12, **owned(1)),
               mount(ROAN, 13, **owned(6)), mount(HORSE, 14))
    monkeypatch.setattr(doc, "why_not_mount", lambda card: "DLC" if
                        card == "mounts/13" else "")
    for card, who in (("mounts/12", 6), ("mounts/14", 6), ("mounts/13", 1)):
        with pytest.raises(S.SaveProblem, match="DLC"):
            doc.set_mount_rider(card, who)
    assert not doc.changes()
    doc.set_mount_rider("mounts/14", 1)
    assert riders(doc)["mounts/14"] == 1


def test_who_has_the_only_one_keeps_it(folder):  # noqa: F811
    doc = made(folder, mount(6, 5), horse(12, **owned(1)))
    with pytest.raises(S.SaveProblem, match="Kliff"):
        doc.set_mount_rider("mounts/12", 6)
    # with a new one for him there is no need to
    new = doc.add_mount(ROAN)
    doc.set_mount_rider(new, 6)
    assert riders(doc) == {"mounts/12": 1, new: 6}
    doc.set_mount_rider("mounts/12", 6)
    assert riders(doc) == {"mounts/12": 6, new: 1}
    doc.undo(f"{new}|{H.NEW}")
    assert not doc.changes() and riders(doc) == {"mounts/12": 1}


def test_a_new_horse_for_somebody_else(folder):  # noqa: F811
    doc = made(folder, mount(6, 5), horse(12, **owned(1)))
    doc.set_mount_rider(doc.add_mount(ROAN), 6)
    (_n, *a), (_m, *b) = flags(saved(doc))
    assert (a, b) == ([1, 1, 0], [6, 0, 0])


def test_the_others_come_to_everybody(folder):  # noqa: F811
    doc = made(folder, mount(6, 5), mount(BEAR, 13, **owned(1)),
               horse(12 + 2, **owned(1)))
    new = doc.add_mount(BEAR + 1) if doc.mounts.book.kind(BEAR + 1) else None
    assert new is None and doc.mounts.callers("mounts/13") == (1,)
    with pytest.raises(S.SaveProblem):
        doc.set_mount_rider("mounts/13", 6)
    doc = made(folder, mount(6, 5), mount(BEAR, 13, **owned(1)),
               mount(BEAR, 14))
    doc.set_mount_rider("mounts/14", 1)
    assert texts(doc) == ["White Bear: comes when you call"]
    assert flags(saved(doc)) == [(13, 0, 0, 0), (14, 1, 1, 0)]


def test_one_that_can_not_be_shown_may_be_the_one(folder):  # noqa: F811
    doc = made(folder, mount(GONE, 5, **owned(1)), mount(HORSE, 12))
    assert doc.mounts.why_not_call("mounts/12", 1)
    with pytest.raises(S.SaveProblem):
        doc.set_mount_rider("mounts/12", 1)
    assert not doc.changes()


def test_a_new_one_goes_with_all_that_it_has(folder):  # noqa: F811
    doc = made(folder, horse())
    card = doc.add_mount(ROAN)
    doc.mounts.set_level(card, 5)
    doc.set_mount_gear(card, 2, BETTER)
    assert doc.mounts.why_not_add(ROAN)
    doc.undo(f"{card}|{H.NEW}")
    assert not doc.changes() and doc.mounts.mount(card) is None
    assert not doc.mounts.why_not_add(ROAN)


def test_who_can_not_be_added(folder):  # noqa: F811
    doc = made(folder, horse())
    offers = doc.mounts.offers()
    assert offers.keys() == {HORSE, ROAN, WAGON, BEAR}
    assert "already" in offers[HORSE] and not offers[ROAN]
    doc.mounts.book.most = 1
    assert "1" in doc.mounts.offers()[ROAN]
    for key in (HORSE, ROAN, SHIP, 5):
        with pytest.raises(S.SaveProblem):
            doc.add_mount(key)
    assert not doc.changes()


@pytest.mark.parametrize("odd", ["type", "clock", "order", "twice"])
def test_a_save_that_is_not_known_is_left_alone(folder, odd):  # noqa: F811
    types = [(n, [("_exp", "uint32", 0, 4) if f[0] == "_exp" else f
                  for f in fields]) for n, fields in TYPES]
    doc = made(folder, horse(20 if odd == "order" else 12),
               mount(ROAN, 12 if odd == "twice" else 15),
               types=types if odd == "type" else TYPES, clock=odd != "clock")
    assert "none can be changed" in doc.mounts.note
    with pytest.raises(S.SaveProblem):
        doc.add_mount(BEAR)
    for m in doc.mounts.mounts():
        assert doc.why_not_mount(m.card)
        with pytest.raises(S.SaveProblem):
            doc.set_mount_gear(m.card, 0, CHAMPRON)


def test_one_of_the_dlc_needs_it(folder, monkeypatch):  # noqa: F811
    has_dlc(monkeypatch, True)
    doc = made(folder, mount(SHIP, 12))
    assert not doc.why_not_mount("mounts/12")
    has_dlc(monkeypatch, False)
    doc = made(folder, mount(SHIP, 12))
    monkeypatch.setattr(S.OpenSave, "dlc_access", lambda *_a: S.dlc_gate
                        .DlcAccess(1, "DLC", "Buy it.", False))
    assert doc.why_not_mount("mounts/12") == "Buy it."


def test_other_changes_go_along(folder):  # noqa: F811
    """The numbers of new things and of new mounts are never the same."""
    doc = made(folder, horse(), bag=[Y.item(Y.OATS, 1, 5)])
    doc.read_offers()
    doc.add(Y.BRICK)
    doc.add_mount(BEAR)
    doc.set_mount_gear("mounts/12", 0, CHAMPRON)
    done, _backup = S.save(doc)
    used = [x.int(n) for b in done._body.blocks for x in b.walk()
            for n in ("_itemNo", "_mercenaryNo") if n in x.type.index
            and x.int(n) is not None]
    assert len(used) == len(set(used)) == 3 + 3


def test_changes_are_brought_back(folder):  # noqa: F811
    doc = made(folder, horse())
    doc.mounts.set_level("mounts/12", 3)
    doc.set_mount_gear("mounts/12", 2, BETTER)
    before, held = texts(doc), doc.changes_now()
    doc.discard()
    assert not doc.changes()
    assert doc.mounts.mount("mounts/12").gear == {2: SADDLE}
    doc.bring_back(held)
    assert texts(doc) == before


def test_its_own_gear_goes_back_on(folder):  # noqa: F811
    doc = made(folder, horse())
    held = "ridden/12/2"
    doc.off_mount("mounts/12", 2)
    assert doc.off_a_mount("mounts/12", 2).key == SADDLE
    doc.set_mount_gear("mounts/12", 2, SADDLE)      # not a second one
    assert not doc.changes() and doc.off_a_mount("mounts/12", 2) is None
    doc.set_mount_gear("mounts/12", 2, BETTER)
    assert doc.off_a_mount("mounts/12", 2) is None
    assert doc.item(held) is not None
    doc.set_mount_gear("mounts/12", 2, SADDLE)
    assert not doc.changes()


def test_only_what_may_be_changed_gets_its_highest_level(
        folder):  # noqa: F811
    doc = made(folder, horse(), mount(ROAN, 15))
    assert doc.mounts.all_levels(
        lambda card: "no" if card == "mounts/12" else "") == 1
    assert [m.level for m in doc.mounts.mounts()] == [1, 5]


def test_quests_leave_the_numbers_of_new_mounts(
        folder, monkeypatch):  # noqa: F811
    monkeypatch.setattr(S.I, "free_numbers", lambda *_a: iter(range(5)))
    doc = made(folder, horse())
    doc._quest_items = {}, {}, 0
    assert doc._bag_for_quests().numbers == 5
    doc.set_mount_gear("mounts/12", 0, CHAMPRON)
    doc.add_mount(BEAR)
    assert doc._bag_for_quests().numbers == 3


def test_the_bag_as_it_was_does_not_have_what_was_taken_off(
        folder):  # noqa: F811
    """Rewards that the game still owes need the room it had."""
    doc = made(folder, horse())
    doc._quest_items = {}, {}, 0
    was = doc._bag_for_quests()
    doc.off_mount("mounts/12", 2)
    assert doc._bag_for_quests().room == was.room - 1
    before = doc._bag_for_quests(True)
    assert (before.room, before.count) == (was.room, was.count)


def test_reading_can_be_stopped():
    with pytest.raises(LoadCancelled):
        H.load_mounts(Y.FakeCatalog(), lambda: True)
    assert H.load_mounts(None) is None


# ── real saves ─────────────────────────────────────────────────────────


def test_a_real_save_is_written(cat, slot):  # noqa: F811
    """Every change at once; what the game had stays as it was."""
    doc = S.open_save(slot, cat)
    edits = doc.open_mounts()
    assert edits is not None and not edits.note
    was = edits.mounts()
    assert was and all(m.kind.name and m.kind.picture for m in was)
    assert not doc.changes()
    moved = 0

    def room() -> bool:
        """One early save has few numbers left for new things."""
        try:
            doc._free_number()
        except S.SaveProblem:
            return False
        return True
    for m in was:
        if not doc.why_not_mount(m.card):
            edits.set_level(m.card, len(m.kind.levels))
            for at in m.kind.slots:
                new = [k for k, why in edits.fits(m.card, at).items()
                       if not why and k != m.gear.get(at)]
                if new and moved < 6 and room():
                    doc.set_mount_gear(m.card, at, new[-1])
                    moved += 1
    added = [doc.add_mount(k) for k, why in edits.offers().items()
             if not why and room()]
    now = edits.mounts()
    done, _backup = S.save(doc)
    then = done.mounts.mounts()
    assert len(then) == len(now) == len(was) + len(added)

    def order(m: H.Mount) -> tuple:
        # the new ones come where their numbers put them
        return m.kind.key, sorted(m.gear.items())
    for a, b in zip(sorted(now, key=order), sorted(then, key=order),
                    strict=True):
        assert (a.kind, a.level, a.gear, a.health, a.main) == (
            b.kind, b.level, b.gear, b.health, b.main)
    numbers = [m.int("_mercenaryNo") for b in done._body.blocks
               if b.type.name == H.BLOCK for m in b.list(H.LIST)]
    assert numbers == sorted(set(numbers))
    items = [x.int("_itemNo") for b in done._body.blocks
             for x in b.walk() if x.type.name == "ItemSaveData"]
    assert moved and len(items) >= moved


def test_all_real_gear_goes_somewhere(cat):  # noqa: F811
    book = H.load_mounts(cat)
    assert len({k for k in (*H.SOLD, *H._GIVEN) if book.kind(k)}) \
        == len(H.SOLD) + len(H._GIVEN)
    horse = book.kind(HORSE)
    assert [len(book.fits(horse, s)) > 5 for s in range(5)] == [True] * 5
    known = I.offers(cat).items
    assert all(p.key in known for got in book.gear.values() for p in got)
