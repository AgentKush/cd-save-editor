"""Starts the app."""
from __future__ import annotations

import logging
import os
import sys
import threading
from logging.handlers import RotatingFileHandler
from pathlib import Path

from cdse import APP_NAME, __version__, i18n, settings
from cdse.platform import IS_WINDOWS, app_data_dir

logger = logging.getLogger(__name__)

FONT = "assets/fonts/Oxanium-VariableFont_wght.ttf"


def _start_log() -> None:
    kinds: list[logging.Handler] = []
    try:
        app_data_dir().mkdir(parents=True, exist_ok=True)
        kinds.append(RotatingFileHandler(
            app_data_dir() / "log.txt", maxBytes=2_000_000, backupCount=1,
            encoding="utf-8", delay=True))
    except OSError:
        pass                                 # it works without one, too
    if sys.stderr is not None:               # there is none in the exe
        kinds.append(logging.StreamHandler())
    logging.basicConfig(
        level=logging.INFO, handlers=kinds or [logging.NullHandler()],
        format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    def fell(kind, e, tb) -> None:
        logger.critical("not caught", exc_info=(kind, e, tb))
    sys.excepthook = fell
    threading.excepthook = lambda a: fell(
        a.exc_type, a.exc_value, a.exc_traceback)
    logger.info("%s %s, %s", APP_NAME, __version__, sys.platform)


def _language() -> str:
    """The one that was chosen, or else the system's if the app has it."""
    from PySide6.QtCore import QLocale
    codes = tuple(c for c, _name in i18n.available_languages())
    if chosen := settings.get("language", among=codes):
        return chosen
    for name in QLocale.system().uiLanguages():
        name = name.replace("_", "-")
        if name.startswith("zh"):
            return "zh-TW" if any(
                x in name for x in ("Hant", "TW", "HK", "MO")) else "zh-CN"
        for code in codes:
            if code.split("-")[0] == name.split("-")[0]:
                return code
    return "en"


def _game() -> Path | None:
    """The game folder: the one that was chosen, or the first that is
    found."""
    from cdse.storage.game_finder import (
        find_game_directories,
        resolve_game_directory,
    )
    if saved := settings.get("game"):
        if game := resolve_game_directory(Path(saved)):
            return game
        logger.info("the game isn't in the chosen folder any more")
    try:
        found = find_game_directories()
    except Exception:
        logger.exception("the game wasn't searched for")
        return None
    logger.info("game folders found: %d", len(found))
    return next((g for f in found if (g := resolve_game_directory(f))), None)


def main() -> int:
    _start_log()
    zoom = settings.get("zoom", "1.0", settings.SCALES)
    if zoom != "1.0":
        os.environ.setdefault("QT_SCALE_FACTOR", zoom)  # Qt reads it once
    if IS_WINDOWS:                           # its own place in the taskbar
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
            APP_NAME.replace(" ", ""))

    from PySide6.QtCore import QLockFile, Qt
    from PySide6.QtGui import QFontDatabase
    from PySide6.QtWidgets import QApplication, QMessageBox
    app = QApplication(sys.argv)
    app.setStyle("fusion")
    app.setApplicationName(APP_NAME)
    from cdse.gui import app_icon
    app_icon.put_on(app)
    i18n.load(_language())
    if i18n.is_rtl():
        app.setLayoutDirection(Qt.LayoutDirection.RightToLeft)

    # two of them would write to the same saves and backups
    lock = QLockFile(str(app_data_dir() / "open.lock"))
    lock.setStaleLockTime(0)                 # only one that crashed is stale
    if not lock.tryLock(10_000 if "--again" in sys.argv else 100) \
            and lock.error() == QLockFile.LockError.LockFailedError:
        QMessageBox.information(None, APP_NAME, tr_open())
        return 1

    from qfluentwidgets import Theme, setFontFamilies, setTheme, setThemeColor

    from cdse.gui import accent, fluent_speed, look
    root = Path(getattr(sys, "_MEIPASS", None)
                or Path(__file__).resolve().parents[2])
    if QFontDatabase.addApplicationFont(str(root / FONT)) >= 0:
        setFontFamilies(["Oxanium", "Segoe UI"])
    fluent_speed.start()
    setTheme(Theme[settings.get("theme", "dark", settings.THEMES).upper()])
    setThemeColor(settings.get("accent", accent.DEFAULT_ACCENT))
    look.start()
    game = _game()
    look.use_game(game)

    from cdse.gui.window import Window
    window = Window(game)
    window.show()
    done = app.exec()
    lock.unlock()
    return done


def tr_open() -> str:
    return i18n.tr("about.already_open")
