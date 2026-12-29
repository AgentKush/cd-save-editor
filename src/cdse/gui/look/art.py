"""The app's own drawings: the page icons and its name, and two pictures:
the emblem in ink and gold, and the landscape of an empty page. The game's
own icon stands in the emblem's place once it was read.
"""
from __future__ import annotations

import logging
import math
import sys
from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import QByteArray, QPointF, QRectF, Qt
from PySide6.QtGui import (
    QColor,
    QFont,
    QIcon,
    QImage,
    QPainter,
    QPainterPath,
    QPixmap,
    QTransform,
)
from PySide6.QtSvg import QSvgRenderer
from qfluentwidgets import FluentIconBase, Theme

from cdse import SHORT_NAME

logger = logging.getLogger(__name__)
_GOLD = "#f2cb8b"

#: 24 x 24: what is drawn in lines, and what is filled
ICONS = {
    "save": (
        ("M3.7 5.2c3-.9 6.2-.5 8.3 1.2v13.9c-2.1-1.7-5.3-2.1-8.3-1.2zM2"
        "0.3 5.2c-3-.9-6.2-.5-8.3 1.2v13.9c2.1-1.7 5.3-2.1 8.3-1.2zM6."
        "5 9.3c1-.1 2 .1 2.8.5M6.5 12.7c1-.1 2 .1 2.8.5"),
        "M15 5.2l2.9-.3v7l-1.5-1.2-1.4 1.5z"),
    "settings": (
        ("M10.34 5.2L10.61 2.8L13.39 2.8L13.66 5.2L15.63 6.02L17.52 4.5"
        "2L19.48 6.48L17.98 8.37L18.8 10.34L21.2 10.61L21.2 13.39L18.8"
        " 13.66L17.98 15.63L19.48 17.52L17.52 19.48L15.63 17.98L13.66 "
        "18.8L13.39 21.2L10.61 21.2L10.34 18.8L8.37 17.98L6.48 19.48L4"
        ".52 17.52L6.02 15.63L5.2 13.66L2.8 13.39L2.8 10.61L5.2 10.34L"
        "6.02 8.37L4.52 6.48L6.48 4.52L8.37 6.02zM12 9a3 3 0 1 1 0 6 3"
        " 3 0 0 1 0-6z"),
        ""),
    "about": (
        ("M12 3.5a8.5 8.5 0 1 1 0 17 8.5 8.5 0 0 1 0-17zM12 11.5v5M10.6"
        " 11.5H12"),
        "M12 6.5l1.5 1.5-1.5 1.5-1.5-1.5z"),
    "done": (
        ("M12 3.5a8.5 8.5 0 1 1 0 17 8.5 8.5 0 0 1 0-17zM8 12.2l2.9 2.9"
        " 5.2-6"),
        ""),
    "wrong": (
        ("M12 3.5 20.5 12 12 20.5 3.5 12zM9.4 9.4l5.2 5.2M14.6 9.4l-5.2"
        " 5.2"),
        ""),
    "warning": (
        "M12 3.3 21.3 19.7H2.7z",
        ("M12 8.3l1.4 1.6-1.4 4.6-1.4-4.6zM12 15.5l1.2 1.2-1.2 1.2-1.2-"
        "1.2z")),
}


def _svg(name: str, colour: str, wide: float = 1.6) -> QByteArray:
    lines, filled = ICONS[name]
    return QByteArray((
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
        f'<path d="{lines}" fill="none" stroke="{colour}" '
        f'stroke-width="{wide}" stroke-linejoin="bevel" '
        'stroke-linecap="square"/>'
        + (f'<path d="{filled}" fill="{colour}"/>' if filled else "")
        + "</svg>").encode())


def draw_icon(p: QPainter, name: str, r: QRectF, colour: str,
              wide: float = 1.6) -> None:
    QSvgRenderer(_svg(name, colour, wide)).render(p, r)


class LookIcon(FluentIconBase):
    """One of :data:`ICONS`, in the colour of the text."""

    def __init__(self, name: str):
        self.name = name

    def _colour(self, theme=Theme.AUTO) -> str:
        from cdse.gui import look
        return look.c()["text"]

    def path(self, theme=Theme.AUTO) -> str:
        return ""

    def icon(self, theme=Theme.AUTO, color=None) -> QIcon:
        pm = QPixmap(96, 96)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        draw_icon(p, self.name, QRectF(0, 0, 96, 96),
                  QColor(color).name() if color else self._colour(theme))
        p.end()
        return QIcon(pm)

    def render(self, painter, rect, theme=Theme.AUTO, indexes=None,
               **attributes) -> None:
        draw_icon(painter, self.name, QRectF(rect),
                  attributes.get("fill") or self._colour(theme))


# ── pictures ───────────────────────────────────────────────────────────


def file(name: str) -> Path:
    """One of the look's pictures."""
    root = getattr(sys, "_MEIPASS", None) if getattr(sys, "frozen", False) \
        else None
    return Path(root or Path(__file__).resolve().parents[4]
                ) / "assets" / "look" / name


@lru_cache(maxsize=8)
def picture(name: str, w: int, h: int) -> QPixmap:
    """A picture at that many real pixels; an empty one if it isn't there."""
    im = QImage(str(file(name)))
    if im.isNull():
        logger.warning("look: no picture %s", name)
        return QPixmap()
    return QPixmap.fromImage(im.scaled(
        w, h, Qt.AspectRatioMode.KeepAspectRatio,
        Qt.TransformationMode.SmoothTransformation))


#: the emblem's height for its width
TALL = 740 / 792


@lru_cache(maxsize=16)
def _emblem(px: int, rim: float) -> QPixmap:
    """The emblem ``px`` wide. ``rim`` pixels of gold go around it where its
    dark edge would be lost on a black ground."""
    pad = math.ceil(rim)
    inner = picture("emblem.png", px - 2 * pad, px)
    if inner.isNull():
        return inner
    out = QPixmap(px, inner.height() + 2 * pad)
    out.fill(Qt.GlobalColor.transparent)
    if rim:
        gold = QPixmap(inner)
        p = QPainter(gold)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceIn)
        p.fillRect(gold.rect(), QColor(_GOLD))
        p.end()
    p = QPainter(out)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    for deg in range(0, 360, 20) if rim else ():
        a = math.radians(deg)
        p.drawPixmap(QPointF(pad + math.cos(a) * rim,
                             pad + math.sin(a) * rim), gold)
    p.drawPixmap(pad, pad, inner)
    p.end()
    return out


#: the game's icon, which stands in the emblem's place
_icon: QIcon | None = None


def use_icon(icon: QIcon | None) -> None:
    """Draw the game's icon from now on, or with None the app's emblem."""
    global _icon
    _icon = icon
    _game.cache_clear()


@lru_cache(maxsize=16)
def _game(px: int) -> QPixmap:
    """The game's icon ``px`` wide, made from its largest picture."""
    if _icon is None:
        return QPixmap()
    size = max(_icon.availableSizes(), key=lambda s: s.width(), default=None)
    if size is None:
        return QPixmap()
    return QPixmap.fromImage(_icon.pixmap(size, 1.0).toImage().scaled(
        px, px, Qt.AspectRatioMode.KeepAspectRatio,
        Qt.TransformationMode.SmoothTransformation))


def emblem(p: QPainter, r: QRectF, *, rim: bool) -> None:
    """The game's icon or the app's emblem in the middle of ``r``, at the real
    pixels of what it is drawn on, so that it is sharp at every zoom."""
    dpr = p.device().devicePixelRatioF()
    pm = _game(max(8, round(min(r.width(), r.height()) * dpr)))
    if pm.isNull():
        wide = min(r.width(), r.height() / TALL)
        pm = _emblem(max(8, round(wide * dpr)),
                     min(1.6, .8 + wide / 300) * dpr if rim else 0)
    if pm.isNull():
        return
    w, h = pm.width() / dpr, pm.height() / dpr
    x, y = r.center().x() - w / 2, r.center().y() - h / 2
    # on whole pixels, or it would be blurred again
    p.drawPixmap(QRectF(round(x * dpr) / dpr, round(y * dpr) / dpr, w, h),
                 pm, QRectF(pm.rect()))


def _words(h: float) -> tuple[QPainterPath, float]:
    """The app's name as a drawing ``h`` high, one word below the other, in
    the letters the app comes with; and how wide it is."""
    face = QFont("Oxanium")
    face.setPixelSize(100)
    face.setWeight(QFont.Weight.DemiBold)
    face.setLetterSpacing(QFont.SpacingType.PercentageSpacing, 106)
    words = SHORT_NAME.upper().split()
    path, tall = QPainterPath(), 72.0        # a capital, and the way down
    for i, word in enumerate(words):
        path.addText(0, tall + i * tall * 1.42, face, word)
    box = path.boundingRect()
    scale = h / max(1.0, box.height())
    path.translate(-box.left(), -box.top())
    return QTransform.fromScale(scale, scale).map(path), box.width() * scale


def lettering_width(h: float) -> float:
    return _words(h)[1]


def lettering(p: QPainter, x: float, y: float, h: float, colour: str
              ) -> float:
    """The app's name; how wide it became."""
    path, wide = _words(h)
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.translate(x, y)
    p.fillPath(path, QColor(colour))
    p.restore()
    return wide
