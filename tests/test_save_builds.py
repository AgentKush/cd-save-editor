"""The sets of gear to load (``cdse.engine.save_builds``): on made-up saves,
and on real ones with the game's own tables (skipped without
``CDSE_TEST_SAVES`` and ``CDSE_GAME_DIR``; see ``test_save_editor_real``).
"""
from __future__ import annotations

from collections import Counter

import pytest

from cdse.engine import save_builds as V
from cdse.engine import save_editor as S
from cdse.engine import save_gear as G
from cdse.engine import save_items as I
from cdse.engine import save_sockets as K
from tests import save_editor_synthetic as Y
from tests.test_save_editor_real import cat, slot  # noqa: F401 - fixtures
from tests.test_save_gear import (  # noqa: F401 - a fixture among them
    BAG,
    GEAR,
    by_number,
    by_slot,
    folder,
    made,
    worn,
)

pytestmark = pytest.mark.save_editor


def a_build(*pieces: V.Piece) -> V.Build:
    return V.Build("mine", "Me", 2026, 12, "https://example.com", pieces)


def test_each_set_is_as_it_should_be():
    assert len({b.id for b in V.BUILDS}) == len(V.BUILDS)
    for b in V.BUILDS:
        slots = [p.slot for p in b.pieces]
        assert len(set(slots)) == len(slots) and b.url.startswith("https://")


def test_what_the_player_has_is_used_first(folder):  # noqa: F811
    doc = made(folder, BAG, GEAR)
    build = a_build(V.Piece(V.WEAPON, Y.SWORD), V.Piece(V.SHIELD, Y.SHIELD),
                    V.Piece(V.RING_2, Y.RING), V.Piece(V.HELM, Y.PEARL_HAT))
    got = {o.piece.key: o for o in doc.look_at_build(build)}
    assert got[Y.SWORD].state == V.WORN and got[Y.SWORD].card == "worn/0"
    assert got[Y.SHIELD].state == V.HAS and got[Y.SHIELD].card == "bag/4"
    # a ring that is worn stays on its finger
    assert got[Y.RING].state == V.WORN and got[Y.RING].piece.slot == V.RING
    # and what comes from a preorder is never given
    assert got[Y.PEARL_HAT].state == V.NOT and got[Y.PEARL_HAT].why
    assert not doc.changes()
    left = doc.load_build(build)
    assert [o.piece.key for o in left] == [Y.PEARL_HAT]
    assert doc.wearing(V.WEAPON).refine == 10
    assert doc.wearing(V.SHIELD).refine == 10
    assert by_slot(S.save(doc)[0]) == by_slot(doc)


def test_a_set_with_its_abyss_gear(folder):  # noqa: F811
    doc = made(folder, BAG, GEAR, chest=[])
    left = doc.load_build(a_build(
        V.Piece(V.WEAPON, Y.SPIKED, (Y.FANG, Y.FEATHER, Y.FANG))),
        refine=False)
    # what doesn't fit is said, and the rest is put in
    assert len(left) == 1 and "Feather I" in left[0].why
    it = doc.wearing(V.WEAPON)
    assert it.key == Y.SPIKED and it.sockets == (Y.FANG, Y.FANG)
    assert it.refine < 10
    done = S.save(doc)[0]
    assert done.wearing(V.WEAPON).sockets == it.sockets
    # the same again changes nothing
    done.load_build(a_build(V.Piece(V.WEAPON, Y.SPIKED, (Y.FANG, Y.FANG))),
                    refine=False)
    assert not done.changes()


class WithFists(Y.FakeCatalog):
    """The same with a two-handed sword and the bare hands."""

    def __init__(self):
        self.records = self.records | {
            GREAT: Y._record("Great Sword", stack=1, levels=11, kind=56,
                             gear=9006, tribes=(Y.HIS,)),
            G.FISTS[1]: Y._record("Ordinary Gloves", stack=1, gear=9006,
                               bag=G.WAITING, tribes=(Y.HIS,))}

    def other_fields(self, stem, key, names):
        got = super().other_fields(stem, key, names) \
            if (stem, key) != ("inventory", G.WAITING) else dict.fromkeys(
                names, 5)
        if stem == "equipslotinfo":
            got["_list"].append({"m0": {"m0": [9006], "m2": G.TWO_HANDS}})
        return got


GREAT = 960


def test_bare_hands_make_way_for_a_two_handed_weapon(folder):  # noqa: F811
    doc = made(folder, [Y.item(GREAT, 41, 1, 0)], [
        *GEAR, worn(G.FISTS[1], 42, G.TWO_HANDS)], catalog=WithFists(),
        waiting=[Y.item(G.FISTS[4], 43, 1, 0)])
    # the slot counts as empty, whatever else is changed
    assert not doc.wearing(G.TWO_HANDS) and len(doc.worn) == 2
    doc.set("worn/0", S.REFINE, 5)
    done = S.save(doc)[0]
    assert by_number(done)[42].int("_slotNo") == G.TWO_HANDS
    done.wear("bag/0")
    armed = S.save(done)[0]
    assert armed.wearing(G.TWO_HANDS).key == GREAT
    assert armed._fists[1][0] == armed._path[0]
    assert by_number(armed)[42].int("_slotNo") == 1     # the first free one
    assert by_number(armed).keys() == by_number(doc).keys()
    # and they are back once the weapon is off
    armed.take_off(armed.wearing(G.TWO_HANDS).id)
    last = S.save(armed)[0]
    assert last._fists[1][0] != last._path[0]
    assert by_number(last)[42].int("_slotNo") == G.TWO_HANDS
    assert last.bag[0].key == GREAT and by_number(last)[43]


def test_every_piece_is_in_the_game_and_fits(cat):  # noqa: F811
    for b in V.BUILDS:
        for p in b.pieces:
            assert len(p.gear) <= K.most(cat, p.key), (b.id, p)
            assert set(p.gear) <= K.fits(cat, p.key), (b.id, p)


@pytest.mark.parametrize("build", V.builds_for(G.KLIFF), ids=lambda b: b.id)
def test_a_set_in_a_real_save(cat, slot, build):  # noqa: F811
    doc = S.open_save(slot, cat)
    told = {o.piece.key for o in doc.look_at_build(build)
            if o.state == V.NOT}
    if not doc.dlc_access(*I.DLC_TABLES).open:  # its abyss gear stays out
        told |= {p.key for p in build.pieces
                 if any(I.needs_dlc(cat, k) for k in p.gear)}
    left = doc.load_build(build)
    assert {o.piece.key for o in left} == told, [o.why for o in left]
    on = sorted((it.key, it.refine, it.sockets) for it in doc.worn)
    for p in build.pieces:
        assert p.key in told or any(
            it.key == p.key and not Counter(p.gear) - Counter(it.sockets)
            for it in doc.worn), p
    if not doc.changes():                       # the DLC's, which isn't there
        return
    was = by_number(doc)
    fists = [x for x in was.values() if x.int("_itemKey") == G.FISTS[1]]
    done = S.save(doc)[0]
    now = by_number(done)
    assert sorted((it.key, it.refine, it.sockets) for it in done.worn) == on
    assert was.keys() <= now.keys()         # nothing gets lost
    # bare hands are worn exactly when there is no two-handed weapon
    assert len(fists) == 1 and not done._bare_hands()
    assert (done._fists[1][0] == done._path[0]) == (
        done.wearing(G.TWO_HANDS) is not None)
