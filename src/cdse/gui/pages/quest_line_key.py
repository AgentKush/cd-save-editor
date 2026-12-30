"""What the lines of a quest tree mean: a small box in its corner, which can
be folded away and stays so."""
from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from cdse import settings
from cdse.gui.pages.quest_tree_view import (
    MAP_ROOM,
    MET,
    OPEN,
    line_pen,
    paint_tip,
)
from cdse.gui.pages.skill_tree_view import _SMOOTH, TEXT
from cdse.i18n import tr

__all__ = ["LineKey"]

_SETTING, _SHOWN, _FOLDED = "quest_line_key", "shown", "folded"
_GAP, _WIDE = 12, 330
#: a line's colour (the chosen quest's has that of the text), whether it is a whole one, its tip, and the key of what
#: it means
_LINES = (
    (MET, True, True, "save.journalui.line_whole"),
    (MET, False, True, "save.journalui.line_steps"),
    (MET, True, False, "save.journalui.line_met"),
    (OPEN, True, False, "save.journalui.line_open"),
    ("", True, False, "save.journalui.line_chosen"),
)


class _Line(QWidget):
    """One line, as the tree draws it."""

    def __init__(self, colour: str, whole: bool, tip: bool):
        super().__init__()
        self._how = colour, whole, tip
        self.setFixedSize(44, 16)

    def paintEvent(self, _event) -> None:
        named, whole, tip = self._how
        colour = QColor(named or TEXT)
        p = QPainter(self)
        p.setRenderHints(_SMOOTH)
        if self.layoutDirection() == Qt.LayoutDirection.RightToLeft:
            p.translate(self.width(), 0)
            p.scale(-1, 1)
        y = self.height() / 2
        end = QPointF(self.width() - 2, y)
        p.setPen(line_pen(colour, 1.8 if named else 2.4, whole))
        p.drawLine(QPointF(1, y), end - QPointF(8 if tip else 0, 0))
        if tip:
            p.translate(end)
            p.rotate(-90)                   # a tip points down
            paint_tip(p, QPointF(), colour, whole)
        p.end()


class LineKey(QFrame):
    """The box. ``tree`` is what it lies on."""

    def __init__(self, tree: QWidget, label: Callable[..., QLabel],
                 button: Callable[..., QPushButton]):
        super().__init__(tree)
        self.setObjectName("journalBox")
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self._tree = tree
        self.fold = button("", "", 13, 26)
        self.fold.clicked.connect(self._turn)
        self._rows = QWidget()
        rows = QGridLayout(self._rows)
        rows.setContentsMargins(2, 2, 2, 2)
        rows.setHorizontalSpacing(10)
        rows.setVerticalSpacing(4)
        rows.setColumnStretch(1, 1)
        for i, (colour, whole, tip, key) in enumerate(_LINES):
            rows.addWidget(_Line(colour, whole, tip), i, 0)
            rows.addWidget(label(tr(key), 12), i, 1)
        col = QVBoxLayout(self)
        col.setContentsMargins(6, 6, 6, 6)
        col.setSpacing(4)
        col.addWidget(self.fold)
        col.addWidget(self._rows)
        tree.installEventFilter(self)
        self._show(settings.get(_SETTING, _SHOWN, (_SHOWN, _FOLDED))
                   == _SHOWN)

    @property
    def is_shown(self) -> bool:
        """Whether it says what the lines mean, or is only its button."""
        return not self._rows.isHidden()

    def _turn(self) -> None:
        self._show(not self.is_shown)
        settings.put(_SETTING, _SHOWN if self.is_shown else _FOLDED)

    def _show(self, on: bool) -> None:
        self._rows.setVisible(on)
        name = tr("save.journalui.line_key")
        self.fold.setText(f"{name}  {'\u2212' if on else '+'}")
        self.fold.setAccessibleName(name)
        self.fold.setToolTip(tr("save.journalui.line_key_hide" if on
                                else "save.journalui.line_key_show"))
        self._place()

    def _place(self) -> None:
        """In the lower right corner; the small map is at the left. Where
        there is no room for both it isn't there."""
        col = self.layout()
        col.activate()
        wide = _WIDE if self.is_shown else col.sizeHint().width()
        high = col.totalHeightForWidth(wide) if self.is_shown \
            else col.sizeHint().height()
        w, h = self._tree.width(), self._tree.height()
        self.setGeometry(w - wide - _GAP, h - high - _GAP, wide, high)
        self.setVisible(w >= wide + MAP_ROOM + _GAP
                        and h >= high + 2 * _GAP)

    def event(self, event) -> bool:
        done = super().event(event)
        if event.type() == QEvent.Type.LayoutRequest:   # another font
            self._place()
        return done

    def eventFilter(self, what, event) -> bool:
        if what is self._tree and event.type() == QEvent.Type.Resize:
            self._place()
        return super().eventFilter(what, event)

    def mousePressEvent(self, event) -> None:
        event.accept()                      # not for the card under it

    mouseReleaseEvent = mouseDoubleClickEvent = mousePressEvent
