"""The accent colour, which can be picked in the settings, and the word that
it changed, for what has it in a style sheet of its own."""
from __future__ import annotations

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QColor
from qfluentwidgets import themeColor

#: stands for "none picked": the look has its own gold instead
DEFAULT_ACCENT = "#2878D0"


def current_accent() -> QColor:
    """The one now."""
    c = themeColor()
    return c if c.isValid() else QColor(DEFAULT_ACCENT)


def accent_shades() -> tuple[str, str, str]:
    """Return ``(base, hover, pressed)`` hexes derived from the accent."""
    c = current_accent()
    return c.name(), c.lighter(115).name(), c.darker(118).name()


def _rel_luminance(c: QColor) -> float:
    """WCAG relative luminance of a colour (0..1)."""
    def _lin(v: int) -> float:
        s = v / 255.0
        return s / 12.92 if s <= 0.03928 else ((s + 0.055) / 1.055) ** 2.4
    return (0.2126 * _lin(c.red()) + 0.7152 * _lin(c.green())
            + 0.0722 * _lin(c.blue()))


def accent_fg() -> str:
    """Best-contrast text colour for text sitting *on* the accent.

    White text on a bright accent (e.g. teal/lime) is hard to read, so we
    switch to near-black once white's contrast drops off. A slight bias
    keeps the familiar white-on-blue look for the default accent.
    """
    L = _rel_luminance(current_accent())
    contrast_white = 1.05 / (L + 0.05)
    contrast_black = (L + 0.05) / 0.05
    return "#FFFFFF" if contrast_white * 1.1 >= contrast_black else "#141414"


class _AccentBus(QObject):
    changed = Signal()


_bus = _AccentBus()


def bus() -> _AccentBus:
    return _bus


def notify_changed() -> None:
    """After ``setThemeColor``."""
    _bus.changed.emit()
