"""What the worn gear gives in numbers: the "Stats" of the worn part, and
under the details of one thing what that gives by itself.

It looks as on the game's own screen: a sign, the name, and for what has
levels fifteen steps in threes of five. They follow every change. What differs
from the opened save is shown beside the new number.
"""
from __future__ import annotations

from collections.abc import Iterable
from dataclasses import replace

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QVBoxLayout,
    QWidget,
)
from qfluentwidgets import SmoothScrollArea

from cdse.engine import save_gear as G
from cdse.engine import save_look as K
from cdse.engine import save_stats as Z
from cdse.engine.game_data import Catalog
from cdse.engine.save_editor import REFINE, OpenSave, SavedItem
from cdse.gui.look import parts
from cdse.gui.pages import slot_art as A
from cdse.gui.pages.widgets import colours, label
from cdse.i18n import is_rtl, tr

__all__ = ["PieceStats", "StatsView", "Told", "pieces", "told"]

#: what one thing gives, what it gave when the save was opened, and the same
#: of what is in its sockets with their names
Told = tuple[Z.Own, Z.Own, tuple[tuple[str, Z.Own], ...]]


def pieces(doc: OpenSave, who: int = G.KLIFF, was: bool = False
           ) -> list[Z.Piece]:
    """What a character wears in this save, with the changes or as it
    ``was``."""
    return [Z.Piece(it.key, it.refine, G.slot_of(it.worn_at),
                    tuple(it.sockets)) for it in doc.worn_by(who, was)]


def told(book: Z.Book | None, it: SavedItem) -> Told | None:
    """What :class:`PieceStats` shows of something, None when it gives
    nothing."""
    if book is None:
        return None
    was = next((s.original for s in it.settings
                if s.name == REFINE and s.original is not None), it.refine)
    now = Z.own(book, it.key, it.refine)
    then = Z.own(book, it.key, was)
    held = tuple((book.title(k), Z.own(book, k)) for k in it.sockets if k)
    return (now, then, held) if held or Z.Own() != now or now != then \
        else None


#: the steps of the game's own screen: they stand in groups of this many
GROUP = 5
#: the colour of a step that is there, in a dark and in a light window
_FULL = "#31ba7e", "#1f9a64"


def _said(s: Z.Stat) -> str:
    """A stat's number as it is read."""
    if s.level is None:
        return f"{round(s.value, 2):,.10g}"
    if not s.value:
        return tr("save.page.stats_lv", n=0)
    return tr("save.page.stats_level", n=s.level,
              percent=f"{round(s.value, 1):g}")


def _more(s: Z.Stat, was: Z.Stat | None) -> float:
    """By how much it differs from what it was."""
    now, then = (s.value, was.value if was else 0) if s.level is None \
        else (s.level, was.level or 0 if was else 0)
    return round(now - then, 2)


class _Sign(QWidget):
    """One of the game's small pictures, in the colour of the text. The place
    stays empty where it isn't there."""

    def __init__(self, art: A.SlotArt, name: str, side: int):
        super().__init__()
        self._art, self._name = art, name
        self.setFixedSize(side, side)
        art.arrived.connect(self.update)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        self._art.sprite(p, self._name, QRectF(self.rect()),
                         colours()["text"])
        p.end()


class _Steps(QWidget):
    """How much of the highest level there is."""

    WIDE, HIGH, GAP, WIDER = 6, 7, 1, 4

    def __init__(self, stat: Z.Stat):
        super().__init__()
        self._stat, self._most = stat, max(1, stat.most)
        self.setFixedSize(
            self._most * (self.WIDE + self.GAP) - self.GAP
            + (self._most - 1) // GROUP * (self.WIDER - self.GAP), self.HIGH)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setPen(Qt.PenStyle.NoPen)
        c = colours()
        dark = QColor(c["text"]).lightness() > 127
        full = QColor(_FULL[0 if dark else 1])
        empty = QColor(c["text"])
        empty.setAlpha(60)
        for n in range(self._most):
            x = n * (self.WIDE + self.GAP) + n // GROUP * (
                self.WIDER - self.GAP)
            if is_rtl():
                x = self.width() - x - self.WIDE
            p.setBrush(full if n < self._stat.level else empty)
            p.drawRect(QRectF(x, 0, self.WIDE, self.HIGH))
        p.end()


class _Row(QWidget):
    """A stat: its sign, its name, its number and how it differs. Where that
    is too wide for one line, the steps come under the name."""

    SIGN, GAP = 20, 8

    def __init__(self, art: A.SlotArt, s: Z.Stat, was: Z.Stat | None,
                 compare: bool):
        super().__init__()
        self._grid = grid = QGridLayout(self)
        grid.setContentsMargins(0, 2, 0, 2)
        grid.setHorizontalSpacing(self.GAP)
        grid.setVerticalSpacing(3)
        grid.setColumnStretch(1, 1)
        grid.addWidget(_Sign(art, A.STATS.get(s.key, ""), self.SIGN), 0, 0)
        name = label(s.name, "label", 13, wrap=True)
        grid.addWidget(name, 0, 1)
        beside = name.minimumSizeHint().width()
        more = _more(s, was) if compare else 0
        said = _said(s)
        if more:
            sign = f"{more:+,g}".replace("-", "\u2212")
            by = label(sign, "good" if more > 0 else "bad", 12, bold=True)
            grid.addWidget(by, 0, 2)
            beside += self.GAP + by.sizeHint().width()
            said_all = f"{s.name}: {said} ({sign})"
        else:
            said_all = f"{s.name}: {said}"
        self._steps: QWidget | None = None
        if s.level is None:
            number = label(said, "text", 14, bold=True)
            grid.addWidget(number, 0, 3)
            figures = 0
            beside += self.GAP + number.sizeHint().width()
        else:
            self._steps = QWidget()
            line = QHBoxLayout(self._steps)
            line.setContentsMargins(0, 0, 0, 0)
            line.setSpacing(self.GAP)
            line.addWidget(_Steps(s))
            level = label(tr("save.page.stats_lv", n=s.level), "text", 13,
                          bold=True)
            # the steps of all rows stand under each other
            level.setMinimumWidth(level.fontMetrics().horizontalAdvance(
                tr("save.page.stats_lv", n=88)) + 4)
            level.setAlignment(Qt.AlignmentFlag.AlignTrailing
                               | Qt.AlignmentFlag.AlignVCenter)
            line.addWidget(level)
            figures = self._steps.sizeHint().width()
            self.setToolTip(said)
        self.setAccessibleName(said_all)
        #: what it takes in one line, and at the least
        self.wide = self.SIGN + self.GAP + beside + (
            self.GAP + figures if figures else 0)
        self._least = self.SIGN + self.GAP + max(beside, figures)
        self.tall: bool | None = None
        self.set_tall(False)

    def set_tall(self, tall: bool) -> None:
        """Whether the steps come under the name."""
        if self._steps is None or tall == self.tall:
            return
        self.tall = tall
        self._grid.removeWidget(self._steps)
        if tall:
            self._grid.addWidget(self._steps, 1, 1, 1, 3,
                                 Qt.AlignmentFlag.AlignLeft)
        else:
            self._grid.addWidget(self._steps, 0, 3)

    def minimumSizeHint(self) -> QSize:
        # not what one line takes: then it would never get narrow
        return QSize(self._least, super().minimumSizeHint().height())


def _fit(rows: Iterable[_Row], width: int) -> None:
    """All of them look the same way, so that the steps stand under each
    other."""
    rows = list(rows)
    tall = any(r.wide > width for r in rows)
    for r in rows:
        r.set_tall(tall)


class PieceStats(QWidget):
    """What one thing gives, for the details of it."""

    #: wider, and the numbers are too far from their names
    WIDEST = 420

    def __init__(self, art: A.SlotArt) -> None:
        super().__init__()
        self._art = art
        self._col = QVBoxLayout(self)
        self._col.setContentsMargins(0, 18, 0, 6)
        self._col.setSpacing(4)
        self.setMaximumWidth(self.WIDEST)
        self._now: Told | None = None
        #: each line in words
        self.lines: list[str] = []
        self.rows: list[_Row] = []
        self.hide()

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        _fit(self.rows, self.width())

    def tell(self, now: Told | None) -> None:
        if now == self._now:
            return
        self._now, self.lines, self.rows = now, [], []
        while (it := self._col.takeAt(0)) is not None:
            if (w := it.widget()) is not None:
                w.hide()
                w.deleteLater()
        self.setVisible(now is not None)
        if now is None:
            return
        mine, was, held = now
        title = label(tr("save.page.stats_tab"), "label", 14, bold=True)
        parts.headline(title)
        self._col.addWidget(title)
        self._own(mine, was)
        for name, gear in held:
            self._col.addSpacing(6)
            self._line(name, "text", bold=True)
            self._own(gear, gear)
        _fit(self.rows, self.width())

    def _line(self, text: str, kind: str, *, bold: bool = False) -> None:
        self._col.addWidget(label(text, kind, 13, bold=bold, wrap=True))
        self.lines.append(text)

    def _own(self, mine: Z.Own, was: Z.Own) -> None:
        of = {s.key: s for s in was.stats}
        lost = of.keys() - {s.key for s in mine.stats}
        for s in (*mine.stats, *(
                replace(s, value=0, level=None if s.level is None else 0)
                for s in was.stats if s.key in lost)):
            row = _Row(self._art, s, of.get(s.key), mine != was)
            self._col.addWidget(row)
            self.rows.append(row)
            self.lines.append(row.accessibleName())
        for text in mine.effects:
            self._line(text, "label" if text in was.effects else "good")
        for text in was.effects:
            if text not in mine.effects:
                self._line(f"\u2212 {text}", "bad")


class StatsView(SmoothScrollArea):
    """The numbers of what is worn, in a column that can be scrolled."""

    def __init__(self, art: A.SlotArt) -> None:
        super().__init__()
        self._art = art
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
        self.rows: list[_Row] = []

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
        skills = self._of.skills
        body, then = (self._book.body(self._who, at) for at in (
            (skills.level, skills.was_level)
            if skills is not None and skills.were_read
            else (None, None))) if self._book is not None else ({}, {})
        now = (self._book, self.ready, worn, body)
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
        self.sheet = sheet = Z.sheet(self._book, worn, body)
        was = Z.sheet(self._book, self._base, then)
        changed = (worn, body) != (self._base, then)
        self._title(G.NAMES[self._who])
        self._rows(sheet.always, was.always, changed)
        self._add(label(tr("save.page.stats_about", who=G.NAMES[self._who]),
                        "dim", 12, wrap=True))
        if sheet.held:
            self._head(tr("save.page.stats_held"))
            self._add(label(tr("save.page.stats_held_about"), "dim", 12,
                            wrap=True))
            of = {h.piece.slot: h.stats for h in was.held}
            # a weapon's lines have what the rest gives in them
            bare = tuple(s for s in was.always if s.key in (
                Z.ATTACK, Z.CRITICAL, Z.ATTACK_SPEED))
            for h in sheet.held:
                self._col.addSpacing(6)
                name = label(self._book.title(h.piece.key), "text", 13,
                             bold=True, wrap=True)
                self._add(name)
                self.lines.append(name.text())
                self._rows(h.stats, of.get(h.piece.slot, bare if any(
                    s.key == Z.ATTACK for s in h.stats) else ()), changed)
        if sheet.effects:
            self._head(tr("save.page.stats_effects"))
            for text in sheet.effects:
                new = changed and text not in was.effects
                self._add(label(text, "good" if new else "label", 13,
                                wrap=True))
                self.lines.append(text)
        self._col.addStretch(1)
        self._fit()
        self._page.adjustSize()
        self.verticalScrollBar().setValue(at)

    def _clear(self) -> None:
        self.sheet, self.lines, self.rows = None, [], []
        while (it := self._col.takeAt(0)) is not None:
            if (w := it.widget()) is not None:
                w.hide()
                w.deleteLater()

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self._fit()

    def _fit(self) -> None:
        m = self._col.contentsMargins()
        _fit(self.rows, self.viewport().width() - m.left() - m.right())

    def _add(self, w: QWidget) -> None:
        self._col.addWidget(w)

    def _title(self, name: str) -> None:
        """The character, as the game has it above the numbers."""
        w = QWidget()
        line = QHBoxLayout(w)
        line.setContentsMargins(0, 0, 0, 4)
        line.setSpacing(8)
        line.addWidget(_Sign(self._art, K.HELMET, 28))
        line.addWidget(label(name, "text", 15, bold=True), 1)
        self._add(w)

    def _head(self, text: str) -> None:
        self._col.addSpacing(12)
        self._add(label(text, "", 14, bold=True, wrap=True))

    def _rows(self, stats: tuple[Z.Stat, ...], was: tuple[Z.Stat, ...],
              compare: bool) -> None:
        of = {s.key: s for s in was}
        for s in stats:
            row = _Row(self._art, s, of.get(s.key), compare)
            self._add(row)
            self.rows.append(row)
            self.lines.append(row.accessibleName())
