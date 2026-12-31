"""The time of day: what a save says of it, and moving it on. On made-up
saves, on their page (offscreen), and on real ones with the game's own tables
(skipped without ``CDSE_TEST_SAVES`` and ``CDSE_GAME_DIR``; see
``test_save_editor_real``).
"""
from __future__ import annotations

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from cdse.engine import save_editor as S
from cdse.engine import save_file as F
from cdse.engine import save_time as TM
from tests import journal_synthetic as Q
from tests.test_save_editor_real import cat, slot  # noqa: F401 - fixtures
from tests.test_save_journal import make  # noqa: F401 - a fixture
from tests.test_save_place import (  # noqa: F401 - a fixture
    place,
    stands,
    the_quest,
    with_places,
)

pytestmark = pytest.mark.save_editor

H = 3_600_000


def types(day: bool = True) -> list:
    return [(n, [*f, ("_currentFarmUpdateDay", "uint32", 0, 4)]
             if n == "MercenaryClanSaveData" and day else f)
            for n, f in with_places(Q.TYPES)]


def at(day: int, hour: float, last: int | None = None, **how) -> dict:
    """A save at this time; ``last`` is the day the farm knows."""
    got = stands(at=place(_fieldTimeRaw=TM.to_raw(day, int(hour * H))),
                 **how)
    got["more"] = [(n, {**v, "_currentFarmUpdateDay":
                        day if last is None else last})
                   if n == "MercenaryClanSaveData" else (n, v)
                   for n, v in got["more"]]
    got["types"] = types()
    return got


def raw_of(b: F.Body) -> int:
    (x,) = b.block("TransformSaveData").list("_fieldSaveDataList")
    return x.int("_fieldTimeRaw")


@pytest.mark.parametrize(("raw", "day", "ms"), [
    (0, 0, 0), (H, 0, 2 * H), (3 * H // 2, 0, 3 * H), (9 * H, 0, 21 * H // 2),
    (39 * H // 2, 0, 21 * H), (20 * H, 0, 22 * H), (21 * H, 1, 0)])
def test_the_clock(raw, day, ms):
    assert TM.to_clock(raw) == (day, ms) and TM.to_raw(day, ms) == raw


def test_it_only_moves_on_and_by_less_than_a_day():
    edges = (0, 1, 3 * H - 1, 3 * H, 6 * H, 21 * H, 21 * H + 1, 24 * H - 1)
    for ms in edges:
        was = TM.to_raw(7, ms)
        for hour in range(24):
            new = TM.next_at(was, hour)
            assert was < new <= was + 21 * H
            assert TM.to_clock(new)[1] == hour * H


def test_the_time_moves_on(make):  # noqa: F811
    doc = make(**at(13, 16.1))
    assert doc.clock == TM.Clock(TM.to_raw(13, int(16.1 * H)))
    assert doc.clock.text == "16:06" and doc.time_next is None
    doc.move_time(18)
    assert [c.text for c in doc.changes()] == ["Time of day: 16:06 → 18:00"]
    doc.move_time(6)                        # in place of the other one
    (line,) = doc.changes()
    assert line.text == "Time of day: 16:06 → 06:00 on the next day"
    done, _backup = S.save(doc)
    assert raw_of(done._body) == TM.to_raw(14, 6 * H)
    # nothing else is another
    (path,) = F.differences(doc._body, done._body, set(), set())
    assert path[1:] == ("_fieldSaveDataList", 0, "_fieldTimeRaw")
    # the game has yet to begin that day
    assert done.clock.text == "06:00" and "moved on already" in done.clock.why
    with pytest.raises(S.SaveProblem, match="moved on already"):
        done.move_time(12)


def test_it_is_taken_back(make):  # noqa: F811
    doc = make(**at(3, 9))
    for back in (lambda: doc.move_time(None), doc.discard,
                 lambda: doc.undo(doc.changes()[0].id)):
        doc.move_time(12)
        kept = doc.changes_now()
        assert doc.twin().changes_now() == kept
        back()
        assert not doc.changes() and doc.time_next is None


def test_with_the_move_to_the_camp(make):  # noqa: F811
    doc = make(**at(3, 9))
    doc.go_to_camp(True)
    doc.move_time(12)
    done, _backup = S.save(doc)
    assert raw_of(done._body) == TM.to_raw(3, 12 * H)
    assert not done.changes() and "already" in done.why_not_go()


@pytest.mark.parametrize(("how", "why"), [
    (at(5, 9, last=4), "moved on already"),
    (at(5, 9, last=6), "can't read the time"),
    ({**at(5, 9), "types": types(False)}, "can't read the time"),
    (stands(at=place(field=2, _fieldTimeRaw=9 * H)), "can't read the time"),
    (stands(at=place(rows=2, _fieldTimeRaw=9 * H)), "can't read the time"),
    (stands(at=place(_fieldTimeRaw=None)), "can't read the time")])
def test_when_it_stays(make, how, why):  # noqa: F811
    if how["types"] == types(False):
        how = {**how, "more": [
            (n, {k: x for k, x in v.items() if k != "_currentFarmUpdateDay"}
             if isinstance(v, dict) else v) for n, v in how["more"]]}
    doc = make(**how)
    assert why in doc.clock.why
    with pytest.raises(S.SaveProblem, match=why):
        doc.move_time(12)
    assert not doc.changes()


def test_not_in_the_middle_of_a_scene(make):  # noqa: F811
    doc = make(**at(5, 9))
    doc._body.block("QuestSaveData").values[
        doc._body.block("QuestSaveData").type.index[
            "_loadingTargetStageKey"]] = b"\1\0\0\0"
    assert "middle of a scene" in TM.read(doc._body).why


def test_a_real_save(slot, cat):  # noqa: F811
    doc = S.open_save(slot, cat)
    if doc.clock.why:
        pytest.skip(doc.clock.why)
    was = doc.clock.raw
    doc.move_time(6)
    done, _backup = S.save(doc)
    assert done.clock.raw == TM.next_at(was, 6) and done.clock.text == "06:00"


def test_the_window(make):  # noqa: F811
    pytest.importorskip("qfluentwidgets")
    from PySide6.QtWidgets import QApplication, QLabel, QWidget

    from cdse.gui.pages.time_dialog import TimeDialog, time_texts
    _app = QApplication.instance() or QApplication([])
    doc = make(**at(13, 16.1))
    home = QWidget()
    home.resize(900, 600)
    box = TimeDialog(doc, home)

    def texts() -> str:
        return " ".join(x.text() for x in box.findChildren(QLabel))
    assert len(box.buttons) == 24 and box.hour == 6
    assert "16:06" in texts() and "06:00 on the next day" in texts()
    box.buttons[17].click()
    assert box.hour == 17
    assert [h for h, b in box.buttons.items() if b.isChecked()] == [17]
    assert "17:00, 0 hours and 54 minutes later" in texts()
    assert not doc.changes()                # it only asks
    doc.move_time(box.hour)
    assert any("17:00" in x for x in time_texts(doc))
    home.deleteLater()
