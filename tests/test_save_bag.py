"""How many slots the bag has: what may be chosen, what is written, what
counts for new things and for rewards, and the mod for more than 240. On
made-up saves, and on real ones with the game's own tables (skipped without
``CDSE_TEST_SAVES`` and ``CDSE_GAME_DIR``; see ``test_save_editor_real``).
"""
from __future__ import annotations

import hashlib
import json
import re
import struct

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
    assert (s.value, s.original, s.lo, s.hi) == (50, 50, 50, 240)
    doc.set_bag_size(200)
    assert doc.bag_change and doc.bag_next == 200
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
    done = S.save(done)[0]
    assert bag_of(body(done)).int(FIELD) == 190
    with pytest.raises(S.SaveProblem, match="stops at 240"):
        done.bag_setting()


@pytest.mark.parametrize("n", [49, 0, -1, 241, 1000, 1460])
def test_never_too_small_or_too_big(make, n):  # noqa: F811
    doc = make()
    with pytest.raises(D.BadValue):
        doc.set_bag_size(n)
    assert not doc.changes()


#: what CDUMM's plugin gives the game with the mod
ON = (810, 1000)


def test_with_the_mod_on(make):  # noqa: F811
    doc = make()
    assert not doc.bag_mod and doc.bag_with_mod == 810
    doc.set_bag_size(100)
    assert doc.bag_with_mod == 860
    cat_ = doc._catalog
    cat_.served = ON
    # an open save keeps what it was opened with
    assert doc.bag_size == 50 and doc.twin().bag_next == 100
    doc = S.open_save(doc.slot, cat_)
    assert doc.bag_mod and (doc.bag_size, doc.bag_most) == (810, 1000)
    assert doc._bag_size() == 810 and doc.fill().size == 810
    assert doc.bag_with_mod == 810
    s = doc.bag_setting()
    assert (s.value, s.lo, s.hi) == (810, 810, 1000)
    doc.set_bag_size(1000)
    assert changes(doc) == ["Bag: 810 \u2192 1,000 slots"]
    only_the_size(doc)
    done, _backup = S.save(doc)
    # the save asks for no more than the game gives by itself
    assert bag_of(body(done)).int(FIELD) == 190
    assert done.bag_size == 1000
    cat_.served = None
    assert S.open_save(done.slot, cat_).bag_size == 240


def test_a_mod_that_only_raises_the_most(make):  # noqa: F811
    doc = make()
    doc._catalog.served = 50, 1000
    doc = S.open_save(doc.slot, doc._catalog)
    assert doc.bag_mod and (doc.bag_size, doc.bag_most) == (50, 240)


def test_a_table_that_gives_no_more_is_no_mod(make):  # noqa: F811
    doc = make()
    doc._catalog.served = 60, 240
    assert not S.open_save(doc.slot, doc._catalog).bag_mod


def test_things_past_240_count_with_the_mod(make):  # noqa: F811
    doc = make(counter_items=FAR)
    doc._catalog.served = ON
    doc = S.open_save(doc.slot, doc._catalog)
    assert doc.bag_past == 1 and doc._bag_for_quests().first == 0
    assert doc.bag_setting().lo == 810


def test_a_save_that_asks_for_too_much(make):  # noqa: F811
    """As an older mod made them: the game gives it 240."""
    doc = make()
    doc._more_slots = 201
    assert doc.bag_size == doc._bag_size() == 240
    with pytest.raises(S.SaveProblem, match="stops at 240"):
        doc.bag_setting()


def test_nothing_stands_past_the_end(make):  # noqa: F811
    doc = make(counter_items=[Y.item(Y.GEM, 400, 1, 99)])
    s = doc.bag_setting()
    assert (s.value, s.original, s.lo) == (100, 50, 100)
    with pytest.raises(D.BadValue):
        doc.set_bag_size(99)                # that thing would be past it
    doc.set_bag_size(100)
    doc.set_bag_size(50)                    # as it was is always right
    assert not doc.changes()


def test_past_all_the_game_gives_only_the_most_is_left(make):  # noqa: F811
    doc = make(counter_items=FAR)
    assert doc.bag_past == 1
    s = doc.bag_setting()
    assert (s.value, s.original, s.lo, s.hi) == (240, 50, 240, 240)
    doc.set_bag_size(240)
    done, _backup = S.save(doc)
    assert done.bag_size == 240 and done.bag_past == 1


def test_a_move_doesnt_free_the_last_slot(make):  # noqa: F811
    doc = make(**with_chest(MASK), counter_items=[
        *FULL[:-1], Y.item(Y.GEM, 400, 1, 199)])
    far = doc.in_slot(199)
    doc.move(far)
    assert doc.bag_past == 0 and doc.bag_setting().lo == 200


def test_a_save_that_isnt_known(make, monkeypatch):  # noqa: F811
    doc = make()
    monkeypatch.setattr(I, "bag_room", lambda _c: None)
    assert "doesn't know" in doc.bag_note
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
    doc.set_bag_size(240)
    with pytest.raises(S.SaveProblem, match="first 240 slots"):
        doc.add(Y.AXE)
    # with the mod there is room
    doc._catalog.served = ON
    doc = S.open_save(doc.slot, doc._catalog)
    assert doc.slot_of(doc.add(Y.AXE)) == 240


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
    """Something stands past the 240 slots, so the bag may once have had
    more."""
    doc = make(counter_items=[Y.item(Y.GEM, 400 + i, 1, 14 + i)
                              for i in range(226)] + [
                                  Y.item(Y.GEM, 700, 1, 299)])
    doc.set_bag_size(240)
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
        "field": field, "new": new} for field, new in (
            ("_defaultSlotCount", 810), ("_maxSlotCount", 1000))]


def test_the_mod_is_saved_as_a_file(tmp_path):
    path = tmp_path / B.MOD_FILE
    B.save_mod(path)
    assert json.loads(path.read_text(encoding="utf-8")) == B.mod()


def test_a_folder_that_cant_be_written_to_says_so(tmp_path):
    with pytest.raises(D.MakerError, match="couldn't be written"):
        B.save_mod(tmp_path / "not there" / B.MOD_FILE)


@needs_game
def test_the_mod_goes_with_the_games_numbers(cat):  # noqa: F811
    """The numbers it changes, in the game's own table and the DLC's."""
    assert I.bag_room(cat) == (B._START, B._MOST) == (50, 240)
    dlc = D._peek_table(cat.game_dir, "inventory", cat._roots, True)
    if dlc is not None and dlc.has(I.BAG):
        assert D._fields_of(dlc, I.BAG, I.ROOM_FIELDS) == dict(
            zip(I.ROOM_FIELDS, (50, 240), strict=True))


# ── whether a mod is on ────────────────────────────────────────────────

EXE = b"the game"
NAME = "gamedata/binarystaticinfo__/bin/{}.staticinfobody"


def served(game, bodies: dict[str, bytes], *, size=8, sha="") -> None:
    """What CDUMM leaves in the game's folder for its plugin."""
    folder = game / "bin64"
    files = folder / "cdumm" / "files"
    lines = [f"cdumm-runtime-manifest\tv=1\texe_size={size}\tpaver=1"]
    for stem, data in bodies.items():
        path = files / NAME.format(stem)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        got = sha or hashlib.sha256(data).hexdigest()
        lines.append("\t".join(
            (NAME.format(stem), NAME.format(stem), str(len(data)), got)))
    (folder / "CrimsonDesert.exe").write_bytes(EXE)
    (folder / "CdummRuntime.asi").write_bytes(b"")
    (folder / "cdumm" / "manifest.tsv").write_text("\n".join(lines) + "\n")


def test_only_what_the_plugin_takes_counts(tmp_path):
    assert D.served_tables(tmp_path, "inventory") == {}
    both = {"inventory": b"a", "inventory.dlc_01": b"b"}
    served(tmp_path, {**both, "iteminfo": b"c", "inventoryx": b"d"})
    assert D.served_tables(tmp_path, "inventory") == both
    served(tmp_path, both, size=9)              # for another game version
    assert D.served_tables(tmp_path, "inventory") == {}
    served(tmp_path, both, sha="0" * 64)        # a file that was changed
    assert D.served_tables(tmp_path, "inventory") == {}
    served(tmp_path, both)
    (tmp_path / "bin64" / "CdummRuntime.asi").unlink()
    assert D.served_tables(tmp_path, "inventory") == {}


def test_nothing_outside_its_folder_is_read(tmp_path):
    served(tmp_path, {"inventory": b"a"})
    (tmp_path / "bin64" / "x.staticinfobody").write_bytes(b"a")
    path = tmp_path / "bin64" / "cdumm" / "manifest.tsv"
    name = NAME.format("inventory")
    path.write_text(path.read_text().replace(
        f"{name}\t{name}", f"{name}\t../../x.staticinfobody"))
    assert D.served_tables(tmp_path, "inventory") == {}


@needs_game
def test_the_mod_is_seen_in_the_games_folder(cat, tmp_path, monkeypatch):  # noqa: F811
    """With the game's own tables, changed as the mod does."""
    bodies = {}
    for dlc in (False, True):
        table = D._peek_table(cat.game_dir, "inventory", cat._roots, dlc)
        if table is None or not table.has(I.BAG):
            continue
        at, size = table.record(I.BAG).span
        record, found = re.subn(
            b"\x32\x00(.{4})\xf0\x00",
            lambda m: struct.pack("<H4sH", 810, m[1], 1000),
            table.body[at:at + size], flags=re.DOTALL)
        assert found == 1
        bodies["inventory.dlc_01" if dlc else "inventory"] = \
            table.body[:at] + record + table.body[at + size:]
    assert B.with_mods(cat) is None
    seen = {}
    monkeypatch.setattr(D, "served_tables", lambda _game, _stem: seen)
    seen.update(bodies)
    assert B.with_mods(cat) == (810, 1000)
    if len(bodies) == 2:                    # the game goes by the DLC's
        del seen["inventory.dlc_01"]
        assert B.with_mods(cat) is None
    seen.clear()
    seen.update(dict.fromkeys(bodies, b"no table"))
    assert B.with_mods(cat) is None


# ── real saves ─────────────────────────────────────────────────────────


@needs_game
def test_the_size_in_a_real_save(cat, slot):  # noqa: F811
    doc = S.open_save(slot, cat)
    assert doc.bag_most == 240 and not doc.bag_note
    assert 50 <= doc.bag_size <= 240
    if doc.bag_size == 240:
        with pytest.raises(S.SaveProblem, match="stops at 240"):
            doc.bag_setting()
        return
    things = [it.key for it in doc.bag]
    doc.set_bag_size(240)
    only_the_size(doc)
    done, _backup = S.save(doc)
    assert bag_of(body(done)).int(FIELD) == 190
    assert [it.key for it in done.bag] == things
    assert done._bag_size() == 240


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
