"""The biggest catches: what a save says of them, and other sizes. On
made-up saves, and on real ones with the game's own tables (skipped without
``CDSE_TEST_SAVES`` and ``CDSE_GAME_DIR``; see ``test_save_editor_real``).
"""
from __future__ import annotations

import struct

import pytest

from cdse.engine import save_editor as S
from cdse.engine import save_file as F
from cdse.engine import save_fishing as FI
from tests import save_editor_synthetic as Y
from tests.test_save_editor_real import cat, slot  # noqa: F401 - fixtures

pytestmark = pytest.mark.save_editor

BASS, TROUT, PIKE = 2006, 2029, 2028
TYPES = [("ContentsMiscSaveData", [
    ("_miniGameRecords", "MiniGameRecordSaveData", 6, 0)]),
    ("MiniGameRecordSaveData", [("_key", "KnowledgeKey", 0, 4),
                                ("_record", "float", 0, 4)])]


def cm(size: float) -> int:
    return int.from_bytes(struct.pack("<f", size), "little")


def body(*rows: tuple[int, float], types: list = TYPES,
         there: bool = True) -> F.Body:
    return F.parse(F.parse(Y.body([("ContentsMiscSaveData", {
        "_miniGameRecords": [("MiniGameRecordSaveData", {
            "_key": k, "_record": cm(v)}) for k, v in rows]}
        if there else {})], types)).to_bytes())


def test_reading_and_writing():
    was, b = (body((BASS, 42.6), (PIKE, 81)) for _ in range(2))
    assert FI.read(b) == {BASS: pytest.approx(42.6), PIKE: 81}
    wanted = FI.put(b, {BASS: 500, TROUT: 615, PIKE: 810})
    again = F.parse(b.to_bytes())
    assert FI.read(again) == {BASS: 50, PIKE: 81, TROUT: 61.5}
    assert len(wanted) == 2                 # the pike was as big already
    assert F.differences(was, again, {(0, "_miniGameRecords", 2)},
                         set()) == wanted


@pytest.mark.parametrize("b", [
    body(there=False), body((BASS, 1), (BASS, 2)), body((0, 5)),
    body((BASS, float("nan"))),
    body((BASS, 1), types=[TYPES[0], (TYPES[1][0], [
        TYPES[1][1][0], ("_record", "uint32", 0, 4)])])])
def test_what_it_leaves_alone(b):
    assert not FI.read(b)


def test_a_real_save(slot, cat):  # noqa: F811
    doc = S.open_save(slot, cat)
    doc.open_journal()
    fish = doc.journal.book.fish
    assert len(fish) == 49
    if not (sizes := FI.read(doc._body)):
        assert all(doc.catch(k) is None for k in fish)
        pytest.skip("no catch in this save")
    assert sizes.keys() <= fish
    have = next(k for k in sizes if doc.journal.is_known(k))
    new = next((k for k in sorted(fish - sizes.keys())
                if doc.journal.is_known(k)), None)
    doc.set_catch(have, 1111)
    if new:
        doc.set_catch(new, 222)
    with pytest.raises(S.BadValue, match="stops at 130"):
        doc.set_catch(have, 2000)
    assert "111.1 cm" in doc.changes()[0].text
    assert doc.twin().changes_now() == doc.changes_now()
    done, _backup = S.save(doc)
    assert FI.read(done._body) == {**sizes, have: pytest.approx(111.1),
                                   **({new: pytest.approx(22.2)} if new
                                      else {})}


def test_the_window():
    pytest.importorskip("qfluentwidgets")
    from PySide6.QtWidgets import QApplication, QWidget

    from cdse.gui.pages.fish_dialog import FishDialog
    _app = QApplication.instance() or QApplication([])
    home = QWidget()
    home.resize(900, 600)
    box = FishDialog("Bass", 426, FI.MOST, home)
    assert box.tenths == 426
    box.box.setValue(FI.MOST)               # far too much
    assert box.tenths == FI.MOST
    box.box.setValue(0)
    assert box.tenths == 1
    assert FishDialog("Bass", 0, FI.MOST, home).tenths >= 1
    home.deleteLater()
