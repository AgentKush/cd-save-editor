"""The house at the camp, which has to move along with it. On made-up saves,
and on real ones (skipped without ``CDSE_TEST_SAVES`` and
``CDSE_GAME_DIR``)."""
from __future__ import annotations

import math
import struct

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("qfluentwidgets")

from cdse.engine import save_editor as S
from cdse.engine import save_file as F
from cdse.engine import save_houses as HO
from cdse.engine import save_place as L
from cdse.engine import save_plot as PL
from cdse.gui.pages import camp_view
from tests import save_editor_synthetic as Y
from tests import test_save_camp_page as TC
from tests.test_journal_view import _qapp, make, wait  # noqa: F401 - fixtures
from tests.test_save_camp_page import camp, texts, words  # noqa: F401
from tests.test_save_editor_real import cat, slot  # noqa: F401 - fixtures

pytestmark = pytest.mark.save_editor

OTHER = 1000245
#: two things of the nine: where they are in the old house and in the new one,
#: in the saves of a player who moved in the game
OLD = (1, 1, 1, 0, -.3826878, 0, .9238772,
       -10411.276, 612.0431, -4417.0874)
NEW = (1, 1, 1, 0, -.9238795, 0, -.3826878,
       -9943.135, 666.7119, 219.88818)

TYPES = TC._joined(TC.TYPES, [
    ("PlayerHouseSaveData", [
        (PL._AREA, "GamePlayTriggerInfoKey", 0, 4)]),
    ("FieldSaveData", [(PL._THINGS, Y.OBJ, 6, 0)]),
    ("FieldGimmickSaveData", [
        (PL._KEY, "FieldGimmickSaveDataKey", 0, 4),
        (PL._ROOT, "FieldGimmickSaveDataKey", 0, 4),
        (PL._WHERE, "Transform", 2, 40),
        (PL._PLACED, "GamePlayTriggerInfoKey", 0, 4)])])


def where(ten) -> int:
    return int.from_bytes(PL._TEN.pack(*ten), "little")


def things(area: int = PL.HILL) -> list:
    """Something in the house, what hangs on it, something in another house,
    and something that is in none."""
    return [("FieldGimmickSaveData", f) for f in (
        {PL._KEY: 7, PL._WHERE: where(OLD), PL._PLACED: area},
        {PL._KEY: 8, PL._WHERE: where(OLD), PL._ROOT: 7},
        {PL._KEY: 9, PL._WHERE: where(OLD), PL._PLACED: OTHER},
        {PL._KEY: 10, PL._WHERE: where(OLD)})]


def area_list(*areas: int) -> bytes:
    return struct.pack(f"<{len(areas)}I", *areas)


def save(*areas: int, of=PL.HILL, quest: int = 5) -> F.Body:
    return F.parse(Y.body([
        ("QuestSaveData", {"_missionStateList": [], "_questStateList": [
            ("QuestStateData", {"_questKey": L.QUEST, "_state": quest})]}),
        ("ContentsMiscSaveData", {
            HO._WORKING: area_list(*areas), PL._HOUSES: [
                ("PlayerHouseSaveData", {PL._AREA: OTHER, "_houseKey": 1}),
                ("PlayerHouseSaveData", {PL._AREA: PL.HILL,
                                         "_houseKey": 16967})]}),
        ("FieldSaveData", {}),
        ("FieldSaveData", {PL._THINGS: things(of)})], TYPES))


def places(body: F.Body) -> list[tuple]:
    return [PL._TEN.unpack(x.raw(PL._WHERE))
            for b in body.blocks if b.has(PL._THINGS)
            for x in b.list(PL._THINGS)]


def test_a_place_in_the_new_house():
    got = PL._TEN.unpack(PL._turned(PL._TEN.pack(*OLD)))
    assert math.dist(got[7:], NEW[7:]) < .01
    assert got[:7] == pytest.approx(NEW[:7], abs=1e-4)


def test_the_house_moves():
    body = save(OTHER, PL.HILL)
    was = F.parse(body.to_bytes())
    assert PL.stayed(body)
    out = PL.put(body)
    assert not PL.stayed(body)
    assert F.differences(was, F.parse(body.to_bytes())) == out
    misc = body.block("ContentsMiscSaveData")
    assert misc.raw(HO._WORKING) == struct.pack("<2I", OTHER, PL.CITY)
    assert [(x.int(PL._AREA), x.int("_houseKey")) for x in misc.list(
        PL._HOUSES)] == [(OTHER, 1), (PL.CITY, 16967)]
    a, b, c, d = places(body)
    assert a == b and math.dist(a[7:], NEW[7:]) < .01
    assert c == d == places(was)[2]
    assert [x.int(PL._PLACED, 0) for x in body.blocks[-1].list(
        PL._THINGS)] == [PL.CITY, 0, OTHER, 0]


def test_only_a_house_that_stayed():
    assert not PL.stayed(save(PL.CITY))
    assert not PL.stayed(save(PL.CITY, PL.HILL))
    assert not PL.stayed(save())
    assert PL.stayed(save(PL.HILL, of=OTHER))       # an empty one
    body = save(PL.HILL)
    x = body.blocks[-1].list(PL._THINGS)[0]
    x.values[x.type.index[PL._WHERE]] = None
    assert not PL.stayed(body)


# ── in the save editor ─────────────────────────────────────────────────


def named(c) -> None:
    """The game's name of the quest."""
    was = c.record_names
    c.record_names = lambda stem, dlc=False: {L.QUEST: L._NAME} \
        if stem == "questinfo" else was(stem, dlc)


def moved(camp, area: int = PL.HILL, quest: int = 5):  # noqa: F811
    """A save whose camp is in the city, on the page of its houses."""
    return camp(
        part=camp_view.HOUSES, types=TYPES, quests={L.QUEST: quest},
        misc={HO._WORKING: area_list(area)}, change=TC.mine(named),
        more=[("FieldSaveData", {PL._THINGS: things(area)})])


def test_the_house_on_the_page(camp):  # noqa: F811
    p = moved(camp)
    v = p._camp.shown
    first = v.list.rows.rows[0]
    assert (first.id, first.about) == (
        PL.CARD, "It stayed behind at the old camp")
    p._camp.go_to(PL.CARD)
    assert "lets you build at neither camp" in words(v)
    v.does[0].click()
    assert texts(p) == ["Your house: moved to the new camp"]
    assert v.list.rows.rows[0].about == "It moves once you save"
    v.does[0].click()
    assert not texts(p)
    v.does[0].click()
    p.show_kind("money")
    p._go_to(p._doc.changes()[0].card)
    wait(lambda: p._camp.loading is None)
    assert p._camp.part == camp_view.HOUSES and v._card == PL.CARD
    new = S.save(p._doc)[0]
    assert not new.house_stayed
    assert places(new._body)[0] == pytest.approx(NEW, abs=.01)
    with pytest.raises(S.SaveProblem):
        new.move_house()


def test_a_house_that_is_where_the_camp_is(camp):  # noqa: F811
    for how in ({"area": PL.CITY}, {"quest": 2}):
        p = moved(camp, **how)
        assert not p._doc.house_stayed
        assert PL.CARD not in {r.id for r in p._camp.shown.list.rows.rows}
        with pytest.raises(S.SaveProblem):
            p._doc.move_house()


def test_a_house_beside_one_of_the_dlcs(camp):  # noqa: F811
    p = moved(camp)
    TC.know(p)
    p._doc.build_house(TC.HOUSE)
    p._doc.move_house()
    new = S.save(p._doc)[0]._body
    assert new.block("ContentsMiscSaveData").raw(HO._WORKING) \
        == area_list(PL.CITY, 31)


def test_the_house_stays_when_the_camp_goes_back(camp, monkeypatch):  # noqa: F811
    p = moved(camp)
    p._doc.move_house()
    monkeypatch.setattr(S.OpenSave, "camp_place", L.Camp(L.HILL))
    assert not p._doc.moves_house
    p._doc.settle()
    assert not texts(p)
    assert "Your house at the camp" in p._doc.went()


def test_the_house_goes_along_with_the_camp(cat, slot, tmp_path,  # noqa: F811
                                            monkeypatch):
    """On a real save: the quest that moves the camp is completed."""
    monkeypatch.setattr(S, "backups_folder", lambda: tmp_path / "backups")
    doc = S.open_save(slot, cat)
    doc.open_journal()
    w = doc.journal.work
    if doc.camp_place.spot is not L.HILL or not PL.stayed(doc._body):
        pytest.skip("the camp has moved, or there is no house yet")
    more = not w.preview_finish(L.QUEST, True).why
    got = w.preview_finish(L.QUEST, more)
    if got.why or L.QUEST not in got.quests:
        pytest.skip(f"the quest can't be completed here: {got.why}")
    w.finish(L.QUEST, more)
    assert doc.moves_house
    new = S.save(doc)[0]
    assert new.camp_place == L.Camp(L.CITY, moves=True)
    assert not new.house_stayed and not PL.stayed(new._body)
    assert PL.CITY in PL._list(new._body)[2]
