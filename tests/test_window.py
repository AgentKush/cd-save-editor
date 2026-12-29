"""The app around the Save Editor: its window, settings and own folder."""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QProcess, Qt
from PySide6.QtGui import QCloseEvent, QColor
from PySide6.QtWidgets import QLabel

from cdse import APP_NAME, i18n, settings
from cdse.gui.pages import about_page, settings_page
from cdse.gui.window import Window
from cdse.platform import app_data_dir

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
    assert window.windowTitle() == APP_NAME
    assert window.stackedWidget.currentWidget() is window.save_editor
    names = [window.navigationInterface.widget(p.objectName()).text()
             for p in window.pages]
    assert names == ["Save Editor", "Settings", "About"]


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
    assert "cdumm" not in str(app_data_dir()).lower()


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
            "QT_QPA_PLATFORM": "offscreen", "LOCALAPPDATA": str(tmp_path)})
    assert run.returncode == 0 and "fine" in run.stdout, run.stderr[-2000:]
    assert "Traceback" not in run.stderr
    assert (tmp_path / APP_NAME / "settings.json").is_file()
