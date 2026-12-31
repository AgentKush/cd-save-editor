"""A camp from above, to look at and to click on.

What it shows is a ``camp_plan.Plan`` and, for each spot, a :class:`Mark` that
says how it is there now. ``camp_view.PlanView`` decides what those are.
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (
    QAccessible,
    QAccessibleEvent,
    QColor,
    QFontMetricsF,
    QImage,
    QPainter,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import QWidget

from cdse.engine.camp_plan import SPOTS, TRAINING, Layer, Plan, around
from cdse.gui.pages.skill_tree_view import game_font

__all__ = ["CampCanvas", "Mark"]

#: how a spot is there: as it is, with the changes, not but it can be, not at all
THERE, NEW, CAN, NOT = "there", "new", "can", "not"

_LAND = QColor(17, 21, 14)
_INK = {THERE: QColor("#d9d2c3"), NEW: QColor("#ff9e4a"),
        CAN: QColor("#f2c980"), NOT: QColor("#98938a")}
#: the most pixels for a metre
_NEAREST = 14


@dataclass(frozen=True)
class Mark:
    """How a spot is shown."""

    name: str
    how: str = THERE
    #: which of its pictures are solid; the first is shown weakly otherwise
    shown: tuple[int, ...] = (0,)


def _pixmap(layer: Layer | None) -> tuple[QPixmap, QRectF] | None:
    """A picture, and where it is with the north on top."""
    if layer is None:
        return None
    w, s, e, n = layer.box
    im = QImage(layer.rgba, layer.width, layer.height, 4 * layer.width,
                QImage.Format.Format_RGBA8888)
    return QPixmap.fromImage(im), QRectF(w, -n, e - w, n - s)


class CampCanvas(QWidget):
    """The plan. The wheel zooms, dragging moves, a click or the arrow keys
    choose a spot."""

    chosen = Signal(str)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMinimumSize(280, 200)
        self.family = ""
        self.plan: Plan | None = None
        self.marks: Mapping[str, Mark] = {}
        self.picked = ""
        self._over = ""
        self._ground: tuple[QPixmap, QRectF] | None = None
        self._pictures: dict[str, list[tuple[QPixmap, QRectF] | None]] = {}
        self._middle = QPointF()
        self._scale = 0.0                   # 0: all of it is shown
        self._first = True                  # and not moved since
        self._pressed: QPointF | None = None
        self._dragged = False

    # -- what it shows --------------------------------------------------

    def show_plan(self, plan: Plan) -> None:
        if plan is self.plan:
            return
        self.plan = plan
        self._ground = _pixmap(plan.ground)
        self._pictures = {name: [_pixmap(x) for x in of]
                          for name, of in plan.layers.items()}
        self._over = ""
        self._first = True
        self._begin()

    def _begin(self) -> None:
        """Show all of it, but not a training ground that is far off."""
        w, s, e, n = around(self.plan.name, TRAINING)
        near = QRectF(w, -n, e - w, n - s).adjusted(-12, -14, 12, 14)
        close = min(self.width() / near.width(), self.height() / near.height())
        far = close > 1.4 * self._fits()
        self._scale = close if far else 0.0
        self._middle = (near if far else self._all()).center()
        self._keep_in()
        self.update()

    def show_marks(self, marks: Mapping[str, Mark], picked: str) -> None:
        self.marks, self.picked = marks, picked
        self._say()
        self.update()

    def _say(self) -> None:
        mark = self.marks.get(self.picked)
        text = mark.name if mark else ""
        if text != self.accessibleDescription():
            self.setAccessibleDescription(text)
            QAccessible.updateAccessibility(QAccessibleEvent(
                self, QAccessible.Event.DescriptionChanged))

    # -- where things are -------------------------------------------------

    def _box(self, name: str) -> QRectF:
        w, s, e, n = SPOTS[self.plan.name][name].box
        return QRectF(w, -n, e - w, n - s)

    def _all(self) -> QRectF:
        w, s, e, n = self.plan.box
        return QRectF(w, -n, e - w, n - s).adjusted(-8, -8, 8, 14)

    def _fits(self) -> float:
        box = self._all()
        return max(.1, min(self.width() / box.width(),
                           self.height() / box.height()))

    @property
    def scale(self) -> float:
        """Pixels for a metre."""
        return max(self._scale, self._fits())

    def fit(self) -> None:
        """All of it at once."""
        self._first = False
        self._scale = 0.0
        if self.plan is not None:
            self._middle = self._all().center()
        self.update()

    def to_screen(self, at: QPointF) -> QPointF:
        return (at - self._middle) * self.scale + QPointF(
            self.width() / 2, self.height() / 2)

    def to_land(self, at: QPointF) -> QPointF:
        return (at - QPointF(self.width() / 2, self.height() / 2)) \
            / self.scale + self._middle

    def _on_screen(self, box: QRectF) -> QRectF:
        return QRectF(self.to_screen(box.topLeft()),
                      self.to_screen(box.bottomRight()))

    def _keep_in(self) -> None:
        box, k = self._all(), self.scale
        for size, first, last, get, put in (
                (self.width(), box.left(), box.right(),
                 self._middle.x, self._middle.setX),
                (self.height(), box.top(), box.bottom(),
                 self._middle.y, self._middle.setY)):
            half = size / 2 / k
            put((first + last) / 2 if first + half >= last - half else
                max(first + half, min(last - half, get())))

    def zoom_by(self, factor: float, at: QPointF | None = None) -> None:
        if self.plan is None:
            return
        self._first = False
        at = at or QPointF(self.width() / 2, self.height() / 2)
        there = self.to_land(at)
        new = min(_NEAREST, self.scale * factor)
        self._scale = 0.0 if new <= self._fits() else new
        self._middle += there - self.to_land(at)
        self._keep_in()
        self.update()

    def spot_at(self, at: QPointF) -> str:
        """The smallest spot there, or ""."""
        if self.plan is None:
            return ""
        for name, where in reversed(self._labels()):
            if where.contains(at):
                return name
        on = self.to_land(at)
        found = [(b.width() * b.height(), name) for name in self.marks
                 if (b := self._box(name)).contains(on)]
        return min(found)[1] if found else ""

    def pick(self, name: str) -> None:
        if name and name != self.picked:
            self.chosen.emit(name)

    # -- what the player does -----------------------------------------------

    def wheelEvent(self, event) -> None:
        self.zoom_by(1.0015 ** event.angleDelta().y(), event.position())
        event.accept()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._pressed, self._dragged = event.position(), False

    def mouseMoveEvent(self, event) -> None:
        at = event.position()
        if self._pressed is not None:
            by = at - self._pressed
            if self._dragged or by.manhattanLength() > 5:
                self._dragged, self._first = True, False
                self._middle -= by / self.scale
                self._pressed = at
                self._keep_in()
                self.update()
            return
        over = self.spot_at(at)
        self.setCursor(Qt.CursorShape.PointingHandCursor if over
                       else Qt.CursorShape.ArrowCursor)
        if over != self._over:
            self._over = over
            self.update()

    def mouseReleaseEvent(self, event) -> None:
        if event.button() != Qt.MouseButton.LeftButton:
            return
        clicked = self._pressed is not None and not self._dragged
        self._pressed = None
        if clicked:
            self.pick(self.spot_at(event.position()))

    def leaveEvent(self, _event) -> None:
        self._over = ""
        self.update()

    def keyPressEvent(self, event) -> None:
        key, names = event.key(), list(self.marks)
        by = {Qt.Key.Key_Right: 1, Qt.Key.Key_Down: 1,
              Qt.Key.Key_Left: -1, Qt.Key.Key_Up: -1}.get(key)
        if by and names:
            i = names.index(self.picked) if self.picked in names else -by
            self.pick(names[(i + by) % len(names)])
        elif key in (Qt.Key.Key_Plus, Qt.Key.Key_Equal):
            self.zoom_by(1.25)
        elif key == Qt.Key.Key_Minus:
            self.zoom_by(.8)
        elif key == Qt.Key.Key_0:
            self.fit()
        else:
            super().keyPressEvent(event)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if self.plan is None:
            return
        if self._first:
            self._begin()
        else:
            self._keep_in()

    def focusInEvent(self, event) -> None:
        super().focusInEvent(event)
        self.update()

    def focusOutEvent(self, event) -> None:
        super().focusOutEvent(event)
        self.update()

    # -- drawing --------------------------------------------------------------

    def _labels(self) -> list[tuple[str, QRectF]]:
        """Where the names are: beside their spots, and not over each
        other."""
        size = QFontMetricsF(game_font(self.family, 13))
        whole = QRectF(self.rect()).adjusted(4, 4, -4, -4)
        out: list[tuple[str, QRectF]] = []
        boxes = {n: self._on_screen(self._box(n)) for n in self.marks}

        def covers(where: QRectF, name: str) -> float:
            """How much it hides of the others."""
            hidden = (where & b for n, b in boxes.items() if n != name)
            return sum(h.width() * h.height() for h in hidden
                       if h.isValid())
        # the big one gets what is left
        for name in sorted(self.marks, key=lambda n: self._box(n).width()
                           * self._box(n).height()):
            box = boxes[name]
            if not box.intersects(whole):
                continue
            w = size.horizontalAdvance(self.marks[name].name) + 18
            h = size.height() + 6
            mid = box.center()
            places = [QRectF(x, y, w, h) for x, y in (
                (mid.x() - w / 2, box.bottom() + 3),
                (mid.x() - w / 2, box.top() - h - 3),
                (box.right() + 4, mid.y() - h / 2),
                (box.left() - w - 4, mid.y() - h / 2),
                (mid.x() - w / 2, mid.y() - h / 2),
                (box.left() - w - 4, box.bottom() - h),
                (box.right() + 4, box.bottom() - h),
                (box.left() - w - 4, box.top()),
                (box.right() + 4, box.top()),
                (box.left(), box.bottom() + 3),
                (box.right() - w, box.bottom() + 3),
                (box.left(), box.top() - h - 3),
                (box.right() - w, box.top() - h - 3))]
            free = [p for p in places if whole.contains(p) and not any(
                p.intersects(o) for _n, o in out)]
            if free:
                out.append((name, min(free, key=lambda p, n=name: round(
                    covers(p, n)))))
        return out

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.fillRect(self.rect(), _LAND)
        if self.plan is None:
            return
        p.setRenderHints(QPainter.RenderHint.Antialiasing
                         | QPainter.RenderHint.SmoothPixmapTransform)
        if self._ground is not None:
            pic, box = self._ground
            p.drawPixmap(self._on_screen(box), pic, QRectF(pic.rect()))
        for name, mark in self.marks.items():
            self._paint_spot(p, name, mark)
        for name in dict.fromkeys((self._over, self.picked)):
            if name in self.marks:
                self._frame(p, name, name == self.picked)
        p.setFont(game_font(self.family, 13))
        for name, where in self._labels():
            mark, on = self.marks[name], name in (self.picked, self._over)
            p.setPen(QPen(_INK[mark.how], 1) if on else Qt.PenStyle.NoPen)
            p.setBrush(QColor(12, 13, 12, 235 if on else 190))
            p.drawRoundedRect(where, 3, 3)
            p.setPen(_INK[mark.how])
            p.drawText(where, Qt.AlignmentFlag.AlignCenter, mark.name)
        if self.hasFocus():
            p.setPen(QPen(QColor(242, 201, 128, 150), 1))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(QRectF(self.rect()).adjusted(.5, .5, -.5, -.5))

    def _paint_spot(self, p: QPainter, name: str, mark: Mark) -> None:
        pictures = self._pictures.get(name, [])
        solid = [i for i in mark.shown if i < len(pictures) and pictures[i]]
        if 0 not in solid and pictures and pictures[0]:
            p.setOpacity(.4 if mark.how == CAN else .28)
            pic, box = pictures[0]
            p.drawPixmap(self._on_screen(box), pic, QRectF(pic.rect()))
            p.setOpacity(1)
        for i in solid:
            pic, box = pictures[i]
            p.drawPixmap(self._on_screen(box), pic, QRectF(pic.rect()))
        if mark.how in (CAN, NEW) or not any(pictures):
            pen = QPen(_INK[mark.how], 1.2)
            if mark.how != NEW:
                pen.setStyle(Qt.PenStyle.DashLine)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(self._on_screen(self._box(name)))

    def _frame(self, p: QPainter, name: str, picked: bool) -> None:
        box = self._on_screen(self._box(name)).adjusted(-3, -3, 3, 3)
        p.setBrush(QColor(242, 201, 128, 22 if picked else 12))
        p.setPen(QPen(QColor(242, 201, 128, 255 if picked else 130),
                      2 if picked else 1))
        p.drawRect(box)
