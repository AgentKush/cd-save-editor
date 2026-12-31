"""What a character wears, as the game's inventory shows it: round and
square slots around a faint drawing. Its other side has what all of it gives
in numbers (``stats_view``).

What sits in a slot that the game's screen has no place for is listed under
the drawing with its name.
"""
from __future__ import annotations

from dataclasses import replace

from PySide6.QtCore import QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (
    QAbstractButton,
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QStyle,
    QVBoxLayout,
    QWidget,
)
from qfluentwidgets import SmoothScrollArea, isDarkTheme

from cdse.engine import save_gear as G
from cdse.engine import save_look as K
from cdse.engine.game_data import Catalog
from cdse.engine.save_editor import OpenSave, SavedItem
from cdse.gui import look
from cdse.gui.look import parts
from cdse.gui.pages import slot_art as A
from cdse.gui.pages.stats_view import StatsView
from cdse.gui.pages.widgets import (
    LIST_PIC,
    Pictures,
    button,
    colours,
    font,
    label,
)
from cdse.i18n import tr

#: how small and how big the drawing gets, against the game's
_LEAST, _MOST = .6, 1.15
#: above and beside it, and a line of the list under it
_EDGE, _ROW = 6, 46
_PAPER = "#17181a"


class _Slot(QAbstractButton):
    """A slot in the drawing, or a line under it."""

    def __init__(self, view: _Ring, place: K.Place, name: str,
                 item: SavedItem | None, shown: K.Shown | None,
                 listed: bool = False, other: bool = False):
        super().__init__(view)
        #: this only is the other hand that the item needs
        self.other = other
        self._view, self.place, self.listed = view, place, listed
        self.item, self.shown, self.name = item, shown, name
        self.found = True
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        said = tr("save.page.slot_empty", slot=name) if item is None else \
            tr("save.page.slot_other_hand" if other
               else "save.page.slot_holds", slot=name, item=item.title)
        if item is not None and item.refine:
            said = "\n".join((said, tr("save.page.line_refine",
                                       level=item.refine)))
        self.setToolTip(said)
        self.setAccessibleName(said.replace("\n", ", "))

    def set_found(self, found: bool) -> None:
        if found != self.found:
            self.found = found
            self.update()

    def focusInEvent(self, e) -> None:
        super().focusInEvent(e)
        self._view.stop_at(self)

    def keyPressEvent(self, e) -> None:
        """An arrow key also clicks the slot it gets to: that only looks at
        what is in it. Enter does what the space bar does."""
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            if not e.isAutoRepeat():
                self.click()
            return
        self._view.walking = True
        try:
            super().keyPressEvent(e)
        finally:
            self._view.walking = False

    def hitButton(self, pos) -> bool:
        if self.listed or not self.place.round:
            return super().hitButton(pos)
        at = QRectF(self.rect()).center() - pos
        return at.x() ** 2 + at.y() ** 2 <= (self.width() / 2) ** 2

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not self.found:
            p.setOpacity(.25)
        r = QRectF(self.rect())
        if self.listed:
            side = r.height() - 4
            r = QRectF(QStyle.visualRect(
                self.layoutDirection(), self.rect(),
                QRect(2, 2, round(side), round(side))))
            c = colours()
            p.setFont(font(12))
            lines = ((self.name, side / 4 + 2, c["dim"]),) \
                if self.item is None else (
                (self.item.title, 2, c["text"]),
                (self.name, side / 2 + 2, c["dim"]))
            for text, y, colour in lines:
                p.setPen(QColor(colour))
                p.drawText(QStyle.visualRect(
                    self.layoutDirection(), self.rect(),
                    QRect(round(side) + 12, round(y),
                          self.width() - round(side) - 14,
                          round(side / 2))),
                    Qt.AlignmentFlag.AlignVCenter
                    | Qt.AlignmentFlag.AlignLeading,
                    p.fontMetrics().elidedText(
                        text, Qt.TextElideMode.ElideRight,
                        self.width() - round(side) - 14))
        v = self._view
        if self.other:
            v.art.other_hand(p, r, self.place, self.shown, v.pictures,
                             self.item.key)
        else:
            v.art.worn(p, r, self.place, self.shown, v.pictures,
                       self.item.key if self.item is not None else None)
        round_ = self.place.round and not self.listed
        if self.isChecked():
            A.frame(p, r, round_)
        elif self.underMouse():
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(255, 255, 255, 18))
            if round_:
                p.drawEllipse(r)
            else:
                p.drawRect(r)
        if A.shows_focus(self):
            A.dotted(p, QRectF(self.rect()).adjusted(1, 1, -1, -1))
        p.end()


class _Ring(QWidget):
    """The drawing with its slots."""

    def __init__(self, art: A.SlotArt, pictures: Pictures):
        super().__init__()
        self.art, self.pictures = art, pictures
        self.slots: list[_Slot] = []
        #: a key is being pressed, which can move to another slot
        self.walking = False
        self._one = QButtonGroup(self)
        self._scale = 1.
        self._field = QRectF()
        self.more = label(tr("save.page.worn_elsewhere"), "dim", 12,
                          wrap=True, parent=self)
        art.arrived.connect(self._again)
        pictures.arrived.connect(self._arrived)

    def _arrived(self, _item: int, size: int) -> None:
        if size == LIST_PIC:
            self._again()

    def _again(self) -> None:
        self.update()
        for s in self.slots:
            s.update()

    def put(self, slots: list[_Slot]) -> None:
        for s in self.slots:
            self._one.removeButton(s)
            s.hide()
            s.deleteLater()
        self.slots = slots
        for s in slots:
            self._one.addButton(s)
            s.show()
        if slots:
            self.stop_at(slots[0])
        self.more.setVisible(any(s.listed for s in slots))

    def stop_at(self, one: _Slot) -> None:
        """Tab gets to ``one``, and the arrow keys to the others."""
        for s in self.slots:
            s.setFocusPolicy(Qt.FocusPolicy.StrongFocus if s is one
                             else Qt.FocusPolicy.ClickFocus)

    def check(self, one: _Slot | None) -> None:
        self._one.setExclusive(False)
        for s in self.slots:
            s.setChecked(s is one or one is not None and s.item is not None
                         and s.item is one.item)
        self._one.setExclusive(True)
        if one is not None:
            self.stop_at(one)

    def _below(self, width: int) -> int:
        """How high the list under the drawing is."""
        n = sum(s.listed for s in self.slots)
        return n * _ROW + self.more.heightForWidth(width) + 14 if n else 0

    def fit(self, width: int, height: int) -> None:
        """Draw it as big as it gets in this room."""
        wide, high = K.FIELD
        # the last slot ends before the field does
        high = max(p.y + p.side for p in K.PLACES)
        below = self._below(width)
        self._scale = k = max(_LEAST, min(
            _MOST, (width - 2 * _EDGE) / wide,
            (height - below - 2 * _EDGE) / high))
        self._field = QRectF((width - wide * k) / 2, _EDGE, wide * k,
                             high * k)
        self.setFixedHeight(max(height, round(
            high * k + 2 * _EDGE + below)))
        y = round(self._field.bottom()) + 10
        if below:
            tall = self.more.heightForWidth(width)
            self.more.setGeometry(0, y, width, tall)
            y += tall + 4
        for s in self.slots:
            if s.listed:
                s.setGeometry(0, y, width, _ROW)
                y += _ROW
            else:                           # the same in every language
                s.setGeometry(QRectF(
                    self._field.x() + s.place.x * k,
                    self._field.y() + s.place.y * k,
                    s.place.side * k, s.place.side * k).toRect())
        self.update()

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if not isDarkTheme():               # it is dark in the game
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(_PAPER))
            p.drawRoundedRect(self._field.adjusted(
                -_EDGE, -_EDGE, _EDGE, _EDGE), look.corner(6), look.corner(6))
        k = self._scale
        x = self._field.center().x()
        y = self._field.y() + 194 * k
        side = 400 * k
        p.setClipRect(self._field.adjusted(-_EDGE, -_EDGE, _EDGE, _EDGE))
        self.art.sprite(p, A.RING, QRectF(x - side / 2, y - 215 * k,
                                          side, side), A.TEXT,
                        min(1., 1.6 * A.seen_opacity(.2)))
        p.end()


class WornView(QWidget):
    """The worn gear with its title."""

    #: the card of what is worn there, ``K.AMMO`` for the arrows, or None for
    #: an empty slot
    chosen = Signal(object)
    #: the card of the arrows, which lie in the bag: go there
    ammo = Signal(str)
    #: the stats are to be shown, and the game's numbers aren't read yet
    unread = Signal()
    #: choose a set of gear to put on
    builds = Signal()
    #: another character is looked at
    turned = Signal()

    def __init__(self, art: A.SlotArt, pictures: Pictures,
                 parent: QWidget | None = None):
        super().__init__(parent)
        col = QVBoxLayout(self)
        col.setContentsMargins(0, 8, 0, 6)
        col.setSpacing(4)
        self.title = label("", "label", 14, bold=True, wrap=True)
        parts.headline(self.title)
        col.addWidget(self.title)
        #: whose gear it is, and a button for each of them
        self.who = G.KLIFF
        self._people = QWidget()
        row = QHBoxLayout(self._people)
        row.setContentsMargins(0, 2, 0, 0)
        row.setSpacing(6)
        one = QButtonGroup(self)
        self.people: dict[int, QPushButton] = {}
        for who, name in G.NAMES.items():
            b = self.people[who] = button(name, "tab", 28, 12)
            b.setCheckable(True)
            one.addButton(b)
            b.clicked.connect(lambda _c=False, w=who: self._turn(w))
            row.addWidget(b)
        row.addStretch(1)
        self.people[self.who].setChecked(True)
        self._people.hide()
        col.addWidget(self._people)
        self._top = QWidget()
        top = QHBoxLayout(self._top)
        top.setContentsMargins(0, 2, 0, 2)
        top.setSpacing(6)
        sides = QButtonGroup(self)
        self.gear_tab = button(tr("save.page.worn_tab"), "tab", 28, 12)
        self.stats_tab = button(tr("save.page.stats_tab"), "tab", 28, 12)
        for n, b in enumerate((self.gear_tab, self.stats_tab)):
            b.setCheckable(True)
            sides.addButton(b)
            b.clicked.connect(lambda _c=False, n=n: self.show_side(n))
            top.addWidget(b)
        top.addStretch(1)
        self.build = button(tr("save.page.builds"), "plain", 28, 12)
        self.build.clicked.connect(self.builds)
        top.addWidget(self.build)
        col.addWidget(self._top)
        self.ring = _Ring(art, pictures)
        self._area = _Area(self.ring)
        self.stats = StatsView(art)
        self._sides = QStackedWidget()
        self._sides.addWidget(self._area)
        self._sides.addWidget(self.stats)
        col.addWidget(self._sides, 1)
        self.show_side(0)
        self.found = label("", "dim", 12, wrap=True)
        self.found.hide()
        col.addWidget(self.found)
        self.setSizePolicy(QSizePolicy.Policy.Ignored,
                           QSizePolicy.Policy.Expanding)
        #: what is drawn now
        self._now: tuple = ()
        #: the empty slot that something is looked for, or None
        self._wanted: int | None = None

    def _turn(self, who: int) -> None:
        if who != self.who:
            self.turn_to(who)
            self.turned.emit()

    def turn_to(self, who: int) -> None:
        """Have the gear of this character here the next time."""
        self.who = who
        self.people[who].setChecked(True)

    def show_side(self, n: int) -> None:
        """The slots (0), or what they give in numbers (1)."""
        (self.stats_tab if n else self.gear_tab).setChecked(True)
        self._sides.setCurrentIndex(n)
        if n:
            self.stats.show_worn()
            if not self.stats.ready:
                self.unread.emit()

    @property
    def on_stats(self) -> bool:
        return self._sides.currentIndex() == 1

    def show_gear(self, doc: OpenSave, catalog: Catalog | None) -> bool:
        """What is worn in this save. The chosen one stays chosen. Whether
        it had to be drawn anew comes back."""
        self._top.setVisible(catalog is not None)
        self._people.setVisible(len(doc.wearers) > 1)
        for who, b in self.people.items():
            b.setVisible(who in doc.wearers)
        if self.who not in doc.wearers:
            self.turn_to(G.KLIFF)
        self.stats.of_save(doc, self.who)
        if self.stats.forget(catalog) and self.on_stats:
            self.show_side(0)
        if self.on_stats:
            self.stats.show_worn()
        kliff = self.who == G.KLIFF
        ammo = doc.ammo if kliff else None
        worn = doc.worn_by(self.who)
        now = (catalog, self.who, worn, ammo)
        if self._now and all(a is b or a == b for a, b in zip(
                now, self._now, strict=True)):
            return False
        self._now = now
        was = self.current()
        at: dict[int, SavedItem] = {}
        others = []
        places = [replace(p, slot=G.spot(self.who, p.slot))
                  if p.slot != K.AMMO else p
                  for p in K.PLACES if p.slot != K.AMMO or kliff]
        for it in worn:
            if it.worn_at in {p.slot for p in places} and \
                    it.worn_at not in at:
                at[it.worn_at] = it
            else:
                others.append(it)

        both = {s: it for it in at.values() for s in G.takes_too(
            catalog, it.key, it.worn_at)} if catalog is not None else {}
        name = self.name_of
        slots = []
        for place in places:
            it = ammo if place.slot == K.AMMO else at.get(place.slot)
            other = it is None and place.slot in both
            it = both[place.slot] if other else it
            shown = doc.shown(it) if it is not None else None
            slots.append(_Slot(self.ring, place, name(place.slot), it, shown,
                               other=other))
        for it in others:
            slots.append(_Slot(
                self.ring, K.Place(it.worn_at, 0, 0, False, ""),
                name(it.worn_at), it, doc.shown(it), listed=True))
        for s in slots:
            s.clicked.connect(lambda _c=False, s=s: self._clicked(s))
        self.ring.put(slots)
        self.select(was)
        self._area.fit()
        return True

    def name_of(self, slot: int) -> str:
        """What a slot is called."""
        n = G.slot_of(slot)
        return K.slot_name(self._now[0] if self._now else None, n) or (
            tr("save.page.slot_ammo") if n == K.AMMO else
            tr("save.page.slot_number", n=n))

    def _clicked(self, s: _Slot) -> None:
        if _number(s) == K.AMMO and not self.ring.walking:
            self.ammo.emit(s.item.id)
        else:
            self.chosen.emit(_number(s))

    def current(self) -> str | int | None:
        return next((_number(s) for s in self.ring.slots if s.isChecked()),
                    None)

    def said(self) -> str:
        """The chosen slot in words."""
        return next((s.accessibleName() for s in self.ring.slots
                     if s.isChecked()), "")

    def select(self, number: str | int | None) -> None:
        """Show this as chosen, or nothing but the slot that something is
        looked for."""
        self.ring.check(next(
            (s for s in self.ring.slots if _number(s) == number and (
                number is not None or s.place.slot == self._wanted)), None))

    def empty(self) -> int | None:
        """The slot that is chosen when nothing is in it."""
        return next((s.place.slot for s in self.ring.slots
                     if s.isChecked() and s.item is None), None)

    def look_for(self, slot: int | None) -> None:
        """Keep this empty slot marked while something is looked for it."""
        self._wanted = slot

    def first_found(self) -> str | int | None:
        """The first thing that is looked for, as ``chosen`` says it."""
        return next((n for s in self.ring.slots if s.found
                     and (n := _number(s)) is not None), None)

    def take_focus(self) -> None:
        """Put the keyboard on the chosen slot."""
        for s in self.ring.slots:
            if s.isChecked() and not s.other:
                s.setFocus()

    def show_found(self, numbers: set | None, text: str = "") -> None:
        """Only these are what is looked for; None: nothing is."""
        for s in self.ring.slots:
            s.set_found(numbers is None or _number(s) in numbers)
        self.found.setText(text)
        self.found.setVisible(bool(text))


def _number(s: _Slot) -> str | int | None:
    """The card of what it has, ``K.AMMO`` for the arrows."""
    if s.place.slot == K.AMMO:
        return K.AMMO if s.item is not None else None
    return s.item.id if s.item is not None and s.item.worn else None


class _Area(SmoothScrollArea):
    """The drawing as big as the room allows; what is too much for a low
    window can be scrolled to."""

    def __init__(self, ring: _Ring):
        super().__init__()
        self._ring = ring
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setWidget(ring)
        self.enableTransparentBackground()
        ring.setObjectName("wornRing")
        ring.setStyleSheet("#wornRing { background: transparent; }")

    def fit(self) -> None:
        self._ring.fit(self.viewport().width(), self.viewport().height())

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self.fit()

    def minimumSizeHint(self) -> QSize:
        return QSize(120, 120)
