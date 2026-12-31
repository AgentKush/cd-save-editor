"""The camp from above and its buildings: the drawing on a made-up game, the
buildings on made-up saves and through the page, and on real ones (skipped
without ``CDSE_TEST_SAVES`` and ``CDSE_GAME_DIR``)."""
from __future__ import annotations

import io
import struct
from types import SimpleNamespace

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("qfluentwidgets")

from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QKeyEvent
from PySide6.QtTest import QTest

from cdse.engine import camp_plan as CP
from cdse.engine import save_buildings as BD
from cdse.engine import save_editor as S
from cdse.engine import save_file as F
from cdse.engine import save_place as L
from cdse.engine import save_storage as R
from cdse.engine.game_data import LoadCancelled
from cdse.gui.pages import camp_view
from cdse.gui.pages.camp_canvas import CampCanvas, Mark
from tests import journal_synthetic as Q
from tests.test_journal_view import _qapp, make  # noqa: F401 - fixtures
from tests.test_save_camp_page import TYPES, camp, words  # noqa: F401
from tests.test_save_editor_real import cat, slot  # noqa: F401 - fixtures

pytestmark = pytest.mark.save_editor

HILL, CITY = L.HILL.name, L.CITY.name
FARM, RANCH = 1001061, 1001064


# -- the drawing ---------------------------------------------------------------


def model(*parts, lo=(-10587, 605, -4440), hi=(-10474, 621, -4343)) -> bytes:
    """Triangles on the box's floor: for each part its picture and the
    corners, from 0 to 65535, with the point in the picture."""
    head = bytearray(1040 + 536 * len(parts))
    head[:4] = b"PAR "
    struct.pack_into("<6f", head, 20, *lo, *hi)
    points, index, at = b"", b"", 1040
    n = m = 0
    for name, corners in parts:
        struct.pack_into("<4I", head, at, len(corners), len(corners), n, m)
        text = f"/some/where/{name}".encode()
        head[at + 16:at + 16 + len(text)] = text
        at += 536
        for i, (x, y, z, u, v) in enumerate(corners):
            points += struct.pack("<4H2e4H", x, y, z, 0, u, v, 0, 0, 0, 0)
            index += struct.pack("<H", i)
        n += len(corners)
        m += len(corners)
    struct.pack_into("<2I", head, 60, len(head), len(points + index))
    return bytes(head) + points + index


ALL = 65535
LOW = [(0, 0, 0, .1, .1), (ALL, 0, 0, .1, .1), (0, 0, ALL, .1, .1)]


def png(colour, size=(4, 4), mode="RGBA") -> bytes:
    from PIL import Image
    out = io.BytesIO()
    Image.new(mode, size, colour).save(out, "PNG")
    return out.getvalue()


def test_a_model_has_the_colours_of_its_pictures():
    from PIL import Image
    data = model(("a.dds", LOW), ("gone.dds", LOW), ("clear.dds", LOW))
    pictures = {"a.dds": (200, 10, 20, 255), "clear.dds": (1, 2, 3, 0)}
    faces = CP.read_model(data, lambda n: Image.new(
        "RGBA", (4, 4), pictures[n]) if n in pictures else None)
    # what isn't solid in the picture isn't there
    assert [c for _f, c in faces] == [(200, 10, 20), CP._WATER[:3]]
    assert faces[0][0][1] == pytest.approx((-10474, 605, -4440))


@pytest.mark.parametrize("spoil", [
    lambda b: b"NOPE" + b[4:],
    lambda b: b[:-2],
    lambda b: b[:60] + struct.pack("<2I", len(b), 8) + b[68:],
    lambda b: b[:-2] + b"\xff\xff",
    lambda b: b[:40]])
def test_another_kind_of_file_is_refused(spoil):
    data = spoil(model(("a.dds", LOW)))
    with pytest.raises((ValueError, struct.error)):
        CP.read_model(data, lambda _n: None)


def test_the_north_is_on_top():
    faces = [(((0, 0, 9), (4, 0, 9), (0, 0, 5)), (255, 0, 0)),
             (((0, 0, 0), (4, 0, 0), (4, 0, 4)), (0, 0, 255))]
    got = CP.draw(faces, fine=2)
    assert got.box == (-1, -1, 5, 10)
    assert (got.width, got.height) == (12, 22)
    rows = [got.rgba[i:i + 48] for i in range(0, len(got.rgba), 48)]

    def colour(of) -> tuple[int, int]:
        return sum(sum(r[0::4]) for r in of), sum(sum(r[2::4]) for r in of)
    assert colour(rows[:11])[0] > 0 == colour(rows[:10])[1]
    assert colour(rows[12:])[1] > 0 == colour(rows[12:])[0]
    assert CP.draw([]) is None


class Files:
    """A game that has these files."""

    def __init__(self, tmp_path, monkeypatch, files: dict[str, bytes]):
        import cdse.archive.paz_read as PR
        paz = tmp_path / "0.paz"
        paz.write_bytes(b"x")
        self.asked = 0

        def entries(_root, group):
            assert group == "0015"
            self.asked += 1
            return [SimpleNamespace(path=p.upper(), paz_file=str(paz))
                    for p in files]
        monkeypatch.setattr(CP, "_pamt_entries", entries)
        monkeypatch.setattr(PR, "_extract_from_paz",
                            lambda e: files[e.path.lower()])
        self.catalog = SimpleNamespace(_roots=[tmp_path])


def ground(name: str) -> dict[str, bytes]:
    colour, height = CP._ground_files(name)
    head = bytearray(128)
    struct.pack_into("<2I", head, 12, 512, 512)
    return {colour: png((90, 120, 60), (512, 512), "RGB"),
            height: bytes(head) + struct.pack("<H", 500) * 512 * 512}


def test_the_plans_of_a_game(tmp_path, monkeypatch):
    farm = CP.SPOTS[HILL]["farm"].models[0]
    g = Files(tmp_path, monkeypatch, {
        **ground(HILL), f"{CP._MODELS}{farm}.pam": model((f"{farm}_0.dds", LOW)),
        f"{CP._MODELS}{farm}_0.dds": png((9, 9, 200, 255)),
        f"{CP._MODELS}graymaneranch_0001_phase02_00.pam": b"nonsense"})
    plans = CP.load_plans(g.catalog)
    assert set(plans) == {HILL, CITY} == set(CP.PLANS)
    hill = plans[HILL]
    w, s, e, n = hill.ground.box
    assert w < hill.box[0] and s < hill.box[1] \
        and e > hill.box[2] and n > hill.box[3]
    assert len(hill.ground.rgba) == 4 * hill.ground.width * hill.ground.height
    assert hill.ground.rgba[3] < 60             # it ends softly
    assert hill.layers["farm"][0] is not None
    # what isn't there, or is another kind of file, is only not drawn
    assert hill.layers["ranch"] == (None,) == plans[CITY].layers["farm2"]
    assert plans[CITY].ground is None
    # and it is read once
    many = g.asked
    assert CP.load_plans(g.catalog) is plans and g.asked == many


def test_reading_can_be_stopped(tmp_path, monkeypatch):
    g = Files(tmp_path, monkeypatch, {})
    with pytest.raises(LoadCancelled):
        CP.load_plans(g.catalog, lambda: True)
    assert not hasattr(g.catalog, "_camp_plans")


def test_every_building_has_its_place():
    for name, spots in CP.SPOTS.items():
        assert {n for n, b in BD.BUILDINGS.items() if name in b.jobs} \
            == set(spots) - {CP.CAMP, CP.HOUSE, CP.TRAINING}
        for spot in spots.values():
            w, s, e, n = spot.box
            assert w < e and s < n and spot.models
        # all of it, with some around, is in one square of the land
        w, s, e, n = CP.around(name)
        x, z = CP._square_of(name)
        assert x * 1024 <= w - 60 and e + 60 <= (x + 1) * 1024
        assert z * 1024 <= s - 60 and n + 60 <= (z + 1) * 1024


# -- the buildings -------------------------------------------------------------


def body_of(level: int = 3, on=(), missions=(FARM, RANCH), quests=None,
            working: int = 0, waiting=(), off=()) -> F.Body:
    keys = (1000004, *BD.LEVELS[:level], *on)
    return F.parse(Q.save_body(types=TYPES, more=[
        ("GamePlayVariableSaveData", {"_gamePlayVariableElementSaveData": [
            ("GamePlayVariableElementSaveData", {
                "_gamePlayVariableKey": k, "_currentVariable": v})
            for v, of in ((1, keys), (0, off)) for k in of]})],
        places={**Q.HELD, 5: {"_operationKey": working}}, waiting=waiting,
        missions=Q.rows() | {k: {"_state": 5} for k in missions},
        quests={Q.CAMP: 2} | (quests or {})))


def edits(*of, **how) -> BD.BuildingEdits:
    return BD.BuildingEdits(body_of(*of, **how), {})


AT_HILL, AT_CITY = L.Camp(L.HILL), L.Camp(L.CITY)


def test_what_can_be_built_where():
    b = edits()
    assert [bool(b.why_not(n, AT_HILL)) for n in BD.BUILDINGS] \
        == [False, False, False, False, True]
    assert b.why_not("farm2", AT_HILL) == S.tr("save.plan.why_city")
    assert b.why_not("farm2", AT_CITY) == S.tr("save.plan.why_quests")
    b = edits(quests={1000867: 5})
    assert not any(b.why_not(n, AT_CITY) for n in BD.BUILDINGS)
    # not before there is a camp
    assert b.why_not("farm", L.Camp(why="None yet")) == "None yet"


def test_the_first_camp_has_to_be_big_enough():
    b = edits(level=2)
    small = S.tr("save.plan.why_level", n=3)
    for name in ("farm", "ranch", "pond", "insects"):
        assert b.why_not(name, AT_HILL) == small
        assert b.why_not(name, AT_HILL, True) == ""
    # the city has no levels
    assert b.why_not("pond", AT_CITY) == ""
    assert b.why_not("farm", AT_CITY) == small
    # and the changes can take the level back
    assert edits().why_not("farm", AT_HILL, False) == small
    assert b.level() == 2 and edits(level=5).level() == 5


def test_the_quests_come_first():
    b = edits(missions=(FARM,))
    assert not b.why_not("farm", AT_HILL)
    assert b.why_not("ranch", AT_HILL) == S.tr("save.plan.why_quests")


def test_what_the_people_build_is_left_to_them():
    b = edits(working=0x9F009A66)
    assert b.working("farm") and not b.working("ranch")
    assert b.why_not("farm", AT_HILL) == S.tr("save.save.camp_job_running")
    assert not b.why_not("ranch", AT_HILL)


def test_what_is_there_isnt_built_again():
    b = edits(on=(1000045,), off=(1000058,))
    assert b.has("pond") and not b.has("insects")
    assert b.why_not("pond", AT_HILL) == S.tr("save.plan.have_it")
    # there and off is nothing the game writes
    assert b.why_not("insects", AT_HILL) == S.tr("save.save.camp_unknown")


def test_a_building_is_written_as_the_game_does():
    body, changes = body_of(), {}
    b = BD.BuildingEdits(body, changes)
    b.set("pond", True)
    b.set("farm", True)
    b.set("farm", False)
    assert b.builds("pond") and not b.builds("farm") and len(changes) == 1
    wanted = {}
    b.write(body, changes, wanted)
    assert len(wanted) == 1
    after = F.parse(body.to_bytes())
    assert R.levels_on(after, [x.key for x in BD.BUILDINGS.values()]) \
        == {1000045}
    assert BD.BuildingEdits(after, {}).has("pond")
    # and nothing without a change
    b.write(body, {}, wanted)
    assert len(wanted) == 1


# -- the canvas ----------------------------------------------------------------


@pytest.fixture
def canvas(_qapp):  # noqa: F811
    c = CampCanvas()
    c.resize(800, 480)
    c.show_plan(CP.Plan(HILL, CP.around(HILL), None, {}))
    c.show_marks({n: Mark(n) for n in CP.SPOTS[HILL]}, "farm")
    c.show()
    yield c
    c.close()


def middle(c: CampCanvas, name: str) -> QPointF:
    return c.to_screen(c._box(name).center())


def test_a_click_chooses(canvas):
    got = []
    canvas.chosen.connect(got.append)
    QTest.mouseClick(canvas, Qt.MouseButton.LeftButton,
                     pos=middle(canvas, "pond").toPoint())
    # what is chosen already isn't chosen again
    QTest.mouseClick(canvas, Qt.MouseButton.LeftButton,
                     pos=middle(canvas, "farm").toPoint())
    assert got == ["pond"]
    # the names can be clicked as well
    name, where = canvas._labels()[0]
    assert canvas.spot_at(where.center()) == name
    assert canvas.spot_at(QPointF(2, 2)) == ""
    assert not canvas.grab().isNull()


def test_the_names_are_not_over_each_other(canvas):
    names = canvas._labels()
    assert {n for n, _w in names} == set(CP.SPOTS[HILL])
    for i, (_n, a) in enumerate(names):
        assert not any(a.intersects(b) for _m, b in names[i + 1:])


def test_zooming_keeps_the_place_and_ends(canvas):
    # so that the edge doesn't move it
    at = middle(canvas, CP.CAMP)
    there_ = canvas.to_land(at)
    before = canvas.scale
    canvas.zoom_by(3, at)
    assert canvas.scale == pytest.approx(3 * before)
    assert (canvas.to_land(at) - there_).manhattanLength() < 1
    for _ in range(20):
        canvas.zoom_by(2)
    assert canvas.scale == 14
    canvas.zoom_by(.0001)
    assert canvas.scale == pytest.approx(canvas._fits())


def test_the_whole_camp_is_seen_first(canvas):
    assert canvas.scale == canvas._fits()
    # in the city the training ground is far off, so it isn't at first
    canvas.show_plan(CP.Plan(CITY, CP.around(CITY), None, {}))
    canvas.show_marks({n: Mark(n) for n in CP.SPOTS[CITY]}, "")
    for width in (800, 500):
        canvas.resize(width, 480)
        whole = canvas.rect().toRectF()
        assert {n for n in CP.SPOTS[CITY] if whole.contains(
            canvas._on_screen(canvas._box(n)))} \
            == set(CP.SPOTS[CITY]) - {CP.TRAINING}
    canvas.fit()
    assert all(whole.contains(canvas._on_screen(canvas._box(n)))
               for n in CP.SPOTS[CITY])


def test_dragging_moves_and_chooses_nothing(canvas):
    got = []
    canvas.chosen.connect(got.append)
    canvas.zoom_by(3)
    before = middle(canvas, CP.CAMP)
    a = before.toPoint()
    QTest.mousePress(canvas, Qt.MouseButton.LeftButton, pos=a)
    QTest.mouseMove(canvas, a + QPointF(40, 0).toPoint())
    QTest.mouseRelease(canvas, Qt.MouseButton.LeftButton,
                       pos=a + QPointF(40, 0).toPoint())
    assert middle(canvas, CP.CAMP).x() == pytest.approx(before.x() + 40)
    assert not got


def test_the_keys_go_through_all(canvas):
    got = []
    canvas.chosen.connect(got.append)
    names = list(CP.SPOTS[HILL])
    for key in (Qt.Key.Key_Right, Qt.Key.Key_Left, Qt.Key.Key_Plus,
                Qt.Key.Key_0):
        canvas.keyPressEvent(QKeyEvent(
            QEvent.Type.KeyPress, key, Qt.KeyboardModifier.NoModifier))
    i = names.index("farm")
    assert got == [names[i + 1], names[i - 1]]


# -- the page ------------------------------------------------------------------


def planned(camp, monkeypatch):  # noqa: F811
    """The page with the plan of a camp that can have everything but the
    pond."""
    monkeypatch.setattr(S.OpenSave, "camp_place", property(
        lambda _s: AT_HILL))
    return camp(on=(1000004, *BD.LEVELS[:3]), steps=(FARM, RANCH),
                part=camp_view.PLAN)


def test_the_plan_of_the_page(camp, monkeypatch):  # noqa: F811
    p = planned(camp, monkeypatch)
    v, real = p._camp, BD.BuildingEdits.why_not
    s = v.shown
    monkeypatch.setattr(BD.BuildingEdits, "why_not", lambda self, n, *a: (
        "Not now" if n == "pond" else real(self, n, *a)))
    s.refresh()
    assert s.camp == HILL and s.camps[HILL].isChecked()
    assert set(s.canvas.marks) == set(CP.SPOTS[HILL])
    hows = {n: m.how for n, m in s.canvas.marks.items()}
    assert hows["farm"] == "can" and hows["pond"] == "not"
    s.canvas.pick("farm")
    assert "150" in words(s)
    s.does[0].click()
    assert ("building-farm", BD.ON) in p._doc._edits
    assert s.canvas.marks["farm"].how == "new"
    assert v.part_of("building-farm") == camp_view.PLAN
    assert [c.text for c in p._doc.changes()] == [
        S.tr("save.plan.change", name=S.tr("save.plan.farm"))]
    s.does[0].click()
    assert not p._doc._edits
    # what can't be says why
    s.canvas.pick("pond")
    assert not s.does[0].isEnabled() and "Not now" in words(s)
    s.top_all.click()
    assert {c for c, _n in p._doc._edits} == {
        "building-farm", "building-ranch", "building-insects"}
    assert not s.top_all.isEnabled()
    # the other camp has its own
    s.show_camp(CITY)
    assert "farm2" in s.canvas.marks and s.canvas.marks["pond"].how == "not"
    v.go_to("building-ranch")
    assert s.camp == HILL and s.canvas.picked == "ranch"
    # and it is saved
    done = S.save(p._doc)[0]
    done.open_plan()
    assert all(map(done.buildings.has, ("farm", "ranch", "insects")))
    assert not done.buildings.has("pond") and not done.changes()


def test_what_another_change_made_possible_goes_with_it(
        camp, monkeypatch):  # noqa: F811
    doc, why = planned(camp, monkeypatch)._doc, []
    monkeypatch.setattr(BD.BuildingEdits, "why_not",
                        lambda *_a: "".join(why))
    doc.set_building("ranch")
    assert doc.settle() == 0
    why.append("Too small")
    assert doc.settle() == 1
    assert S.tr("save.plan.ranch") in doc.went() and not doc._edits
    with pytest.raises(S.SaveProblem, match="Too small"):
        doc.set_building("ranch")


# -- a real save ---------------------------------------------------------------


def test_everything_built_in_a_real_save(cat, slot):  # noqa: F811
    doc = S.open_save(slot, cat)
    doc.open_plan()
    names = [n for n in BD.BUILDINGS if not doc.why_not_building(n)]
    if not names:
        pytest.skip("nothing can be built in it")
    before = R.levels_on(doc._body, [b.key for b in BD.BUILDINGS.values()])
    for n in names:
        doc.set_building(n)
    done, *_ = S.save(doc)
    done.open_plan()
    assert all(map(done.buildings.has, names))
    assert R.levels_on(done._body, [b.key for b in BD.BUILDINGS.values()]) \
        == before | {BD.BUILDINGS[n].key for n in names}
