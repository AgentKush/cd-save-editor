"""How many slots the bag has: what may be chosen, what is written, what
counts for new things and for rewards, and the mod that more than 240 need. On
made-up saves, and on real ones with the game's own tables (skipped without
``CDSE_TEST_SAVES`` and ``CDSE_GAME_DIR``; see ``test_save_editor_real``).
"""
from __future__ import annotations

import json

import pytest

from cdse.engine import game_data as D
from cdse.engine import save_bag as B
from cdse.engine import save_editor as S
from cdse.engine import save_file as F
from cdse.engine import save_items as I
from cdse.engine import save_storage as R
from cdse.engine.save_everything import _progress
from tests import journal_synthetic as Q
from tests import save_editor_synthetic as Y
from tests.test_save_editor_real import (  # noqa: F401 - fixtures
    GAME,
    cat,
    needs_game,
    slot,
)
from tests.test_save_finish import finish, written
from tests.test_save_journal import body, gate, make  # noqa: F401 - fixtures
from tests.test_save_storage import (  # noqa: F401 - a fixture
    FULL,
    MASK,
    no_conditions,
    with_chest,
)

pytestmark = pytest.mark.save_editor

FIELD = "_varyExpandSlotCount"
#: one loose thing further back than the game's own slots go
FAR = [Y.item(Y.GEM, 400, 1, 299)]


def bag_of(b: F.Body) -> F.Obj:
    return next(x for x in b.block("InventorySaveData").list("_inventorylist")
                if x.int("_inventoryKey") == I.BAG)


def changes(doc: S.OpenSave) -> list[str]:
    return [c.text for c in doc.changes()]


def only_the_size(doc: S.OpenSave) -> None:
    """What would be written differs from the save in that one number."""
    got = F.differences(doc._body, written(doc), set(), set())
    assert [at[-1] for at in got] == [FIELD]


# ── what may be chosen ─────────────────────────────────────────────────


def test_bigger_without_a_mod(make):  # noqa: F811
    doc = make()
    assert (doc.bag_size, doc.bag_most, doc.bag_note) == (50, 240, "")
    s = doc.bag_setting()
    assert (s.value, s.original, s.lo, s.hi) == (50, 50, 50, 1000)
    doc.set_bag_size(200)
    assert doc.bag_change and doc.bag_next == 200 and not doc.bag_needs_mod
    assert changes(doc) == ["Bag: 50 \u2192 200 slots"]
    assert doc.bag_setting().value == 200
    only_the_size(doc)
    done, _backup = S.save(doc)
    assert bag_of(body(done)).int(FIELD) == 150
    assert done.bag_size == 200 and not done.changes()
    # it is the save's now, and can't go down again
    assert done.bag_setting().lo == 200
    with pytest.raises(D.BadValue):
        done.set_bag_size(199)
    done.set_bag_size(240)
    assert bag_of(body(S.save(done)[0])).int(FIELD) == 190


@pytest.mark.parametrize("n", [49, 0, -1, 1001, 1460])
def test_never_too_small_or_too_big(make, n):  # noqa: F811
    doc = make()
    with pytest.raises(D.BadValue):
        doc.set_bag_size(n)
    assert not doc.changes()


def test_past_what_the_game_gives(make):  # noqa: F811
    doc = make()
    doc.set_bag_size(500)
    assert doc.bag_needs_mod
    assert changes(doc) == [("Bag: 50 \u2192 500 slots (more than 240 needs a "
                            "mod like Bigger bag)")]
    # what Save Editor puts in only counts on what the game gives by itself
    assert doc._bag_size() == 240
    done, _backup = S.save(doc)
    assert bag_of(body(done)).int(FIELD) == 450
    assert done.bag_size == 500 and done._bag_size() == 240
    assert done.bag_needs_mod and not done.bag_change
    done.set_bag_size(B.MOST)
    done = S.save(done)[0]
    assert done.bag_size == 1000
    with pytest.raises(S.SaveProblem, match="stops at 1,000"):
        done.bag_setting()


def test_nothing_stands_past_the_end(make):  # noqa: F811
    doc = make(counter_items=FAR)
    assert doc.bag_past == 1
    s = doc.bag_setting()
    assert (s.value, s.original, s.lo) == (300, 50, 300)
    with pytest.raises(D.BadValue):
        doc.set_bag_size(240)               # that thing would be past it
    doc.set_bag_size(300)
    doc.set_bag_size(50)                    # as it was is always right
    assert not doc.changes()


def test_a_move_doesnt_free_the_last_slot(make):  # noqa: F811
    doc = make(**with_chest(MASK), counter_items=[
        *FULL[:-1], Y.item(Y.GEM, 400, 1, 299)])
    far = doc.in_slot(299)
    doc.move(far)
    assert doc.bag_past == 0 and doc.bag_setting().lo == 300


def test_a_save_that_isnt_known(make, monkeypatch):  # noqa: F811
    doc = make()
    monkeypatch.setattr(I, "bag_room", lambda _c: None)
    assert "doesn't know" in doc.bag_note and not doc.bag_needs_mod
    for do in (doc.bag_setting, lambda: doc.set_bag_size(60)):
        with pytest.raises(S.SaveProblem, match="doesn't know"):
            do()


def test_not_without_the_games_tables(make):  # noqa: F811
    doc = S.open_save(make().slot, None)
    assert "couldn't read" in doc.bag_note
    with pytest.raises(S.SaveProblem, match="couldn't read"):
        doc.set_bag_size(60)


# ── what is put in ─────────────────────────────────────────────────────


def test_new_things_fit_in_the_bigger_bag(make):  # noqa: F811
    doc = make(counter_items=FULL)
    with pytest.raises(S.SaveProblem, match="first 50 slots"):
        doc.add(Y.AXE)
    doc.set_bag_size(60)
    card = doc.add(Y.AXE)
    assert doc.slot_of(card) == 50
    # it can't lose the slot it is in
    (size, _new) = doc.changes()
    with pytest.raises(S.SaveProblem, match="Take that back first"):
        doc.undo(size.id)
    with pytest.raises(S.SaveProblem, match="Take that back first"):
        doc.set_bag_size(50)
    assert doc.bag_next == 60 and doc.bag_setting().lo == 51
    done, _backup = S.save(doc)
    assert max(x.int("_slotNo") for x in bag_of(body(done)).list("_itemList")
               ) == 50
    doc = make(counter_items=FULL)
    doc.set_bag_size(60)
    doc.undo(doc.add(Y.AXE) + f"|{S.ADDED}")
    doc.undo(doc.changes()[0].id)
    assert not doc.changes()


def test_never_past_what_the_game_gives(make):  # noqa: F811
    doc = make(counter_items=[Y.item(Y.GEM, 200 + i, 1, i)
                              for i in range(14, 240)])
    doc.set_bag_size(600)
    with pytest.raises(S.SaveProblem, match="first 240 slots"):
        doc.add(Y.AXE)


def test_discard_and_bring_back(make):  # noqa: F811
    doc = make()
    doc.set_bag_size(120)
    was = doc.discard()
    assert doc.bag_next == 50
    doc.bring_back(was)
    assert doc.bag_next == 120 and doc.twin().bag_next == 120


def test_rewards_fit_in_it(make):  # noqa: F811
    doc = make(counter_items=FULL)
    assert doc._bag_for_quests().room == 0
    assert "needs 1 free slot" in doc.journal.work.why_finish(Q.CAMP)
    doc.set_bag_size(80)
    assert doc._bag_for_quests().room == 30
    # what the save has without the changes is still full
    assert doc._bag_for_quests(True).room == 0
    assert not doc.journal.work.why_finish(Q.CAMP)
    doc.journal.set(finish(Q.CAMP), True)
    assert not doc.journal.problem()
    # without the slots its reward would be lost, so they stay
    size = next(c for c in doc.changes() if c.card == B.CARD)
    with pytest.raises(S.SaveProblem, match="need the bigger bag"):
        doc.undo(size.id)
    assert doc.bag_next == 80
    doc.undo(next(c for c in doc.changes() if c.card != B.CARD).id)
    doc.undo(size.id)
    assert not doc.changes()


def test_rewards_know_that_only_the_first_slots_count(make):  # noqa: F811
    """In a bag just made bigger nothing stands past slot 240 yet."""
    doc = make(counter_items=[Y.item(Y.GEM, 400 + i, 1, 14 + i)
                              for i in range(226)])
    doc.set_bag_size(240)
    bag = doc._bag_for_quests()
    assert (bag.room, bag.first) == (0, 0)
    assert "Save Editor only counts" not in doc.journal.work.why_finish(Q.CAMP)
    doc.set_bag_size(700)
    for d in (doc, S.save(doc)[0]):
        d.open_journal()
        bag = d._bag_for_quests()
        assert (bag.room, bag.first) == (0, 240)
        assert "Save Editor only counts the first 240 slots" in \
            d.journal.work.why_finish(Q.CAMP)
        assert d.journal.look_ahead().first == 240
        assert d.journal.space().first == 240


def test_the_size_isnt_progress(make):  # noqa: F811
    doc = make()
    doc.set_bag_size(80)
    assert not _progress(doc.changes_now())


def test_with_a_move_to_the_storage(make):  # noqa: F811
    doc = make(**with_chest(MASK), counter_items=FULL)
    doc.set_bag_size(100)
    card = next(it.id for it in doc.bag if not doc.why_not_move(it.id))
    doc.move(card)
    done, _backup = S.save(doc)
    assert done.bag_size == 100 and len(done.storage) == 2


# ── the mod ────────────────────────────────────────────────────────────


def test_the_mod_stays_below_every_places_end():
    assert B.MOST < R.HARD_END
    (target,) = B.mod()["targets"]
    assert target["file"] == "inventory.pabgb"
    assert target["intents"] == [{
        "entry": "Character", "key": I.BAG, "op": "set",
        "field": "_maxSlotCount", "new": 1000}]


def test_the_mod_is_saved_as_a_file(tmp_path):
    path = tmp_path / B.MOD_FILE
    B.save_mod(path)
    assert json.loads(path.read_text(encoding="utf-8")) == B.mod()


def test_a_folder_that_cant_be_written_to_says_so(tmp_path):
    with pytest.raises(D.MakerError, match="stays as it was"):
        B.save_mod(tmp_path / "not there" / B.MOD_FILE)


@needs_game
def test_the_mod_names_a_field_the_game_has(cat):  # noqa: F811
    """The number it changes, in the game's own table."""
    assert cat.other_fields("inventory", I.BAG, ("_maxSlotCount",)) == \
        {"_maxSlotCount": 240}


# ── real saves ─────────────────────────────────────────────────────────


@needs_game
def test_the_size_in_a_real_save(cat, slot):  # noqa: F811
    doc = S.open_save(slot, cat)
    assert doc.bag_most == 240 and not doc.bag_note
    assert 50 <= doc.bag_size <= 1000
    s, things = doc.bag_setting(), [it.key for it in doc.bag]
    assert s.lo > max(doc.slot_of(it.id) for it in doc.bag)
    for n in dict.fromkeys((max(s.lo, 240), 1000)):
        doc = S.open_save(slot, cat)
        if n == doc.bag_size:
            continue
        doc.set_bag_size(n)
        only_the_size(doc)
        done, _backup = S.save(doc)
        assert bag_of(body(done)).int(FIELD) == n - 50
        assert [it.key for it in done.bag] == things
        assert done._bag_size() == min(n, 240)


def test_the_made_up_catalog_has_the_games_numbers():
    assert I.bag_room(Q.Catalog()) == (50, 240)


def test_the_games_table_is_read_once_for_a_place():
    """The page asks for the bag's size at every click, once per item."""
    class Counting(Q.Catalog):
        reads = 0
        broken = True

        def other_fields(self, stem, key, names):
            self.reads += 1
            return None if self.broken else \
                super().other_fields(stem, key, names)

    game = Counting()
    assert I.bag_room(game) is None and I.bag_room(game) is None
    assert game.reads == 2               # a failure isn't kept
    game.broken = False
    assert {I.bag_room(game) for _ in range(50)} == {(50, 240)}
    assert game.reads == 3
    assert I.bag_room(Q.Catalog()) == (50, 240)     # each game its own
