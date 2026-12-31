"""The sockets of gear and the abyss gear in them. On made-up saves, and on
real ones with the game's own tables (skipped without ``CDSE_TEST_SAVES`` and
``CDSE_GAME_DIR``; see ``test_save_editor_real``).
"""
from __future__ import annotations

import contextlib
import random
from dataclasses import replace

import pytest

from cdse.engine import save_editor as S
from cdse.engine import save_file as F
from cdse.engine import save_items as I
from cdse.engine import save_sockets as X
from tests import save_editor_synthetic as Y
from tests.test_save_editor_real import cat, slot  # noqa: F401 - fixtures
from tests.test_save_gear import (  # noqa: F401 - fixture
    CATALOG,
    by_number,
    folder,
    has_dlc,
    made,
    quick,
    worn,
)

pytestmark = pytest.mark.save_editor
FANG, CLAW, FEATHER = Y.FANG, Y.CLAW, Y.FEATHER


def places(*held, opened: int | None = None) -> dict:
    """The fields of a thing with these in its sockets."""
    opened = len(held) if opened is None else opened
    return {"_maxSocketCount": 5,
            **({"_validSocketCount": opened} if opened else {}),
            "_socketSaveDataList": [("ItemSocketSaveData", {
                "_currentEndurance": 55, "_itemKey": k} if k else {})
                for k in (*held, *(0,) * (5 - len(held)))]}


def sword(no: int, at: int, *held, **more) -> tuple[str, dict]:
    return Y.item(Y.SPIKED, no, 1, at, **places(*held, **more))


def inside(x: F.Obj) -> list[tuple]:
    return [(s.int("_itemKey"), s.int("_currentEndurance"))
            for s in x.list("_socketSaveDataList")]


def texts(doc: S.OpenSave) -> list[str]:
    return [c.text for c in doc.changes()]


def test_what_fits_and_how_many(folder):  # noqa: F811
    doc = made(folder, [sword(21, 0, FANG), Y.item(Y.HELM, 22, 1, 1),
                        Y.item(Y.OATS, 23, 4, 2)])
    assert X.most(CATALOG, Y.SPIKED) == 3 and not X.most(CATALOG, Y.OATS)
    # the claw fits, but nobody gets one in normal play
    assert X.fits(CATALOG, Y.SPIKED) == {FANG, CLAW}
    assert doc.for_sockets("bag/0") == {FANG: ""}
    assert X.fits(CATALOG, Y.HELM) == {FEATHER}
    assert doc.most_sockets("bag/0") == 3 and not doc.why_not_sockets("bag/0")
    assert "no sockets" in doc.why_not_sockets("bag/2")
    assert doc.why_not_sockets("bag/9")


def test_what_one_does_comes_without_what_all_say(monkeypatch):
    assert X.about(CATALOG, FANG) == ""
    monkeypatch.setattr(CATALOG, "item_text", lambda _n: (
        "Goes in a socket.<br/><br/>Fang I: Bites <b>hard</b>."),
        raising=False)
    assert X.about(CATALOG, FANG) == "Bites <b>hard</b>."


def test_one_goes_in_and_a_socket_opens(folder):  # noqa: F811
    doc = made(folder, [sword(21, 0, FANG)])
    doc.set_sockets("bag/0", (FANG, 0, FANG))
    assert texts(doc) == [
        "Spiked Sword: sockets Fang I → Fang I, empty, Fang I"]
    assert doc.item("bag/0").sockets == (FANG, 0, FANG)
    before = by_number(doc)[21]
    done, _ = S.save(doc)
    x = by_number(done)[21]
    # what was in keeps its wear, and nothing else is different
    assert inside(x) == [(FANG, 55), (None, None), (FANG, 65535),
                         (None, None), (None, None)]
    assert x.int("_validSocketCount") == 3
    assert [f.name for f, v, w in zip(
        x.type.fields, x.values, before.values, strict=True) if v != w] == [
        "_validSocketCount", "_socketSaveDataList"]
    assert inside(before)[2] == (None, None) and len(done.bag) == 1


def test_what_comes_out_goes_to_the_bag(folder):  # noqa: F811
    doc = made(folder, [sword(21, 0, FANG, FANG)])
    doc.set_sockets("bag/0", (0, 0))
    assert texts(doc) == [
        "Spiked Sword: sockets Fang I, Fang I → empty, empty",
        "Fang I: 2 added"]
    # one goes back in
    doc.set_sockets("bag/0", (0, FANG))
    assert texts(doc)[1:] == ["Fang I: 1 added"]
    done, _ = S.save(doc)
    x = {it.key: it for it in done.bag}
    assert x[Y.SPIKED].sockets == (0, FANG) and x[FANG].count == 1


def test_it_goes_on_the_stack_there_is_and_off_it_again(
        folder):  # noqa: F811
    doc = made(folder, [sword(21, 0, FANG), Y.item(FANG, 22, 7, 1)])
    doc.set("bag/1", S.COUNT, 9)
    doc.set_sockets("bag/0", (0,))
    assert doc.item("bag/1").count == 10
    change = next(c.id for c in doc.changes() if c.id.endswith(S.SOCKETS))
    doc.undo(change)
    assert doc.item("bag/1").count == 9 and len(doc.changes()) == 1
    doc.set_sockets("bag/0", (0,))
    doc.set("bag/1", S.COUNT, 5)            # fewer than there were
    doc.undo(change)
    assert doc.item("bag/1").count == 4     # the one that went back
    assert doc.item("bag/0").sockets == (FANG,)


def gems(doc: S.OpenSave, key: int = FANG) -> int:
    """How many of an abyss gear there are, wherever they are."""
    return sum(it.count for it in (*doc.bag, *doc.storage)
               if it.key == key) + sum(
        it.sockets.count(key) for it in (
            *doc.bag, *doc.storage, *doc.worn, *doc.special, *doc.key_items))


def take_back(doc: S.OpenSave, card: str, name: str) -> None:
    doc.undo(f"{card}|{name}")


@pytest.mark.parametrize("stack", [0, 7])
@pytest.mark.parametrize("way", [
    "undo stack", "undo sockets", "remove stack", "remove and back",
    "remove", "remove, undo stack", "store, undo sockets",
    "store, undo stack", "more, undo sockets", "more, undo stack"])
def test_none_is_lost_and_none_is_doubled(folder, way, stack):  # noqa: F811
    """Whatever half of the change is taken back, and after whatever."""
    doc = made(folder, [sword(21, 0, FANG), Y.item(Y.OATS, 23, 4, 2), *(
        [Y.item(FANG, 22, stack, 1)] if stack else [])],
        chest=[Y.item(Y.HIDE, 34, 9, 0)])
    all_of_them = gems(doc)
    assert all_of_them == stack + 1
    doc.set_sockets("bag/0", (0, 0))
    assert gems(doc) == all_of_them
    on = next(it.id for it in doc.bag if it.key == FANG)
    name = S.COUNT if stack else S.ADDED
    left = all_of_them
    if way.startswith("store"):
        if not stack:
            pytest.skip("what is new isn't moved")
        doc.move(on)
    if way.startswith("more"):
        doc.set(on, S.COUNT, doc.item(on).count + 5)
        left += 5 if way.endswith("sockets") else 0
    if way.startswith("remove"):
        doc.remove(on if way == "remove stack" else "bag/0")
        if way == "remove stack":
            left = 1                        # the one in the socket
        elif way == "remove and back":
            take_back(doc, "bag/0", S.REMOVED)
            assert doc.item("bag/0").sockets == (0, 0)
        elif way == "remove, undo stack":
            take_back(doc, on, name)
            left = stack                    # one went with the sword
    if way.endswith("undo stack") and "remove" not in way:
        take_back(doc, on, name)
        assert doc.item("bag/0").sockets == (FANG,)
    if way.endswith("undo sockets"):
        take_back(doc, "bag/0", S.SOCKETS)
    assert gems(doc) == left
    assert gems(doc.twin()) == left
    said = texts(doc)
    if said:
        done, _ = S.save(doc)
        assert gems(done) == left
        assert len(said) == len(set(said))


def _do_something(rng: random.Random, doc: S.OpenSave, first: dict,
                  *more: str) -> None:
    card = rng.choice([it.id for it in (*doc.bag, *doc.storage, *doc.worn)])
    do = rng.choice(("sockets", "sockets", "undo", "undo", "away", "remove",
                     "move", "wear", "take_off", *more))
    if do == "sockets":
        card = rng.choice(sorted(first))
        doc.set_sockets(card, tuple(rng.choice((0, k)) for k in first[card]))
    elif do == "undo":
        doc.undo(rng.choice(doc.changes()).id)
    elif do == "away":
        doc.bring_back(doc.discard())
    elif do == "less":
        doc.step(rng.choice([it.id for it in (*doc.bag, *doc.storage)
                             if it.key == FANG]), S.COUNT, -1)
    elif do != "remove" or rng.random() < .3:
        getattr(doc, do)(card)


@pytest.mark.parametrize("seed", range(12))
def test_none_is_doubled_when_the_player_lowers_stacks(
        folder, seed):  # noqa: F811
    rng = random.Random(seed)
    doc = made(folder, [sword(21, 0, FANG, FANG), sword(22, 1, 0, FANG), *(
        [Y.item(FANG, 24, 3, 3)] if seed % 2 else [])],
        [worn(Y.SPIKED, 11, 0, **places(FANG))],
        chest=[Y.item(Y.HIDE, 34, 9, 0)])
    first = {it.id: it.sockets for it in (*doc.bag, *doc.worn) if it.sockets}
    n = gems(doc)
    for _ in range(150):
        with contextlib.suppress(S.SaveProblem, IndexError):
            _do_something(rng, doc, first, "less", "less")
        assert gems(doc) <= n, texts(doc)
    doc.discard()
    assert gems(doc) == n


@pytest.mark.parametrize("seed", range(12))
def test_whatever_is_done_in_whatever_order(folder, seed):  # noqa: F811
    """The abyss gear of the save is always somewhere: in a socket, in the
    bag or the storage, or in what the player deletes."""
    rng = random.Random(seed)
    doc = made(folder, [sword(21, 0, FANG, FANG), sword(22, 1, 0, FANG),
                        Y.item(Y.OATS, 23, 4, 2), *(
        [Y.item(FANG, 24, 3, 3)] if seed % 2 else [])],
        [worn(Y.SPIKED, 11, 0, **places(FANG))],
        chest=[Y.item(Y.HIDE, 34, 9, 0)])
    first = {it.id: it.sockets for it in (*doc.bag, *doc.worn) if it.sockets}

    def deleted() -> int:
        return sum(doc._edits.get((c, S.SOCKETS), first[c]).count(FANG)
                   if c in first else doc._in_save(c).count
                   for c in doc._gone if c in first
                   or doc._in_save(c).key == FANG)
    n, done = gems(doc), 0
    for _ in range(150):
        try:
            _do_something(rng, doc, first)
        except (S.SaveProblem, IndexError):     # there may be no change
            continue
        done += 1
        assert gems(doc) + deleted() == n, (done, texts(doc))
    assert done > 40
    n -= deleted()
    if doc.changes():
        doc, _ = S.save(doc)
        assert gems(doc) == n


def test_the_players_own_count_stays(folder):  # noqa: F811
    doc = made(folder, [sword(21, 0, FANG), Y.item(FANG, 22, 7, 1)])
    doc.set("bag/1", S.COUNT, 6)
    doc.set_sockets("bag/0", (0,))
    assert doc.item("bag/1").count == 7
    doc.set_sockets("bag/0", (FANG,))
    assert doc.item("bag/1").count == 6 and len(doc.changes()) == 1
    # taken off the stack by the player, and then the stack is as it was
    doc.set_sockets("bag/0", (0,))
    doc.set("bag/1", S.COUNT, 2)
    take_back(doc, "bag/1", S.COUNT)
    assert not doc.changes() and gems(doc) == 8


@pytest.mark.parametrize("stack", [0, 7])
@pytest.mark.parametrize(("typed", "left"), [
    ((), 0), (("-", "+"), 0), (("-",), -1), (("1", "12"), 4)])
def test_the_count_of_the_stack_is_changed_in_between(
        folder, stack, typed, left):  # noqa: F811
    """A number that is typed is a smaller one at first."""
    doc = made(folder, [sword(21, 0, FANG), *(
        [Y.item(FANG, 22, stack, 1)] if stack else [])])
    doc.set_sockets("bag/0", (0,))
    on = next(it.id for it in doc.bag if it.key == FANG)
    if not stack:                           # it is never fewer than one
        left = {("-", "+"): 1, ("-",): 0, ("1", "12"): 11}.get(typed, left)
    for t in typed:
        if t in "-+":
            doc.step(on, S.COUNT, 1 if t == "+" else -1)
        else:
            doc.set_text(on, S.COUNT, t)
    take_back(doc, "bag/0", S.SOCKETS)
    assert doc.item("bag/0").sockets == (FANG,)
    assert gems(doc) == stack + 1 + left


def test_two_things_and_a_stack_the_player_lowers(folder):  # noqa: F811
    doc = made(folder, [sword(21, 0, FANG, FANG), sword(22, 1, FANG)])
    doc.set_sockets("bag/0", (0, 0))
    doc.set_sockets("bag/1", (0,))
    doc.step(next(it.id for it in doc.bag if it.added), S.COUNT, -1)
    take_back(doc, "bag/0", S.SOCKETS)
    assert gems(doc) == 2                   # one of the three is deleted
    take_back(doc, "bag/1", S.SOCKETS)
    assert gems(doc) == 3 and not doc.changes()


def test_a_new_one_put_as_it_was_and_another_language(
        folder, monkeypatch):  # noqa: F811
    doc = made(folder)
    known = I.offers(CATALOG).items
    monkeypatch.setitem(known, Y.SPIKED, replace(
        known[Y.SPIKED], opened=3))
    card = doc.add(Y.SPIKED)
    doc.set_sockets(card, (0, 0, 0))
    doc.set_sockets(card, (FANG, 0, 0))
    assert len(texts(doc)) == 1 and "Fang I" in doc.item(card).about
    monkeypatch.setitem(known, Y.SPIKED, replace(
        known[Y.SPIKED], warning="Achtung"))    # its texts are read again
    assert len(texts(doc)) == 1


def test_two_things_and_one_stack(folder):  # noqa: F811
    doc = made(folder, [sword(21, 0, FANG, FANG), sword(22, 1, FANG)])
    doc.set_sockets("bag/0", (0, 0))
    doc.set_sockets("bag/1", (0,))
    assert texts(doc)[-1] == "Fang I: 3 added"
    take_back(doc, "bag/0", S.SOCKETS)
    assert texts(doc) == ["Spiked Sword: sockets Fang I → empty",
                          "Fang I: 1 added"]
    doc.set_sockets("bag/0", (0, FANG))
    was = doc.discard()
    doc.bring_back(was)
    take_back(doc, next(it.id for it in doc.bag if it.added), S.ADDED)
    assert not doc.changes() and gems(doc) == 3


def test_one_that_nobody_gets_moves_with_its_wear(folder):  # noqa: F811
    doc = made(folder, [sword(21, 0, 604, 0)])
    doc.set_sockets("bag/0", (0, 604))
    done, _ = S.save(doc)
    assert inside(by_number(done)[21])[:2] == [(None, None), (604, 55)]


def test_what_a_quick_slot_has_a_copy_of(folder):  # noqa: F811
    doc = made(folder, [sword(21, 0, FANG)], held=[quick(5, Y.SPIKED, 21)])
    assert "quick slot" in doc.why_not_sockets("bag/0")


def test_nothing_comes_out_without_room(folder):  # noqa: F811
    doc = made(folder, [sword(21, 0, FANG), *(
        Y.item(Y.GEM, 100 + i, 1, i) for i in range(1, 50))])
    with pytest.raises(S.SaveProblem, match="Fang I would go to your bag"):
        doc.set_sockets("bag/0", (0,))
    assert not doc.changes() and doc.item("bag/0").sockets == (FANG,)
    doc.set_sockets("bag/0", (FANG, FANG))      # that needs none
    assert len(doc.changes()) == 1


def test_what_nobody_can_get_again_stays_in(folder):  # noqa: F811
    doc = made(folder, [sword(21, 0, 604)])
    with pytest.raises(S.SaveProblem, match="would go to your bag"):
        doc.set_sockets("bag/0", (FANG,))
    doc.set_sockets("bag/0", (604, FANG))
    assert len(doc.changes()) == 1


@pytest.mark.parametrize("held", [
    (FEATHER,), (Y.OATS,), (99999,), (), (FANG, 0, 0, 0)])
def test_what_does_not_go(folder, held):  # noqa: F811
    doc = made(folder, [sword(21, 0, FANG)])
    with pytest.raises(S.SaveProblem):
        doc.set_sockets("bag/0", held)
    assert not doc.changes()


def test_worn_gear(folder):  # noqa: F811
    doc = made(folder, gear=[worn(Y.SPIKED, 11, 0, **places(FANG))])
    doc.set_sockets("worn/0", (0, FANG))
    assert doc.worn[0].sockets == (0, FANG)
    done, _ = S.save(doc)
    assert done.worn[0].sockets == (0, FANG)
    assert not done.bag                     # it only changed its socket


@pytest.mark.parametrize("deed", ["off", "on", "store", "remove", "seen"])
def test_together_with_what_moves_it(folder, deed, monkeypatch):  # noqa: F811
    has_dlc(monkeypatch, True)
    doc = made(folder, [Y.item(Y.SPIKED, 21, 1, 0, _isNewMark=1,
                               **places(FANG))],
        [worn(Y.SPIKED, 11, 0, **places(FANG))],
        chest=[Y.item(Y.HIDE, 34, 9, 0)])
    card = "worn/0" if deed == "off" else "bag/0"
    doc.set_sockets(card, (FANG, FANG, 0))
    {"off": lambda: doc.take_off(card), "on": lambda: doc.wear(card),
     "store": lambda: doc.move(card), "remove": lambda: doc.remove(card),
     "seen": doc.mark_seen}[deed]()
    done, _ = S.save(doc)
    x = by_number(done).get(11 if deed == "off" else 21)
    assert deed == "remove" if x is None else inside(x)[:3] == [
        (FANG, 55), (FANG, 65535), (None, None)]


def test_a_new_one(folder):  # noqa: F811
    doc = made(folder)
    card = doc.add(Y.SPIKED, 4)
    assert doc.item(card).sockets == (FANG,)
    doc.set_sockets(card, (0, FANG, 0))
    assert doc.item(card).sockets == (0, FANG, 0) and not doc.item(card).about
    assert texts(doc)[1:] == [
        "Spiked Sword: sockets Fang I → empty, Fang I, empty"]
    doc.undo(f"{card}|{S.SOCKETS}")
    assert doc.item(card).sockets == (FANG,) and len(texts(doc)) == 1
    doc.set_sockets(card, (0, FANG, 0))
    done, _ = S.save(doc)
    x = stored_one(done)
    assert inside(x)[:3] == [(None, None), (FANG, 65535), (None, None)]
    assert x.int("_validSocketCount") == 3 and done.bag[0].refine == 4


def stored_one(doc: S.OpenSave) -> F.Obj:
    return next(x for x in by_number(doc).values()
                if x.int("_itemKey") == Y.SPIKED)


def test_copies_and_unknown_ones_are_left_alone(folder):  # noqa: F811
    doc = made(folder, [sword(21, 0, FANG), sword(22, 1, FANG, opened=0),
                        Y.item(Y.SPIKED, 23, 1, 2), sword(21, 3, FANG)])
    for card in ("bag/0", "bag/1", "bag/2"):
        assert doc.why_not_sockets(card)
        with pytest.raises(S.SaveProblem):
            doc.set_sockets(card, (0,))


def test_changes_go_away_and_come_back(folder):  # noqa: F811
    doc = made(folder, [sword(21, 0, FANG)])
    doc.set_sockets("bag/0", (0,))
    said = texts(doc)
    was = doc.discard()
    assert not doc.changes() and doc.item("bag/0").sockets == (FANG,)
    doc.bring_back(was)
    assert texts(doc) == said and texts(doc.twin()) == said
    doc.set_sockets("bag/0", (FANG,))
    assert not doc.changes()


# ── real saves ─────────────────────────────────────────────────────────


def test_every_real_one_fits(cat, slot):  # noqa: F811
    doc = S.open_save(slot, cat)
    for it in (*doc.bag, *doc.storage, *doc.worn):
        assert len(it.sockets) <= X.most(cat, it.key)
        held = set(filter(None, it.sockets))
        assert held <= X.fits(cat, it.key)


def test_a_real_save_is_written(cat, slot, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setattr(S, "backups_folder", lambda: tmp_path / "backups")
    monkeypatch.setattr(S, "game_running", lambda: False)
    I.offers(cat)
    doc = S.open_save(slot, cat)
    wanted = {}
    for it in (*doc.worn, *doc.bag, *doc.storage):
        if doc.why_not_sockets(it.id) or len(wanted) == 12:
            continue
        can = sorted(k for k, why in doc.for_sockets(it.id).items()
                     if not why)
        if not can:
            continue
        held = tuple(can[(i + len(wanted)) % len(can)]
                     for i in range(doc.most_sockets(it.id)))
        try:
            doc.set_sockets(it.id, held)
        except S.SaveProblem as e:
            assert "bag" in str(e)
            continue
        wanted[doc._no_of(it.id)] = held
    if not wanted:
        pytest.skip("nothing in this save has sockets")
    done, _ = S.save(doc)
    for no, held in wanted.items():
        x = next(x for b in done._body.blocks if b.type.name in (
            "InventorySaveData", "EquipmentSaveData", "MercenaryClanSaveData")
            for x in b.walk() if x.type.name == "ItemSaveData"
            and x.int("_itemNo") == no)
        assert tuple(k for k, _w in inside(x)[:len(held)]) == held
        assert x.int("_validSocketCount") == len(held)
