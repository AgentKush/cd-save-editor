"""The player's horses and other mounts, a part of the save editor: their
levels, what they wear, and new ones. The animals at the camp are shown in the
same way.

What a save has and what can be changed is in ``cdse.engine.save_mounts``, the
lists and the portraits are the ones of the people's page.
"""
from __future__ import annotations

import logging
import re
from collections.abc import Callable
from dataclasses import dataclass, replace

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QFontDatabase, QImage, QPainter
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)
from qfluentwidgets import (
    IndeterminateProgressBar,
    SearchLineEdit,
    SpinBox,
    SubtitleLabel,
)

from cdse.engine import game_data as D
from cdse.engine import save_mounts as H
from cdse.engine.game_data import Catalog, stoppable
from cdse.engine.save_editor import OpenSave, SaveProblem
from cdse.engine.save_gear import NAMES
from cdse.gui.page_texts import Wrapped
from cdse.gui.pages.people_canvas import (
    Face,
    PeopleArt,
    Portraits,
    load_art,
    paint_face,
)
from cdse.gui.pages.people_view import _QSS, _end_both, _List, _Paint, _Row
from cdse.gui.pages.quest_dialogs import UNTRIED
from cdse.gui.pages.skill_tree_view import (
    _SMOOTH,
    game_font,
    put_in_tab_order,
    scrolling,
)
from cdse.gui.pages.widgets import (
    Dialog,
    ItemPicker,
    PictureBox,
    Pictures,
    Task,
    label,
    stylesheet,
)
from cdse.i18n import tr, trn

logger = logging.getLogger(__name__)

__all__ = ["GearPicker", "MountPicker", "MountsView"]

_KINDS = {"horse": "save.mounts.kind_horse",
          "special": "save.mounts.kind_special",
          "wagon": "save.mounts.kind_wagon", "ship": "save.mounts.kind_ship",
          "dragon": "save.mounts.kind_dragon",
          "machine": "save.mounts.kind_machine",
          H.PETS: "save.animals.kind_pet", H.FARM: "save.animals.kind_farm",
          H.FISH: "save.animals.kind_fish",
          H.INSECTS: "save.animals.kind_insect"}


@dataclass(frozen=True)
class _Words:
    """What a group of mounts or animals is called where."""

    list: str = "save.mounts.list"
    none: str = "save.mounts.none"
    add: str = "save.mounts.add"
    add_title: str = "save.mounts.add_title"
    add_about: str = "save.mounts.add_about"
    search: str = "save.mounts.search"
    none_found: str = "save.mounts.none_found"
    panel: str = "save.mounts.panel"


_WORDS = {
    H.MOUNTS: _Words(),
    H.PETS: _Words(
        "save.animals.list_pets", "save.animals.no_pets",
        "save.animals.add_pet", "save.animals.add_pet_title",
        "save.animals.add_pet_about", "save.animals.search",
        "save.animals.none_found", "save.animals.panel"),
    H.FARM: _Words(
        "save.animals.list_farm", "save.animals.no_farm",
        "save.animals.add_farm", "save.animals.add_farm_title",
        "save.animals.add_farm_about", "save.animals.search",
        "save.animals.none_found", "save.animals.panel"),
    H.FISH: _Words(
        "save.animals.list_fish", "save.animals.no_fish",
        "save.animals.add_fish", "save.animals.add_fish_title",
        "save.animals.add_fish_about", "save.animals.search",
        "save.animals.none_found", "save.animals.panel"),
    H.INSECTS: _Words(
        "save.animals.list_insects", "save.animals.no_insects",
        "save.animals.add_insect", "save.animals.add_insect_title",
        "save.animals.add_insect_about", "save.animals.search",
        "save.animals.none_found", "save.animals.panel")}
#: the groups of which there can be several of one kind
_SEVERAL = (H.FARM, H.FISH, H.INSECTS)
_ITEM, _ITEM_SIZE = "item:", 144
#: the kinds of mounts -> what their slots are called
_SLOTS = {
    "horse": ("save.mounts.slot_helm", "save.mounts.slot_armour",
              "save.mounts.slot_saddle", "save.mounts.slot_stirrups",
              "save.mounts.slot_shoes"),
    "special": ("save.mounts.slot_saddle",),
    "dragon": ("save.mounts.slot_dragon",),
    H.PETS: ("save.animals.slot_head", "save.animals.slot_body",
             "save.animals.slot_extra"),
    "wagon": ("save.mounts.slot_wheels", "save.mounts.slot_lantern",
              "save.mounts.slot_cargo", "save.mounts.slot_seat")}


def _sheet(name: str = "MountsView") -> str:
    return _QSS.replace("PeopleView", name)


def _list_sheet() -> str:
    """The rules for the list, for one that isn't in the view."""
    rules = re.findall(r"^PeopleView (Q(?:ListView|ScrollBar)[^}]*})", _QSS,
                       re.MULTILINE)
    return "\n".join(rules)


class _Faces(Portraits):
    """The portraits, and for those that have none the picture of their
    item."""

    def __init__(self, view: MountsView):
        super().__init__(view)
        self._things = view.pictures
        self._things.arrived.connect(self._came)
        self._ready: dict[int, QImage | None] = {}

    def use(self, source) -> None:
        self._ready.clear()
        super().use(source)

    def get(self, name: str) -> QImage | None:
        if not name.startswith(_ITEM):
            return super().get(name)
        key = int(name.removeprefix(_ITEM))
        if key not in self._ready:
            got = self._things.get(key, _ITEM_SIZE)
            if got is None:
                return None
            self._ready[key] = got.toImage()
        return self._ready[key]

    def _came(self, key: int, size: int) -> None:
        if size == _ITEM_SIZE:
            self.arrived.emit(f"{_ITEM}{key}")


def _picture(kind: H.Kind) -> str:
    """What the view's portraits know its picture by."""
    return f"{_ITEM}{kind.item}" if kind.item else kind.picture


class _Portrait(QWidget):
    """The picture of what is chosen."""

    def __init__(self, view: MountsView):
        super().__init__()
        self.view, self.face = view, None
        self.setFixedSize(150, 150)

    def paintEvent(self, _event) -> None:
        if self.face is None:
            return
        p = QPainter(self)
        p.setRenderHints(_SMOOTH)
        v = self.view
        paint_face(p, v.art, QRectF(self.rect()), self.face,
                   v.portraits.get(self.face.picture), v.family)
        p.end()


class _LevelBox(QFrame):
    """The level of a mount: one button for each that it can have."""

    def __init__(self, view: MountsView, m: H.Mount):
        super().__init__()
        self.setObjectName("peopleBox")
        self.view, self.card = view, m.card
        col = QVBoxLayout(self)
        col.setContentsMargins(12, 9, 12, 11)
        col.setSpacing(6)
        self.title = view._label("", 16, "gold")
        col.addWidget(self.title)
        line = QHBoxLayout()
        line.setSpacing(6)
        self.buttons: list[QPushButton] = []
        for n in range(1, max(m.kind.most, m.level) + 1):
            b = view._button(str(n), "tab", 16, 34)
            b.setCheckable(True)
            b.setAutoExclusive(True)        # one of them always counts
            b.setMinimumWidth(48)
            b.setAccessibleName(tr("save.mounts.set_level", n=n))
            b.clicked.connect(lambda _c=False, n=n: view.set_level(n))
            line.addWidget(b)
            self.buttons.append(b)
        line.addStretch(1)
        col.addLayout(line)
        self.about = view._label("", 13, "dim")
        col.addWidget(self.about)

    def show_level(self, m: H.Mount, why: str) -> None:
        top = len(m.kind.levels)
        self.title.setText(tr("save.mounts.level_of", n=m.level, top=top))
        for n, b in enumerate(self.buttons, 1):
            b.setChecked(n == m.level)
            # one that has grown further can't be put back after that
            b.setEnabled(not why and max(n, m.level) <= m.kind.most)
        need = m.kind.levels[min(m.level, top) - 1][0]
        self.about.setText(
            tr("save.mounts.at_the_top") if m.level >= top else
            tr("save.animals.grows_up")
            if m.kind.top and m.level <= m.kind.top else
            tr("save.mounts.experience", have=f"{m.exp:,}",
               need=f"{need:,}"))


class _CallBox(QFrame):
    """Who a mount comes to: a button for each character that can have it, or
    one alone for what they share."""

    def __init__(self, view: MountsView, m: H.Mount, why: str):
        super().__init__()
        self.setObjectName("peopleBox")
        col = QVBoxLayout(self)
        col.setContentsMargins(12, 9, 12, 11)
        col.setSpacing(6)
        own = m.kind.kind in H.OWN
        col.addWidget(view._label(tr(
            "save.mounts.who_calls" if own else "save.mounts.comes"), 16,
            "gold"))
        line = QHBoxLayout()
        line.setSpacing(6)
        self.buttons: list[QPushButton] = []
        whys = []
        for who in view.edits.callers(m.card):
            b = view._button(NAMES[who] if own else tr(
                "save.mounts.main" if m.rider else "save.mounts.call_this"),
                "tab", 14, 34)
            b.setCheckable(True)
            b.setChecked(m.rider == who)
            no = view.why_not_call(m.card, who)
            b.setEnabled(not no)
            whys.append(no)
            b.clicked.connect(lambda _c=False, w=who: view.call(w))
            line.addWidget(b)
            self.buttons.append(b)
        line.addStretch(1)
        col.addLayout(line)
        no = "" if why else next(filter(None, whys), "")
        col.addWidget(view._label(no or tr(
            "save.mounts.who_calls_about" if own
            else "save.mounts.comes_about"), 13, "dim"))


class _GearRow(QFrame):
    """One slot for gear."""

    def __init__(self, view: MountsView, m: H.Mount, slot: int, name: str,
                 why: str):
        super().__init__()
        self.setObjectName("peopleBox")
        self.slot = slot
        cat, key = view.catalog, m.gear.get(slot)
        row = QHBoxLayout(self)
        row.setContentsMargins(10, 7, 10, 7)
        row.setSpacing(10)
        if key:
            row.addWidget(PictureBox(40, view.pictures, key))
        else:
            row.addSpacing(50)
        words = QVBoxLayout()
        words.setSpacing(0)
        words.addWidget(view._label(name, 12, "dim"))
        what = cat.item_title(key) if key else tr("save.mounts.nothing_worn")
        words.addWidget(view._label(what, 15, "" if key else "dim"))
        was = view._doc.off_a_mount(m.card, slot)
        if goes := view.where_to(m.card, slot):
            words.addWidget(view._label(goes, 12, "dim"))
        row.addLayout(words, 1)
        self.setMinimumHeight(58)
        self.buttons: list[QPushButton] = []

        def add(text: str, do: Callable[[int], None]) -> None:
            b = view._button(tr(text), "", 13, 30)
            b.setAccessibleName(f"{name}: {b.text()}")
            b.setEnabled(not why)
            b.clicked.connect(lambda: do(slot))
            row.addWidget(b, 0, Qt.AlignmentFlag.AlignVCenter)
            self.buttons.append(b)
        if view.edits.fits(m.card, slot):
            add("save.mounts.change_piece" if key else
                "save.mounts.put_piece", view.pick_gear)
        if was is not None:
            add("save.mounts.undo_piece",
                lambda s: view.put_back(s, was.key))
        if key:
            add("save.mounts.undo_piece" if slot in m.put_on else
                "save.mounts.take_off", view.take_off)


class GearPicker(ItemPicker):
    """The gear that fits. ``item`` is the one that was picked."""

    def __init__(self, view: MountsView, card: str, slot: int,
                 parent: QWidget):
        whys = view.edits.fits(card, slot)
        now = view.edits.mount(card)
        worn = now.gear.get(slot)

        if worn in whys:
            whys[worn] = tr("save.mounts.worn_now")

        def about(key: int) -> str:
            gives = view.edits.book.piece(key).health // 1000
            return tr("save.mounts.gives_health", n=f"{gives:,}") \
                if gives else ""

        def find(text: str) -> list[D.Entry]:
            got = [replace(e, internal=whys[e.key] or about(e.key))
                   for e in view.catalog.search(D.ITEMS, text)
                   if e.key in whys]
            return sorted(got, key=lambda e: bool(whys[e.key]))
        super().__init__(
            view.catalog, view.pictures, tr("save.mounts.pick_gear_about"),
            whys.__getitem__, parent, find)
        self.viewLayout.itemAt(0).widget().setText(tr(
            "save.mounts.pick_gear", mount=now.title))
        self.yesButton.setText(tr("save.mounts.put_piece"))


class MountPicker(Dialog):
    """The mounts that can be added. ``key`` is the one that was picked."""

    def __init__(self, view: MountsView, parent: QWidget):
        super().__init__(parent)
        self.key: int | None = None
        #: how many of it
        self.count = 1
        self._view, self._whys = view, view.edits.offers(view.group)
        words = _WORDS[view.group]
        self._none = words.none_found
        self.widget.setMinimumWidth(480)
        self.widget.setStyleSheet(stylesheet())
        title = SubtitleLabel(tr(words.add_title))
        self.setAccessibleName(title.text())
        self.viewLayout.addWidget(title)
        self.viewLayout.addWidget(label(
            tr(words.add_about), "label", 13, wrap=True))
        self.search = SearchLineEdit()
        self.search.setPlaceholderText(tr(words.search))
        self.search.setAccessibleName(tr(words.search))
        self.search.textChanged.connect(self._fill)
        self.viewLayout.addWidget(self.search)
        self.list = _List(view)
        self.list.setAccessibleName(title.text())
        self.list.setStyleSheet(_list_sheet())
        self.list.setFixedHeight(max(3 * _Paint.HIGH, min(
            7 * _Paint.HIGH, parent.window().height() - (
                430 if view.group in _SEVERAL else 360))))
        self.list.chosen.connect(self._choose)
        self.list.doubleClicked.connect(lambda _i: self._take())
        self.viewLayout.addWidget(self.list)
        self.many: SpinBox | None = None
        if view.group in _SEVERAL:
            taken, most = view.edits.room(view.group)
            row = QHBoxLayout()
            row.addWidget(label(tr("save.animals.how_many"), "text", 14))
            self.many = SpinBox()
            self.many.setRange(1, max(1, most - taken))
            self.many.setAccessibleName(tr("save.animals.how_many"))
            row.addWidget(self.many)
            row.addWidget(label(tr("save.animals.places_free", n=max(
                0, most - taken)), "label", 13))
            row.addStretch(1)
            self.viewLayout.addLayout(row)
        self.message = label("", "bad", 13, wrap=True)
        self.viewLayout.addWidget(self.message)
        self.yesButton.setText(tr("save.mounts.add_yes"))
        self.cancelButton.setText(tr("main.cancel"))
        view.portraits.arrived.connect(self._arrived)
        self._chosen: int | None = None
        self._fill("")
        self.first = self.search

    def _arrived(self, _name: str) -> None:
        self.list.viewport().update()

    def _fill(self, text: str) -> None:
        book, words = self._view.edits.book, text.casefold().split()
        rows = []
        for key, why in self._whys.items():
            kind = book.kind(key)
            name = self._view.edits.title(kind)
            what = tr(_KINDS[H.KINDS.get(kind.kind, kind.group)])
            if all(w in f"{name} {what}".casefold() for w in words):
                rows.append(_Row(key, Face(
                    name=name, picture=_picture(kind), unmet=bool(why)),
                    why or self._about(kind, what)))
        # those that can't be added come last
        rows.sort(key=lambda r: bool(self._whys[r.id]))
        if self._chosen not in {r.id for r in rows}:
            self._chosen = None
        self.list.show_rows(rows, self._chosen)
        self._say("" if rows else tr(self._none))

    def _about(self, kind: H.Kind, what: str) -> str:
        if kind.group == H.MOUNTS:
            return tr("save.mounts.offer_line", kind=what,
                      health=f"{kind.levels[-1][1] // 1000:,}")
        book = self._view.edits.book
        if any(book.fits(kind, s) for s in kind.slots):
            return tr("save.animals.wears", kind=what)
        return tr("save.animals.young", kind=what) if kind.top else what

    def keyPressEvent(self, event) -> None:
        """As in the window that finds an item."""
        if event.key() == Qt.Key.Key_Down and self.search.hasFocus():
            self.list.setFocus()
            if not self.list.currentIndex().isValid():
                self.list.setCurrentIndex(self.list.rows.index(0))
            return
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self._take()
            return
        super().keyPressEvent(event)

    def _choose(self, key: int) -> None:
        self._chosen = key
        self._say(self._whys[key])

    def _say(self, text: str) -> None:
        self.message.setText(text)
        self.message.setVisible(bool(text))
        self.yesButton.setEnabled(
            self._chosen is not None and not self._whys[self._chosen])

    def _take(self) -> None:
        if self.yesButton.isEnabled() and self.validate():
            self.accept()

    def validate(self) -> bool:
        if self._chosen is None or self._whys[self._chosen]:
            return False
        self.key = self._chosen
        if self.many is not None:
            self.count = self.many.value()
        return True


class MountsView(QWidget):
    """The mounts of a save."""

    #: a change was made: whoever hears it calls :meth:`refresh`
    changed = Signal()
    #: why something can't be done, or "" once something could
    said = Signal(str)
    #: what was done
    told = Signal(str)

    def __init__(self, pictures: Pictures, parent: QWidget | None = None,
                 group: str = H.MOUNTS):
        super().__init__(parent)
        #: which of them it shows
        self.group = group
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setStyleSheet(_sheet(type(self).__name__))
        self.pictures = pictures
        self._doc: OpenSave | None = None
        self.edits: H.MountEdits | None = None
        self.catalog: Catalog | None = None
        self.art: PeopleArt | None = None
        self._art_of: Catalog | None = None
        self.portraits = _Faces(self)
        self.family = ""
        self._tasks: list[Task] = []
        self._closed = False
        #: another part of the save editor reads the game's files first
        self.waits = False
        self._goal = ""                     # to be shown once it is loaded
        self._card = ""                     # the one that is shown
        self._built: tuple = ()             # what the panel was made for
        self._labels: list[tuple[QLabel, int]] = []
        self.level: _LevelBox | None = None
        self.calls: _CallBox | None = None
        self.rows: list[_GearRow] = []
        self._build()
        self.portraits.arrived.connect(self._arrived)
        self.destroyed.connect(
            lambda *_a, t=self._tasks, p=self.portraits: _end_both(t, p))

    # -- building -------------------------------------------------------

    def _label(self, text: str, px: int, part: str = "") -> QLabel:
        out = Wrapped(text)
        out.setTextFormat(Qt.TextFormat.PlainText)
        out.setWordWrap(True)
        out.setProperty("part", part)
        out.setFont(game_font(self.family, px))
        self._labels.append((out, px))
        return out

    def _button(self, text: str, part: str, px: int, height: int
                ) -> QPushButton:
        out = QPushButton(text)
        out.setProperty("part", part)
        out.setProperty("px", px)
        out.setFont(game_font(self.family, px))
        out.setFixedHeight(height)
        out.setCursor(Qt.CursorShape.PointingHandCursor)
        return out

    def _build(self) -> None:
        col = QVBoxLayout(self)
        col.setContentsMargins(0, 0, 0, 0)
        self._pages = QStackedWidget()
        col.addWidget(self._pages)
        wait = QWidget()
        inside = QVBoxLayout(wait)
        inside.addStretch(1)
        self._wait_text = Wrapped()
        self._wait_text.setWordWrap(True)
        self._wait_text.setAlignment(Qt.AlignmentFlag.AlignCenter)
        inside.addWidget(self._wait_text)
        self._wait_bar = IndeterminateProgressBar(start=False)
        self._wait_bar.setFixedWidth(240)
        self._wait_bar.setAccessibleName(tr(self._LOADING))
        inside.addWidget(self._wait_bar, 0, Qt.AlignmentFlag.AlignCenter)
        inside.addStretch(1)
        self._pages.addWidget(wait)
        main = QWidget()
        self._pages.addWidget(main)
        row = QHBoxLayout(main)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        self._side = side = QFrame()
        side.setObjectName("peopleSide")
        low = QVBoxLayout(side)
        low.setContentsMargins(0, 8, 1, 8)
        low.setSpacing(6)
        self.list = _List(self)
        words = _WORDS[self.group]
        self.list.setAccessibleName(tr(words.list))
        self.list.chosen.connect(self.show_mount)
        low.addWidget(self.list, 1)
        buttons = QVBoxLayout()
        low.addLayout(buttons)              # or each is a window for a moment
        buttons.setContentsMargins(10, 2, 10, 0)
        buttons.setSpacing(6)
        self.count = self._label("", 12, "dim")
        buttons.addWidget(self.count)
        self.more = self._button("", "wide", 13, 30)
        self.more.clicked.connect(self._more_places)
        self.more.hide()
        buttons.addWidget(self.more)
        self.top_all = self._button(
            tr("save.mounts.all_levels"), "wide", 13, 30)
        self.top_all.clicked.connect(self._level_all)
        buttons.addWidget(self.top_all)
        self.top_all.setVisible(self.group in (H.MOUNTS, H.FARM))
        self.add_one = self._button(tr(words.add), "wide", 13, 30)
        self.add_one.clicked.connect(self.add_mount)
        buttons.addWidget(self.add_one)
        row.addWidget(side)
        panel = QFrame()
        panel.setObjectName("peopleInner")
        out = QVBoxLayout(panel)
        out.setContentsMargins(22, 12, 8, 0)
        inner = QWidget()
        inner.setObjectName("peopleInner")
        self._col = QVBoxLayout(inner)
        self._col.setContentsMargins(0, 0, 14, 14)
        self._col.setSpacing(6)
        self._scroll = scrolling(tr(words.panel), inner)
        out.addWidget(self._scroll)
        row.addWidget(panel, 1)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._side.setFixedWidth(max(230, min(340, self.width() // 4)))
        self._fit()

    def _fit(self) -> None:
        """Labels that wrap say how high they are only for a width. What is
        hidden counts for nothing, and Qt shows new ones only later."""
        for i in range(self._col.count()):
            if (w := self._col.itemAt(i).widget()) is not None:
                w.show()
        self._scroll.widget().setMinimumHeight(
            self._col.totalHeightForWidth(self._scroll.viewport().width()))

    def sizeHint(self) -> QSize:
        return QSize(700, 480)

    # -- loading --------------------------------------------------------

    @property
    def loading(self) -> Task | None:
        """The worker, while it reads."""
        return self._tasks[0] if self._tasks else None

    def show_mounts(self, doc: OpenSave | None, catalog: Catalog | None
                    ) -> None:
        """A save's mounts, or that there are none to show."""
        if doc is not self._doc:
            self.edits = None
        self._doc, self.catalog = doc, catalog
        if catalog is None or doc is None:
            self._wait(tr(self._NO_GAME), False)
            return
        if self.edits is not None and self._art_of is catalog:
            self._show_all()
            return
        art = self.art if self._art_of is catalog else None
        text = tr(self._READING)
        if art is None and self.waits:
            text += "\n\n" + tr("save.people.reading_after")
        self._wait(text, True)
        if self._tasks or self._closed:
            return

        def work(task: Task) -> tuple:
            edits = self._read(doc, task.cancelled)
            with stoppable(task.cancelled):
                return doc, catalog, edits, art or (
                    load_art(catalog) if edits is not None else None)
        task = Task(work, self)
        self._tasks.append(task)
        task.finished.connect(self._loaded)
        task.start()

    #: what is said while it reads, and when that didn't work
    _READING, _UNREAD = "save.mounts.reading", "save.mounts.not_read"
    _NO_GAME, _LOADING = "save.mounts.no_game", "save.mounts.loading"

    @staticmethod
    def _read(doc: OpenSave, cancelled: Callable[[], bool]) -> object | None:
        """What is shown of the save; on the worker."""
        return doc.open_mounts(cancelled)

    def forget(self) -> None:
        """Another save is opened."""
        self._doc = self.edits = None
        self._goal = self._card = ""

    def _wait(self, text: str, busy: bool) -> None:
        self._wait_text.setText(text)
        self._wait_text.setFont(game_font(self.family, 17))
        self._wait_bar.setVisible(busy)
        if busy:
            self._wait_bar.start()
        else:
            self._wait_bar.stop()
        self._pages.setCurrentIndex(0)

    def _loaded(self) -> None:
        if not self._tasks or not self._tasks[0].isFinished():
            return
        task = self._tasks.pop()
        if self._closed:
            return
        if task.cancelled():            # the app stays open after all
            self.show_mounts(self._doc, self.catalog)
            return
        self._wait_bar.stop()
        doc, catalog, edits = self._doc, self.catalog, None
        if task.error is not None:
            # not its text, which can hold a path
            logger.warning("save mounts: not shown: %s",
                           type(task.error).__name__)
        else:
            doc, catalog, edits, art = task.result
            if edits is not None and catalog is self.catalog:
                self._use_art(art, catalog)
        task.deleteLater()
        if doc is not self._doc or catalog is not self.catalog:
            self.show_mounts(self._doc, self.catalog)  # another one by now
            return
        if edits is None:
            self._wait(tr(self._UNREAD), False)
            return
        self.edits = edits
        self._show_all()

    def _use_art(self, art: PeopleArt, catalog: Catalog) -> None:
        """Dress everything in the game's art and font."""
        if art is self.art:
            return
        self.art, self._art_of = art, catalog
        if art.font:
            number = QFontDatabase.addApplicationFontFromData(art.font)
            families = QFontDatabase.applicationFontFamilies(number) \
                if number >= 0 else []
            self.family = families[0] if families else ""
        art.font = None
        self.portraits.use(art.source)
        self._built = ()
        for b in self.findChildren(QPushButton):
            if b.property("px"):
                b.setFont(game_font(self.family, b.property("px")))
        for lb, px in self._labels:
            lb.setFont(game_font(self.family, px))

    def stop(self, timeout_ms: int = 60000) -> bool:
        """End the threads; the view is going away."""
        self._closed = True
        return _end_both(self._tasks, self.portraits, timeout_ms)

    def _arrived(self, _name: str) -> None:
        self.list.viewport().update()
        for w in self.findChildren(_Portrait):
            w.update()

    # -- showing --------------------------------------------------------

    def _show_all(self) -> None:
        self._pages.setCurrentIndex(1)
        goal, self._goal = self._goal, ""
        if goal:
            self._card = goal
        self.refresh()

    def _face(self, m: H.Mount) -> Face:
        return Face(name=m.title, picture=_picture(m.kind),
                    changed=m.changed)

    def refresh(self) -> None:
        """Show what the changes made of it."""
        if self.edits is None or self._pages.currentIndex() != 1:
            return
        mounts = self.edits.mounts(self.group)
        if self._card not in {m.card for m in mounts}:
            # what was new has a card of its own once it is saved
            new = self._card.rpartition("/")[2] \
                if self._card.startswith(f"{H.CARD}new/") else ""
            self._card = next(
                (m.card for m in reversed(mounts) if str(m.kind.key) == new),
                mounts[0].card if mounts else "")
        rows = []
        for m in mounts:
            top = m.kind.most
            about = tr(_KINDS[m.kind_name])
            if top > 1:
                about = tr("save.mounts.row_level", kind=about, n=m.level)
            if m.rider and m.kind.kind in H.OWN and m.rider in NAMES:
                about = tr("save.mounts.row_of", about=about,
                           who=NAMES[m.rider])
            if m.new or m.changed:
                about = tr("save.mounts.row_new" if m.new else
                           "save.mounts.row_changed", about=about)
            rows.append(_Row(m.card, self._face(m), about))
        self.list.show_rows(rows, self._card)
        unknown = self.edits.unknown_in(self.group)
        self.count.setText(" ".join(filter(None, (
            self._counted(mounts),
            unknown and trn("save.mounts.unknown", unknown)))))
        self._show_more()
        self.top_all.setEnabled(bool(
            self.edits.low(self._doc.why_not_mount, self.group)))
        self.add_one.setEnabled(not self.edits.note)
        self._show_panel()

    def _counted(self, mounts: list[H.Mount]) -> str:
        if self.group == H.MOUNTS:
            return trn("save.mounts.count", len(mounts))
        taken, most = self.edits.room(self.group)
        free = sum(not m.kind.counted for m in mounts)
        return " ".join(filter(None, (
            tr("save.animals.places", n=taken, most=most),
            free and trn("save.animals.no_place", free))))

    def _show_more(self) -> None:
        """The places that finished challenges should have given."""
        n = self.edits.lost_places() if self.group == H.PETS else 0
        on = bool(n) and (H.PLACES, H.NEW) not in self._doc.changes_now()[0]
        self.more.setVisible(on)
        if on:
            self.more.setText(trn("save.animals.more_places", n))
            self.more.setToolTip(tr("save.animals.more_places_why"))

    def _more_places(self) -> None:
        self._do(self._doc.more_pet_places)
        self.list.setFocus()                # the button is gone

    def show_mount(self, card: str) -> None:
        self._card = card
        self._show_panel()

    def go_to(self, card: str) -> None:
        """Show what a change is on."""
        if self.edits is None or self.art is None:
            self._goal = card
            return
        self._card = card
        self.refresh()

    def _clear(self) -> None:
        inner = self._scroll.widget()
        self._labels = [(lb, px) for lb, px in self._labels
                        if not inner.isAncestorOf(lb)]
        self.level, self.calls, self.rows = None, None, []

        def empty(col) -> None:
            while (item := col.takeAt(0)) is not None:
                if (w := item.widget()) is not None:
                    w.hide()
                    w.deleteLater()
                elif item.layout() is not None:
                    empty(item.layout())
        empty(self._col)

    def where_to(self, card: str, slot: int) -> str:
        """Where what was taken off goes; "" when it is deleted, or when
        nothing was taken off."""
        now = self._doc.item(f"{H.RIDDEN}{card.removeprefix(H.CARD)}/{slot}"
                             ) if self._doc.off_a_mount(card, slot) else None
        return "" if now is None else tr(
            "save.page.off_to_storage" if now.stored else
            "save.page.goes_to_bag", item=now.title)

    def _show_panel(self) -> None:
        m = self.edits.mount(self._card) if self._card else None
        why = self._doc.why_not_mount(self._card) if m else self.edits.note
        state = id(self.edits), m, why, m and [
            self.where_to(m.card, s) for s in sorted(m.kind.slots)], m and [
            self.why_not_call(m.card, w) for w in self.edits.callers(m.card)]
        if state == self._built:
            return
        bar = self._scroll.verticalScrollBar()
        same = m is not None and self._built and self._built[1] is not None \
            and self._built[1].card == m.card
        at = bar.value() if same else 0
        had = self.focusWidget()
        inside = had is not None and self._scroll.widget().isAncestorOf(had)
        focus = next(((r.slot, r.buttons.index(had)) for r in self.rows
                      if had in r.buttons), None)
        number = self.level.buttons.index(had) if self.level is not None \
            and had in self.level.buttons else None
        call = self.calls.buttons.index(had) if self.calls is not None \
            and had in self.calls.buttons else None
        self._built = state
        self._clear()
        col = self._col
        if m is None:
            unknown = self.edits.unknown_in(self.group)
            col.addWidget(self._label(why or (
                trn("save.mounts.unknown", unknown) if unknown
                else tr(_WORDS[self.group].none)), 15, "dim"))
            col.addStretch(1)
            self._fit()
            return
        head = QWidget()
        top = QHBoxLayout(head)
        top.setContentsMargins(0, 0, 0, 0)
        top.setSpacing(18)
        picture = _Portrait(self)
        picture.face = Face(name=m.title, picture=_picture(m.kind))
        top.addWidget(picture, 0, Qt.AlignmentFlag.AlignTop)
        words = QVBoxLayout()
        words.setSpacing(3)
        words.addWidget(self._label(m.title, 22))
        words.addWidget(self._label(tr(_KINDS[m.kind_name]), 14, "gold"))
        if self.group == H.MOUNTS:
            words.addWidget(self._label(tr(
                "save.mounts.health", n=f"{m.health:,}"), 14))
        else:
            if m.rider in NAMES:
                words.addWidget(self._label(tr(
                    "save.animals.with_you", who=NAMES[m.rider]), 14))
            if not m.kind.counted:
                words.addWidget(self._label(tr(
                    "save.animals.needs_no_place"), 14))
        if m.new:
            words.addWidget(self._label(tr("save.mounts.is_new"), 13,
                                        "good"))
            b = self._button(tr("save.mounts.take_back"), "", 13, 30)
            b.clicked.connect(lambda: self._do(
                lambda: self._doc.undo(f"{m.card}|{H.NEW}")))
            words.addSpacing(4)
            words.addWidget(b, 0, Qt.AlignmentFlag.AlignLeft)
        words.addStretch(1)
        top.addLayout(words, 1)
        col.addWidget(head)
        if why:
            col.addWidget(self._label(why, 13, "bad"))
        if m.kind.most > 1:
            self.level = _LevelBox(self, m)
            self.level.show_level(m, why)
            col.addWidget(self.level)
        if self.edits.callers(m.card):
            self.calls = _CallBox(self, m, why)
            col.addWidget(self.calls)
        names = _SLOTS.get(m.kind_name, ())
        slots = [s for s in sorted(m.kind.slots) if s in m.gear
                 or self.edits.fits(m.card, s)
                 or self._doc.off_a_mount(m.card, s)]
        if slots:
            col.addSpacing(6)
            col.addWidget(self._label(tr("save.mounts.gear"), 17, "gold"))
        for s in slots:
            name = tr(names[s]) if s < len(names) \
                else tr("save.mounts.slot_n", n=s + 1)
            self.rows.append(_GearRow(self, m, s, name, why))
            col.addWidget(self.rows[-1])
        if slots and not why:
            col.addWidget(self._label(tr("save.mounts.gear_about"), 12,
                                      "dim"))
        if m.new and self.group != H.MOUNTS:
            col.addWidget(self._label(tr(UNTRIED), 12, "dim"))
        col.addStretch(1)
        self._fit()
        bar.setValue(at)
        put_in_tab_order(self)
        if number is not None and self.level is not None:
            self.level.buttons[number].setFocus()
        elif call is not None and call < len(self.calls.buttons):
            self.calls.buttons[call].setFocus()
        elif focus is not None:
            for r in self.rows:
                if r.slot == focus[0] and r.buttons:
                    r.buttons[min(focus[1], len(r.buttons) - 1)].setFocus()
                    break
            else:
                self.list.setFocus()
        elif inside:                        # what had it is gone
            self.list.setFocus()

    # -- changing -------------------------------------------------------

    def set_level(self, n: int) -> None:
        self._do(lambda: self.edits.set_level(self._card, n))

    def why_not_call(self, card: str, who: int) -> str:
        return self._doc.why_not_call(card, who)

    def call(self, who: int) -> None:
        """Have the mount come when this character calls."""
        self._built = ()                    # the button shows it already
        self._do(lambda: self._doc.set_mount_rider(self._card, who))

    def _level_all(self) -> None:
        got: list[int] = []
        self._do(lambda: got.append(
            self.edits.all_levels(self._doc.why_not_mount, self.group)))
        if got:
            self.list.setFocus()            # the button is off now
            self.told.emit(trn(
                "save.mounts.told_levels" if self.group == H.MOUNTS else
                "save.animals.told_levels", got[0]))

    def take_off(self, slot: int) -> None:
        self._do(lambda: self._doc.off_mount(self._card, slot))

    def put_back(self, slot: int, key: int) -> None:
        self._do(lambda: self._doc.set_mount_gear(self._card, slot, key))

    def pick_gear(self, slot: int) -> None:
        """Ask what goes in this slot."""
        picker = GearPicker(self, self._card, slot, self.window())
        try:
            picker.exec()
            key = picker.item
        finally:
            picker.deleteLater()            # the window would keep it
        for r in self.rows:
            if r.slot == slot and r.buttons:
                r.buttons[0].setFocus()
        if key is not None:
            self._do(lambda: self._doc.set_mount_gear(self._card, slot, key))

    def add_mount(self) -> None:
        """Ask which mount to add."""
        picker = MountPicker(self, self.window())
        try:
            done = picker.exec()
            key, count = picker.key, picker.count
        finally:
            self.portraits.arrived.disconnect(picker._arrived)
            picker.deleteLater()
        if not done or key is None:
            self.add_one.setFocus()
            return
        self.list.setFocus()

        def add() -> None:
            was = self._doc.changes_now()
            try:
                for _n in range(count):
                    self._card = self._doc.add_mount(key)
            except SaveProblem:
                self._doc.bring_back(was)   # not only some of them
                raise
        if self._do(add):
            title = self.edits.mount(self._card).title
            self.told.emit(
                tr("save.mounts.told_added", mount=title) if count == 1
                else trn("save.animals.told_added", count, name=title))

    def _do(self, what: Callable[[], object]) -> bool:
        try:
            what()
        except SaveProblem as e:
            self.said.emit(str(e))
            self._built = ()
            self.refresh()
            return False
        self.said.emit("")
        self.changed.emit()
        return True
