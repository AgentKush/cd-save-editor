"""The app's icon, on its windows and in the taskbar."""
from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from cdse.platform import IS_MACOS


def put_on(app: QApplication) -> None:
    """On a Mac the icon comes with the app bundle, and one that is set here
    would stand in the Dock larger than its neighbours."""
    if not IS_MACOS:
        root = Path(getattr(sys, "_MEIPASS", None)
                    or Path(__file__).resolve().parents[3])
        app.setWindowIcon(QIcon(str(root / "assets" / "icon" / "app.ico")))
