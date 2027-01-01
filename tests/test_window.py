"""The app around the Save Editor: its window, settings and own folder."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QProcess, Qt
from PySide6.QtGui import QCloseEvent, QColor
from PySide6.QtTest import QSignalSpy
from PySide6.QtWidgets import QLabel

from cdse import APP_NAME, __version__, i18n, settings
from cdse.gui.pages import about_page, settings_page
from cdse.gui.window import Window
from cdse.platform import IS_MACOS, app_data_dir

if IS_MACOS and os.environ["QT_QPA_PLATFORM"] == "offscreen":
    # the library asks macOS for the real window, and there is none
    pytest.skip("needs a real window on a Mac; the build tries the app",
                allow_module_level=True)

SRC = Path(__file__).resolve().parents[1] / "src"


@pytest.fixture
def window(qapp, monkeypatch):
    from cdse.gui.pages.save_editor_page import SaveEditorPage
    monkeypatch.setattr(SaveEditorPage, "refresh", lambda _s: None,
                        raising=False)
    i18n.load("en")
    w = Window(None)
    yield w
    w.save_editor.may_close = lambda: True
    w.close()
    w.deleteLater()
    i18n.load("en")
    qapp.setLayoutDirection(Qt.LayoutDirection.LeftToRight)


def test_it_opens_on_the_save_editor(window):
    assert window.windowTitle() == f"{APP_NAME} {__version__}"
    assert window.titleBar.titleLabel.text() == window.windowTitle()
    assert window.stackedWidget.currentWidget() is window.save_editor
    names = [window.navigationInterface.widget(p.objectName()).text()
             for p in window.pages]
    assert names == ["Save Editor", "Settings", "About"]


def test_a_size_from_windows_before_the_title_is_there(window, monkeypatch):
    from PySide6.QtCore import QSize
    from PySide6.QtGui import QResizeEvent
    monkeypatch.delattr(window.titleBar, "titleLabel")
    window.resizeEvent(QResizeEvent(QSize(1200, 800), QSize(800, 600)))


def test_nothing_else_is_seen_while_it_is_made(qapp):
    """What is shown before it has a parent is a small window for a moment."""
    from PySide6.QtCore import QEvent, QObject
    from PySide6.QtWidgets import QWidget
    seen = []

    class Watch(QObject):
        def eventFilter(self, o, e):
            if e.type() == QEvent.Type.Show and isinstance(o, QWidget) \
                    and o.isWindow():
                seen.append(type(o).__name__)
            return False
    watch = Watch()
    qapp.installEventFilter(watch)
    try:
        w = Window(None)
    finally:
        qapp.removeEventFilter(watch)
    w.close()
    w.deleteLater()
    assert not seen


@pytest.mark.parametrize(("room", "want"), [
    ((1280, 672), (1240, 672)), ((960, 500), (960, 500)),
    ((1920, 1040), (1240, 820))])
def test_it_fits_the_screen(window, monkeypatch, room, want):
    from PySide6.QtCore import QRect
    monkeypatch.setattr(window, "screen", lambda: SimpleNamespace(
        availableGeometry=lambda: QRect(0, 0, *room)))
    window._fit_screen()
    assert (window.width(), window.height()) == want
    # the display of the tests has a frame of 2 around a window
    assert QRect(0, 0, *room).adjusted(-3, -3, 3, 3).contains(
        window.geometry())


def test_a_game_folder_that_cant_be_read_doesnt_stop_it(monkeypatch):
    from cdse import main
    from cdse.storage import game_finder

    def locked(_p):
        raise PermissionError
    settings.put("game", "X:/game")
    monkeypatch.setattr(game_finder, "resolve_game_directory", locked)
    monkeypatch.setattr(game_finder, "find_game_directories",
                        lambda: [Path("Y:/game")])
    assert main._game() is None


def test_changes_that_would_be_lost_hold_the_window(window):
    done = []
    window.save_editor.stop = lambda: done.append(window.isVisible())
    window.show()
    window.save_editor.may_close = lambda: False
    e = QCloseEvent()
    window.closeEvent(e)
    assert not e.isAccepted() and not done and window.isVisible()
    window.save_editor.may_close = lambda: True
    e = QCloseEvent()
    window.closeEvent(e)
    # it is gone from the screen before the work it waits for ends
    assert e.isAccepted() and done == [False]
    assert settings.get("window")


@pytest.mark.parametrize("code", ["de", "ar", "ja"])
def test_a_language_is_kept_and_everything_follows(window, qapp, code):
    page = window.settings_page
    page.language.setCurrentIndex(page.language.findData(code))
    assert settings.get("language") == code == i18n.current_language()
    texts = json.loads((SRC / "cdse" / "translations" / f"{code}.json")
                       .read_text("utf-8"))
    row = window.navigationInterface.widget(page.objectName())
    assert row.text() == texts["nav.settings"]
    seen = {w.text() for w in page.findChildren(QLabel)}
    assert texts["settings.theme"] in seen
    assert texts["settings.interface_zoom"] in seen
    assert (qapp.layoutDirection() == Qt.LayoutDirection.RightToLeft) \
        == (code == "ar")


def test_what_is_chosen_is_kept(window):
    page = window.settings_page
    page.theme.setCurrentIndex(settings.THEMES.index("light"))
    page._set_accent(QColor("#4cc2ff"))
    page.zoom.setCurrentIndex(settings.SCALES.index("1.25"))
    assert not page.restart.isHidden()
    kept = json.loads((app_data_dir() / "settings.json").read_text("utf-8"))
    assert kept == {"theme": "light", "accent": "#4cc2ff", "zoom": "1.25"}
    page.theme.setCurrentIndex(settings.THEMES.index("dark"))


@pytest.mark.parametrize("closes", [True, False])
def test_a_restart_asks_like_closing_does(window, monkeypatch, closes):
    started = []
    monkeypatch.setattr(QProcess, "startDetached",
                        lambda *a: started.append(a))
    monkeypatch.setenv("QT_SCALE_FACTOR", "1.5")
    monkeypatch.setenv("PYINSTALLER_RESET_ENVIRONMENT", "")
    monkeypatch.setattr(type(window), "close", lambda _s: closes)
    window.settings_page._restart()
    assert started == ([(sys.executable, ["-m", "cdse", "--again"])]
                       if closes else [])
    monkeypatch.undo()


def test_another_game_folder(window, monkeypatch, tmp_path):
    page = window.settings_page
    said = []
    monkeypatch.setattr(page, "_bar", lambda _m, key: said.append(key))
    monkeypatch.setattr(settings_page, "pick_directory",
                        lambda *_a: str(tmp_path))
    page._pick_folder()                      # no game in there
    assert said == ["settings.invalid_dir"] and not settings.get("game")
    monkeypatch.setattr(settings_page, "resolve_game_directory",
                        lambda p: p / "game")
    page._pick_folder()
    assert settings.get("game") == str(tmp_path / "game")
    assert window.save_editor.game()[0] == tmp_path / "game"


def test_the_backups_can_be_opened(window, monkeypatch):
    from cdse.engine.save_editor import backups_folder
    shown = []
    monkeypatch.setattr(about_page, "open_path", shown.append)
    assert backups_folder().parent == app_data_dir()
    seen = "\n".join(w.text() for w in window.about.findChildren(QLabel))
    assert "faisalkindi" in seen and "{app}" not in seen


def test_the_folder_is_not_that_of_the_mod_manager():
    assert app_data_dir().name == APP_NAME


def test_a_broken_settings_file_doesnt_stop_it():
    app_data_dir().mkdir(parents=True, exist_ok=True)
    for bad in ("", "[1]", '{"theme": 3}', "\udcff"):
        (app_data_dir() / "settings.json").write_bytes(
            bad.encode("utf-8", "surrogateescape"))
        assert settings.get("theme", "dark", settings.THEMES) == "dark"
    assert settings.put("theme", "light")
    assert settings.get("theme", "dark", settings.THEMES) == "light"


def test_the_whole_app_starts_and_ends(tmp_path):
    """In its own process, as a player starts it, with the look on."""
    script = tmp_path / "go.py"
    script.write_text(
        "import site, sys\n"
        "for p in [p for p in sys.path if p.endswith('site-packages')]:\n"
        "    site.addsitedir(p)\n"
        "from PySide6.QtCore import QTimer\n"
        "from PySide6.QtWidgets import QApplication\n"
        "from cdse import main\n"
        "main._game = lambda: None\n"
        "def end():\n"
        "    w = next(w for w in QApplication.topLevelWidgets()\n"
        "             if type(w).__name__ == 'Window')\n"
        "    from cdse.gui import look\n"
        "    assert look.on() and w.isVisible()\n"
        "    from cdse.gui.pages import skill_tree_view as s\n"
        "    assert s.GOLD == look.dark()['gold'], s.GOLD\n"
        "    for page in w.pages:\n"
        "        w.switchTo(page)\n"
        "        w.grab()\n"
        "    print('fine', flush=True)\n"
        "    w.close()\n"
        "run = QApplication.exec\n"
        "def go(*_a):\n"
        "    QTimer.singleShot(1500, end)\n"
        "    return run()\n"
        "QApplication.exec = go\n"
        "raise SystemExit(main.main())\n", "utf-8")
    run = subprocess.run(
        [sys.executable, "-B", str(script)], capture_output=True, text=True,
        timeout=120, cwd=tmp_path, check=False, env={
            **os.environ, "PYTHONPATH": os.pathsep.join(sys.path),
            "QT_QPA_PLATFORM": "offscreen", "LOCALAPPDATA": str(tmp_path),
            "XDG_DATA_HOME": str(tmp_path)})
    assert run.returncode == 0 and "fine" in run.stdout, run.stderr[-2000:]
    assert "Traceback" not in run.stderr
    assert (tmp_path / APP_NAME / "settings.json").is_file()


def test_the_bar_of_a_wayland_desktop_has_room(window, monkeypatch):
    """The button that saves is at the bottom."""
    from PySide6.QtCore import QRect

    from cdse.gui import window as W
    monkeypatch.setattr(window, "screen", lambda: SimpleNamespace(
        availableGeometry=lambda: QRect(0, 0, 1024, 640),
        devicePixelRatio=lambda: 1.25))       # a Steam Deck at 125 %
    monkeypatch.setattr(W.QGuiApplication, "platformName",
                        lambda: "wayland-egl")
    window._fit_screen()
    assert window.minimumHeight() == window.height() == 640 - 48


@pytest.mark.parametrize(("scheme", "want"), [
    ("Dark", "DARK"), ("Unknown", "DARK"), ("Light", "LIGHT")])
def test_the_systems_theme_on_linux(qapp, monkeypatch, scheme, want):
    from cdse.gui import theme
    hints = SimpleNamespace(
        colorScheme=lambda: getattr(Qt.ColorScheme, scheme))
    monkeypatch.setattr(theme, "IS_LINUX", True)
    monkeypatch.setattr(theme, "QApplication",
                        SimpleNamespace(styleHints=lambda: hints))
    assert theme.of("auto").name == want
    assert theme.of("light").name == "LIGHT"


# ── what is new ────────────────────────────────────────────────────────


def test_what_is_new_is_shown_once():
    from cdse.gui import news
    assert not news.is_new(False)            # somebody who has just got it
    assert not news.is_new(False)
    settings.put("seen", "0.0.1")            # the file replaced by hand
    assert news.is_new(False) and not news.is_new(False)
    assert news.is_new(True)                 # the app has updated itself


def test_it_is_shown_to_those_before_it_was_kept():
    from cdse.gui import news
    settings.put("window", "AAAA")
    assert news.is_new(False) and not news.is_new(False)


def test_what_is_new_is_of_this_version(window, qapp, monkeypatch):
    from cdse import update
    from cdse.gui import news
    assert news.OF == __version__ and news.NEWS
    opened = []
    monkeypatch.setattr(news.QDesktopServices, "openUrl",
                        lambda url: opened.append(url.toString()))
    window.show()
    window.about.news.click()
    box = window.findChild(news.NewsDialog)
    said = [w.text() for w in box.findChildren(QLabel)]
    assert all(i18n.tr(key) in said for key in news.NEWS)
    assert f"Version {__version__}" in said
    box.all.click()
    assert opened == [update.ALL]
    ended = QSignalSpy(box.finished)
    box.yesButton.click()                    # it fades out first
    assert ended.count() or ended.wait(10_000)
    box = news.show(window, True)
    assert f"Updated to version {__version__}." in [
        w.text() for w in box.findChildren(QLabel)]
    box.close()
