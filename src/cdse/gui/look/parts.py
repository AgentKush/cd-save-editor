"""What a page can ask for by name. In the classic look every one of these
leaves the widget as it is."""
from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QFrame, QLabel, QSizePolicy, QWidget

from cdse.gui import look
from cdse.gui.look import paint

_AA = QPainter.RenderHint.Antialiasing


def title_font(f: QFont, size: str) -> QFont:
    """The font of a title; ``size`` is one of the names in ``tokens.TYPE``."""
    from cdse.gui.look import faces
    f = QFont(f)
    f.setFamilies(faces.families(title=True))
    f.setStyleStrategy(faces.TITLE)
    f.setWeight(QFont.Weight.Normal)
    f.setPixelSize(look.px(size))
    return f


def title(label: QLabel, size: str = "group") -> None:
    """What a page shows one of, by its name."""
    if look.on():
        from cdse.gui.look import faces
        QLabel.setFont(label, title_font(label.font(), size))
        faces.written(label, label.text())   # a name in another script


def _start(p: QPainter, w: QWidget) -> None:
    p.setRenderHint(_AA)
    if w.isRightToLeft():
        p.translate(w.width(), 0)
        p.scale(-1, 1)


class Rule(QFrame):
    """A line between two parts of a page; in the look it fades."""

    def paintEvent(self, e) -> None:
        if not look.on():
            super().paintEvent(e)
            return
        p = QPainter(self)
        _start(p, self)
        paint.rule(p, 0, self.width(), 0, look.c()["edge"], .8, start=True)


def headline(label: QLabel, size: str = "group", line: bool = True) -> None:
    """The title of a group of things: gold, and a line after it."""
    if not look.on():
        return
    title(label, size)
    gold = QColor(look.c()["gold"])
    if hasattr(label, "setTextColor"):
        label.setTextColor(gold, gold)
    else:
        label.setStyleSheet(f"QLabel {{ color: {look.c()['gold']}; }}")
    if not line:
        return
    label.setSizePolicy(QSizePolicy.Policy.Expanding,
                        label.sizePolicy().verticalPolicy())
    was = type(label).paintEvent

    def draw(e) -> None:
        was(label, e)
        p, t = QPainter(label), look.c()
        _start(p, label)
        x = label.fontMetrics().horizontalAdvance(label.text()) + 14
        y = label.contentsRect().center().y() + 2
        if x < label.width() - 30:
            paint.diamond(p, x, y, 3, t["gold"])
            paint.rule(p, x + 9, label.width(), y, t["gold"], .55,
                       start=True)
    label.paintEvent = draw


def start(*labels: QLabel | None) -> None:
    """Texts on the side the page starts at, a Latin name in an Arabic list
    too."""
    if look.on():
        from cdse.gui.page_texts import start_aligned
        for label in filter(None, labels):
            start_aligned(label)


def near() -> str:
    """The side a style sheet draws the line of a notice on."""
    from PySide6.QtWidgets import QApplication
    rtl = QApplication.layoutDirection() == Qt.LayoutDirection.RightToLeft
    return "right" if rtl else "left"


def cut(label: QLabel, where=Qt.TextElideMode.ElideRight) -> None:
    """A label that ends in dots, or has them ``where``, when there is no
    room for all of it; its tip says the rest."""
    was, tip = type(label).paintEvent, label.toolTip()

    def draw(e) -> None:
        text, room = label.text(), label.contentsRect()
        whole = label.fontMetrics().horizontalAdvance(text) <= room.width()
        label.setToolTip(tip if whole else
                         "\n".join(filter(None, (text, tip))))
        if whole:
            was(label, e)
            return
        p = QPainter(label)
        p.setPen(label.palette().color(label.foregroundRole()))
        p.drawText(room, Qt.AlignmentFlag.AlignVCenter
                   | Qt.AlignmentFlag.AlignLeading,
                   label.fontMetrics().elidedText(text, where, room.width()))
    label.paintEvent = draw


def side(w: QWidget) -> None:
    """The ground of a panel beside the page, from its ``paintEvent``."""
    p, t = QPainter(w), look.c()
    _start(p, w)
    p.fillRect(w.rect(), paint.shade(t["rail"], .94))
    p.setOpacity(.35)
    p.fillRect(w.rect(), paint.grain(t["text"]))
    p.setOpacity(1)
    paint.rule_down(p, 0, 0, w.height(), t["gold"], .6)


def frame(p: QPainter, r: QRectF, colour: str, alpha: float = .9) -> None:
    """A thin frame with a diamond in each corner: something fits in here."""
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(paint.shade(colour, alpha), 1.2, Qt.PenStyle.DashLine))
    p.drawRect(r)
    for x in (r.left(), r.right()):
        for y in (r.top(), r.bottom()):
            paint.diamond(p, x, y, 5, colour)


def rank(button, of: str) -> None:
    """Another rank than the button's class has: ``first`` for the only
    answer of a dialog, ``plain`` where another button is the one to press."""
    if look.on():
        from qfluentwidgets import setCustomStyleSheet
        button.setProperty("lookFill", of)
        note = f"/* {of} */"                 # its sheet is made anew
        setCustomStyleSheet(button, note, note)


def badge(label: QLabel) -> None:
    """A word beside a title gets the sign that badges have."""
    if not look.on():
        return
    was, m = type(label).paintEvent, label.contentsMargins()
    rtl = label.isRightToLeft()
    label.setContentsMargins(m.left() + 16 * (not rtl), m.top(),
                             m.right() + 16 * rtl, m.bottom())

    def draw(e) -> None:
        was(label, e)
        p = QPainter(label)
        p.setRenderHint(_AA)
        paint.diamond(p, label.width() - 6 if rtl else 6,
                      label.height() / 2 + .5, 4,
                      label.palette().color(label.foregroundRole()).name())
    label.paintEvent = draw


def slab(w: QWidget, chosen=None, tone: str = "") -> None:
    """A row or a card of a page's own on the same strip as all the others.
    ``chosen`` says whether it is the one picked; ``tone`` is the colour of
    a line before it."""
    if not look.on():
        return
    from cdse.gui.look import skin

    def draw(_e) -> None:
        skin.row(w, 1 if chosen and w.underMouse() else 0,
                 bool(chosen and chosen()), w.width() + w.height())
        if tone:
            x = w.width() - 4 if w.isRightToLeft() else 0
            QPainter(w).fillRect(QRectF(x, 5, 4, w.height() - 10),
                                 QColor(look.c()[tone]))
    w.setAttribute(Qt.WidgetAttribute.WA_Hover, chosen is not None)
    w.paintEvent = draw


def sign(p: QPainter, r, colour: str, filled: bool = True) -> None:
    """The diamond before a word, in the middle of ``r``."""
    at = QRectF(r).center()
    p.save()
    paint.diamond(p, at.x(), at.y(), 4, colour, filled=filled)
    p.restore()


def picked(row: QWidget) -> None:
    """The one row of a list that is in use."""
    if not look.on():
        return

    def draw(_e) -> None:
        p = QPainter(row)
        p.setRenderHint(_AA)
        p.setLayoutDirection(row.layoutDirection())
        look.picked_row(p, row.rect())
    row.paintEvent = draw


def nothing(label: QLabel) -> None:
    """The one line on a page that has nothing to show yet: under a
    picture."""
    if not look.on():
        return
    from qfluentwidgets import isDarkTheme

    from cdse.gui.look import art
    title(label)
    label.setMinimumHeight(330)
    label.setAlignment(Qt.AlignmentFlag.AlignHCenter
                       | Qt.AlignmentFlag.AlignBottom)
    was = type(label).paintEvent

    def draw(e) -> None:
        dpr = label.devicePixelRatioF()
        wide = min(620, label.width())
        high = round(wide * 270 / 620)
        pm = art.picture(f"empty-{'dark' if isDarkTheme() else 'light'}.png",
                         round(wide * dpr), round(high * dpr))
        p = QPainter(label)
        p.drawPixmap(QRectF((label.width() - wide) / 2, 8, wide, high), pm,
                     QRectF(pm.rect()))
        p.end()
        was(label, e)
    label.paintEvent = draw
