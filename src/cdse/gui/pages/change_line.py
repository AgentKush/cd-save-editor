"""Small parts that several pages share."""
from __future__ import annotations

from PySide6.QtCore import QElapsedTimer, Qt
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QVBoxLayout,
    QWidget,
)

from cdse.gui.page_texts import directed
from cdse.gui.pages.widgets import (
    Pictures,
    Task,
    button,
    label,
)
from cdse.i18n import tr


class ChangeLine(QWidget):
    """Undo, and what the change is; under it why it can't be made."""

    def __init__(self) -> None:
        super().__init__()
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        self.undo = button(tr("maker.undo"), "plain", 24, 12)
        row.addWidget(self.undo, 0, Qt.AlignmentFlag.AlignTop)
        words = QVBoxLayout()
        words.setContentsMargins(0, 2, 0, 0)
        words.setSpacing(1)
        self.text = label("", "", 13, wrap=True)
        self.why = label("", "bad", 12, wrap=True)
        self.why.hide()
        words.addWidget(self.text)
        words.addWidget(self.why)
        row.addLayout(words, 1)
        self.go = button(tr("maker.show"), "flat", 24, 12)
        row.addWidget(self.go, 0, Qt.AlignmentFlag.AlignTop)

    def height_at(self, width: int) -> int:
        buttons = (self.undo.sizeHint(), self.go.sizeHint())
        width -= sum(b.width() + self.layout().spacing() for b in buttons)
        words = sum(w.heightForWidth(width) + 1
                    for w in (self.text, self.why) if not w.isHidden())
        return max(words + 2, self.undo.maximumHeight())

    def show_change(self, text: str, why: str) -> None:
        self.text.setText(directed(text))
        self.why.setText(directed(why))
        self.why.setVisible(bool(why))
        for b in (self.undo, self.go):
            b.setAccessibleName(tr("maker.action_on", action=b.text(),
                                   what=text))


def rule() -> QFrame:
    out = QFrame()
    out.setProperty("mm", "rule")
    out.setFixedHeight(1)
    return out


def end_threads(tasks: list[Task], pictures: Pictures,
                timeout_ms: int = 60000) -> bool:
    """Ask every thread to stop, and wait for them."""
    left = QElapsedTimer()
    left.start()
    ok = True
    try:
        for t in tasks:
            t.cancel()
        pictures.end()
        for t in (*tasks, pictures):
            ok &= t.wait(max(1, timeout_ms - left.elapsed()))
    except RuntimeError:
        pass                    # already deleted by Qt: nothing left to stop
    return ok
