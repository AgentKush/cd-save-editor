"""What differs between Windows, macOS and Linux."""
from __future__ import annotations

import logging
import os
import shutil
import subprocess
import sys
from pathlib import Path

from cdse import APP_NAME

logger = logging.getLogger(__name__)

IS_WINDOWS = sys.platform == "win32"
IS_MACOS = sys.platform == "darwin"
IS_LINUX = sys.platform.startswith("linux")


def _user_data() -> Path:
    if IS_WINDOWS:
        local = os.environ.get("LOCALAPPDATA")
        return Path(local) if local else Path.home() / "AppData" / "Local"
    if IS_MACOS:
        return Path.home() / "Library" / "Application Support"
    xdg = os.environ.get("XDG_DATA_HOME")
    return Path(xdg) if xdg else Path.home() / ".local" / "share"


def app_data_dir() -> Path:
    """The app's own folder: the settings, the log and the backups. Whoever
    writes there creates it."""
    return _user_data() / APP_NAME


def cdumm_folder(game: Path) -> Path:
    """Where the mod manager CDUMM keeps its files for this game, if it is in
    use. Only its copies of the game's original files are of interest, and
    they are only read: with mods in the game's own files, the original ones
    are there. Someone may have moved the folder, and then a small file says
    where to."""
    try:
        moved = (_user_data() / "cdumm" / "cdmods_path.txt").read_text(
            "utf-8").strip()
        if moved and Path(moved).is_dir():
            return Path(moved)
    except (OSError, ValueError):
        pass
    return Path(game) / "CDMods"


def is_mac_game(game: Path) -> bool:
    """Whether this is the game's macOS version."""
    return IS_MACOS or "Contents/Resources/packages" in game.as_posix()


def open_path(path: Path) -> bool:
    """Show a file or a folder with the program the system has for it."""
    try:
        if IS_WINDOWS:
            os.startfile(path)
            return True
        tool = "open" if IS_MACOS else shutil.which("xdg-open")
        if tool:
            env = dict(os.environ)
            if IS_LINUX and getattr(sys, "frozen", False):
                # the built app has libraries of its own, which would be the
                # wrong ones for a program of the system
                for name in ("LD_LIBRARY_PATH", "QT_PLUGIN_PATH",
                             "QML2_IMPORT_PATH"):
                    env.pop(name, None)
                if was := env.pop("LD_LIBRARY_PATH_ORIG", None):
                    env["LD_LIBRARY_PATH"] = was
            subprocess.Popen([tool, str(path)], env=env)
            return True
    except OSError as e:
        logger.warning("not opened: %s", type(e).__name__)
    return False


_IS_WINE: bool | None = None


def is_wine() -> bool:
    """Whether this Windows program runs in Wine or Proton. Their ``ntdll``
    exports ``wine_get_version``, and that of Windows never does."""
    global _IS_WINE
    if _IS_WINE is None:
        _IS_WINE = False
        if IS_WINDOWS:
            try:
                import ctypes
                _IS_WINE = hasattr(ctypes.WinDLL("ntdll"), "wine_get_version")
            except OSError as e:
                logger.debug("is_wine: %s", e)
    return _IS_WINE
