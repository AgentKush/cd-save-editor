"""The camp in the Save Editor: comrades and their jobs, animals and houses.
On a made-up save and game through the page, and on real ones (skipped without
``CDSE_TEST_SAVES`` and ``CDSE_GAME_DIR``; see ``test_save_editor_real``).
"""
from __future__ import annotations

import struct
from dataclasses import replace

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("qfluentwidgets")

from PySide6.QtWidgets import QApplication, QLabel

from cdse.engine import save_comrades as CR
from cdse.engine import save_editor as S
from cdse.engine import save_file as F
from cdse.engine import save_houses as HO
from cdse.engine import save_mounts as H
from cdse.gui.pages import camp_view, mounts_view
from tests import journal_synthetic as Q
from tests import save_editor_synthetic as Y
from tests import test_save_mounts as TM
from tests.test_journal_view import _qapp, make, wait  # noqa: F401 - fixtures
from tests.test_save_editor_real import cat, slot  # noqa: F401 - fixtures

pytestmark = pytest.mark.save_editor

#: who is there: two at the camp, one of them at work, one that is lost, one
#: that a quest brings
ANNA, BERT, LOST, LATER = 501, 502, 503, 504
SMITHY, FARM, PLOT, OTHER = 601, 602, 603, 604
JOB, FOREVER, ODD = 701, 702, 703
CAT_, DOG_, COW, CALF, CARP, KOI = 801, 802, 803, 804, 805, 806
CAMP, HOUSE, FAR = 1000005, 1000095, 1000110


def _joined(*lists) -> list:
    """The types of several made-up saves; a type gets the fields of all."""
    out: dict[str, dict] = {}
    for name, fields in (x for of in lists for x in of):
        have = out.setdefault(name, {})
        for f in fields:
            have.setdefault(f[0], f)
    return [(name, list(f.values())) for name, f in out.items()]


TYPES = _joined(Q.TYPES, TM.TYPES, [
    ("MercenarySaveData", [
        ("_workPlaceFactionNodeKey", "FactionNodeKey", 0, 4)]),
    ("FactionNodeElementSaveData", [
        ("_operationCurrentProgress", "float", 0, 4),
        ("_operationStateType", "FactionOperationStateType", 2, 1),
        ("_operatorMercenaryList", Y.OBJ, 6, 0),
        ("_isOperationRepeat", "bool", 0, 1)]),
    ("FactionOperatorSaveData", [("_mercenaryNo", "MercenaryNo", 0, 8)]),
    ("ContentsMiscSaveData", [
        (HO._WORKING, "GamePlayTriggerInfoKey", 3, 4)])])


class Game(TM.Tables):
    """Animals too."""

    def __init__(self, catalog):
        super().__init__(catalog)
        kinds = {v: k for k, v in H.ANIMALS.items()}
        pet, farm, fish = kinds[H.PETS], kinds[H.FARM], kinds[H.FISH]
        one, five = ((0, 1000),), ((1, 1000),) * 5
        self._kinds |= {k.key: k for k in (
            H.Kind(CAT_, "Cat", pet, one, {}, 0),
            H.Kind(DOG_, "Dog", pet, one, {0: (TM.HELMS,)}, 0),
            H.Kind(COW, "Cow", farm, five, {}, 0),
            H.Kind(CALF, "Calf", farm, five, {}, 0, top=2),
            H.Kind(CARP, "Carp", fish, one, {}, 0, item=Y.HIDE),
            H.Kind(KOI, "Koi", fish, one, {}, 0, counted=False,
                   special=True))}
        self.animals = {pet: (CAT_, DOG_), farm: (COW, CALF), fish: (CARP,)}
        self.most = 3

    def places(self, kind):
        return dict.fromkeys(H._PLACES, 5) \
            if H.ANIMALS.get(kind) == H.PETS else {}


def mine(change=lambda _cat: None):
    def set_up(c) -> None:
        c._mounts_book = Game(c)
        c._crew = CR.Crew({p.key: p for p in (
            CR.Person(ANNA, "Anna", 70, "", 11, Q.SWORD),
            CR.Person(BERT, "Bert", 71, "", 12, Q.SWORD),
            CR.Person(LOST, "Lotte", 72, "", 13, Q.SWORD),
            CR.Person(LATER, "Spoiler", 70, "", 14, Q.SWORD),
            CR.Person(CR.MACHINE, "Tin", 72))},
            {JOB: CR.Job(100), FOREVER: CR.Job(50, True)},
            {SMITHY: Q.CAT, FARM: Q.DOG})
        c._houses = {
            HOUSE: HO.House(HOUSE, 31, PLOT, Q.CAT),
            HOUSE + 1: HO.House(HOUSE + 1, 32, OTHER, Q.CAT),
            HOUSE + 2: HO.House(HOUSE + 2, 33, SMITHY, Q.CAT),
            FAR: HO.House(FAR, 34, OTHER, Q.CAT)}
        change(c)
    return set_up


def one(key: int, no: int, **more) -> tuple[str, dict]:
    return TM.mount(key, no, **more)


def job(key: int, progress: float, **more) -> dict:
    return {"_operationKey": key, "_operationCurrentProgress": int.from_bytes(
        struct.pack("<f", progress), "little"),
            "_operationStateType": 1, "_operatorMercenaryList": [
                ("FactionOperatorSaveData", {"_mercenaryNo": 12})], **more}


def there(*more) -> list:
    return [one(ANNA, 11), one(BERT, 12, _workPlaceFactionNodeKey=SMITHY),
            *more]


@pytest.fixture
def camp(make, monkeypatch, tmp_path):  # noqa: F811
    monkeypatch.setattr(S, "backups_folder", lambda: tmp_path / "backups")

    def camp(*animals, on=(CAMP,), steps=(), places=None, change=None,
             types=TYPES, part=camp_view.COMRADES, more=(), **how):
        p = make(kind="camp", change=change or mine(), types=types,
                 missions=Q.rows() | {
            k: {"_state": 5} for k in (11, 12, 13, *steps)},
            places={**Q.HELD, SMITHY: job(JOB, 25.0),
                    FARM: job(ODD, 1.0)} if places is None else places,
            more=[Y.camp(**{f"v{k}": 1 for k in on}),
                  ("MercenaryClanSaveData", {H.LIST: list(
                      animals or there())}),
                  ("TransformSaveData", {"_field": (
                      "TransformFieldSaveData", {"_fieldTimeRaw": TM.NOW})}),
                  *more], **how)
        wait(lambda: p._camp.loading is None)
        p._camp.show_part(part)
        wait(lambda: p._camp.loading is None)
        QApplication.processEvents()
        return p
    return camp


def names(v) -> list[str]:
    return [r.face.name for r in v.list.rows.rows]


def about(v, card: str) -> str:
    return next(r.about for r in v.list.rows.rows if r.id == card)


def words(v) -> str:
    QApplication.processEvents()
    return "\n".join(lb.text() for lb in v._scroll.widget()
                     .findChildren(QLabel) if not lb.isHidden())


def texts(p) -> list[str]:
    return [c.text for c in p._doc.changes()]


def saved(p) -> F.Body:
    return S.save(p._doc)[0]._body


def rows(body: F.Body, kind: str) -> list[F.Obj]:
    return list(H._rows_of(body, kind))


# ── comrades ───────────────────────────────────────────────────────────


def test_who_is_there(camp):
    p = camp()
    v = p._camp.shown
    assert "2 of 4 comrades" in v.count.text()
    assert "Works at Lynx" in about(v, f"{CR.CARD}{BERT}")
    assert about(v, f"{CR.CARD}{ANNA}") == "With you"
    assert "Lost" in about(v, f"{CR.CARD}{LOST}")
    # who comes with the story stays hidden
    assert "Spoiler" not in names(v)
    v.go_to(f"{CR.CARD}{LATER}")
    assert "hidden" in words(v)
    assert not v.top_all.isHidden()
    v.top_all.click()
    assert "Spoiler" in names(v)
    assert "with a quest" in words(v)


def test_a_lost_one_comes_back(camp):
    p = camp()
    v = p._camp.shown
    v.go_to(f"{CR.CARD}{LOST}")
    v.does[0].click()
    assert texts(p) == ["Lotte: back with your comrades"]
    assert "New" in about(v, f"{CR.CARD}{LOST}")
    v.does[0].click()
    assert not texts(p)
    v.does[0].click()
    got = rows(saved(p), "MercenarySaveData")
    assert [x.int("_characterKey") for x in got] == [ANNA, BERT, LOST]
    assert got[2].int("_mercenaryNo") not in (0, 11, 12)


def test_who_can_not_be_added(camp):
    p = camp()
    for key, why in ((ANNA, "already"), (LATER, "with a quest"),
                     (CR.MACHINE, "research")):
        with pytest.raises(S.SaveProblem, match=why):
            p._doc.add_comrade(f"{CR.CARD}{key}")
    assert not texts(p)


def test_the_machine_after_its_research(camp, monkeypatch):
    p = camp(change=mine(lambda c: c._journal_book.entries.update({
        CR.RESEARCH: replace(c._journal_book.entries[Q.CAT],
                             key=CR.RESEARCH, name="Research")})))
    p._doc.journal._known.add(CR.RESEARCH)
    v = p._camp.shown
    v.go_to(f"{CR.CARD}{CR.MACHINE}")       # not a name of the story's
    v.does[0].click()
    assert texts(p) == ["Tin: added to your comrades"]
    monkeypatch.setitem(p._doc.comrades._rows, CR.FACTORY, None)
    assert "at work" in p._doc.comrades.why_not_add(f"{CR.CARD}{CR.MACHINE}")
    monkeypatch.undo()
    p._doc.journal._known.discard(CR.RESEARCH)
    assert not texts(p) and "Tin" in p._doc.went()


def test_a_job_is_finished(camp):
    p = camp()
    v, card = p._camp.shown, f"{CR.JOB}{SMITHY}"
    v.go_to(card)
    assert "25 % done" in words(v) and "Bert" in words(v)
    v.does[0].click()
    assert texts(p) == ["Job at Lynx: finished after you load the save"]
    assert "done after" in about(v, card)
    v.does[0].click()
    assert not texts(p)
    v.does[0].click()
    x = next(x for x in rows(saved(p), "FactionNodeElementSaveData")
             if x.int("_ownerFactionKey") == SMITHY)
    assert struct.unpack("<f", x.raw("_operationCurrentProgress"))[0] \
        == pytest.approx(99.95)
    assert x.int("_operationKey") == JOB


def test_a_job_that_is_not_known_is_left_alone(camp):
    p = camp()
    v = p._camp.shown
    v.go_to(f"{CR.JOB}{FARM}")
    assert not v.does[0].isEnabled() and "doesn't know" in words(v)
    with pytest.raises(S.SaveProblem, match="doesn't know"):
        p._doc.finish_job(f"{CR.JOB}{FARM}")
    with pytest.raises(S.SaveProblem, match="no job"):
        p._doc.finish_job(f"{CR.JOB}{PLOT}")


def test_a_game_that_is_not_known(camp):
    p = camp(change=mine(lambda c: setattr(c, "_crew", None)))
    assert p._doc.comrades is None
    assert "couldn't be read" in " ".join(
        lb.text() for lb in p._camp.shown.findChildren(QLabel))


# ── animals ────────────────────────────────────────────────────────────


def picks(monkeypatch, key: int, count: int = 1) -> None:
    def use(self):
        self.key, self.count = key, count
        return True
    monkeypatch.setattr(mounts_view.MountPicker, "exec", use)


def test_a_pet(camp, monkeypatch):
    p = camp(*there(one(DOG_, 14)), part=H.PETS)
    v = p._camp.shown
    assert names(v) == ["Dog"] and "1 of 3 places" in v.count.text()
    assert v.calls is None and v.level is None
    picks(monkeypatch, CAT_)
    v.add_one.click()
    assert texts(p) == ["Cat: added to your pets"]
    assert names(v) == ["Dog", "Cat"] and "2 of 3" in v.count.text()
    # they aren't mounts
    assert not p._doc.mounts.mounts()
    with pytest.raises(S.SaveProblem, match="already"):
        p._doc.add_mount(CAT_)
    got = rows(saved(p), "MercenarySaveData")
    assert [x.int("_characterKey") for x in got][-1] == CAT_


def test_several_fish_at_once(camp, monkeypatch):
    p = camp(*there(one(KOI, 14)), on=(CAMP, *H._HOMES[H.FISH][0]),
             part=H.FISH)
    v = p._camp.shown
    assert "0 of 3 places taken. 1 more" in v.count.text()
    picks(monkeypatch, CARP, 3)
    v.add_one.click()
    assert names(v) == ["Koi", "Carp 1", "Carp 2", "Carp 3"] or \
        names(v).count("Carp") == 3
    # there is no room for a fourth, nor for some of two more
    with pytest.raises(S.SaveProblem, match="3 places"):
        p._doc.add_mount(CARP)
    keys = [x.int("_characterKey") for x in rows(
        saved(p), "MercenarySaveData")]
    assert keys.count(CARP) == 3


def test_too_many_at_once_adds_none(camp, monkeypatch):
    p = camp(on=(CAMP, *H._HOMES[H.FISH][0]), part=H.FISH)
    picks(monkeypatch, CARP, 4)
    p._camp.shown.add_one.click()
    assert not texts(p) and "places" in p._said.text()


def test_without_a_pond(camp):
    p = camp(part=H.FISH)
    assert set(p._doc.mounts.offers(H.FISH).values()) \
        == {"Your camp has no pond yet. Play on until it has one."}


def test_young_ones_stay_below_grown(camp):
    p = camp(*there(one(CALF, 14)), part=H.FARM)
    v = p._camp.shown
    assert len(v.level.buttons) == 2
    v.top_all.click()
    assert p._doc.mounts.mounts(H.FARM)[0].level == 2


def test_places_that_challenges_gave(camp):
    steps = list(H._PLACES.values())[:2]
    p = camp(part=H.PETS, steps=steps)
    v = p._camp.shown
    assert v.more.text() == "Get 10 missing places"
    v.more.click()
    assert v.more.isHidden() and "of 13 places" in v.count.text()
    assert len(texts(p)) == 1
    on = {x.int("_gamePlayVariableKey") for x in rows(
        saved(p), "GamePlayVariableElementSaveData")}
    assert on == {CAMP, *list(H._PLACES)[:2]}


# ── houses ─────────────────────────────────────────────────────────────


def know(p) -> None:
    p._doc.journal._known.add(Q.CAT)
    p._camp.refresh()


def test_a_house(camp):
    p = camp(part=camp_view.HOUSES)
    of = p._doc.houses
    know(p)
    assert not of.why_not(HOUSE)
    assert "building it" in of.why_not(HOUSE + 2)
    assert "island" in of.why_not(FAR)
    p._camp.go_to(f"{HO.CARD}{HOUSE}")
    v = p._camp.shown
    v.does[0].click()
    assert texts(p) == ["a place without a name: house built"]
    v.does[0].click()
    assert not texts(p)
    v.top_all.click()
    assert len(texts(p)) == 2 and not v.top_all.isEnabled()
    body = saved(p)
    assert {x.int("_gamePlayVariableKey") for x in rows(
        body, "GamePlayVariableElementSaveData")} == {CAMP, HOUSE, HOUSE + 1}
    misc = next(b for b in body.blocks
                if b.type.name == "ContentsMiscSaveData")
    assert misc.raw(HO._WORKING) == struct.pack("<2I", 31, 32)


def test_houses_that_can_not_be_built(camp):
    p = camp(on=(1000006,), part=camp_view.HOUSES)
    assert "camp has to be open" in p._doc.houses.why_not(HOUSE)
    with pytest.raises(S.SaveProblem, match="camp"):
        p._doc.build_house(HOUSE)
    p = camp(on=(CAMP, HOUSE), part=camp_view.HOUSES)
    assert "already" in p._doc.houses.why_not(HOUSE)
    assert "haven't found" in p._doc.houses.why_not(HOUSE + 1)
    assert "A house you haven't found yet" in names(p._camp.shown)


# ── all together ───────────────────────────────────────────────────────


def test_all_of_it_in_one_save(camp, monkeypatch):
    p = camp(part=H.PETS, steps=H._PLACES.values())
    know(p)
    doc = p._doc
    doc.add_comrade(f"{CR.CARD}{LOST}")
    doc.finish_job(f"{CR.JOB}{SMITHY}")
    doc.add_mount(CAT_)
    doc.add_mount(COW) if not doc.mounts.offers(H.FARM)[COW] else None
    doc.more_pet_places()
    doc.build_house(HOUSE)
    p._after_edit()
    n = len(texts(p))
    was = doc.changes_now()
    for c in doc.changes():
        doc.undo(c.id)
    assert not doc.changes()
    doc.bring_back(was)
    assert len(doc.changes()) == n
    got = rows(saved(p), "MercenarySaveData")
    numbers = [x.int("_mercenaryNo") for x in got]
    assert numbers == sorted(set(numbers)) and len(got) >= 4


def test_a_change_leads_to_its_part(camp):
    p = camp(part=H.PETS)
    p._doc.add_mount(CAT_)
    know(p)
    p._doc.build_house(HOUSE)
    p._after_edit()
    p.show_kind("money")
    for c, part in zip(p._doc.changes(), (H.PETS, camp_view.HOUSES),
                       strict=True):
        p._go_to(c.card)
        wait(lambda: p._camp.loading is None)
        assert p._kind == "camp" and p._camp.part == part
        assert p._camp.shown._card == c.card


def test_a_real_camp(cat, slot, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(S, "backups_folder", lambda: tmp_path / "backups")
    doc = S.open_save(slot, cat)
    assert doc.open_camp()
    doc.open_mounts()
    have, most = doc.comrades.count
    assert most == 53 and 0 <= have <= most
    assert all(c.who.name and c.who.picture for c in doc.comrades.comrades())
    for c in doc.comrades.comrades():
        if not doc.comrades.why_not_add(c.card):
            doc.add_comrade(c.card)
    for j in doc.comrades.jobs():
        if not doc.comrades.why_not_finish(j.card):
            doc.finish_job(j.card)
    for group in (H.PETS, H.FARM, H.FISH, H.INSECTS):
        can = [k for k, why in doc.mounts.offers(group).items() if not why]
        if can:
            doc.add_mount(can[0])
    doc.more_pet_places()
    for key in doc.houses.open():
        doc.build_house(key)
    n = len(doc.changes())
    if not n:
        pytest.skip("nothing can be changed in this save")
    assert not S.save(doc)[0].changes()


def test_what_goes_with_another_change(camp):
    """A house whose entry isn't added after all, and pets whose places
    aren't there after all."""
    p = camp(part=camp_view.HOUSES)
    know(p)
    p._doc.build_house(HOUSE)
    p._after_edit()
    assert len(texts(p)) == 1
    p._doc.journal._known.discard(Q.CAT)
    p._after_edit()
    assert not p._doc.changes() and not p._doc.houses.builds(HOUSE)
    assert "isn't possible without that change" in " ".join(
        x.text() for x in p.findChildren(QLabel))


def test_pets_without_their_places(camp, monkeypatch):
    p = camp(part=H.PETS, steps=list(H._PLACES.values())[:1])
    doc = p._doc
    doc.more_pet_places()
    first, last = doc.add_mount(CAT_), None
    taken, _most = doc.mounts.room(H.PETS)
    real = type(doc.mounts).room
    monkeypatch.setattr(type(doc.mounts), "room", lambda s, g: (
        real(s, g)[0], taken + ((H.PLACES, H.NEW) in s._edits)))
    last = doc.add_mount(next(
        k for k, why in doc.mounts.offers(H.PETS).items() if not why))
    assert [c.card for c in doc.changes()] == [H.PLACES, first, last]
    doc.undo(f"{H.PLACES}|{H.NEW}")
    assert [c.card for c in doc.changes()] == [first]
    assert "Taken back too" in doc.went() and not doc.went()


def test_every_part_that_reads_is_waited_for(camp):
    from cdse.gui.pages.save_editor_page import _loading
    p = camp()

    class Works:
        def cancelled(self) -> bool:
            return False
    one, two = Works(), Works()
    p._camp.parts[H.PETS]._tasks.append(one)
    p._camp.parts[H.FISH]._tasks.append(two)
    try:
        assert _loading(p._camp) == [one, two] and p._camp.loading is one
    finally:
        p._camp.parts[H.PETS]._tasks.clear()
        p._camp.parts[H.FISH]._tasks.clear()
    assert _loading(p._camp) == [] == _loading(p._mounts)
