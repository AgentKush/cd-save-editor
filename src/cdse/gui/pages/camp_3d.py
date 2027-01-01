"""A camp as it stands in the game, to look at, to turn and to click on.

It shows a ``camp_scene.Scene``, drawn by ``camp_gl``, and takes the same
marks as the flat ``camp_canvas.CampCanvas``, which is there for computers
that can't do this.
"""
from __future__ import annotations

import math
import time
from collections.abc import Iterator, Mapping

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (
    QAccessible,
    QAccessibleEvent,
    QColor,
    QFontMetricsF,
    QImage,
    QMatrix4x4,
    QPainter,
    QPen,
    QVector3D,
)
from PySide6.QtWidgets import QWidget

from cdse.engine.camp_plan import CAMP, TRAINING
from cdse.engine.camp_scene import Scene
from cdse.gui.pages import camp_gl
from cdse.gui.pages.camp_canvas import _INK, _LAND, CAN, NEW, NOT, Mark
from cdse.gui.pages.camp_gl import Look, Painter3D
from cdse.gui.pages.skill_tree_view import game_font

__all__ = ["Camp3D"]

_GOLD = .95, .79, .50
_PLOT = {CAN: (*_GOLD, .85), NEW: (1., .62, .29, .9), NOT: (.7, .68, .64, .6)}
#: how steep it is seen, in degrees, and from how far, in metres
_STEEP, _FAR = (12., 88.), (9., 260.)
_WIDE = 38.
#: the milliseconds a step of the loading may take, and a picture before the
#: next ones are coarser while the view moves
_STEP, _SLOW = 12, 55


class Camp3D(QWidget):
    """The camp. Dragging moves it, dragging with the right button turns it,
    the wheel zooms, a click or the arrow keys choose a spot."""

    chosen = Signal(str)
    #: the graphics card doesn't go on
    failed = Signal()

    def __init__(self, painter: Painter3D, parent: QWidget | None = None):
        super().__init__(parent)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.PreventContextMenu)
        self.setMinimumSize(280, 200)
        self.family = ""
        self.says = ""                      # while there is nothing to see
        self.marks: Mapping[str, Mark] = {}
        self.picked = ""
        self._painter = painter
        self.scene: Scene | None = None
        self._loads: Iterator[float] | None = None
        self._picture = QImage()
        self._stale = True
        self._ratio = 0.0                   # of the screen it is drawn for
        self._over = ""
        self.yaw, self.steep, self.far = 30., 40., 90.
        self.at = QVector3D()
        self._pressed: QPointF | None = None
        self._turns = self._dragged = False
        self._took = 0.0
        self._timer = QTimer(self)
        self._timer.setInterval(0)
        self._timer.timeout.connect(self._load_on)
        #: draws it finely once the view stands still
        self._rest = QTimer(self)
        self._rest.setSingleShot(True)
        self._rest.setInterval(160)
        self._rest.timeout.connect(self._again)

    @classmethod
    def make(cls, parent: QWidget | None = None) -> Camp3D | None:
        """One, or None on a computer that can't show it."""
        painter = camp_gl.start()
        return None if painter is None else cls(painter, parent)

    # -- what it shows ----------------------------------------------------

    @property
    def ready(self) -> bool:
        return self.scene is not None and self._loads is None

    def wait(self, text: str) -> None:
        """Show nothing but this for now."""
        self._timer.stop()
        self._loads = self.scene = None
        self._painter.clear()
        self.says = text
        self.update()

    def show_scene(self, scene: Scene) -> None:
        self.wait(self.says)
        self.scene = scene
        self._over = ""
        self.fit()
        self._loads = self._painter.load(scene)
        self._timer.start()

    def _load_on(self) -> None:
        end = time.monotonic() + _STEP / 1000
        if not self._painter.begin():
            self._timer.stop()
            self.failed.emit()
            return
        try:
            while time.monotonic() < end:
                if next(self._loads, None) is None:
                    self._loads = None
                    self._timer.stop()
                    self.scene = self._painter.scene
                    self._again()
                    return
        except Exception:  # noqa: BLE001 - what its driver doesn't do
            self._timer.stop()
            self.failed.emit()
        finally:
            self._painter.end()

    def show_marks(self, marks: Mapping[str, Mark], picked: str) -> None:
        if picked != self.picked and self.ready:
            self.picked = picked
            self._come_to(picked)
        self.marks, self.picked = marks, picked
        self._say()
        self._again()

    def _say(self) -> None:
        mark = self.marks.get(self.picked)
        text = mark.name if mark else ""
        if text != self.accessibleDescription():
            self.setAccessibleDescription(text)
            QAccessible.updateAccessibility(QAccessibleEvent(
                self, QAccessible.Event.DescriptionChanged))

    def _again(self) -> None:
        self._stale = True
        self.update()

    # -- where it is seen from ----------------------------------------------

    def fit(self) -> None:
        """All of it, but not a training ground that is far off."""
        if self.scene is None:
            return
        pts = [c for n, b in self.scene.boxes.items() if n != TRAINING
               for c in b]
        xs, zs = [p[0] for p in pts], [p[2] for p in pts]
        self.yaw, self.steep = 30., 42.
        wide = max(max(xs) - min(xs), 1.35 * (max(zs) - min(zs)))
        room = max(.6, min(1.6, self.width() / max(1, self.height())))
        self.far = self._near(_FAR, 24 + 1.3 * wide / room)
        self._go((min(xs) + max(xs)) / 2, (min(zs) + max(zs)) / 2)

    @staticmethod
    def _near(between: tuple[float, float], x: float) -> float:
        return max(between[0], min(between[1], x))

    def _go(self, x: float, z: float) -> None:
        """Look at that point of the land."""
        if self.scene is None:
            return
        pts = [c for b in self.scene.boxes.values() for c in b]
        x, z = (self._near((min(p[k] for p in pts) - 40,
                            max(p[k] for p in pts) + 40), v)
                for k, v in ((0, x), (2, z)))
        self.at = QVector3D(x, self._land(x, z) + 1, z)
        self._again()

    def _land(self, x: float, z: float) -> float:
        """How high it is there. Some spots are on rocks over the land."""
        land = self.scene.height
        return max([land(x, z), *(
            low[1] for low, high in self.scene.boxes.values()
            if low[0] <= x <= high[0] and low[2] <= z <= high[2]
            and low[1] > 1.5 + land((low[0] + high[0]) / 2,
                                    (low[2] + high[2]) / 2))])

    def eye(self) -> QVector3D:
        y, s = math.radians(self.yaw), math.radians(self.steep)
        out = self.at + QVector3D(math.sin(y) * math.cos(s), math.sin(s),
                                  math.cos(y) * math.cos(s)) * self.far
        if self.scene is not None:          # not in a hill
            out.setY(max(out.y(), self._land(out.x(), out.z()) + 2.5))
        return out

    def _view(self) -> QMatrix4x4:
        p, v = QMatrix4x4(), QMatrix4x4()
        p.perspective(_WIDE, self.width() / max(1, self.height()),
                      max(.5, self.far / 60), 1100)
        v.lookAt(self.eye(), self.at, QVector3D(0, 1, 0))
        return p * v

    def to_screen(self, p: QVector3D) -> QPointF | None:
        """Where that is on the widget, or None behind the eye."""
        v = self._view().map(_four(p))
        if v.w() <= 0:
            return None
        return QPointF((v.x() / v.w() + 1) / 2 * self.width(),
                       (1 - v.y() / v.w()) / 2 * self.height())

    def _ray(self, at: QPointF) -> tuple[QVector3D, QVector3D]:
        back, _ok = self._view().inverted()
        x = at.x() / max(1, self.width()) * 2 - 1
        y = 1 - at.y() / max(1, self.height()) * 2
        a, b = (back.map(QVector3D(x, y, z)) for z in (-1, .9))
        return a, (b - a).normalized()

    def _on_land(self, at: QPointF) -> QVector3D | None:
        """The point of the land under there."""
        a, d = self._ray(at)
        t, step = 0.0, max(.5, self.far / 120)
        while t < 900:
            p = a + d * t
            if p.y() <= self._land(p.x(), p.z()):
                return p
            t += step
        return None

    def zoom_by(self, factor: float, at: QPointF | None = None) -> None:
        if self.scene is None:
            return
        before = self._on_land(at) if at is not None else None
        self.far = self._near(_FAR, self.far / factor)
        after = self._on_land(at) if before is not None else None
        move = before - after if after is not None else QVector3D()
        self._go(self.at.x() + move.x(), self.at.z() + move.z())

    def turn(self, right: float, up: float) -> None:
        self.yaw = (self.yaw + right) % 360
        self.steep = self._near(_STEEP, self.steep + up)
        self._again()

    def move_by(self, right: float, down: float) -> None:
        """Along the land, in metres as it is seen."""
        y = math.radians(self.yaw)
        self._go(self.at.x() + right * math.cos(y) + down * math.sin(y),
                 self.at.z() - right * math.sin(y) + down * math.cos(y))

    def _come_to(self, name: str) -> None:
        """Move so that it is seen."""
        if name not in self.scene.boxes:
            return
        mid = self._middle(name)
        at = self.to_screen(mid)
        room = self.rect().toRectF().adjusted(40, 30, -40, -30)
        if at is None or not room.contains(at):
            self._go(mid.x(), mid.z())

    # -- the spots ------------------------------------------------------------

    def _middle(self, name: str) -> QVector3D:
        a, b = self.scene.boxes[name]
        return QVector3D(*((i + j) / 2 for i, j in zip(a, b, strict=True)))

    def spot_at(self, at: QPointF) -> str:
        """The smallest spot there, or ""."""
        if not self.ready:
            return ""
        for name, where in reversed(self._labels()):
            if where.contains(at):
                return name
        start, way = self._ray(at)
        land = self._on_land(at)
        end = (land - start).length() + 1 if land is not None else 1e9
        found = []
        for name in self.marks:
            if name not in self.scene.boxes:
                continue
            low, high = self.scene.boxes[name]
            t = _meets(start, way, low, high)
            if t is not None and t <= end:
                found.append(((high[0] - low[0]) * (high[2] - low[2]), name))
        return min(found)[1] if found else ""

    def pick(self, name: str) -> None:
        if name and name != self.picked:
            self.chosen.emit(name)

    def _looks(self) -> dict[tuple[str, int], Look]:
        out = {}
        for name, mark in self.marks.items():
            on = .07 * (name == self.picked) + .05 * (name == self._over)
            # all of the camp is too much to colour
            on = 0 if name == CAMP else on
            for i in mark.shown:
                out[name, i] = Look(1., (1., .62, .29, .13 + on)
                                    if mark.how == NEW else (*_GOLD, on))
            if 0 not in mark.shown:
                out[name, 0] = Look(.5, (*_GOLD, .38 + on)) \
                    if mark.how == CAN else Look(
                        .26 if not mark.shown else .34, (.8, .8, .8, .25))
        return out

    def _plots(self) -> list[tuple[tuple, tuple, float]]:
        out = []
        for name, mark in self.marks.items():
            if name not in self.scene.boxes:
                continue
            on = name in (self.picked, self._over)
            if not on and mark.how not in (CAN, NEW):
                continue
            a, b = self.scene.boxes[name]
            r, g, c, s = _PLOT.get(mark.how, (*_GOLD, .7))
            out.append(((a[0], a[2], b[0], b[2]),
                        (r, g, c, s if on else .6 * s), a[1] - 3))
        return out

    # -- what the player does ---------------------------------------------------

    def wheelEvent(self, event) -> None:
        self._moving()
        self.zoom_by(1.0015 ** event.angleDelta().y(), event.position())
        event.accept()

    def mousePressEvent(self, event) -> None:
        if self._pressed is not None or self.scene is None:
            return
        b = event.button()
        if b in (Qt.MouseButton.LeftButton, Qt.MouseButton.RightButton,
                 Qt.MouseButton.MiddleButton):
            self._turns = b != Qt.MouseButton.LeftButton or bool(
                event.modifiers() & (Qt.KeyboardModifier.ControlModifier
                                     | Qt.KeyboardModifier.ShiftModifier))
            self._pressed, self._dragged = event.position(), False

    def mouseMoveEvent(self, event) -> None:
        at = event.position()
        if self._pressed is not None:
            by = at - self._pressed
            if self._dragged or by.manhattanLength() > 5:
                self._dragged = True
                self._pressed = at
                self._moving()
                if self._turns:
                    self.turn(-.35 * by.x(), .3 * by.y())
                else:
                    k = 2 * self.far * math.tan(math.radians(_WIDE / 2)) \
                        / max(1, self.height())
                    self.move_by(-by.x() * k, -by.y() * k / max(
                        .35, math.sin(math.radians(self.steep))))
            return
        over = self.spot_at(at)
        self.setCursor(Qt.CursorShape.PointingHandCursor if over
                       else Qt.CursorShape.ArrowCursor)
        if over != self._over:
            self._over = over
            self._again()

    def mouseReleaseEvent(self, event) -> None:
        if self._pressed is None:
            return
        clicked = not self._dragged and not self._turns
        self._pressed = None
        if clicked and event.button() == Qt.MouseButton.LeftButton:
            self.pick(self.spot_at(event.position()))

    def leaveEvent(self, _event) -> None:
        if self._over:
            self._over = ""
            self._again()

    def _moving(self) -> None:
        self._rest.start()

    def keyPressEvent(self, event) -> None:
        K, key, names = Qt.Key, event.key(), list(self.marks)
        by = {K.Key_Right: 1, K.Key_Down: 1, K.Key_Left: -1,
              K.Key_Up: -1}.get(key)
        step = self.far / 12
        if by and names:
            i = names.index(self.picked) if self.picked in names else -by
            self.pick(names[(i + by) % len(names)])
        elif key in (K.Key_Plus, K.Key_Equal):
            self.zoom_by(1.25)
        elif key == K.Key_Minus:
            self.zoom_by(.8)
        elif key == K.Key_0:
            self.fit()
        elif key in (K.Key_Q, K.Key_E):
            self._moving()
            self.turn(9 if key == K.Key_Q else -9, 0)
        elif key in (K.Key_PageUp, K.Key_PageDown):
            self._moving()
            self.turn(0, 6 if key == K.Key_PageUp else -6)
        elif key in (K.Key_W, K.Key_A, K.Key_S, K.Key_D):
            self._moving()
            self.move_by(step * ((key == K.Key_D) - (key == K.Key_A)),
                         step * ((key == K.Key_S) - (key == K.Key_W)))
        else:
            super().keyPressEvent(event)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._again()

    def focusInEvent(self, event) -> None:
        super().focusInEvent(event)
        self.update()

    def focusOutEvent(self, event) -> None:
        super().focusOutEvent(event)
        self.update()

    # -- drawing ----------------------------------------------------------------

    def _labels(self) -> list[tuple[str, QRectF]]:
        """Where the names are: over their spots, and not over each other."""
        size = QFontMetricsF(game_font(self.family, 13))
        whole = QRectF(self.rect()).adjusted(4, 4, -4, -4)
        out: list[tuple[str, QRectF]] = []
        for name, mark in self.marks.items():
            if name not in self.scene.boxes:
                continue
            a, b = self.scene.boxes[name]
            top = self.to_screen(QVector3D(
                (a[0] + b[0]) / 2, b[1] + .6, (a[2] + b[2]) / 2))
            if top is None or not whole.contains(top):
                continue
            w = size.horizontalAdvance(mark.name) + 18
            h = size.height() + 6
            box = QRectF(top.x() - w / 2, top.y() - h, w, h)
            for dy in (0, -1, 1, -2, 2, -3, 3):
                there = box.translated(0, dy * (h + 3))
                if whole.contains(there) and not any(
                        there.intersects(o) for _n, o in out):
                    out.append((name, there))
                    break
        return out

    def _draw(self) -> None:
        """A new picture of it."""
        k = self._ratio = self.devicePixelRatioF()
        quick = self._rest.isActive() and self._took > _SLOW / 1000
        if quick:
            k *= .5
        size = QSize(max(1, round(self.width() * k)),
                     max(1, round(self.height() * k)))
        start = time.monotonic()
        self._picture = self._painter.paint(
            size, self._view(), self.eye(), self.at, max(150., 2 * self.far),
            self._looks(), self._plots(), not quick)
        if not quick:
            self._took = time.monotonic() - start
        self._stale = False

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.fillRect(self.rect(), _LAND)
        p.setRenderHints(QPainter.RenderHint.Antialiasing
                         | QPainter.RenderHint.SmoothPixmapTransform)
        if not self.ready:
            p.setPen(_INK[CAN])
            p.setFont(game_font(self.family, 17))
            p.drawText(QRectF(self.rect()).adjusted(20, 20, -20, -20),
                       Qt.AlignmentFlag.AlignCenter
                       | Qt.TextFlag.TextWordWrap, self.says)
            return
        if self._stale or self._ratio != self.devicePixelRatioF():
            self._draw()
            if self._picture.isNull():
                QTimer.singleShot(0, self.failed.emit)
                return
        p.drawImage(QRectF(self.rect()), self._picture,
                    QRectF(self._picture.rect()))
        p.setFont(game_font(self.family, 13))
        for name, where in self._labels():
            mark, on = self.marks[name], name in (self.picked, self._over)
            p.setPen(QPen(_INK[mark.how], 1) if on else Qt.PenStyle.NoPen)
            p.setBrush(QColor(12, 13, 12, 235 if on else 180))
            p.drawRoundedRect(where, 3, 3)
            p.setPen(_INK[mark.how])
            p.drawText(where, Qt.AlignmentFlag.AlignCenter, mark.name)
        if self.hasFocus():
            p.setPen(QPen(QColor(242, 201, 128, 150), 1))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(QRectF(self.rect()).adjusted(.5, .5, -.5, -.5))


def _four(p: QVector3D):
    out = p.toVector4D()
    out.setW(1)
    return out


def _meets(start: QVector3D, way: QVector3D, low, high) -> float | None:
    """How far it is along a line to a box, or None when it misses it."""
    near, far = 0.0, math.inf
    for k in range(3):
        s, w = (getattr(v, "xyz"[k])() for v in (start, way))
        if abs(w) < 1e-9:
            if not low[k] <= s <= high[k]:
                return None
            continue
        a, b = sorted(((low[k] - s) / w, (high[k] - s) / w))
        near, far = max(near, a), min(far, b)
    return near if near <= far else None
