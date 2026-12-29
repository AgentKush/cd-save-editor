"""Dark or light."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication
from qfluentwidgets import Theme

from cdse.platform import IS_LINUX


def of(name: str) -> Theme:
    """The theme of a setting. What "auto" is on Linux is asked of Qt: the
    library runs a program of the system for it, which can't start with the
    built app's own libraries, and then takes it for light."""
    if name == "auto" and IS_LINUX:
        light = QApplication.styleHints().colorScheme() \
            == Qt.ColorScheme.Light
        return Theme.LIGHT if light else Theme.DARK
    return Theme[name.upper()]
