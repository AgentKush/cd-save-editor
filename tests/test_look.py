"""Save Editor's own look: what can be read stays readable, whatever the theme and
the accent, and the classic look is left alone."""
from pathlib import Path

import pytest
from PySide6.QtCore import Qt
from PySide6.QtSvg import QSvgRenderer

from cdse.gui import look
from cdse.gui.look import art
from cdse.gui.look import tokens as T
from cdse.gui.look.recolour import recolour

ACCENTS = ("", "#0e7490", "#ff00ff", "#000000", "#ffffff", "#ffe600",
           "#2b0a3d")


@pytest.mark.parametrize("dark", (True, False))
@pytest.mark.parametrize("accent", ACCENTS)
def test_every_text_can_be_read_on_every_surface(dark, accent):
    c = T.Palette(dark, accent).c
    for text in T.TEXTS:
        for ground in (*T.SURFACES, "slab", "picked"):
            assert T.contrast(c[text], c[ground]) >= 4.5, (text, ground)
    for text, fill in (("on_gold", "gold"), ("on_gold", "gold_up"),
                       ("on_gold", "gold_down"), ("bone_text", "bone")):
        assert T.contrast(c[text], c[fill]) >= 4.5, (text, fill)
    assert T.contrast(c["gold"], c["here"]) >= 4.5
    for tone in ("good", "warn", "bad", "info", "gold"):
        assert T.contrast(T.DARK["text"], c[f"{tone}_deep"]) >= 4.5, tone


@pytest.mark.parametrize("dark", (True, False))
def test_a_border_that_can_be_used_is_seen(dark):
    c = T.Palette(dark).c
    for ground in ("ground", "rail", "panel", "well"):
        assert T.contrast(c["edge"], c[ground]) >= 3, ground
        assert T.contrast(c["gold"], c[ground]) >= 3, ground


@pytest.mark.parametrize("dark", (True, False))
def test_old_colours_keep_their_meaning_and_are_readable(dark):
    c = T.Palette(dark).c
    for fill, text in (("#DC2626", "#FFFFFF"), ("#2878D0", "white"),
                       ("#1A2E1A" if dark else "#E8F5E9",
                        "#81C784" if dark else "#2E7D32"),
                       ("#6366F1", "#FFFFFF")):
        out = recolour(f"QLabel {{ background: {fill}; color: {text}; "
                       "border-radius: 11px; }", c, dark, 4)
        got = dict(part.split(":") for part in
                   out[out.index("{") + 1:out.index("}")].split(";")
                   if part.strip())
        got = {k.strip(): v.strip() for k, v in got.items()}
        assert T.contrast(got["background"], got["color"]) >= 4.5, out
        assert got["border-radius"] == "4px"


@pytest.mark.parametrize("dark", (True, False))
def test_the_painted_ground_is_as_readable_as_its_colour(qapp, dark):
    """Grain and glow are painted over it: measure what is on the screen."""
    from PySide6.QtGui import QColor, QImage, QPainter

    from cdse.gui.look import paint
    c = T.Palette(dark).c
    image = QImage(900, 600, QImage.Format.Format_RGB32)
    image.fill(QColor(c["ground"]))
    p = QPainter(image)
    paint.ground(p, 900, 600, c, dark)
    p.end()
    spots = image.scaled(18, 12, mode=Qt.TransformationMode.SmoothTransformation)
    for x in range(spots.width()):
        for y in range(spots.height()):
            seen = spots.pixelColor(x, y)
            for text in T.TEXTS:
                assert T.contrast(c[text], seen.name()) >= 4.5, (text, x, y)
            if dark:        # neutral, not brown
                assert max(seen.getRgb()[:3]) - min(seen.getRgb()[:3]) <= 10


def test_a_sheet_follows_the_theme_there_and_back():
    dark, light = T.Palette(True).c, T.Palette(False).c
    names = {v: k for c in (light, dark) for k, v in reversed(c.items())}
    first = f"a {{ color: {dark['dim']}; background: {dark['panel']}; }}"
    there = recolour(first, light, True, 4, names)
    assert there == (f"a {{ color: {light['dim']}; "
                     f"background: {light['panel']}; }}")
    assert recolour(there, dark, False, 4, names) == first


def test_an_accent_never_looks_like_a_warning():
    for accent in ("#ff8d95", "#ff9f4a", "#c0392b", "#2ecc71"):
        for dark in (True, False):
            c = T.Palette(dark, accent).c
            for tone in ("good", "warn", "bad"):
                assert T.apart(c["gold"], c[tone]) > 20, (accent, tone)


def test_the_looks_own_colours_are_left_alone():
    c = T.Palette(True).c
    for name in (*T.TEXTS, *T.SURFACES, "edge", "line", "picked", "here"):
        sheet = f"color: {c[name]};"
        assert recolour(sheet, c, True, 4) == sheet, name


def test_every_page_icon_is_a_drawing(qapp):
    for name in art.ICONS:
        assert QSvgRenderer(art._svg(name, "#ffffff")).isValid(), name


# ── pictures ───────────────────────────────────────────────────────────


def _drawn(w: int, h: int, draw, dpr: float = 1):
    from PySide6.QtGui import QImage, QPainter
    im = QImage(round(w * dpr), round(h * dpr), QImage.Format.Format_ARGB32)
    im.setDevicePixelRatio(dpr)
    im.fill(0)
    p = QPainter(im)
    draw(p)
    p.end()
    return im


@pytest.mark.parametrize("px", (16, 32, 72, 160))
@pytest.mark.parametrize("dpr", (1, 1.5, 2))
def test_the_emblem_is_gold_in_ink_at_every_size(qapp, px, dpr):
    from PySide6.QtCore import QRectF
    im = _drawn(px, px, lambda p: art.emblem(p, QRectF(0, 0, px, px),
                                             rim=True), dpr)
    # the hilt is gold, there is ink around it, and nothing is cut off
    hilt = im.pixelColor(round(px * dpr * .5), round(px * dpr * .387)).name()
    assert T.contrast(hilt, "#0d0e10") > 7
    some = [im.pixelColor(x, y) for x in range(0, im.width(), 2)
            for y in range(0, im.height(), 2)]
    assert any(c.alpha() == 255 and c.lightness() < 60 for c in some)
    corner = max(2, round(px * dpr * .06))
    assert im.pixelColor(corner // 2, corner // 2).alpha() == 0


def test_the_apps_name_is_drawn_as_high_as_asked(qapp):
    from PySide6.QtGui import QFontDatabase

    from cdse.main import FONT
    root = Path(__file__).resolve().parents[1]
    assert QFontDatabase.addApplicationFont(str(root / FONT)) >= 0
    wide = round(art.lettering_width(38))
    im = _drawn(wide + 20, 58, lambda p: art.lettering(p, 10, 10, 38, "#fff"))
    inked = [(x, y) for x in range(im.width()) for y in range(im.height())
             if im.pixelColor(x, y).alpha() > 40]
    assert abs(min(x for x, _y in inked) - 10) <= 1
    assert abs(max(x for x, _y in inked) - 10 - wide) <= 2
    assert abs(min(y for _x, y in inked) - 10) <= 1
    assert abs(max(y for _x, y in inked) - 48) <= 1


_DRESSED = """
import site
import sys
for folder in [p for p in sys.path if p.endswith("site-packages")]:
    site.addsitedir(folder)                  # pywin32 needs its .pth
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget
app = QApplication(sys.argv[:1])
from qfluentwidgets import CaptionLabel, StrongBodyLabel, Theme, setTheme
from cdse.gui import look
was = QWidget.styleSheet, QWidget.setStyleSheet, QWidget.sizeHint
sets = []
QWidget.setStyleSheet = lambda w, q: (sets.append(w), was[1](w, q))[1]
setTheme(Theme.DARK)
look.start("game")
assert look.on() and QWidget.styleSheet is not was[0]
small = CaptionLabel("by Mirra")
assert len(sets) == 1, len(sets)
name, mine = StrongBodyLabel("Cloaks"), CaptionLabel("late")
mine.setTextColor("#dc2626", "#f87171")

def ink(w, colour):
    w.ensurePolished()
    got = w.palette().color(w.foregroundRole()).name()
    assert got == look.c()[colour], (w.text(), got, look.c()[colour])

def check():
    ink(small, "dim"), ink(name, "text"), ink(mine, "bad")
check()
seen = look.c()["text"]
given = small.styleSheet()
small.setStyleSheet(given)                   # read, and set again
assert small.styleSheet() == given
for theme in (Theme.LIGHT, Theme.DARK):
    setTheme(theme)
    QTest.qWait(50)
    check()
    assert (look.c()["text"] == seen) == (theme == Theme.DARK)
print("fine")
"""


def _alone(tmp_path, script: str) -> None:
    """In its own process: a look once put on stays on."""
    import os
    import subprocess
    import sys
    path = tmp_path / "alone.py"
    path.write_text(script, "utf-8")
    run = subprocess.run(
        [sys.executable, "-B", str(path)], capture_output=True, text=True,
        timeout=180, cwd=tmp_path, check=False, env={
            **os.environ, "PYTHONPATH": os.pathsep.join(sys.path),
            "QT_QPA_PLATFORM": "offscreen", "LOCALAPPDATA": str(tmp_path),
            "APPDATA": str(tmp_path)})
    assert "fine" in run.stdout, run.stderr[-2000:]


def test_a_new_label_is_dressed_once_and_follows_the_theme(tmp_path):
    _alone(tmp_path, _DRESSED)


_START = """
import site
import sys
for folder in [p for p in sys.path if p.endswith("site-packages")]:
    site.addsitedir(folder)                  # pywin32 needs its .pth
from PySide6.QtCore import QEvent, Qt, QTimer
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import *
from cdse.gui import look
from cdse.gui.look import parts
from cdse.i18n import load
app = QApplication([])
load("en")
look.start("game")
from qfluentwidgets import *
assert look.on()
win = QWidget()
win.resize(1000, 700)
win.show()
"""

_ASKED = _START + """
import qfluentwidgets as Q
from cdse.gui.look import plain

def answer(name, text=""):
    box = next(w for w in app.allWidgets()
               if isinstance(w, Q.MessageBoxBase | Q.MessageBox)
               and w.isVisible())
    for edit in box.findChildren(Q.LineEdit):
        edit.setText(text)
    getattr(box, name).click()

Yes, No = QMessageBox.StandardButton.Yes, QMessageBox.StandardButton.No
for button, want in (("yesButton", Yes), ("cancelButton", No)):
    box = QMessageBox(QMessageBox.Icon.Question, "Title", "Text?", Yes | No,
                      win)
    QTimer.singleShot(50, lambda b=button: answer(b))
    assert box.exec() == want, button
QTimer.singleShot(50, lambda: answer("yesButton", "typed"))
assert QInputDialog.getText(win, "Title", "Name:") == ("typed", True)
QTimer.singleShot(50, lambda: answer("cancelButton", "typed"))
assert not QInputDialog.getText(win, "Title", "Name:")[1]
print("fine")
"""

_PARTS = _START + """
def seen(w):
    image = w.grab().toImage()
    return image.pixelColor(image.width() // 2, image.height() - 6).name()
for theme in (Theme.DARK, Theme.LIGHT, Theme.DARK):
    setTheme(theme)
    gold, quiet = PrimaryPushButton("", win), PrimaryPushButton("", win)
    parts.rank(quiet, "plain")
    for b in (gold, quiet):
        b.resize(160, 40)
        b.show()
    app.processEvents()
    assert seen(gold) != seen(quiet), theme
    text = TextEdit(win)
    text.resize(300, 200)
    text.show()
    app.processEvents()
    assert text.grab().toImage().pixelColor(150, 100).name() == \\
        look.c()["well"].lower(), theme
print("fine")
"""


def test_qts_own_questions_look_like_the_others_and_answer_the_same(
        tmp_path):
    _alone(tmp_path, _ASKED)


def test_the_parts_of_a_page(tmp_path):
    _alone(tmp_path, _PARTS)


def test_the_parts_leave_the_classic_look_alone(qapp):
    """Nothing is on here: every one of them must do nothing."""
    from PySide6.QtWidgets import QFrame, QLabel
    from qfluentwidgets import PrimaryPushButton

    from cdse.gui.look import parts
    assert not look.on()
    label, card, button = QLabel("a"), QFrame(), PrimaryPushButton("b")
    before = (label.font(), label.styleSheet(), label.alignment(),
              label.sizePolicy(), button.styleSheet(), card.focusPolicy())
    for call in (parts.headline, parts.start):
        call(label)
    parts.picked(card)
    parts.rank(button, "plain")
    assert before == (label.font(), label.styleSheet(), label.alignment(),
                      label.sizePolicy(), button.styleSheet(),
                      card.focusPolicy())
    assert "paintEvent" not in vars(label) and "paintEvent" not in vars(card)
    assert look.tone("bad", "#123456") == "#123456"
    assert look.qss("text", "QLabel {}") == "QLabel {}"


_VIEWS = _START + """
from cdse.gui.look import tokens as T, views
from cdse.gui.pages import (camp_view, journal_view, mounts_view, people_canvas,
                             people_view,
                             quest_line_key, quest_tree_view, quest_view,
                             skill_tree_view,
                             world_map_view)
files = journal_view, people_view, quest_view, skill_tree_view, world_map_view
setThemeColor("#2878D0")                          # as Save Editor starts
setTheme(Theme.LIGHT)
views.fit()
dark = T.Palette(True).c
for f in files:                                   # dark in both themes
    assert (f.GOLD, f.TEXT) == (dark["gold"], dark["text"]), f.__name__
assert quest_tree_view._COLOURS[quest_tree_view.NOW] == dark["gold"]
assert quest_line_key.TEXT == quest_tree_view.TEXT == dark["text"]
assert skill_tree_view.PICKED == "#ffb305"        # the game's own

class SkillTreeView(QWidget):
    pass
SkillTreeView.__module__ = skill_tree_view.__name__
page = QWidget()
v = SkillTreeView(page)
b, away = QPushButton("Learn", v), QPushButton("Save")
b.setProperty("part", "main")
v.setStyleSheet(skill_tree_view._QSS)
dressed = views.sheet(v, skill_tree_view._QSS)
assert dark["gold"] in dressed
for old in ("#ffd292", "#f6f0f0", "#acacac"):
    assert old not in dressed, old
assert views.inside(b) and not views.inside(away)
assert views.colours_for(b) == dark
assert views.colours_for(away) == T.Palette(False).c

setThemeColor("#4cc2ff")                          # the accent is there too
views.fit()
mine = T.Palette(True, "#4cc2ff").c
assert mine["gold"] != dark["gold"]
assert skill_tree_view.GOLD == journal_view.GOLD == mine["gold"]
assert skill_tree_view.PICKED == mine["gold_up"]
assert people_canvas.STYLES[people_canvas.L.FAMILY].colour == mine["gold"]

# one of a few has a dot in its ring, not the tick that leaves it
from cdse.gui.pages.world_map_view import _Check
marks = []
for one in (True, False):
    c = _Check(14, one=one)
    c.setText("Stop at 99")
    c.setChecked(True)
    c.resize(200, 24)
    shot = c.grab().toImage()
    marks.append([shot.pixelColor(x, y).name() for x in range(20)
                  for y in range(24)])
assert marks[0] != marks[1]
assert look.c()["gold"] in marks[0]
print("fine")
"""


_QUESTS = _START + """
from types import SimpleNamespace
from cdse.gui.look import views
from cdse.gui.pages import quest_dialogs as Q
from cdse.gui.pages.world_map_view import _Check


class Ask(Q._Ask):
    def __init__(self):
        super().__init__("Reset?", "Reset quest", None, str, bool, "", win)
        self._col.addLayout(self._said)
        self._box = self._tick("Also the later ones", True)
        self._col.addWidget(self._box)
        self.more = self._list_button("Show what moves", lambda: None)
        for i in range(40):                   # more than the window has room for
            self._point(str(i))
        self._end_with("Not now")


for theme in (Theme.DARK, Theme.LIGHT):       # a dialog like the others
    setTheme(theme)
    app.processEvents()
    box = Ask()
    box.show()
    app.processEvents()
    t = look.c()
    assert views.colours_for(box._box) == t
    assert not box.yesButton.isEnabled()
    assert "#1f2023" not in box.widget.styleSheet()
    bad = [w for w in box.findChildren(QLabel) if w.text() == "Not now"]
    assert bad[0].palette().windowText().color().name() == t["bad"]
    assert box.yesButton.height() == box.cancelButton.height() == 36
    assert box.more.palette().buttonText().color().name() == t["text"]
    assert box.more.grab().toImage().pixelColor(
        box.more.width() // 2, 3).name() != t["text"]
    assert box.widget.height() <= win.height()
    assert win.rect().contains(box.cancelButton.mapTo(
        win, box.cancelButton.rect().bottomRight()))
    box.close()
print("fine")
"""


def test_the_quest_dialogs_are_like_the_others(tmp_path):
    _alone(tmp_path, _QUESTS)


def test_the_screens_like_the_games_share_the_looks_colours(tmp_path):
    _alone(tmp_path, _VIEWS)


def test_every_colour_of_those_screens_has_a_name():
    from cdse.gui.look import views
    names = T.Palette(True).c
    for name in (*views._MEANS.values(), *views._SHEET.values()):
        assert name in names, name


_FIXES = _START + """
from cdse.gui.look import skin
setTheme(Theme.DARK)


def seen(w):
    image = w.grab().toImage()
    return {image.pixelColor(x, y).name() for x in range(image.width())
            for y in range(image.height())}


# the library's own tick is drawn like Save Editor's, ticked or not
page = QWidget()
box = CheckBox("Select all", page)
box.resize(160, 30)
box.setChecked(True)
page.show()
assert look.c()["gold"] in seen(box)
box.setChecked(False)
assert look.c()["gold"] not in seen(box)

# what isn't a widget can be asked about too: a test's stand-in for a box
assert look.warn(object()) is not None

# sheets of a colour that is gone don't stay
sizes = []
for colour in ("#123abc", "#22aa77", "#aa7722", "#7722aa", "#bb2255"):
    setThemeColor(colour)
    app.processEvents()
    sizes.append(len(skin._MADE))
assert max(sizes[1:]) <= sizes[1] + 5, sizes

# a colour that was the accent once is what it was again
setThemeColor("#2ecc71")
look.c()
setThemeColor("#cc2222")
said = QLabel("Clean")
said.setStyleSheet("color: #2ECC71;")
said.ensurePolished()
assert said.palette().color(said.foregroundRole()).name() == look.c()["good"]

# a box to tick has room for its text, on one line and with the look's font
from cdse.gui.look import faces
from cdse.gui.pages.world_map_view import _Check
face = app.font()
face.setWordSpacing(1)
app.setFont(face)
box = _Check(14)
box.setText("Show what I haven't found (spoilers)")
box.resize(box.sizeHint())
assert box.height() == box.heightForWidth(box.width()) == \\
    box.heightForWidth(4000)
marks = []
for way in (Qt.LayoutDirection.LeftToRight, Qt.LayoutDirection.RightToLeft):
    box.setLayoutDirection(way)
    image = box.grab().toImage()
    ground = image.pixelColor(box.width() // 2, 0)
    marks.append([any(image.pixelColor(x, y) != ground for y in range(24))
                  for x in (3, box.width() - 4)])
assert marks == [[True, False], [False, True]], marks

# another theme reaches a page that nobody sees, too
from PySide6.QtTest import QTest
hidden = [CaptionLabel(str(i)) for i in range(40)]
setTheme(Theme.LIGHT)
QTest.qWait(600)
assert {w.palette().color(w.foregroundRole()).name()
        for w in hidden} == {look.c()["dim"]}
print("fine")
"""


def test_what_the_review_of_the_look_found(tmp_path):
    _alone(tmp_path, _FIXES)



def test_a_gold_that_is_picked_never_is_the_colour_of_a_state():
    """Old style sheets say a state by its colour: one that is the accent
    too became the accent."""
    for dark in (True, False):
        plain = T.Palette(dark).c
        for name in ("good", "warn", "bad", "info"):
            for accent in (plain[name], "#dc2626", "#16a34a"):
                c = T.Palette(dark, accent).c
                assert c["gold"] not in (
                    c["good"], c["warn"], c["bad"], c["info"])


def test_a_font_that_is_damaged_is_no_font(tmp_path):
    from cdse.engine.game_pictures import font_files
    from cdse.gui.look.fonts import FILES
    folder = tmp_path / "0012"
    folder.mkdir()
    (folder / "0.pamt").write_bytes(b"\x00" * 400)
    (folder / "0.paz").write_bytes(b"\xff" * 400)
    assert font_files(tmp_path, FILES) == {}


def test_every_colour_the_save_editors_screens_write_is_looked_after():
    """One that is new in their style sheets would stay as it is."""
    import re
    from importlib import import_module

    from cdse.gui.look import views
    for name in views.MODULES:
        sheet = getattr(import_module(name), "_QSS", "")
        new = {c.lower() for c in re.findall("#[0-9a-fA-F]{6}", sheet)
               } - set(views._SHEET)
        assert not new, (name, new)


@pytest.mark.parametrize("scale", [1.0, 2.0])
def test_a_big_window_draws_its_paper_and_rows_once(
        qapp, monkeypatch, scale) -> None:
    """The paper of a big window is more than ``_ROOM`` on its own. It threw
    everything else out, and each frame drew it all again."""
    from collections import OrderedDict

    from PySide6.QtCore import QRectF
    from PySide6.QtGui import QPainter, QPixmap

    from cdse.gui.look import paint
    from cdse.gui.look.tokens import DARK
    monkeypatch.setattr(paint, "_kept", OrderedDict())
    wide, high = round(5120 / scale), round(2880 / scale)
    on = QPixmap(64, 64)
    on.setDevicePixelRatio(scale)

    def frame() -> None:
        p = QPainter(on)
        paint.ground(p, wide, high, DARK, True)
        for seed in range(7):
            for tone in ("panel", "raised"):
                paint.slab(p, QRectF(0, 0, wide - 300, 70), DARK[tone],
                           DARK["text"], seed=seed)
        p.end()
    frame()
    first = [id(pm) for pm in paint._kept.values()]
    frame()
    assert sorted(id(pm) for pm in paint._kept.values()) == sorted(first)
    assert len(first) == 1 + 14 + 1          # and the tile of grain


def test_drawings_of_other_sizes_are_let_go(qapp, monkeypatch) -> None:
    from collections import OrderedDict

    from cdse.gui.look import paint
    monkeypatch.setattr(paint, "_kept", OrderedDict())
    monkeypatch.setattr(paint, "_ROOM", 1 << 20)
    for n in range(40):
        paint._keep(("one", n), 256, 256, 1.0, lambda _p: None)
    held = sum(map(paint._bytes, paint._kept.values()))
    assert held <= (1 << 20) + 2 * 256 * 256 * 4


_MESSAGES = _START + """
from PySide6.QtTest import QTest
from cdse import update
from cdse.gui import updates as U
from cdse.gui.pages.save_editor_page import SaveEditorPage
from cdse.gui.window import Window
win.close()
SaveEditorPage.refresh = lambda _s: None
win = Window(None)
win.show()
pages, of = win.stackedWidget, win.updates
def top():
    QTest.qWait(350)                         # they slide in
    return pages.mapTo(win, pages.rect().topLeft()).y()
for code in ("en", "ar"):
    win._new_language(code)
    win.resize(1240, 820)
    was = top()
    of._update = update.Update("9.9.9", "", 1, "")
    of._set(U.OUT)
    other = U.InfoBar.success("", "Another", duration=-1, parent=win,
                              position=U.InfoBarPosition.TOP)
    for width in (1240, 1000):
        win.resize(width, 720)
        below = top()
        one, two = of._bar.geometry(), other.geometry()
        assert win.titleBar.height() <= one.top(), (code, one)
        assert one.bottom() < two.top() and two.bottom() < below, (code, two)
        nav = win.navigationInterface.geometry()
        for at in (one, two):
            assert win.rect().contains(at) and not nav.intersects(at), code
    win.resize(1700, 720)                    # the sidebar pushes the page
    side = win.navigationInterface
    for opens in (True, False):
        side.panel.toggle()
        QTest.qWait(500)
        below = top()
        assert (side.width() > 100) == opens, (code, side.width())
        one, two = of._bar.geometry(), other.geometry()
        for at in (one, two):
            assert win.rect().contains(at), (code, at)
            assert not side.geometry().intersects(at), (code, at)
            middle = pages.mapTo(win, pages.rect().center()).x()
            assert abs(at.center().x() - middle) < 3, (code, opens, at)
        assert one.bottom() < two.top() and two.bottom() < below, code
    of._set(U.IDLE)                          # the other one goes up
    less = top()
    assert was < less < below and other.y() < two.top()
    other.close()
    assert top() == was
# Windows does this while the app starts maximized: it tells of the size from
# before when the window has its real one
from PySide6.QtCore import QCoreApplication, QSize
from PySide6.QtGui import QResizeEvent
from cdse.gui import news
box = news.show(win, True)
QCoreApplication.sendEvent(win, QResizeEvent(QSize(650, 507), QSize(640, 480)))
QTest.qWait(50)
assert box.size() == win.size() != QSize(650, 507), box.size()
card = box.widget.geometry().center() - box.rect().center()
assert card.manhattanLength() < 4, card
print("fine")
"""


def test_a_message_covers_nothing(tmp_path):
    """It has a line of its own, and the page is below it meanwhile."""
    from cdse.platform import IS_MACOS
    if IS_MACOS:
        pytest.skip("the library asks macOS for the real window")
    _alone(tmp_path, _MESSAGES)
