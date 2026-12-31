"""What the worn gear gives in numbers: the "Stats" of the worn part.

It follows every change. What differs from the opened save is shown beside
the new number.
"""
from __future__ import annotations

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)
from qfluentwidgets import SmoothScrollArea

from cdse.engine import save_gear as G
from cdse.engine import save_stats as Z
from cdse.engine.game_data import Catalog
from cdse.engine.save_editor import OpenSave
from cdse.gui.pages.widgets import colours, label
from cdse.i18n import is_rtl, tr

__all__ = ["StatsView", "pieces"]


def pieces(doc: OpenSave, who: int = G.KLIFF, was: bool = False
           ) -> list[Z.Piece]:
    """What a character wears in this save, with the changes or as it
    ``was``."""
    return [Z.Piece(it.key, it.refine, G.slot_of(it.worn_at),
                    tuple(it.sockets)) for it in doc.worn_by(who, was)]


def _said(s: Z.Stat) -> str:
    """A stat's number as it is read."""
    if not s.value:
        return "0"
    if s.level is None:
        return f"{round(s.value, 2):,g}"
    return tr("save.page.stats_level", n=s.level,
              percent=f"{round(s.value, 1):g}")


def _more(s: Z.Stat, was: Z.Stat | None) -> float:
    """By how much it differs from what it was."""
    now, then = (s.value, was.value if was else 0) if s.level is None \
        else (s.level, was.level or 0 if was else 0)
    return round(now - then, 2)


class _Steps(QWidget):
    """How much of the highest level there is."""

    def __init__(self, stat: Z.Stat):
        super().__init__()
        self._stat = stat
        self.setFixedHeight(5)
        self.setSizePolicy(QSizePolicy.Policy.Expanding,
                           QSizePolicy.Policy.Fixed)

    def sizeHint(self) -> QSize:
        return QSize(60, 5)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setPen(Qt.PenStyle.NoPen)
        c, most = colours(), max(1, self._stat.most)
        wide = self.width() / most
        for n in range(most):
            x = self.width() - (n + 1) * wide if is_rtl() else n * wide
            p.setBrush(QColor(c["accent" if n < self._stat.level
                                else "line"]))
            p.drawRect(QRectF(x + .5, 0, wide - 1, self.height()))
        p.end()


class _Row(QWidget):
    """A stat: its name, its number and how it differs."""

    def __init__(self, s: Z.Stat, was: Z.Stat | None, compare: bool):
        super().__init__()
        col = QVBoxLayout(self)
        col.setContentsMargins(0, 2, 0, 2)
        col.setSpacing(3)
        line = QHBoxLayout()
        line.setSpacing(8)
        line.addWidget(label(s.name, "label", 13, wrap=True), 1)
        more = _more(s, was) if compare else 0
        said = _said(s)
        if more:
            sign = f"{more:+,g}".replace("-", "\u2212")
            line.addWidget(label(sign, "good" if more > 0 else "bad", 12,
                                 bold=True))
            said_all = f"{s.name}: {said} ({sign})"
        else:
            said_all = f"{s.name}: {said}"
        line.addWidget(label(said, "text", 14, bold=True))
        col.addLayout(line)
        if s.level is not None:
            col.addWidget(_Steps(s))
        self.setAccessibleName(said_all)


class StatsView(SmoothScrollArea):
    """The numbers of what is worn, in a column that can be scrolled."""

    def __init__(self) -> None:
        super().__init__()
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setAccessibleName(tr("save.page.stats_tab"))
        self._page = QWidget()
        self._page.setObjectName("wornStats")
        self._page.setStyleSheet("#wornStats { background: transparent; }")
        self._col = QVBoxLayout(self._page)
        self._col.setContentsMargins(0, 4, 14, 8)
        self._col.setSpacing(4)
        self.setWidget(self._page)
        self.enableTransparentBackground()
        #: the game that the numbers were asked for
        self._catalog: Catalog | None = None
        self._book: Z.Book | None = None
        #: the save that is open, and what was worn when it was opened
        self._of: OpenSave | None = None
        self._who = G.KLIFF
        self._base: list[Z.Piece] = []
        self._now: tuple | None = None
        #: what is shown, and each line in words
        self.sheet: Z.Sheet | None = None
        self.lines: list[str] = []

    @property
    def ready(self) -> bool:
        """Whether the game's numbers were read, or can't be."""
        return self._catalog is not None

    def of_save(self, doc: OpenSave, who: int = G.KLIFF) -> None:
        """Show this character of this save, and compare it with the save
        without changes."""
        if (doc, who) != (self._of, self._who):
            self._of, self._who, self._now = doc, who, None
            self._base = pieces(doc, who, was=True)

    def read(self, catalog: Catalog | None, book: Z.Book | None) -> None:
        self._catalog, self._book, self._now = catalog, book, None

    def forget(self, catalog: Catalog | None) -> bool:
        """The numbers of another game are none of this one's."""
        other = self.ready and catalog is not self._catalog
        if other:
            self.read(None, None)
        return other

    def show_worn(self) -> None:
        """Work it out anew when something else is worn."""
        if self._of is None:
            return
        worn = pieces(self._of, self._who)
        now = (self._book, self.ready, worn)
        if now == self._now:
            return
        self._now = now
        at = self.verticalScrollBar().value()
        self._clear()
        if self._book is None:
            self._add(label(tr("save.page.stats_not_read" if self.ready
                               else "save.page.stats_reading"),
                            "label", 13, wrap=True))
            self._col.addStretch(1)
            return
        self.sheet = sheet = Z.sheet(self._book, worn)
        was = Z.sheet(self._book, self._base)
        changed = worn != self._base
        self._add(label(tr("save.page.stats_about", who=G.NAMES[self._who]),
                        "dim", 12, wrap=True))
        # with and without a weapon can't be compared
        self._rows(sheet.always, (*was.attack, *was.always), changed)
        if sheet.held:
            self._head(tr("save.page.stats_held"))
            self._add(label(tr("save.page.stats_held_about"), "dim", 12,
                            wrap=True))
            of = {h.piece.slot: h.stats for h in was.held}
            for h in sheet.held:
                self._col.addSpacing(6)
                name = label(self._book.title(h.piece.key), "text", 13,
                             bold=True, wrap=True)
                self._add(name)
                self.lines.append(name.text())
                self._rows(h.stats, of.get(h.piece.slot, was.attack),
                           changed)
        if sheet.effects:
            self._head(tr("save.page.stats_effects"))
            for text in sheet.effects:
                new = changed and text not in was.effects
                self._add(label(text, "good" if new else "label", 13,
                                wrap=True))
                self.lines.append(text)
        self._col.addStretch(1)
        self._page.adjustSize()
        self.verticalScrollBar().setValue(at)

    def _clear(self) -> None:
        self.sheet, self.lines = None, []
        while (it := self._col.takeAt(0)) is not None:
            if (w := it.widget()) is not None:
                w.hide()
                w.deleteLater()

    def _add(self, w: QWidget) -> None:
        self._col.addWidget(w)

    def _head(self, text: str) -> None:
        self._col.addSpacing(12)
        self._add(label(text, "", 14, bold=True, wrap=True))

    def _rows(self, stats: tuple[Z.Stat, ...], was: tuple[Z.Stat, ...],
              compare: bool) -> None:
        of = {s.key: s for s in was}
        for s in stats:
            row = _Row(s, of.get(s.key), compare)
            self._add(row)
            self.lines.append(row.accessibleName())
