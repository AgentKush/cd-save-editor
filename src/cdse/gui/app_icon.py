"""The app's icon, on its windows, in them and in the taskbar: the game's own.

It is read from the player's game and kept in the app's folder, because the
game's program is large and slow to open. A program that was built on a
computer with the game has it inside already. Without a game it is the app's
own drawing."""
from __future__ import annotations

import logging
import os
import sys
import threading
from pathlib import Path

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from cdse.archive import exe_icon
from cdse.gui.look import art
from cdse.platform import IS_MACOS, app_data_dir

logger = logging.getLogger(__name__)

_ROOT = Path(getattr(sys, "_MEIPASS", None)
             or Path(__file__).resolve().parents[3]) / "assets" / "icon"
#: what a build puts there, see save-editor.spec
BUILT_IN = _ROOT / "game.ico"


def put_on(app: QApplication) -> None:
    """What is there at once. On a Mac the icon comes with the app bundle,
    and the app's drawing would stand in the Dock larger than others."""
    kept = _kept()
    if BUILT_IN.is_file():
        _show(app, QIcon(str(BUILT_IN)))
    elif not IS_MACOS:
        own = QIcon(str(_ROOT / "app.ico"))
        game = QIcon(str(kept)) if kept.is_file() else own
        if game is own or game.pixmap(32).isNull():
            app.setWindowIcon(own)
            art.use_icon(None)
        else:
            _show(app, game)


def _show(app: QApplication, icon: QIcon) -> None:
    app.setWindowIcon(icon)
    art.use_icon(icon)
    for w in app.allWidgets():
        w.update()


def use_game(app: QApplication, game: Path | None) -> threading.Thread | None:
    """Read the game's icon beside everything else, unless it is known."""
    if game is None or BUILT_IN.is_file():
        return None
    if IS_MACOS:                    # ``game`` is a folder in the game's bundle
        file = game.parent / "CrimsonDesert_AppIcon.icns"
        if file.is_file() and not (icon := QIcon(str(file))).isNull():
            _show(app, icon)
        return None
    if _kept().is_file():
        return None
    done = _Done(app)
    done.read.connect(lambda: _show(app, QIcon(str(_kept()))))
    t = threading.Thread(target=_read, daemon=True, name="icon",
                         args=(game / "bin64" / "CrimsonDesert.exe", done))
    t.start()
    return t


class _Done(QObject):
    read = Signal()


def _kept() -> Path:
    return app_data_dir() / "game.ico"


def _read(exe: Path, done: _Done) -> None:
    to = _kept()
    part = to.with_suffix(".part")
    try:
        data = exe_icon.read(exe)
        to.parent.mkdir(parents=True, exist_ok=True)
        part.write_bytes(data)
        os.replace(part, to)
        done.read.emit()
    except (OSError, ValueError) as e:
        logger.info("the game's icon wasn't read: %s", type(e).__name__)
    except RuntimeError:
        logger.debug("the app was closed meanwhile")
