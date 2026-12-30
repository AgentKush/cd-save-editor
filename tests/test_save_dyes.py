"""The colours that gear is dyed in. On made-up saves, and on real ones with
the game's own tables (skipped without ``CDSE_TEST_SAVES`` and
``CDSE_GAME_DIR``; see ``test_save_editor_real``).
"""
from __future__ import annotations

import pytest

from cdse.engine import save_dyes as D
from cdse.engine import save_editor as S
from cdse.engine import save_file as F
from tests import save_editor_synthetic as Y
from tests.test_save_editor_real import cat, slot  # noqa: F401 - fixtures
from tests.test_save_gear import (  # noqa: F401 - fixture
    CATALOG,
    by_number,
    folder,
    has_dlc,
    worn,
)

pytestmark = pytest.mark.save_editor

RED, BLUE = 501, 502
#: greys, then five shades of twenty
_COLOURS = tuple(0x100000 * (i % 16) + i for i in range(109))
ROW, NOW_ROW = [
    [(name, "int8", 0, 1), ("_dyeColorR", "uint8", 0, 1),
     ("_dyeColorG", "uint8", 0, 1), ("_dyeColorB", "uint8", 0, 1),
     ("_dyeColorA", "uint8", 0, 1), ("_grimeOpacity", "int8", 0, 1),
     ("_dyeColorGroupInfoKey", "DyeColorGroupInfoKey", 0, 4),
     ("_texturePalleteKey", "uint16", 0, 2),
     ("_disableSymbol", "int8", 0, 1), *more]
    for name, more in (("_dyeSlotNo", ()), ("_dyeSlotNoOrGroupNo", (
        ("_dyeingColorPalleteInfoKey", "uint16", 0, 2),)))]


def types(row=NOW_ROW) -> list:
    """The types of a save in which something was dyed, or wasn't."""
    out = [(n, [*f[:-1], (D.LIST, Y.OBJ, 6, 0), f[-1]]
            if n == "ItemSaveData" else f) for n, f in Y.TYPES]
    return out + ([("ItemDyeSaveData", row)] if row else [])


class Paints:
    """The dyes of a made-up game."""

    dyes = (D.Dye(RED, "Red Dye", _COLOURS),
            D.Dye(BLUE, "Blue Dye", tuple(c ^ 0xFF for c in _COLOURS)))
    dye = D.Book.dye

    def parts(self, key):
        return {0: "metal", 1: "cloth", 4: ""} if key in (
            Y.HELM, Y.SPIKED) else {}


@pytest.fixture
def paints(monkeypatch):
    has_dlc(monkeypatch, True)
    monkeypatch.setattr(D, "load_dyes", lambda _c: Paints())
    monkeypatch.setattr(D, "dyeable", lambda _c, key: key in (
        Y.HELM, Y.SPIKED, Y.SHIELD))


def row(part: int = 0, colour: int | None = None, dye: int = RED, *,
        name: str = "_dyeSlotNoOrGroupNo", **more) -> tuple[str, dict]:
    has = {name: part} if part else {}
    if colour is not None:
        has |= {n: v for n, v in zip(D._CHANNELS, colour.to_bytes(3, "big"),
                                     strict=True) if v}
        has |= {"_dyeColorA": 255, "_dyeColorGroupInfoKey": dye}
    return "ItemDyeSaveData", has | more


def helm(no: int, at: int, *rows) -> tuple[str, dict]:
    return Y.item(Y.HELM, no, 1, at, **({D.LIST: list(rows)} if rows else {}))


def made(folder, bag=(), gear=(), of=NOW_ROW) -> S.OpenSave:  # noqa: F811
    Y.write_slot(folder, save=body(bag, gear, of))
    return S.open_save(S.Slot("Slot 0", folder), CATALOG)


def body(bag=(), gear=(), of=NOW_ROW) -> bytes:
    return Y.body([
        ("EquipmentSaveData", {"_list": list(gear), "_useItemSaveList": []}),
        ("InventorySaveData", {"_platformUniqueId": 1, "_inventorylist": [
            Y.chest([Y.item(Y.HIDE, 34, 9, 6)]),
            ("InventoryElementSaveData", {
                "_inventoryKey": 2, "_varyExpandSlotCount": 0,
                "_itemList": list(bag)})]}),
        ("StoreSaveData", {"_flags": b"\1\0\2\0"}), Y.camp(lv0=1)],
        types(of))


def rows(x: F.Obj) -> list[dict]:
    """What the save has of each part."""
    return [{f: int.from_bytes(v, "little") for f, v in zip(
        r.type.index, r.values, strict=True) if v is not None}
        for r in x.list(D.LIST)]


def texts(doc: S.OpenSave) -> list[str]:
    return [c.text for c in doc.changes()]


@pytest.mark.parametrize("of", [ROW, NOW_ROW])
def test_something_is_dyed_as_the_game_does_it(
        folder, paints, of):  # noqa: F811
    doc = made(folder, [helm(21, 0)], of=of)
    assert not doc.why_not_dye("bag/0") and doc.item("bag/0").dyes == ()
    red, blue = _COLOURS[80], Paints.dyes[1].colours[3]
    doc.set_dyes("bag/0", {4: (BLUE, blue), 0: (RED, red)})
    assert texts(doc) == ["Shadow Helm: new colours"]
    assert doc.new_dyes == {"bag/0"}
    before = by_number(doc)[21]
    done, _ = S.save(doc)
    x, name = by_number(done)[21], of[0][0]
    assert rows(x) == [row(0, red)[1], row(4, blue, BLUE, name=name)[1]]
    assert [f.name for f, v, w in zip(
        x.type.fields, x.values, before.values, strict=True)
        if v != w] == [D.LIST]
    assert done.item("bag/0").dyes == ((0, (RED, red)), (4, (BLUE, blue)))


def test_what_else_a_dyer_did_stays(folder, paints):  # noqa: F811
    old = _COLOURS[70], _COLOURS[71]
    doc = made(folder, [helm(
        21, 0, row(4, old[0], _grimeOpacity=0, _disableSymbol=1),
        row(1, old[1]), row(0, None, _texturePalleteKey=9))])
    assert dict(doc.item("bag/0").dyes) == {4: (RED, old[0]),
                                            1: (RED, old[1])}
    doc.set_dyes("bag/0", {0: (RED, _COLOURS[9])})
    done, _ = S.save(doc)
    # the row that has nothing left is gone, and the order stays
    assert rows(by_number(done)[21]) == [
        {"_dyeSlotNoOrGroupNo": 4, "_grimeOpacity": 0, "_disableSymbol": 1},
        {**row(0, _COLOURS[9])[1], "_texturePalleteKey": 9}]


def test_without_any_colour_there_is_no_list(folder, paints):  # noqa: F811
    doc = made(folder, [helm(21, 0, row(1, _COLOURS[3]))])
    doc.set_dyes("bag/0", {})
    assert texts(doc) == ["Shadow Helm: the dye comes off"]
    done, _ = S.save(doc)
    assert by_number(done)[21].raw(D.LIST) is None


def test_one_row_goes_and_one_comes(folder, paints):  # noqa: F811
    doc = made(folder, [helm(21, 0, row(0, _COLOURS[3]),
                             row(1, _COLOURS[4]))])
    doc.set_dyes("bag/0", {1: (RED, _COLOURS[5]), 4: (BLUE, 0xFF)})
    done, _ = S.save(doc)
    assert rows(by_number(done)[21]) == [
        row(1, _COLOURS[5])[1], row(4, 0xFF, BLUE)[1]]


def test_the_same_again_is_no_change(folder, paints):  # noqa: F811
    doc = made(folder, [helm(21, 0, row(1, _COLOURS[3]))])
    was = dict(doc.item("bag/0").dyes)
    doc.set_dyes("bag/0", {})
    doc.set_dyes("bag/0", was)
    assert not doc.changes()
    doc.set_dyes("bag/0", {})
    doc.undo(f"bag/0|{S.DYES}")
    assert not doc.changes() and dict(doc.item("bag/0").dyes) == was


def test_worn_gear_and_what_goes_somewhere_else(
        folder, paints, monkeypatch):  # noqa: F811
    monkeypatch.setattr(S.OpenSave, "_one_of_two", lambda *_a: False)
    doc = made(folder, [helm(21, 0)], [worn(Y.HELM, 11, 3)])
    want = {1: (RED, _COLOURS[50])}
    doc.set_dyes("worn/0", want)
    doc.set_dyes("bag/0", want)
    doc.move("bag/0")
    doc.take_off("worn/0")
    done, _ = S.save(doc)
    assert [rows(by_number(done)[n]) for n in (11, 21)] == [
        [row(1, _COLOURS[50])[1]]] * 2


def test_what_goes_for_good_takes_its_colours_along(
        folder, paints):  # noqa: F811
    doc = made(folder, [helm(21, 0)])
    doc.set_dyes("bag/0", {1: (RED, _COLOURS[50])})
    doc.remove("bag/0")
    assert len(doc.changes()) == 1 and not doc.new_dyes
    S.save(doc)


def test_why_something_can_not_be_dyed(folder, paints,  # noqa: F811
                                       monkeypatch):
    bag = [helm(21, 0), Y.item(Y.OATS, 22, 5, 1), Y.item(Y.SHIELD, 23, 1, 2),
           helm(24, 3, row(1, _COLOURS[3], _dyeingColorPalleteInfoKey=4))]
    doc = made(folder, bag)
    assert not doc.dyeable("bag/1") and doc.dyeable("bag/2")
    # its parts aren't known, or it isn't stored in the known way
    for card in ("bag/1", "bag/2", "bag/3"):
        assert "can't be dyed" in doc.why_not_dye(card), card
    assert doc.why_not_dye("bag/9")
    for wrong in ({2: (RED, _COLOURS[1])}, {1: (RED, 0x123456)},
                  {1: (77, _COLOURS[1])}):
        with pytest.raises(S.SaveProblem):
            doc.set_dyes("bag/0", wrong)
    assert not doc.changes()
    monkeypatch.setattr(D, "load_dyes", lambda _c: None)
    assert "couldn't be read" in doc.why_not_dye("bag/0")
    # nobody dyed anything in this one
    assert "at a dyer" in made(folder, bag[:1], of=None).why_not_dye("bag/0")


def test_a_part_that_only_one_shape_has_can_change(
        folder, paints):  # noqa: F811
    doc = made(folder, [helm(21, 0, row(7, _COLOURS[3]))])
    doc.set_dyes("bag/0", {7: (BLUE, 0xFF)})
    done, _ = S.save(doc)
    assert rows(by_number(done)[21]) == [row(7, 0xFF, BLUE)[1]]


def test_what_was_dyed_can_stay_whatever_it_is(folder, paints):  # noqa: F811
    doc = made(folder, [helm(21, 0, row(7, 0x123456, 77))])
    was = dict(doc.item("bag/0").dyes)
    doc.set_dyes("bag/0", was | {0: (RED, _COLOURS[1])})
    done, _ = S.save(doc)
    assert len(rows(by_number(done)[21])) == 2


# ── the game's own tables ──────────────────────────────────────────────


def test_the_games_dyes(cat):  # noqa: F811
    book = D.load_dyes(cat)
    assert len(book.dyes) == 10 and all(d.name for d in book.dyes)
    assert len({d.name for d in book.dyes}) == 10
    assert {len(d.colours) for d in book.dyes} == {
        D.GREYS + D.SHADES * 20}
    # Solas Plate Boots, and oats
    assert book.parts(131024) == {0: "metal", 1: "metal", 2: "leather"}
    assert D.dyeable(cat, 131024) and not D.dyeable(cat, 1000001)


def test_a_real_save_is_dyed(cat, slot, monkeypatch):  # noqa: F811
    has_dlc(monkeypatch, True)
    doc = S.open_save(slot, cat)
    book = D.load_dyes(cat)
    known = [(it.id, it.dyes) for it in (*doc.bag, *doc.storage, *doc.worn)
             if it.dyes]
    for _card, dyes in known:
        assert all(c in book.dye(k).colours for _p, (k, c) in dyes)
    if not D.knows(doc._body.types):
        assert not known
        pytest.skip("nothing was ever dyed in it")
    some = [it for it in (*doc.bag, *doc.storage, *doc.worn)
            if not doc.why_not_dye(it.id)]
    some = [*[it for it in some if it.dyes], *some[:20]]
    assert some
    want = {}
    for n, it in enumerate(some):
        d = book.dyes[n % 10]
        want[it.id] = {p: (d.key, d.colours[(n * 7 + p) % 109])
                       for p in book.parts(it.key)}
        doc.set_dyes(it.id, want[it.id])
    done, _ = S.save(doc)
    for card, dyes in want.items():
        assert dict(done.item(card).dyes) == dyes
