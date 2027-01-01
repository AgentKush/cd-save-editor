"""The camp as it is in the game: its models on made-up files, the view with a
painter that doesn't need a graphics card, and the page. The real camps are
read with ``CDSE_GAME_DIR`` (skipped without it)."""
from __future__ import annotations

import re
import struct
from array import array

import pytest

pytest.importorskip("PySide6")
pytest.importorskip("qfluentwidgets")

from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QImage, QKeyEvent
from PySide6.QtTest import QTest

from cdse.engine import camp_plan as CP
from cdse.engine import camp_scene as CS
from cdse.engine import save_editor as S
from cdse.engine import scene_file as SF
from cdse.engine.game_data import LoadCancelled
from cdse.gui.pages import camp_gl, camp_view
from cdse.gui.pages.camp_3d import Camp3D
from cdse.gui.pages.camp_canvas import CAN, NEW, NOT, THERE, CampCanvas, Mark
from tests.test_camp_plan import CITY, HILL, LOW, model, planned
from tests.test_journal_view import _qapp, make  # noqa: F401 - fixtures
from tests.test_save_camp_page import camp  # noqa: F401 - a fixture
from tests.test_save_editor_real import cat  # noqa: F401 - a fixture

pytestmark = pytest.mark.save_editor

# -- the files -----------------------------------------------------------------

_PAMI = """<Material PrimitiveName="wall" MaterialName="Wood" AlphaTest="1">
<V Name="_baseColorTexture" Value="A/Wall.dds"/>
<V Name="_tintColor" Value="0.5 1 1 1"/></Material>
<Material PrimitiveName="hidden" MaterialName="NoRender"></Material>
<Material PrimitiveName="deep" MaterialName="WaterVolume"></Material>
<Material PrimitiveName="plain" MaterialName="Stone">
<RepresentColor x="1" y="0.5" z="0"/></Material>"""


def with_count(*parts) -> bytes:
    out = bytearray(model(*parts))
    struct.pack_into("<I", out, 16, len(parts))
    return bytes(out)


def test_a_model_and_what_is_on_it():
    m = SF.read_model(with_count(("wall.dds", LOW), ("hidden.dds", LOW),
                                 ("deep.dds", LOW), ("plain.dds", LOW)),
                      _PAMI)
    assert not m.tree and len(m.corners) == 12 * 20
    wall, plain = m.parts
    assert (wall.picture, wall.holes, wall.kind) == ("a/wall.dds", True,
                                                     "Wood")
    assert wall.tint[0] == pytest.approx(.5 ** 2.2)
    assert plain.picture == "" and plain.tint[0] == 1
    # the corners of each part come after those of the one before
    assert array("I", m.index).tolist() == [0, 1, 2, 9, 10, 11]
    assert m.size[0] == pytest.approx(113)


def whole(*names) -> bytes:
    """A model with these parts, named as the game names them."""
    return re.sub(rb"/some/where/([\w.]+)",
                  lambda m: m[1].ljust(len(m[0]), b"\0"),
                  with_count(*((n, LOW) for n in names)))


def simpler(*forms, old=b"") -> bytes:
    """A ``.pamlod``: for each form its parts as (name, corners, indices)."""
    head, body, table = bytearray(112 - 28), b"", b""
    for i, parts in enumerate(forms):
        v = k = 0
        head += struct.pack("<2I", i + 1, len(parts))
        for name, mine, index in parts:
            head += struct.pack("<4I", mine, len(index), v, k)
            head += (name + b"\0" + old).ljust(520, b"\0")
            v, k = v + mine, k + len(index)
        table += struct.pack("<2I", len(body), 20 * v + 2 * k) + bytes(4)
        body += bytes(20 * v) + b"".join(
            struct.pack(f"<{len(x)}H", *x) for _n, _m, x in parts)
    start = len(head) + len(table) + 8
    for i in range(len(forms)):
        at, = struct.unpack_from("<I", table, 12 * i)
        table = table[:12 * i] + struct.pack("<I", at + start) \
            + table[12 * i + 4:]
    struct.pack_into("<2I8x6f", head, 0, len(forms), start, 0, 0, 0, 1, 2, 3)
    return bytes(head + table + bytes(8)) + body


def test_the_simpler_forms_of_a_model():
    two = [[(b"wall.dds", 4, (0, 1, 2, 2, 3, 0)), (b"plain.dds", 3,
                                                  (0, 1, 2))],
           [(b"wall.dds", 3, (0, 1, 2)), (b"hidden.dds", 3, (0, 2, 1)),
            (b"plain.dds", 3, (2, 1, 0))]]
    full = whole("other.dds", "wall.dds", "hidden.dds", "plain.dds")
    # the end of an older, longer name can still be there
    for old in (b"", b"xx_n.dds\0"):
        a, b = SF.read_simpler(simpler(*two, old=old), full, _PAMI)
        assert a.size == b.size == (1, 2, 3)
        assert [(x.picture, x.first, x.count) for x in a.parts] == [
            ("a/wall.dds", 0, 6), ("", 6, 3)]
        assert array("I", b.index).tolist() == [0, 1, 2, 8, 7, 6]
    # a part without a name in the .pami: it is the one at the same place in
    # the whole model, not in the simpler form
    odd = whole("wall.dds", "hidden.dds", "deep.dds", "odd.dds")
    a, = SF.read_simpler(simpler([(b"odd.dds", 3, (0, 1, 2))]), odd, _PAMI)
    assert a.parts[0].kind == "Stone"
    good = simpler(*two)
    for bad in (b"", good[:300], good[:-6], b"\1" + good[1:],
                good.replace(b"plain.dds", b"plain.xxx")):
        with pytest.raises((ValueError, struct.error)):
            SF.read_simpler(bad, full, _PAMI)


class _X11:
    """The libraries of a Linux desktop, as far as they are asked here."""

    def __init__(self, display=1, extension=1, kinds=3):
        self.closed = 0

        def f(give):
            def call(*_a):
                return give
            return call
        self.XOpenDisplay = f(display)
        self.XDefaultScreen = self.XFree = f(0)
        self.glXQueryExtension = f(extension)

        def choose(_d, _s, _what, many):
            many._obj.value = kinds
            return 5 if kinds else None
        self.glXChooseFBConfig = choose

        def close(_d):
            self.closed += 1
        self.XCloseDisplay = close


@pytest.mark.parametrize("of, ends", [
    ({}, False), ({"kinds": 0}, True), ({"extension": 0}, False),
    ({"display": None}, True)])
def test_linux_without_a_driver_has_the_flat_plan(monkeypatch, of, ends):
    x = _X11(**of)
    monkeypatch.setattr(camp_gl.sys, "platform", "linux")
    monkeypatch.setattr(camp_gl.QGuiApplication, "platformName",
                        lambda: "xcb")
    monkeypatch.setattr(camp_gl.ctypes, "CDLL", lambda _name: x)
    assert camp_gl._would_end() is ends
    assert x.closed == (of.get("display", 1) is not None)
    if ends:
        assert camp_gl.start() is None

    def missing(_name):
        raise OSError
    monkeypatch.setattr(camp_gl.ctypes, "CDLL", missing)
    assert not camp_gl._would_end()
    monkeypatch.setattr(camp_gl.sys, "platform", "win32")
    assert not camp_gl._would_end()


def test_what_a_heap_of_models_takes_up():
    def row(x, z, big=1.):
        return (big, 0, 0, x, 0, big, 0, 0, 0, 0, big, z)
    m = SF.Model((0, 0, 0), (2, 2, 2), 20, b"", b"", ())
    low, high = camp_gl._takes_up(m, [row(0, 0), row(10, 0, 2.)])
    assert low[0] <= 0 and high[0] >= 14 and high[1] >= 4 and low[2] <= 0
    assert high[0] < 17
    rows = [row(x, 0) for x in range(0, 200, 5)]
    heaps = camp_gl._near_each_other(rows)
    assert len(heaps) == 4 and sorted(r for h in heaps for r in h) == rows
    assert camp_gl._near_each_other(rows[:5]) == [rows[:5]]


@pytest.mark.parametrize("data", [b"", b"PAR ", b"nothing at all" * 200,
                                  with_count(("a.dds", LOW))[:-3]])
def test_what_is_no_model_is_an_error(data):
    for read in (lambda: SF.read_model(data, ""), lambda: SF.read_tree(data)):
        with pytest.raises((ValueError, struct.error)):
            read()


def test_the_land_between_its_points():
    step = CS.WIDE / CS.POINTS
    heights = array("f", [float(i % CS.POINTS) for i in range(
        CS.POINTS * CS.POINTS)])
    assert CS.land_height(heights, 0, 0) == pytest.approx(CS.POINTS / 2)
    assert CS.land_height(heights, step / 2, 9) == pytest.approx(
        CS.POINTS / 2 + .5)
    # outside it goes on as its edge
    assert CS.land_height(heights, -9999, 9999) == 0


def test_no_game_has_no_camp():
    assert CS.load_scene(None, HILL) is None


@pytest.mark.parametrize("name", [HILL, CITY])
def test_the_real_camps(cat, name):  # noqa: F811
    s = CS.load_scene(cat, name)
    if s is None:
        pytest.skip("this copy of the game is without its places")
    assert set(s.spots) == set(CP.SPOTS[name]) == set(s.boxes)
    assert all(of and any(of) for of in s.spots.values())
    assert len(s.heights) == CS.POINTS ** 2
    assert len(s.colour) == 3 * CS.POINTS ** 2
    for what, (low, high) in s.boxes.items():
        assert all(a < b for a, b in zip(low, high, strict=True)), what
        mid = [(a + b) / 2 for a, b in zip(low, high, strict=True)]
        assert max(map(abs, mid)) < CS.WIDE / 2, what
        # some stand on rocks, ten metres over the land
        assert low[1] - 10 <= s.height(mid[0], mid[2]) <= high[1] + 3, what
    used = {p for of in s.spots.values() for x in of for p in x}
    assert used | set(s.around) == set(s.models)
    for m in s.models.values():
        most = len(m.corners) // m.stride
        assert max(array("I", m.index), default=0) < most
        assert all(x.first + x.count <= len(m.index) // 4 for x in m.parts)
    # each has a picture, a colour of its own, or is water
    assert not [p for p, m in s.models.items() for x in m.parts
                if "/cliff/" in p and x.picture not in s.pictures]
    assert sum(len(x) for p, x in s.around.items() if "/cliff/" in p) > 1000
    # those far away are shown in a simpler form
    assert sum("#" in p for p in s.around) > 50
    with pytest.raises(LoadCancelled):
        CS.load_scene(cat, name, lambda: True)


# -- the view --------------------------------------------------------------------


class Painter:
    """Takes what is to be drawn and gives an empty picture."""

    def __init__(self, works=True):
        self.works, self.scene, self.seen = works, None, []

    def begin(self):
        return self.works

    def end(self):
        pass

    def clear(self):
        self.scene = None

    def load(self, scene):
        self.scene = scene
        yield 0.
        yield 1.

    def paint(self, size, *of):
        self.seen.append(of)
        out = QImage(size, QImage.Format.Format_RGB32)
        out.fill(0)
        return out


def a_scene(name=HILL) -> CS.Scene:
    boxes = {n: ((20. * i - 60, 0., -8.), (20. * i - 48, 5., 8.))
             for i, n in enumerate(CP.SPOTS[name])}
    return CS.Scene(name, (0., 0., 0.), array(
        "f", bytes(4 * CS.POINTS ** 2)), b"", {}, {}, {}, {}, boxes)


@pytest.fixture
def view(_qapp):  # noqa: F811
    c = Camp3D(Painter())
    c.resize(800, 480)
    c.show()
    c.show_scene(a_scene())
    while not c.ready:
        _qapp.processEvents()
    c.show_marks({n: Mark(n, THERE, (0,)) for n in CP.SPOTS[HILL]}, "farm")
    yield c
    c.close()


def spot(c: Camp3D, name: str) -> QPoint:
    return c.to_screen(c._middle(name)).toPoint()


def test_a_click_in_the_view_chooses(view):
    got = []
    view.chosen.connect(got.append)
    for n in ("pond", "farm"):
        assert view.spot_at(QPointF(spot(view, n))) == n
        QTest.mouseClick(view, Qt.MouseButton.LeftButton, pos=spot(view, n))
    assert got == ["pond"]                  # the farm is the one already
    name, where = view._labels()[0]
    assert view.spot_at(where.center()) == name
    assert view.spot_at(QPointF(2, 2)) == ""
    boxes = [b for _n, b in view._labels()]
    assert not any(a.intersects(b) for i, a in enumerate(boxes)
                   for b in boxes[:i])


def test_all_is_seen_first(view):
    whole = view.rect()
    assert all(whole.contains(spot(view, n)) for n in view.marks
               if n != CP.TRAINING)


def drag(view, button, by):
    a = view.rect().center()
    QTest.mousePress(view, button, pos=a)
    for k in (.5, 1):
        QTest.mouseMove(view, a + QPoint(round(by[0] * k), round(by[1] * k)))
    QTest.mouseRelease(view, button, pos=a + QPoint(*by))


def test_dragging_moves_or_turns_and_chooses_nothing(view):
    got = []
    view.chosen.connect(got.append)
    at, yaw = view.at, view.yaw
    view.steep = 88.
    before = QPointF(spot(view, "ranch"))
    drag(view, Qt.MouseButton.LeftButton, (60, 0))
    assert view.at != at and view.yaw == yaw
    assert spot(view, "ranch").x() == pytest.approx(before.x() + 60, abs=6)
    at = view.at
    drag(view, Qt.MouseButton.RightButton, (60, 30))
    assert view.at == at and view.yaw != yaw
    drag(view, Qt.MouseButton.RightButton, (0, -3000))
    assert view.steep == 12
    assert not got


def test_zooming_in_the_view_ends(view):
    at = QPointF(spot(view, "pond"))
    there = view._on_land(at)
    view.zoom_by(1.5, at)
    assert (view._on_land(at) - there).length() < 3
    for _i in range(30):
        view.zoom_by(2)
    assert view.far == 9
    for _i in range(30):
        view.zoom_by(.5)
    assert view.far == 260


def test_the_eye_stays_over_the_land(view):
    hill = array("f", [0.] * CS.POINTS ** 2)
    for i in range(len(hill)):
        if i % CS.POINTS > CS.POINTS / 2 + 4:
            hill[i] = 90.
    view.scene = CS.Scene(HILL, (0., 0., 0.), hill, b"", {}, {}, {}, {},
                          view.scene.boxes)
    view.yaw, view.steep, view.far = 90., 12., 60.
    assert view.eye().y() > 90


def test_the_keys_of_the_view(view):
    got, names = [], list(view.marks)
    view.chosen.connect(got.append)

    def press(*keys):
        for k in keys:
            view.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, k,
                                         Qt.KeyboardModifier.NoModifier))
    K = Qt.Key
    press(K.Key_Right, K.Key_Up)
    i = names.index("farm")
    assert got == [names[i + 1], names[i - 1]]
    yaw, far, at = view.yaw, view.far, view.at
    press(K.Key_Q)
    assert view.yaw != yaw
    press(K.Key_E, K.Key_Plus, K.Key_W)
    assert view.yaw == yaw and view.far < far and view.at != at
    press(K.Key_0)
    assert (view.far, view.at) == (far, at)


def test_what_is_not_there_is_shown_weakly(view):
    view.show_marks({"farm": Mark("F", CAN, ()), "pond": Mark("P", NOT, ()),
                     "ranch": Mark("R", NEW, (0,)),
                     CP.CAMP: Mark("C", THERE, (1, 2))}, "pond")
    looks = view._looks()
    assert 0 < looks["pond", 0].there < looks["farm", 0].there < 1
    assert looks["ranch", 0].there == looks[CP.CAMP, 2].there == 1
    assert looks[CP.CAMP, 0].there < 1      # what a higher level adds
    # the plots that are for something have a grid: all but the camp's
    assert len(view._plots()) == 3
    view.grab()
    assert view._painter.seen[-1][4] == looks


def test_choosing_what_is_out_of_sight_goes_there(view):
    view.zoom_by(8)
    far = max(view.scene.boxes, key=lambda n: (
        view._middle(n) - view.at).length())
    view.show_marks(view.marks, far)
    assert view.rect().contains(spot(view, far))


@pytest.mark.parametrize("how", ["begin", "load", "paint"])
def test_a_card_that_gives_up_is_told(_qapp, how):  # noqa: F811
    c, got = Camp3D(Painter(how != "begin")), []
    c.resize(300, 200)
    c.failed.connect(lambda: got.append(how))
    if how == "load":
        c._painter.load = lambda _s: iter(lambda: 1 / 0, 0)
    if how == "paint":
        c._painter.paint = lambda *_a: QImage()
    c.show()
    c.show_scene(a_scene())
    for _i in range(200):
        _qapp.processEvents()
        if got:
            break
    c._timer.stop()
    assert got
    c.close()


def test_no_card_is_no_error(_qapp):  # noqa: F811
    assert isinstance(camp_gl.start(), camp_gl.Painter3D | None)
    assert Camp3D.make() is None or Camp3D.make().scene is None


# -- the page ------------------------------------------------------------------------


@pytest.fixture
def solid(camp, monkeypatch, _qapp):  # noqa: F811
    """The page on a computer that can show the camp."""
    read = []

    def scene(_self, name, cancelled=lambda: False):
        read.append(name)
        return a_scene(name)
    monkeypatch.setattr(Camp3D, "make", classmethod(
        lambda cls, parent=None: cls(Painter(), parent)))
    monkeypatch.setattr(S.OpenSave, "open_scene", scene)
    p = planned(camp, monkeypatch)
    s = p._camp.shown

    def wait():
        for _i in range(3000):
            _qapp.processEvents()
            if s.solid is None or s.solid.ready and not s._scenes:
                return
            QTest.qWait(1)
        raise AssertionError("not read")
    wait()
    return p, s, read, wait


def test_the_page_shows_the_camp_as_it_is(solid):
    p, s, read, wait = solid
    assert s.view is s.solid and s.canvas.isHidden() and read == [HILL]
    assert set(s.solid.marks) == set(CP.SPOTS[HILL])
    s.solid.pick("farm")
    s.does[0].click()
    assert p._doc._edits and s.solid.marks["farm"].how == NEW
    assert s.solid.marks["farm"].shown == (0,)
    s.show_camp(CITY)
    assert not s.solid.ready and s.solid.says
    wait()
    assert read == [HILL, CITY] and "farm2" in s.solid.marks
    s.show_camp(HILL)                       # while it is read, back again
    s.show_camp(CITY)
    wait()
    assert s.solid.scene.name == CITY and s.camp == CITY


def test_the_flat_plan_goes_on_when_the_card_does_not(solid, _qapp):  # noqa: F811
    p, s, _read, _wait = solid
    s.solid.pick("farm")
    s.does[0].click()
    s.solid.failed.emit()
    assert s.solid is None and isinstance(s.view, CampCanvas)
    while s.loading is not None:
        _qapp.processEvents()
    _qapp.processEvents()
    assert not s.canvas.isHidden()
    assert s.canvas.marks["farm"].how == NEW and p._doc._edits


def test_a_camp_that_cannot_be_read_is_shown_flat(solid, monkeypatch, _qapp):  # noqa: F811
    _p, s, _read, wait = solid
    monkeypatch.setattr(S.OpenSave, "open_scene", lambda *_a: None)
    s.show_camp(CITY)
    wait()
    while s.loading is not None:
        _qapp.processEvents()
    _qapp.processEvents()
    assert s.solid is None and "farm2" in s.canvas.marks


def test_closing_while_it_is_read(solid, monkeypatch):
    _p, s, _read, _wait = solid

    def slow(_self, _name, cancelled):
        while not cancelled():
            QTest.qSleep(1)
        raise LoadCancelled
    monkeypatch.setattr(S.OpenSave, "open_scene", slow)
    s.show_camp(CITY)
    assert s.loading is not None and s.stop(5000)
    assert camp_view.PLAN


def test_a_read_that_was_stopped_is_done_again(solid):
    """Closing was asked for, but the app stays open."""
    _p, s, read, wait = solid
    s.show_camp(CITY)
    s.loading.cancel()
    wait()
    assert s.solid.ready and s.solid.scene.name == CITY
    assert read[-1] == CITY


def test_the_card_gives_up_while_another_save_is_read(solid, _qapp):  # noqa: F811
    p, s, _read, _wait = solid
    p._doc.plans = {}
    s._flat()
    while s.loading is not None:
        _qapp.processEvents()
    p._doc.plans = {}                       # as when that read was the last
    s.refresh()
    while s.loading is not None:
        _qapp.processEvents()
    _qapp.processEvents()
    assert set(s.canvas.marks) == set(CP.SPOTS[HILL])


# -- files that are not as they should be ------------------------------------------


class Files:
    """A game with only these."""

    def __init__(self, **of):
        self.of = of

    def get(self, path):
        data = self.of.get(path.rpartition("/")[2].partition(".")[0])
        if isinstance(data, Exception):
            raise data
        return data


def thing(name, *inside):
    kind = type("T", (), {"name": name, "fields": (),
                          "index": {"_childSceneObjects": 0}})
    return CS.Obj(kind, [SF.ObjList(list(inside))], b"1")


def part(id_, **of):
    """One of the lists of a file, with these fields."""
    names = [type("F", (), {"name": n}) for n in of]
    kind = type("T", (), {"name": "x", "fields": names, "index": {
        n: i for i, n in enumerate(of)}})
    return CS.Obj(kind, list(of.values()), id_)


def test_rocks_that_were_put_down_as_one():
    def file(path):
        return part(b"", _path=path.encode())

    def at(*xs):
        return b"".join(struct.pack("<10f", 1, 1, 1, 0, 0, 0, 1, x, 0, 0)
                        for x in xs)

    def rocks(*of, gone=()):
        many = SF.ObjList(list(of))
        many.gone = gone
        return part(b"c", _meshGroupInfo=many)

    def shown(have):
        t = CS._Thing()
        t.parts[b"c"] = have
        return [(p, x[2][0]) for p, x in CS._World(Files())._models(
            t, CS._HERE)]
    have: dict = {}
    name = "_staticMeshInstanceFileName"
    CS._World._part(have, rocks(
        part(b"1", **{name: file("A/Cliff.pami"), "_transforms": at(1, 5)}),
        part(b"2", **{name: file("a/bush.pat"), "_transforms": at(7)}),
        part(b"3", **{name: file("a/captureonly.pami"),
                      "_transforms": at(9)})))
    every = [("a/cliff.pami", 1), ("a/cliff.pami", 5), ("a/bush.pat", 7)]
    assert shown(have) == every
    # where it is used, only what is different is said of them
    CS._World._part(have, rocks(part(b"1", _ignoreCollisionMasks=3)))
    assert shown(have) == every
    CS._World._part(have, rocks(part(b"2", _transforms=at(8)), gone=(b"1",)))
    assert shown(have) == [("a/bush.pat", 8)]


@pytest.mark.parametrize("start", [b"", b"\xef\xbb\xbf\r\n"])
def test_a_small_file_that_is_locked(monkeypatch, start):
    from types import SimpleNamespace as N

    from cdse.archive import paz_read
    from cdse.archive.paz_crypto import decrypt
    plain = start + b"<StaticMeshInstance Version=\"1\">"
    files = CS._Files.__new__(CS._Files)
    files._at = {"a/pond.pami": N(data=decrypt(plain, "pond.pami")),
                 "a/rock.pami": N(data=plain)}
    monkeypatch.setattr(paz_read, "_extract_from_paz", lambda e: e.data)
    assert files.get("A/Pond.pami") == files.get("a/rock.pami") == plain


def test_a_prefab_in_itself_ends(monkeypatch):
    world = CS._World(Files(a=b"", b=b""))
    a, b = (f"object/{n}.prefab" for n in "ab")
    world._prefabs = {a: thing("x", thing(b)), b: thing("x", thing(a))}
    assert world._thing(thing(a)).inside
    monkeypatch.setattr(CS, "_MOST_THINGS", 2)
    with pytest.raises(ValueError):
        world._thing(thing(a))


def test_a_prefab_that_cannot_be_read_is_left_out():
    class Odd(Exception):
        pass
    world = CS._World(Files(a=Odd(), b=b"nothing"))
    assert world.prefab("object/a.prefab") is None
    assert world.prefab("object/b.prefab") is None and world.unread == 2
    with pytest.raises(LoadCancelled):
        CS._World(Files(a=LoadCancelled())).prefab("object/a.prefab")


def test_a_backup_without_its_archive_is_passed_over(tmp_path, monkeypatch):
    from types import SimpleNamespace as N
    (tmp_path / "here.paz").write_bytes(b"x")
    monkeypatch.setattr(CS, "_pamt_entries", lambda root, _g: [
        N(path=CS._ROOT + "A.palevel", paz_file=str(tmp_path / root))])
    files = CS._Files(N(_roots=("gone.paz", "here.paz")))
    assert files._at[CS._ROOT + "a.palevel"].paz_file.endswith("here.paz")
