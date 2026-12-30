"""A family tree of quests, painted on one canvas: drag or two fingers to
move it, the wheel or a pinch to zoom, the arrow keys to go from card to
card, and a small map of all of it in the corner.

It knows nothing of a save: ``quest_view`` says what each card shows
(:class:`Node`), and ``cdse.engine.quest_layout`` where it stands.
"""
from __future__ import annotations

import math
import time
import unicodedata
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from functools import lru_cache

from PySide6.QtCore import (
    QEasingCurve,
    QEvent,
    QPointF,
    QRectF,
    Qt,
    QTimer,
    QVariantAnimation,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QFont,
    QFontMetrics,
    QInputDevice,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QTextLayout,
    QTextOption,
    QTransform,
)
from PySide6.QtWidgets import QToolTip, QWidget

from cdse.engine.quest_layout import Net, Places, Port, route
from cdse.engine.quest_tables import Link
from cdse.engine.save_quests import DONE, NOW, UNMET
from cdse.gui.pages.journal_board import _cover
from cdse.gui.pages.skill_tree_view import (
    _SMOOTH,
    DARK,
    DIM,
    GOLD,
    PICKED,
    TEXT,
    Art,
    _sheet,
    game_font,
)
from cdse.gui.pages.world_map_view import GREEN
from cdse.i18n import tr

__all__ = ["COLUMN", "ENDS", "HOT", "MAP_ROOM", "MET", "OPEN", "ROW",
           "STARTS_ANEW", "Node", "QuestTree", "line_pen", "paint_sign",
           "paint_tip"]

#: a card, and the room it takes with the space around it
_W, _H = 240, 86
COLUMN, ROW = _W + 28, _H + 62
_NEAREST, _FARTHEST, _READING = 1.6, 0.08, 1.0
#: Far away a card is only its title, written large, and from further away
#: only how it stands. A look comes in between its two zooms: the large title
#: at once, or two titles would be over each other.
_WHOLE, _SMALL, _TINY = range(3)
_FADES = {_SMALL: (.55, .5499), _TINY: (.23, .17)}
#: the game completes it, or starts it anew, when it loads the save
ENDS, STARTS_ANEW = "ends", "starts anew"
_COLOURS = {DONE: GREEN, NOW: GOLD, UNMET: "#8a8683", ENDS: "#7fb8d8",
            STARTS_ANEW: "#d89a7f"}
_LEFT, _MID = Qt.AlignmentFlag.AlignLeft, Qt.AlignmentFlag.AlignVCenter
_CENTRE = Qt.AlignmentFlag.AlignHCenter
#: where the small map is, from the corner, and its longest side
_MAP_GAP, _MAP = 12, 170
#: at the most this much at the left is the small map's
MAP_ROOM = _MAP + 2 * _MAP_GAP
#: a line is the chosen quest's, or what it starts from is done, or isn't
HOT, MET, OPEN = TEXT, "#a98a5c", "#5f5e60"


#: how much larger than it is written a text is laid out
_FINE = 16


@lru_cache(4000)
def _laid(text: str, px: int, family: str, look: str, width: float,
          height: float, align: Qt.AlignmentFlag, lines: int
          ) -> tuple[QPainterPath, bool]:
    """A text in a box at 0, 0, a little smaller and then cut off if it is too
    long, and whether all of it fits. It is a drawing, laid out only once: a
    font has other widths at every size, so its letters would move about while
    the tree is zoomed. ``look`` is what the font leaves open."""
    def broken(words: str, size: int) -> tuple[QTextLayout, float, float]:
        font = QFont()
        font.fromString(look)
        named = game_font(family, size)
        font.setFamilies(named.families())
        font.setPixelSize(size * _FINE)
        font.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
        at = QTextLayout(words, font)
        how = QTextOption()
        how.setWrapMode(QTextOption.WrapMode.WordWrap)
        at.setTextOption(how)
        at.beginLayout()
        y = wide = 0.0
        while (line := at.createLine()).isValid():
            line.setLineWidth(width * _FINE)
            line.setPosition(QPointF(0, y))
            y += line.height() + max(0, line.leading())
            wide = max(wide, line.naturalTextWidth())
        at.endLayout()
        return at, y / _FINE, wide / _FINE

    def fits(at: QTextLayout, high: float, wide: float) -> bool:
        return at.lineCount() <= lines and high <= height + 1 \
            and wide <= width + 1
    whole, words, least = False, text, math.ceil(px * .8)
    for size in range(px, least - 1, -1):
        got = broken(text, size)
        if fits(*got):
            whole = True
            break
    while not whole and len(words) > 1:
        words = words[:-1].rstrip()
        got = broken(words + "\u2026", least)
        if fits(*got):
            break
    layout, high, _wide = got
    out = QPainterPath()
    if align & Qt.AlignmentFlag.AlignVCenter:
        top = (height - high) / 2
    else:
        top = 0.0
    said = layout.text()
    right = next((unicodedata.bidirectional(c) != "L" for c in text
                  if unicodedata.bidirectional(c) in ("L", "R", "AL")), False)
    for i in range(layout.lineCount()):
        line = layout.lineAt(i)
        part = said[line.textStart():line.textStart() + line.textLength()
                    ].rstrip()
        free = width * _FINE - line.naturalTextWidth()
        x = free / 2 if align & Qt.AlignmentFlag.AlignHCenter \
            else free if right else 0
        out.addText(QPointF(x, top * _FINE + line.y() + line.ascent()),
                    layout.font(), part)
    return QTransform.fromScale(1 / _FINE, 1 / _FINE).map(out), whole


def _write(p: QPainter, box: QRectF, text: str, px: int, family: str,
           colour: str, align: Qt.AlignmentFlag, lines: int) -> bool:
    """Write in a box. Says whether all of it fits."""
    path, whole = _laid(text, px, family, p.font().toString(), box.width(),
                        box.height(), align, lines)
    p.fillPath(path.translated(box.topLeft()), QColor(colour))
    return whole


def _line(tops: Sequence[Port], bottoms: Sequence[Port], level: float
          ) -> QPainterPath:
    """Upright and level lines from all of ``tops`` to all of ``bottoms``,
    round where the level one ends."""
    out = QPainterPath()
    ends = [(t.x, t.y) for t in tops] + [(b.x, b.y) for b in bottoms]
    left, right = min(x for x, _y in ends), max(x for x, _y in ends)
    if right - left < .01:
        out.moveTo(left, min(y for _x, y in ends))
        out.lineTo(left, max(y for _x, y in ends))
        return out
    r = min(8.0, (right - left) / 2, *(abs(level - y) for _x, y in ends))
    inner = {left: left, right: right}
    for edge, way in ((left, 1), (right, -1)):
        # both up and down from there: a corner would say less than is true
        if len({y < level for x, y in ends if abs(x - edge) < .01}) == 1:
            inner[edge] = edge + way * r
    out.moveTo(inner[left], level)
    out.lineTo(inner[right], level)
    for x, y in ends:
        edge = left if abs(x - left) < .01 else right \
            if abs(x - right) < .01 else None
        if edge is None or inner[edge] == edge:
            out.moveTo(x, y)
            out.lineTo(x, level)
        else:
            out.moveTo(x, y)
            out.lineTo(x, level + (r if y > level else -r))
            out.quadTo(x, level, inner[edge], level)
    return out


@dataclass(frozen=True, slots=True)
class Node:
    """What a card shows."""

    key: int
    title: str
    #: the small line below the title, and how it stands
    line: str = ""
    state: str = UNMET
    picture: str = ""
    dlc: bool = False
    #: the game shows a line of it on screen
    tracked: bool = False
    #: small words on its upper and its lower edge
    above: str = ""
    below: str = ""


def paint_sign(p: QPainter, state: str, x: float, y: float, r: float
               ) -> None:
    """How it stands, by its shape too: a tick, a diamond or a ring; a tick
    in a ring for what will be done, and an arrow in a circle for what
    starts anew."""
    colour = QColor(_COLOURS[state])
    p.save()
    p.translate(x, y)
    p.setPen(QPen(colour, r * .28))
    p.setBrush(Qt.BrushStyle.NoBrush)
    if state == DONE:
        p.setBrush(colour)
        p.drawEllipse(QPointF(0, 0), r, r)
        p.setPen(QPen(QColor(DARK), r * .32, Qt.PenStyle.SolidLine,
                      Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.drawPolyline([QPointF(-r * .45, 0), QPointF(-r * .1, r * .4),
                        QPointF(r * .5, -r * .4)])
    elif state == NOW:
        p.setBrush(colour)
        d = r * 1.15
        p.drawPolygon([QPointF(0, -d), QPointF(d, 0), QPointF(0, d),
                       QPointF(-d, 0)])
    elif state == ENDS:
        p.drawEllipse(QPointF(0, 0), r, r)
        p.drawPolyline([QPointF(-r * .45, 0), QPointF(-r * .1, r * .4),
                        QPointF(r * .5, -r * .4)])
    elif state == STARTS_ANEW:
        p.drawArc(QRectF(-r * .9, -r * .9, r * 1.8, r * 1.8),
                  30 * 16, -280 * 16)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(colour)
        p.drawPolygon([QPointF(-r * .25, -r * 1.5), QPointF(r * .7, -r * .85),
                       QPointF(-r * .25, -r * .25)])
    else:
        p.drawEllipse(QPointF(0, 0), r * .85, r * .85)
    p.restore()


def line_pen(colour: QColor, thick: float, whole: bool) -> QPen:
    """What a line is drawn with; dashes when only some steps wait."""
    pen = QPen(colour, thick, Qt.PenStyle.SolidLine,
               Qt.PenCapStyle.FlatCap, Qt.PenJoinStyle.RoundJoin)
    if not whole:
        pen.setDashPattern([4, 3])
    return pen


def paint_tip(p: QPainter, end: QPointF, colour: QColor, whole: bool
              ) -> None:
    """The tip of a line that ends there, going down."""
    p.setPen(QPen(colour, 1.2, Qt.PenStyle.SolidLine,
                  Qt.PenCapStyle.FlatCap, Qt.PenJoinStyle.MiterJoin))
    p.setBrush(colour if whole else QColor(DARK))
    p.drawPolygon([end, end + QPointF(-5, -9), end + QPointF(5, -9)])


class QuestTree(QWidget):
    """The canvas."""

    #: a card was chosen
    picked = Signal(int)
    #: other cards came into sight
    moved = Signal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMinimumSize(260, 90)
        self.art, self.family = Art(), ""
        self.nodes: dict[int, Node] = {}
        self.places = Places()
        self.zoom, self.middle = _READING, QPointF()
        self.chosen = 0
        self.found: frozenset[int] = frozenset()
        self._hover = 0
        self._nets: list[Net] = []
        #: by card and look: for which zoom, and whether its title is cut
        self._made: dict[tuple[int, int], tuple[float, QPixmap, bool]] = {}
        self._drag: tuple[QPointF, QPointF] | None = None
        self._dragged = self._on_map = False
        self._trail: list[tuple[float, QPointF]] = []
        self._speed = QPointF()
        self._roll = QTimer(self, interval=15)
        self._roll.timeout.connect(self._rolling)
        self._glide = QVariantAnimation(self)
        self._glide.setDuration(380)
        self._glide.setEasingCurve(QEasingCurve.Type.InOutCubic)
        self._glide.setStartValue(0.0)
        self._glide.setEndValue(1.0)
        self._glide.valueChanged.connect(self._gliding)
        self._way = (QPointF(), QPointF(), 1.0, 1.0)
        # cards are painted again, and pictures asked for, once it rests
        self._rest = QTimer(self, interval=120, singleShot=True)
        self._rest.timeout.connect(self._rested)

    # -- what it shows --------------------------------------------------

    def show_nodes(self, nodes: Iterable[Node], places: Places) -> None:
        """Other cards, or the same in another state."""
        new = {n.key: n for n in nodes}
        for at in [at for at in self._made
                   if new.get(at[0]) != self.nodes.get(at[0])]:
            del self._made[at]
        self.nodes = new
        if places is not self.places:
            self.places = places
            self._made.clear()
            self._nets = route(places, _H, _W)
            self.stop()
        self._keep_in()
        self._name()
        self._rest.start()
        self.update()

    def renew(self) -> None:
        """Paint the cards again: there are more pictures."""
        self._made.clear()
        self.update()

    def pictures(self) -> set[str]:
        """The names of the pictures of the cards in sight."""
        if self._far(_SMALL) == 1:
            return set()
        see = self._seen().adjusted(-COLUMN, -ROW, COLUMN, ROW)
        return {n.picture for k, n in self.nodes.items()
                if n.picture and self.box(k).intersects(see)}

    def box(self, key: int) -> QRectF:
        x, y = self.places.at[key]
        return QRectF(x - _W / 2, y - _H / 2, _W, _H)

    # -- where it is ----------------------------------------------------

    def _far(self, look: int) -> float:
        """How much of a look there is at this zoom, from 0 to 1."""
        near, far = _FADES[look]
        return max(0.0, min(1.0, (near - self.zoom) / (near - far)))

    def _seen(self) -> QRectF:
        """What of the tree is in sight."""
        w, h = self.width() / self.zoom, self.height() / self.zoom
        return QRectF(self.middle.x() - w / 2, self.middle.y() - h / 2, w, h)

    def to_tree(self, at: QPointF) -> QPointF:
        return self.middle + (at - QPointF(self.rect().center())) / self.zoom

    def to_screen(self, at: QPointF) -> QPointF:
        return (at - self.middle) * self.zoom + QPointF(self.rect().center())

    def node_at(self, at: QPointF) -> int:
        spot = self.to_tree(at)
        return next((k for k in self.nodes if self.box(k).contains(spot)), 0)

    def _keep_in(self) -> None:
        """At least a part of the tree stays in sight; one that fits stands
        in the middle."""
        def kept(at: float, size: float, seen: float) -> float:
            seen /= self.zoom
            if size + 40 <= seen:
                return size / 2
            half = seen / 2 - 60 / self.zoom
            return max(min(half, size / 2), min(max(
                size - half, size / 2), at))
        self.middle = QPointF(
            kept(self.middle.x(), self.places.width, self.width()),
            kept(self.middle.y(), self.places.height, self.height()))

    def stop(self) -> None:
        """Stand still."""
        self._roll.stop()
        self._glide.stop()

    def go(self, key: int, glide: bool = True) -> None:
        """Bring a card to the middle, near enough to be read."""
        if key not in self.places.at:
            return
        self._go(QPointF(*self.places.at[key]),
                 max(self.zoom, _READING * .85), glide)

    def fit(self) -> None:
        """All of it."""
        self._go(QPointF(self.places.width / 2, self.places.height / 2),
                 max(_FARTHEST, min(1.0, self.width() / max(
                     1, self.places.width + 60), self.height() / max(
                     1, self.places.height + 60))), True)

    def _go(self, to: QPointF, zoom: float, glide: bool) -> None:
        self.stop()
        if glide and self.isVisible():
            self._way = QPointF(self.middle), to, self.zoom, zoom
            self._glide.start()
            return
        self.middle, self.zoom = to, zoom
        self._change()

    def _gliding(self, t: float) -> None:
        a, b, near, far = self._way
        self.middle = a + (b - a) * t
        self.zoom = near * (far / near) ** t
        self._change()

    def _rolling(self) -> None:
        """What a push is still good for after letting go."""
        self.middle -= self._speed * .015 / self.zoom
        self._speed *= .93
        self._change()
        if self._speed.manhattanLength() < 20:
            self._roll.stop()

    def _change(self) -> None:
        self._keep_in()
        self._rest.start()
        self.update()

    def _rested(self) -> None:
        self.update()
        self.moved.emit()

    def zoom_by(self, factor: float, at: QPointF | None = None) -> None:
        self.stop()
        at = at if at is not None else QPointF(self.rect().center())
        under = self.to_tree(at)
        self.zoom = max(_FARTHEST, min(_NEAREST, self.zoom * factor))
        self.middle += under - self.to_tree(at)
        self._change()

    def resizeEvent(self, _event) -> None:
        self._change()

    # -- the mouse, and a trackpad --------------------------------------

    def event(self, event) -> bool:
        if event.type() == QEvent.Type.NativeGesture:
            if event.gestureType() \
                    == Qt.NativeGestureType.ZoomNativeGesture:
                self.zoom_by(1 + event.value(), event.position())
                return True
        elif event.type() == QEvent.Type.ToolTip:
            n = self.nodes.get(self.node_at(QPointF(event.pos())))
            cut = n and (self._far(_SMALL) > 0 or self._made.get(
                (n.key, _WHOLE), (0, None, True))[2])
            QToolTip.showText(event.globalPos(), ", ".join(filter(None, (
                n.title, n.line))) if cut else "", self)
            return True
        return super().event(event)

    def wheelEvent(self, event) -> None:
        event.accept()
        zoom = event.modifiers() & Qt.KeyboardModifier.ControlModifier
        by = event.pixelDelta()
        if event.device().type() == QInputDevice.DeviceType.TouchPad \
                and not by.isNull() and not zoom:
            self.stop()
            self.middle -= QPointF(by) / self.zoom
            self._change()
        else:
            self.zoom_by(1.0015 ** event.angleDelta().y(), event.position())

    def mousePressEvent(self, event) -> None:
        self.stop()
        if event.button() not in (Qt.MouseButton.LeftButton,
                                  Qt.MouseButton.MiddleButton):
            return
        self._on_map = self._map_box().contains(event.position())
        if self._on_map:
            self._map_to(event.position())
            return
        self._drag = event.position(), QPointF(self.middle)
        self._dragged = False
        self._trail = [(time.monotonic(), event.position())]

    def mouseMoveEvent(self, event) -> None:
        at = event.position()
        if self._on_map:
            self._map_to(at)
            return
        if self._drag is None:
            over = 0 if self._map_box().contains(at) else self.node_at(at)
            if over != self._hover:
                self._hover = over
                self.setCursor(Qt.CursorShape.PointingHandCursor if over
                               else Qt.CursorShape.ArrowCursor)
                self.update()
            return
        by = at - self._drag[0]
        if not self._dragged and by.manhattanLength() < 6:
            return
        self._dragged = True
        self.setCursor(Qt.CursorShape.ClosedHandCursor)
        now = time.monotonic()
        self._trail = [t for t in self._trail if now - t[0] < .1]
        self._trail.append((now, at))
        self.middle = self._drag[1] - by / self.zoom
        self._change()

    def mouseReleaseEvent(self, event) -> None:
        drag, self._drag = self._drag, None
        if self._on_map or drag is None:
            self._on_map = False
            return
        key = self.node_at(event.position())
        self.setCursor(Qt.CursorShape.PointingHandCursor if key
                       else Qt.CursorShape.ArrowCursor)
        if self._dragged:
            now = time.monotonic()
            first = next((t for t in self._trail if now - t[0] < .1), None)
            if first and now - first[0] > .01:
                self._speed = (event.position() - first[1]) / (
                    now - first[0])
                if self._speed.manhattanLength() > 150:
                    self._roll.start()
        elif key and event.button() == Qt.MouseButton.LeftButton:
            self.pick(key)

    def leaveEvent(self, _event) -> None:
        self._hover = 0
        self.update()

    # -- the keyboard ---------------------------------------------------

    def pick(self, key: int) -> None:
        self.chosen = key
        self._name()
        self.update()
        self.picked.emit(key)

    def keyPressEvent(self, event) -> None:
        way = {Qt.Key.Key_Left: (-1, 0), Qt.Key.Key_Right: (1, 0),
               Qt.Key.Key_Up: (0, -1), Qt.Key.Key_Down: (0, 1)}.get(
            event.key())
        if way:
            key = self.beside(self.chosen, *way)
            if key:
                self.pick(key)
                self.go(key)
        elif event.key() in (Qt.Key.Key_Plus, Qt.Key.Key_Equal):
            self.zoom_by(1.25)
        elif event.key() == Qt.Key.Key_Minus:
            self.zoom_by(1 / 1.25)
        else:
            super().keyPressEvent(event)

    def beside(self, key: int, dx: int, dy: int) -> int:
        """The nearest card that way, or 0."""
        at = self.places.at
        if key not in at:
            return next(iter(at), 0)
        x, y = at[key]
        best = 0, math.inf
        for k, (a, b) in at.items():
            along = (a - x) * dx + (b - y) * dy
            across = abs((a - x) * dy) + abs((b - y) * dx)
            if along > 1 and (far := along + across * 2) < best[1] \
                    and (dy or across < ROW / 2):
                best = k, far
        return best[0]

    def _name(self) -> None:
        """For a screen reader: the card that is chosen."""
        n = self.nodes.get(self.chosen)
        self.setAccessibleName(tr(
            "save.journalui.tree_at", quest=", ".join(filter(None, (
                n.title, n.line)))) if n else tr("save.journalui.tree"))
        self.setAccessibleDescription(tr("save.journalui.tree_keys"))

    # -- painting -------------------------------------------------------

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHints(_SMOOTH)
        p.fillRect(self.rect(), QColor(DARK))
        p.save()
        p.translate(self.rect().center())
        p.scale(self.zoom, self.zoom)
        p.translate(-self.middle)
        see = self._seen()
        self._paint_wires(p, see)
        if self.places.loose is not None and self.places.wires:
            y = self.places.loose - 34
            _write(p, QRectF(16, y, 600, 24),
                   tr("save.journalui.tree_loose"), 17, self.family, GOLD,
                   _LEFT | _MID, 1)
        for key in self.nodes:
            box = self.box(key)
            if box.adjusted(-8, -24, 8, 24).intersects(see):
                self._paint_card(p, key, box)
        p.restore()
        self._paint_map(p)
        if self.hasFocus():
            p.setPen(QPen(QColor(PICKED), 1))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(self.rect().adjusted(0, 0, -1, -1))
        p.end()

    def focusInEvent(self, event) -> None:
        super().focusInEvent(event)
        self.update()

    def focusOutEvent(self, event) -> None:
        super().focusOutEvent(event)
        self.update()

    def _paint_wires(self, p: QPainter, see: QRectF) -> None:
        """The lines, and over them those of the chosen card."""
        for net in self._nets:
            self._paint_net(p, net, net.tops, net.bottoms, see, False)
        for net in self._nets:
            def ours(port: Port) -> list[Link]:
                return [k for k in port.links
                        if self.chosen in (k.before, k.after)]
            tops = [t for t in net.tops if ours(t)]
            # a line that goes on below is only ours for what is ours there
            bottoms = [b for b in net.bottoms if ours(b)]
            if tops and bottoms:
                self._paint_net(p, net, tops, bottoms, see, True)

    def _paint_net(self, p: QPainter, net: Net, tops: Sequence[Port],
                   bottoms: Sequence[Port], see: QRectF, hot: bool) -> None:
        path = _line(tops, bottoms, net.level)
        if not path.boundingRect().adjusted(-9, -12, 9, 12).intersects(see):
            return
        done = all(self.nodes[k.before].state == DONE for t in tops
                   for k in t.links if k.before in self.nodes)
        colour = QColor(HOT if hot else MET if done else OPEN)
        # it stays a line when all of the tree is in sight
        thick = max(2.4 if hot else 1.6, .9 / self.zoom)
        p.setBrush(Qt.BrushStyle.NoBrush)
        # where two cross, the upper one leaves a gap in the other
        p.setPen(QPen(QColor(DARK), thick + 5, Qt.PenStyle.SolidLine,
                      Qt.PenCapStyle.FlatCap))
        p.drawPath(path)
        p.setPen(line_pen(colour, thick, net.whole))
        p.drawPath(path)
        for b in bottoms:
            if b.quest:
                # above the small words on the card's edge
                over = 11 if self._far(_SMALL) < 1 and b.quest in self.nodes \
                    and self.nodes[b.quest].above else 1
                paint_tip(p, QPointF(b.x, b.y - over), colour, net.whole)

    def _paint_card(self, p: QPainter, key: int, box: QRectF) -> None:
        small, tiny = self._far(_SMALL), self._far(_TINY)
        for look, much in ((_WHOLE, float(small < 1)),
                           (_SMALL, small if tiny < 1 else 0), (_TINY, tiny)):
            if much:
                p.setOpacity(much)
                self._paint_look(p, key, look, box)
        p.setOpacity(1)
        n = self.nodes[key]
        if key == self.chosen or key in self.found or key == self._hover:
            strong = key == self.chosen
            p.setBrush(QColor(255, 210, 146, 26 if strong else 12))
            p.setPen(QPen(QColor(PICKED if strong else GOLD),
                          (3 if strong else 1.6) / min(1, self.zoom)))
            p.drawRoundedRect(box.adjusted(-2, -2, 2, 2), 4, 4)
        if small < 1:
            p.setOpacity(1 - small)
            for text, y in ((n.above, box.top()), (n.below, box.bottom())):
                if text:
                    self._edge(p, text, box.center().x(), y)
            p.setOpacity(1)

    def _paint_look(self, p: QPainter, key: int, look: int, box: QRectF
                    ) -> None:
        """One of the looks of a card, which is painted again for another
        zoom once the tree rests."""
        ratio, at = self.zoom * self.devicePixelRatioF(), (key, look)
        old = self._made.get(at)
        busy = self._rest.isActive() or self._drag is not None
        if old is None or old[0] != ratio and not busy:
            im = _sheet(_W, _H, ratio)
            q = QPainter(im)
            q.setFont(self.font())
            q.setRenderHints(_SMOOTH)
            cut = self._card(q, self.nodes[key], look)
            q.end()
            old = self._made[at] = ratio, QPixmap.fromImage(im), cut
        # a sheet has whole pixels, so it is a little larger than the card
        p.drawPixmap(box, old[1], QRectF(0, 0, _W * old[0], _H * old[0]))

    def _edge(self, p: QPainter, text: str, x: float, y: float) -> None:
        """Small words that lie on the edge of a card."""
        w = min(_W - 20, 14 + 6.4 * len(text))
        box = QRectF(x - w / 2, y - 8, w, 16)
        p.setPen(QPen(QColor("#5b5346"), 1))
        p.setBrush(QColor("#2f2a22"))
        p.drawRoundedRect(box, 8, 8)
        _write(p, box.adjusted(5, 0, -5, 0), text, 11, self.family,
               "#e2cfa9", _CENTRE | _MID, 1)

    def _card(self, p: QPainter, n: Node, look: int) -> bool:
        """Paint a card at 0, 0. Says whether its title is cut."""
        inner = QRectF(1, 1, _W - 2, _H - 2)
        shape = QPainterPath()
        shape.addRoundedRect(inner, 3, 3)
        p.fillPath(shape, QColor("#1b1c1f" if n.state == UNMET
                                 else "#26241f" if n.state == NOW
                                 else "#222325"))
        im = self.art.get(n.picture.strip()) if n.picture else None
        if im is not None and look == _WHOLE:
            # fades out to the right, like the game's list of quests
            side = _sheet(110, _H, p.device().devicePixelRatio())
            q = QPainter(side)
            q.setRenderHints(_SMOOTH)
            q.setOpacity(.7 if n.state == UNMET else 1)
            _cover(q, im, QRectF(0, 0, 110, _H))
            q.setOpacity(1)
            q.setCompositionMode(
                QPainter.CompositionMode.CompositionMode_DestinationIn)
            fade = QLinearGradient(50, 0, 108, 0)
            fade.setColorAt(0, QColor(0, 0, 0, 255))
            fade.setColorAt(1, QColor(0, 0, 0, 0))
            q.fillRect(QRectF(0, 0, 110, _H), fade)
            q.end()
            p.save()
            p.setClipPath(shape)
            p.drawImage(QRectF(0, 0, 110, _H), side)
            p.restore()
        edge = {DONE: "#5f7350", NOW: GOLD}.get(n.state, "#46474c")
        p.setPen(QPen(QColor(edge), 1.8 if n.state == NOW else 1.2))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(shape)
        colour = "#b9b4b0" if n.state == UNMET else TEXT
        if look == _TINY:
            fill = QColor(_COLOURS[n.state])
            fill.setAlphaF(.75)
            p.fillPath(shape, fill)
            return True
        if look == _SMALL:
            fits = _write(p, inner.adjusted(27, 3, -8, -3), n.title, 25,
                          self.family, colour, _LEFT | _MID, 3)
            paint_sign(p, n.state, 14, 14, 9)
            return not fits
        # the title doesn't move when its picture comes
        left = 96 if n.picture.strip() else 14
        fits = _write(
            p, QRectF(left, 12, _W - left - 8, 42) if n.above
            else QRectF(left, 7, _W - left - 8, 46), n.title, 16, self.family,
            colour, _LEFT | _MID, 2)
        paint_sign(p, n.state, left + 7, _H - 19, 6)
        _write(p, QRectF(left + 20, _H - 29, _W - left - 26, 20),
               n.line, 12, self.family,
               GOLD if n.state == NOW else DIM, _LEFT | _MID, 1)
        if n.tracked:
            text = tr("save.journalui.card_tracked")
            wide = max(70, QFontMetrics(game_font(self.family, 11))
                       .horizontalAdvance(text) + 10)
            band = QRectF(_W - wide - 2, 2, wide, 16)
            p.fillRect(band, QColor(58, 50, 38, 240))
            _write(p, band, text, 11, self.family, GOLD, _CENTRE | _MID, 1)
        elif n.dlc:
            band = QRectF(_W - 38, 2, 36, 16)
            p.fillRect(band, QColor("#3b3358"))
            _write(p, band, tr("save.journalui.dlc"), 11, self.family, TEXT,
                   _CENTRE | _MID, 1)
        return not fits

    # -- the small map --------------------------------------------------

    def _map_box(self) -> QRectF:
        """Where the small map is; empty when all of the tree is seen."""
        w, h = self.places.width, self.places.height
        see = self._seen()
        if not self.nodes or see.width() >= w and see.height() >= h \
                or self.width() < 420 or self.height() < 260:
            return QRectF()
        s = min(min(_MAP, self.width() * .2) / w,
                min(_MAP * 1.5, self.height() * .55) / h)
        mw, mh = max(34.0, w * s + 10), max(24.0, h * s + 10)
        return QRectF(_MAP_GAP, self.height() - mh - _MAP_GAP, mw, mh)

    def _map_scale(self, box: QRectF) -> tuple[float, QPointF]:
        w, h = self.places.width, self.places.height
        s = min((box.width() - 10) / w, (box.height() - 10) / h)
        return s, box.center() - QPointF(w, h) * s / 2

    def _map_to(self, at: QPointF) -> None:
        box = self._map_box()
        if not box.isEmpty():
            s, corner = self._map_scale(box)
            self.middle = (at - corner) / s
            self._change()

    def _paint_map(self, p: QPainter) -> None:
        box = self._map_box()
        if box.isEmpty():
            return
        s, corner = self._map_scale(box)
        p.setPen(QPen(QColor("#4a4b50"), 1))
        p.setBrush(QColor("#18191c"))
        p.drawRoundedRect(box, 3, 3)
        for key, n in self.nodes.items():
            b = self.box(key)
            at = corner + b.topLeft() * s
            p.fillRect(QRectF(at.x(), at.y(), max(2.5, b.width() * s),
                              max(2.0, b.height() * s)),
                       QColor(PICKED if key == self.chosen
                              else _COLOURS[n.state]))
        see = self._seen()
        view = QRectF(corner + see.topLeft() * s, see.size() * s) \
            .intersected(box.adjusted(2, 2, -2, -2))
        p.setPen(QPen(QColor(TEXT), 1.4))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(view)
