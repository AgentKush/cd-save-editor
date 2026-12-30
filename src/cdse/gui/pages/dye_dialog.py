"""The dyes of a piece of gear: choose parts of it, and a colour for them.
Nothing is changed in the save before "Use these"."""
from __future__ import annotations

from PySide6.QtCore import QEvent, QPoint, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QButtonGroup,
    QPushButton,
    QSizePolicy,
    QToolTip,
    QVBoxLayout,
    QWidget,
)
from qfluentwidgets import ComboBox, FlowLayout, SubtitleLabel

from cdse.engine import game_data as D
from cdse.engine import save_dyes as Y
from cdse.engine.save_editor import OpenSave, SaveProblem
from cdse.gui.pages.widgets import (
    Dialog,
    button,
    colours,
    label,
    stylesheet,
)
from cdse.i18n import tr

__all__ = ["DyeDialog", "Palette"]

_PARTS = {"cloth": "save.page.dye_cloth", "leather": "save.page.dye_leather",
          "metal": "save.page.dye_metal"}


class Palette(QWidget):
    """The colours of a dye: its greys in a line, and its shades below."""

    picked = Signal(int)
    _GAP = 8

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._dye: Y.Dye | None = None
        self._across = 1
        self.at, self.chosen = 0, -1
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMouseTracking(True)
        size = QSizePolicy(QSizePolicy.Policy.Expanding,
                           QSizePolicy.Policy.Fixed)
        size.setHeightForWidth(True)
        self.setSizePolicy(size)

    def show_dye(self, dye: Y.Dye, chosen: int = -1) -> None:
        self._dye, self.chosen = dye, chosen
        more = len(dye.colours) - Y.GREYS
        self._across = max(1, Y.GREYS, -(-more // Y.SHADES))
        self.at = max(0, chosen)
        self._tell()
        self.updateGeometry()
        self.update()

    def name_of(self, i: int) -> str:
        return tr("save.page.dye_colour", dye=self._dye.name, n=i + 1)

    def _tell(self) -> None:
        self.setAccessibleName(self.name_of(self.at))

    def _place(self, i: int) -> tuple[int, int]:
        """The row and column of a colour."""
        if i < Y.GREYS:
            return 0, i
        row, column = divmod(i - Y.GREYS, self._across)
        return row + 1, column

    def cell(self, i: int) -> QRect:
        side = self.width() / self._across
        row, column = self._place(i)
        x, y = column * side, row * side + (self._GAP if row else 0)
        return QRect(round(x), round(y), round(x + side) - round(x),
                     round(y + side) - round(y))

    def colour_at(self, where: QPoint) -> int:
        """The colour there, -1 for none."""
        n = len(self._dye.colours) if self._dye else 0
        return next((i for i in range(n) if self.cell(i).contains(where)), -1)

    def heightForWidth(self, width: int) -> int:
        n = len(self._dye.colours) if self._dye else 0
        rows = self._place(n - 1)[0] + 1 if n else 1
        return round(width / self._across * rows) + self._GAP

    def hasHeightForWidth(self) -> bool:
        return True

    def sizeHint(self) -> QSize:
        return QSize(440, self.heightForWidth(440))

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self.setFixedHeight(self.heightForWidth(self.width()))

    def paintEvent(self, _event) -> None:
        if self._dye is None:
            return
        p, c = QPainter(self), colours()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        for i, colour in enumerate(self._dye.colours):
            r = QRectF(self.cell(i)).adjusted(1.5, 1.5, -1.5, -1.5)
            p.fillRect(r, QColor(colour))
            if i == self.chosen or i == self.at and self.hasFocus():
                p.setPen(QPen(QColor(c["accent" if i == self.chosen
                                       else "text"]), 2))
                p.drawRect(r.adjusted(-.5, -.5, .5, .5))
        p.end()

    def event(self, e: QEvent) -> bool:
        if e.type() == QEvent.Type.ToolTip:
            i = self.colour_at(e.pos())
            QToolTip.showText(e.globalPos(), self.name_of(i) if i >= 0
                              else "", self)
            return True
        return super().event(e)

    def mousePressEvent(self, e) -> None:
        i = self.colour_at(e.position().toPoint())
        if e.button() == Qt.MouseButton.LeftButton and i >= 0:
            self.at = i
            self._tell()
            self.picked.emit(i)

    def keyPressEvent(self, e) -> None:
        n = len(self._dye.colours) if self._dye else 0
        row, column = self._place(self.at)
        key = e.key()
        if key in (Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.picked.emit(self.at)
            return
        step = {Qt.Key.Key_Left: (0, -1), Qt.Key.Key_Right: (0, 1),
                Qt.Key.Key_Up: (-1, 0), Qt.Key.Key_Down: (1, 0)}.get(key)
        if step is None:
            super().keyPressEvent(e)
            return
        row, column = row + step[0], column + step[1]
        if row == 0:
            column = min(column, Y.GREYS - 1)
        for i in range(n):
            if self._place(i) == (row, column):
                self.at = i
                self._tell()
                self.update()
                break

    def focusInEvent(self, e) -> None:
        super().focusInEvent(e)
        self.update()

    def focusOutEvent(self, e) -> None:
        super().focusOutEvent(e)
        self.update()


class _Part(QPushButton):
    """A part, with a square of the colour that it has."""

    def __init__(self, text: str):
        super().__init__(text)
        self.setProperty("mm", "pill")
        self.setCheckable(True)
        self.setFixedHeight(34)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.name, self.colour = text, -1

    def set_colour(self, colour: int, said: str) -> None:
        self.colour = colour
        self.setAccessibleName(f"{self.name}: {said}")
        self.setToolTip(said)
        self.update()

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        if self.colour >= 0:
            p = QPainter(self)
            r = QRect(8, self.height() - 8, self.width() - 16, 4)
            p.fillRect(r, QColor(self.colour))
            p.end()


class DyeDialog(Dialog):
    """``now`` is the colour of each part that is dyed. Accepting it puts
    that in the save's changes; why that can't be is shown."""

    def __init__(self, doc: OpenSave, catalog: D.Catalog, card: str,
                 parent: QWidget):
        super().__init__(parent)
        self._doc, self._card = doc, card
        self._book = Y.load_dyes(catalog)
        it = doc.item(card)
        self._was = dict(it.dyes)
        self.now = dict(it.dyes)
        self.widget.setFixedWidth(min(620, max(320, parent.width() - 60)))
        self.widget.setStyleSheet(stylesheet())
        self.setAccessibleName(tr("save.page.dyes_of", item=it.title))
        title = SubtitleLabel(self.accessibleName())
        title.setWordWrap(True)
        self.viewLayout.addWidget(title)
        self.viewLayout.addWidget(label(
            tr("save.page.dyes_about"), "label", 13, wrap=True))

        # one that only somebody else's shape of it has may be dyed too
        of = dict(sorted((dict.fromkeys(self._was, "")
                          | self._book.parts(it.key)).items()))
        self.parts: dict[int | None, _Part] = {}
        row = QWidget()
        flow = FlowLayout(row)
        flow.setContentsMargins(0, 0, 0, 0)
        flow.setHorizontalSpacing(6)
        flow.setVerticalSpacing(6)
        group = QButtonGroup(self)
        for n, slot in enumerate((None, *of)):
            text = tr("save.page.dye_all") if slot is None else tr(
                "save.page.dye_part_of", n=n, material=tr(_PARTS[of[slot]])) \
                if of[slot] in _PARTS else tr("save.page.dye_part", n=n)
            b = _Part(text)
            b.clicked.connect(lambda _c=False, s=slot: self.choose(s))
            group.addButton(b)
            flow.addWidget(b)
            self.parts[slot] = b
        self.viewLayout.addWidget(row)

        self.dyes = ComboBox()
        for d in self._book.dyes:
            self.dyes.addItem(d.name, userData=d.key)
        self.dyes.setAccessibleName(tr("save.page.dye"))
        self.dyes.currentIndexChanged.connect(lambda _i: self._show_palette())
        self.viewLayout.addWidget(self.dyes)
        self.palette_of = Palette()
        self.palette_of.picked.connect(self.dye)
        col = QVBoxLayout()
        col.addWidget(self.palette_of)
        self.viewLayout.addLayout(col)
        self.off = button(tr("save.page.dye_remove"), "plain", 30, 13)
        self.off.clicked.connect(self.take_off)
        self.viewLayout.addWidget(self.off, 0, Qt.AlignmentFlag.AlignLeft)
        self.bad = label("", "bad", 13, wrap=True)
        self.viewLayout.addWidget(self.bad)
        self.yesButton.setText(tr("save.page.sockets_use"))
        self.cancelButton.setText(tr("main.cancel"))
        self.first = self.parts[None]
        self.slot: int | None = None
        self.choose(None)

    def _chosen(self) -> list[int]:
        """The parts that a colour goes on."""
        return [s for s in self.parts if s is not None] \
            if self.slot is None else [self.slot]

    def choose(self, slot: int | None) -> None:
        """Have the next colour go on this part, or on all of them."""
        self.slot = slot
        self.parts[slot].setChecked(True)
        has = {self.now.get(s) for s in self._chosen()}
        has.discard(None)
        if len(has) == 1:
            key = next(iter(has))[0]
            at = next((i for i, d in enumerate(self._book.dyes)
                       if d.key == key), -1)
            if at >= 0 and at != self.dyes.currentIndex():
                self.dyes.setCurrentIndex(at)
        self._show()

    def _show_palette(self) -> None:
        d = self._book.dyes[max(0, self.dyes.currentIndex())]
        has = {self.now.get(s) for s in self._chosen()}
        one = next(iter(has)) if len(has) == 1 else None
        self.palette_of.show_dye(d, d.colours.index(one[1]) if one and
                                 one[0] == d.key and one[1] in d.colours
                                 else -1)

    def _show(self) -> None:
        for slot, b in self.parts.items():
            has = self.now.get(slot) if slot is not None else None
            if slot is None:
                continue
            d = self._book.dye(has[0]) if has else None
            b.set_colour(has[1] if has else -1, tr("save.page.dye_own")
                         if not has else tr(
                "save.page.dye_colour", dye=d.name, n=d.colours.index(
                    has[1]) + 1) if d and has[1] in d.colours
                else f"#{has[1]:06X}")
        self._show_palette()
        self.off.setEnabled(any(s in self.now for s in self._chosen()))
        self.bad.hide()
        self.yesButton.setEnabled(self.now != self._was)

    def dye(self, i: int) -> None:
        """Give the chosen parts this colour of the dye."""
        d = self._book.dyes[max(0, self.dyes.currentIndex())]
        self.now |= dict.fromkeys(self._chosen(), (d.key, d.colours[i]))
        self._show()

    def take_off(self) -> None:
        """Give the chosen parts their own colour back."""
        for s in self._chosen():
            self.now.pop(s, None)
        if self.off.hasFocus():             # the button is off now
            self.parts[self.slot].setFocus()
        self._show()

    def validate(self) -> bool:
        try:
            self._doc.set_dyes(self._card, self.now)
        except (SaveProblem, D.MakerError) as e:
            self.bad.setText(str(e))
            self.bad.show()
            return False
        return True
