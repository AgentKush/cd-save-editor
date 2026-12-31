"""The Save Editor page: pick a save, change its money, camp resources, item
counts, refine levels, skills, map, people's Trust and Journal, add items to
the bag or the Private Storage, move things there, give that its 1,000 slots,
set the size of the bag, save it, and put a backup back.

``cdse.engine.save_editor`` holds the rules and does the reading and
writing; anything slow runs on one worker thread at a time. Items look and
work as in the mod maker, whose widgets these are.

A save sits in folders named after the user and the account: nothing here
shows or logs a path, or an error's own text.
"""
from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime
from itertools import chain, pairwise
from pathlib import Path

from PySide6.QtCore import QEvent, QRect, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (
    QBoxLayout,
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QMenu,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QStyle,
    QVBoxLayout,
    QWidget,
)
from qfluentwidgets import (
    CheckBox,
    IndeterminateProgressBar,
    MessageBox,
    PrimaryPushButton,
    PushButton,
    SearchLineEdit,
    SmoothScrollArea,
    TitleLabel,
    qconfig,
)
from qfluentwidgets.components.widgets.scroll_bar import ArrowButton

from cdse import garbage
from cdse.engine import dlc_gate
from cdse.engine import game_data as D
from cdse.engine import save_bag as B
from cdse.engine import save_camp as C
from cdse.engine import save_dyes as Y
from cdse.engine import save_editor as S
from cdse.engine import save_fishing as FI
from cdse.engine import save_gear as G
from cdse.engine import save_houses as HO
from cdse.engine import save_items as I
from cdse.engine import save_journal as N
from cdse.engine import save_look as K
from cdse.engine import save_map as M
from cdse.engine import save_mounts as H
from cdse.engine import save_people as P
from cdse.engine import save_place as L
from cdse.engine import save_stats as Z
from cdse.engine import save_storage as R
from cdse.engine import save_supplies as U
from cdse.engine import save_time as TM
from cdse.engine import skill_tree as T
from cdse.engine.save_items import in_a_row
from cdse.gui import accent, look
from cdse.gui.file_dialogs import pick_directory, pick_new_file
from cdse.gui.look import parts
from cdse.gui.pages.bag_dialog import BagDialog, bag_text
from cdse.gui.pages.build_dialog import BuildDialog, build_name
from cdse.gui.pages.bulk_dialogs import CampDialog
from cdse.gui.pages.camp_view import CampView
from cdse.gui.pages.change_line import ChangeLine, end_threads, rule
from cdse.gui.pages.dye_dialog import DyeDialog
from cdse.gui.pages.everything_view import (
    PLACE,
    EverythingView,
    place_button,
    place_texts,
    size_button,
)
from cdse.gui.pages.item_grid import GroupBar, Slot, SlotGrid
from cdse.gui.pages.item_panel import ItemPanel
from cdse.gui.pages.journal_view import JournalView
from cdse.gui.pages.mounts_view import MountsView
from cdse.gui.pages.people_view import PeopleView
from cdse.gui.pages.skill_tree_view import SkillTreeView
from cdse.gui.pages.slot_art import SlotArt
from cdse.gui.pages.socket_dialog import SocketDialog
from cdse.gui.pages.stats_view import told
from cdse.gui.pages.time_dialog import TimeDialog, time_button, time_texts
from cdse.gui.pages.widgets import (
    CardGrid,
    ItemPicker,
    NumberField,
    Pictures,
    Task,
    button,
    colours,
    label,
    mark,
    stylesheet,
)
from cdse.gui.pages.world_map_view import WorldMapView
from cdse.gui.pages.worn_view import WornView
from cdse.i18n import tr, trn
from cdse.platform import IS_LINUX, is_mac_game

logger = logging.getLogger(__name__)

(MONEY, BAG, STORAGE, WORN, MOUNTS, CAMP, SKILLS, MAP, PEOPLE, JOURNAL,
 EVERYTHING) = (
    "money", "bag", "storage", "worn", "mounts", "camp", "skills", "map",
    "people", "journal", "everything")
SILVER, COPPER = "silver", "copper"
#: the parts of a save, in the order of their buttons, and their names
_KINDS = {MONEY: "save.page.kind_money", BAG: "save.page.kind_bag",
          STORAGE: "save.page.kind_storage",
          WORN: "save.page.kind_worn", MOUNTS: "save.page.kind_mounts",
          CAMP: "save.page.kind_camp", SKILLS: "save.page.kind_skills",
          MAP: "save.page.kind_map", PEOPLE: "save.page.kind_people",
          JOURNAL: "save.page.kind_journal",
          EVERYTHING: "save.page.kind_everything"}
#: the parts that things can be added to, and what the engine calls them
_PLACES = {BAG: I.BAG, STORAGE: R.STORAGE}
#: how those that read the game's files are called in a sentence
_WAITED = {MOUNTS: "save.page.waiting_mounts",
           CAMP: "save.page.waiting_camp",
           MAP: "save.page.waiting_map",
           PEOPLE: "save.page.waiting_people",
           JOURNAL: "save.page.waiting_journal",
           EVERYTHING: "save.page.waiting_everything"}
#: the parts with a view of their own
_VIEWS = (MOUNTS, CAMP, SKILLS, MAP, PEOPLE, JOURNAL, EVERYTHING)
#: the money's row; the bag's items have their place in the save, from 0,
#: those of the storage theirs from this one, as do the special goods, the
#: key items and what is worn, and added ones count down from -2. What the
#: mounts wear has a card with two numbers, and a row by where it is in
#: _RIDDEN
MONEY_ROW, STORE_ROW = -1, 1_000_000
SPECIAL_ROW, KEY_ROW, WORN_ROW = 2_000_000, 3_000_000, 4_000_000
RIDDEN_ROW = 5_000_000
#: the names of the parts have at least as much room, where they need it
_NARROW = 900
#: how much less room there is at each side of a part's name in a narrow window,
#: and whether it leaves out how many things there are; look/__init__.py and
#: widgets.py have the same numbers
_CLOSER = (0, False), (8, False), (13, True)
_RIDDEN: list[str] = []
#: from this width on the worn gear is beside the bag
WIDE = 1150
#: the list of changes is at least this high
_ONE_LINE = 34
STATE, SLOTS, EDITOR, BACKUPS = range(4)
#: the title of the part about the time of day
TIME = "save.page.time_title"
#: the card of the camp's resources, under the money
STOCK = "stock"

_STEAM = "save.page.steam_asks"
_HINTS = {S.COUNT: "save.page.count_hint",
          S.REFINE: "save.page.refine_hint"}
_MONTHS = ("save.page.month_1", "save.page.month_2", "save.page.month_3",
           "save.page.month_4", "save.page.month_5", "save.page.month_6",
           "save.page.month_7", "save.page.month_8", "save.page.month_9",
           "save.page.month_10", "save.page.month_11", "save.page.month_12")
#: the line under a thing's name: whether its count, its refine level and that
#: it can't be changed belong there
_LINES = {
    (False, False, False): "",
    (True, False, False): "save.page.line_count",
    (False, True, False): "save.page.line_refine",
    (False, False, True): "save.page.line_fixed",
    (True, True, False): "save.page.line_count_refine",
    (True, False, True): "save.page.line_count_fixed",
    (False, True, True): "save.page.line_refine_fixed",
    (True, True, True): "save.page.line_count_refine_fixed"}


class SaveEditorPage(QWidget):
    """The page. It looks for saves when it is shown."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("SaveEditorPage")
        #: the game folder, CDUMM's folder for it (None: where it usually is),
        #: and the game's items when they were read already
        self.game: Callable[[], tuple[Path | None, Path | None,
                                      D.Catalog | None]] = \
            lambda: (None, None, None)
        self._catalog: D.Catalog | None = None
        self._folder: str | None = None         # None: the game's own place
        self._doc: S.OpenSave | None = None
        #: whether the player was told that the changes move the camp
        self._camp_said = False
        self._slot: S.Slot | None = None        # whose backups are shown
        self._no_items = False                  # the game's items weren't read
        self._kind = MONEY
        self._at: dict[str, int | None] = {}
        #: which rows the lists had when they were filled
        self._filled: dict[str, list[int]] = {}
        self._adding = I.BAG                    # where the next new one goes
        #: the empty slot of the worn gear that the lists are for, or None:
        #: they show all there is
        self._for: int | None = None
        #: what gear gives in this game, None when it couldn't be read
        self._book: Z.Book | None = None
        self._put_back: tuple | None = None     # what was discarded
        self._tasks: list[Task] = []            # the one at work, or none
        self._then: Callable[[Task], None] | None = None
        self._writing = self._closed = False
        self._drop = False                      # yes, close without saving
        self._old_language = False              # it changed during a task

        #: the parts that read the game's files, in the order they were shown
        self._reading: list[str] = []

        self._pictures = Pictures(self)
        self._art = SlotArt(self)
        self._group = K.ALL                     # the one that is looked at
        #: character -> the set that was put on last
        self._build_of: dict[int, str] = {}
        self._wide = False
        self._build()
        self._restyle()
        qconfig.themeChangedFinished.connect(self._restyle)
        accent.bus().changed.connect(self._restyle)
        # Qt aborts when a running QThread goes, and destroyed comes before
        # the children do
        self.destroyed.connect(
            lambda *_a, t=self._tasks, a=self._art.tasks, p=self._pictures:
            end_threads([*t, *a], p))

    # ── building ───────────────────────────────────────────────────────

    def _build(self) -> None:
        col = QVBoxLayout(self)
        col.setContentsMargins(0, 18, 0, 0)
        col.setSpacing(0)
        head = QHBoxLayout()
        head.setContentsMargins(36, 0, 22, 10)
        head.setSpacing(10)
        head.addWidget(TitleLabel(tr("save.page.title")))
        trial = label(tr("save.page.experimental"), "count", 13, bold=True)
        parts.badge(trial)
        head.addWidget(trial, 0,
                       Qt.AlignmentFlag.AlignVCenter)
        head.addStretch(1)
        self._own_folder = PushButton(tr("save.page.use_game_folder"))
        self._own_folder.clicked.connect(lambda: self._look_in(None))
        self._choose_folder = PushButton(tr("save.page.choose_folder"))
        self._choose_folder.clicked.connect(self.choose_folder)
        self._refresh = PushButton(tr("save.page.refresh"))
        self._refresh.clicked.connect(self.find_saves)
        for b in (self._own_folder, self._choose_folder, self._refresh):
            head.addWidget(b)
        col.addLayout(head)
        col.addWidget(rule())
        self._pages = _Pages()
        for page in (self._build_state(), self._build_slots(),
                     self._build_editor(), self._build_backups()):
            self._pages.addWidget(page)
        col.addWidget(self._pages, 1)
        col.addWidget(self._build_bar())
        #: what is off while the worker is at it
        self._idle = (self._pages, self._own_folder, self._choose_folder,
                      self._refresh, self._see, self._discard, self._save,
                      self._changes, self._said_button)
        for b in self.findChildren(ArrowButton):
            # a scroll bar's: they have no name, and there are other keys
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._go(STATE)

    def retranslate_ui(self) -> None:
        """The language changed: build the page anew. An open save stays open
        with its changes."""
        if self._tasks:
            self._old_language = True   # once that is over
            return
        self._old_language = False
        self._editor.settle()
        at, kind = self._pages.currentIndex(), self._kind
        who, side = self._worn.who, int(self._worn.on_stats)
        why = self._notice_text.text()
        said = (self._said.text(), self._said.property("mm"),
                self._said_button.text(), self._said_do)
        for v in (self._skills, *self._readers.values()):
            v.stop()
        self._reading.clear()
        old = QWidget()
        old.setLayout(self.layout())        # and all that is in it
        self._kind_group.deleteLater()
        old.deleteLater()
        self._build()
        self._worn.turn_to(who)
        self._fit_tools()
        self._say(*said)
        if self._doc is not None:
            self._show_doc(why)
            self.show_kind(kind)
            if self._for is not None:
                self._look_for(self._for)
                self._show_item()
            self._after_edit()
            self._worn.show_side(side)
        elif at == BACKUPS:
            self.show_backups(self._slot)
        elif self.isVisible():              # or once it is shown
            self.find_saves()

    def _build_state(self) -> QWidget:
        """What is going on, or why there is nothing to see."""
        page = QWidget()
        col = QVBoxLayout(page)
        col.setContentsMargins(36, 24, 36, 24)
        col.setSpacing(12)
        col.addStretch(2)
        self._state_title = label("", "", 18, bold=True, wrap=True)
        self._state_text = label("", "dim", 14, wrap=True)
        for lb in (self._state_title, self._state_text):
            lb.setAlignment(Qt.AlignmentFlag.AlignCenter)
            col.addWidget(lb)
        parts.nothing(self._state_title)
        self._state_bar = IndeterminateProgressBar(start=False)
        self._state_bar.setFixedWidth(280)
        self._state_bar.setAccessibleName(tr("save.page.loading"))
        col.addWidget(self._state_bar, 0, Qt.AlignmentFlag.AlignCenter)
        col.addStretch(3)
        return page

    def _build_slots(self) -> QWidget:
        page, col = _scrolling()
        box = QFrame()
        box.setProperty("mm", "notice")
        inside = QVBoxLayout(box)
        inside.setContentsMargins(14, 10, 14, 11)
        inside.setSpacing(5)
        first = label(tr("save.page.before_you_start"), "", 13, bold=True)
        parts.headline(first)
        inside.addWidget(first)
        for text in (
                "save.page.start_experimental", "save.page.start_old_save",
                "save.page.start_close_game", _STEAM,
                "save.page.start_no_cross_save"):
            line = QHBoxLayout()
            line.setSpacing(8)
            line.addWidget(label("\u2022", "label", 13), 0,
                           Qt.AlignmentFlag.AlignTop)
            line.addWidget(label(tr(text), "label", 13, wrap=True), 1)
            inside.addLayout(line)
        col.addWidget(box)
        col.addSpacing(16)
        self._slots_title = label("", "label", 14, bold=True)
        parts.headline(self._slots_title)
        col.addWidget(self._slots_title)
        col.addSpacing(2)
        col.addWidget(label(tr("save.page.open_to_change"),
                            "dim", 13, wrap=True))
        col.addSpacing(10)
        self._slots = CardGrid(card_min=280)
        col.addWidget(self._slots)
        col.addStretch(1)
        return page

    def _build_editor(self) -> QWidget:
        page = QWidget()
        col = QVBoxLayout(page)
        col.setContentsMargins(36, 10, 0, 0)
        col.setSpacing(0)
        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 22, 7)
        top.setSpacing(12)
        top.addWidget(self._back_button(self.close_save))
        words = QVBoxLayout()
        words.setSpacing(0)
        self._doc_name = label("", "", 14, bold=True, wrap=True)
        self._doc_about = label("", "dim", 12, wrap=True)
        words.addWidget(self._doc_name)
        words.addWidget(self._doc_about)
        top.addLayout(words, 1)
        # a row of their own: there are too many for a narrow window
        self._kind_row = kinds = QWidget()
        kinds.setMinimumWidth(1)            # until they are fitted
        lines = QVBoxLayout(kinds)
        lines.setContentsMargins(0, 0, 22, 8)
        lines.setSpacing(4)
        self._kind_lines = QHBoxLayout(), QHBoxLayout()
        for line in self._kind_lines:
            line.setSpacing(8)
            line.addStretch(1)
            lines.addLayout(line)
        self._closer = 0
        self._kind_group = QButtonGroup(self)
        self._kind_buttons: dict[str, QPushButton] = {}
        #: what each says, and that without how many things there are
        self._kind_texts: dict[str, tuple[str, str]] = {}
        for kind, name in _KINDS.items():
            if kind == STORAGE:
                continue                    # next to the bag, in the list
            b = button(tr(name), "pill", 32, 13)
            b.setCheckable(True)
            b.clicked.connect(lambda _c=False, k=kind: self.show_kind(k))
            self._kind_group.addButton(b)
            self._kind_buttons[kind] = b
            self._kind_texts[kind] = b.text(), b.text()
            if kind == WORN and self._wide:
                b.hide()        # shown here, it would be a window of its own
            # this one is about all the others, so it stands above them
            if kind == EVERYTHING:
                top.addWidget(b)
            else:
                first = self._kind_lines[0]
                first.insertWidget(first.count() - 1, b)
        self._doc_backups = button(tr("save.page.backups"), "plain", 32, 13)
        self._doc_backups.clicked.connect(self._backups_of_open)
        top.addWidget(self._doc_backups)
        col.addLayout(top)
        col.addWidget(kinds)
        self._notice = QWidget()
        framed = QVBoxLayout(self._notice)
        framed.setContentsMargins(0, 0, 22, 10)
        box = QFrame()
        box.setProperty("mm", "notice")
        framed.addWidget(box)
        inside = QVBoxLayout(box)
        inside.setContentsMargins(12, 8, 12, 8)
        self._notice_text = label("", "label", 13, wrap=True)
        inside.addWidget(self._notice_text)
        col.addWidget(self._notice)
        col.addWidget(rule())

        col.addWidget(self._build_tools())
        middle = QHBoxLayout()
        middle.setSpacing(0)
        self._worn = WornView(self._art, self._pictures)
        self._worn.chosen.connect(lambda card: self._choose_worn(
            _row(card) if isinstance(card, str) else card))
        self._worn.ammo.connect(self._go_to)
        self._worn.unread.connect(self._read_stats)
        self._worn.builds.connect(self.choose_build)
        self._worn.turned.connect(self._turned)
        self._details = self._build_details()
        self._side = self._build_side()
        #: the worn gear, the details and the slots, next to each other
        self._parts = _Parts(self._worn, self._details, self._side)
        middle.addWidget(self._parts, 1)
        self._skills = SkillTreeView()
        self._skills.changed.connect(self._after_edit)
        self._skills.said.connect(self._say)
        self._skills.hide()
        middle.addWidget(self._skills, 1)
        self._map = WorldMapView()
        self._map.changed.connect(self._after_edit)
        self._map.said.connect(lambda text: self._say(text, "bad"))
        self._map.hide()
        middle.addWidget(self._map, 1)
        self._mounts = MountsView(self._pictures)
        self._mounts.changed.connect(self._after_edit)
        self._mounts.said.connect(lambda text: self._say(text, "bad"))
        self._mounts.told.connect(lambda text: self._say(text, "label"))
        self._mounts.hide()
        middle.addWidget(self._mounts, 1)
        self._camp = CampView(self._pictures)
        self._camp.changed.connect(self._after_edit)
        self._camp.said.connect(lambda text: self._say(text, "bad"))
        self._camp.told.connect(lambda text: self._say(text, "label"))
        self._camp.elsewhere.connect(self._go_to)
        self._camp.hide()
        middle.addWidget(self._camp, 1)
        self._people = PeopleView()
        self._people.changed.connect(self._after_edit)
        self._people.said.connect(lambda text: self._say(text, "bad"))
        self._people.told.connect(lambda text: self._say(text, "label"))
        self._people.hide()
        middle.addWidget(self._people, 1)
        self._journal = JournalView()
        self._journal.changed.connect(self._after_edit)
        self._journal.said.connect(lambda text: self._say(text, "bad"))
        self._journal.told.connect(self._on_told)
        self._journal.elsewhere.connect(self._go_to)
        self._journal.renamed.connect(self._on_renamed)
        self._map.elsewhere.connect(self._go_to)
        self._journal.hide()
        middle.addWidget(self._journal, 1)
        self._everything = EverythingView()
        self._everything.completed.connect(self._on_completed)
        self._everything.bigger.connect(self.change_size)
        self._everything.filled.connect(self.fill_camp)
        self._everything.placed.connect(self.go_to_camp)
        self._everything.hide()
        middle.addWidget(self._everything, 1)
        #: they read the game's files one after the other
        self._readers = {MOUNTS: self._mounts, CAMP: self._camp,
                         MAP: self._map,
                         PEOPLE: self._people, JOURNAL: self._journal,
                         EVERYTHING: self._everything}
        col.addLayout(middle, 1)
        return page

    def _build_tools(self) -> QWidget:
        """Above the slots: which ones, and what isn't about one thing."""
        self._tools = tools = QWidget()
        # one that was put next to each other must not keep the window wide
        tools.setSizePolicy(QSizePolicy.Policy.Ignored,
                            QSizePolicy.Policy.Fixed)
        self._places = QWidget()
        both = QHBoxLayout(self._places)
        both.setContentsMargins(0, 0, 0, 0)
        both.setSpacing(6)
        self._place_buttons: dict[str, QPushButton] = {}
        for kind in _PLACES:
            b = button(tr(_KINDS[kind]), "pill", 32, 13)
            b.setCheckable(True)
            b.setAutoExclusive(True)
            b.clicked.connect(lambda _c=False, k=kind: self.show_kind(k))
            both.addWidget(b)
            self._place_buttons[kind] = b
        both.addStretch(1)
        self._search = SearchLineEdit()
        self._search.setPlaceholderText(tr("save.page.search"))
        self._search.setAccessibleName(tr("save.page.search"))
        self._search.textChanged.connect(self._fill_list)
        self._search.returnPressed.connect(self._take_first)
        self._search.setMinimumWidth(140)
        self._search.setMaximumWidth(460)
        self._size = button("", "plain", 34)
        self._size.clicked.connect(
            lambda: self.change_bag() if self._kind == BAG
            else self.change_size())
        self._add = button(tr("save.page.add_an_item"), "plain", 34)
        self._add.clicked.connect(self.add_item)
        self._tool_buttons = QWidget()
        row = QHBoxLayout(self._tool_buttons)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        row.addStretch(1)
        for w in (self._add, self._size):
            row.addWidget(w)
        row.addWidget(self._search, 4)
        #: next to each other where there is room, else one under the other
        self._tool_row = QBoxLayout(QBoxLayout.Direction.TopToBottom, tools)
        self._tool_row.setContentsMargins(0, 8, 22, 2)
        self._tool_row.setSpacing(8)
        self._tool_row.addWidget(self._places)
        self._tool_row.addWidget(self._tool_buttons, 1)
        for w, then in ((self._add, self._size), (self._size, self._search)):
            QWidget.setTabOrder(w, then)
        return tools

    def _build_details(self) -> QWidget:
        """What is chosen, and what can be done with it."""
        details = QWidget()
        col = QVBoxLayout(details)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(0)
        self._editor = ed = ItemPanel(self._art, self._pictures)
        ed.set_text.connect(self._on_text)
        ed.stepped.connect(self._on_step)
        #: what the button of a section does, by its title in each language it
        #: was shown in
        self._does: dict[str, Callable[[], None]] = {}
        ed.pressed.connect(
            lambda title: self._does.get(title, self.fill_camp)())
        col.addWidget(ed, 1)
        self._move = button(tr("save.page.move_to_storage"), "plain", 34)
        self._move.clicked.connect(self.move_item)
        self._sockets = button(tr("save.page.sockets"), "plain", 34)
        self._sockets.clicked.connect(self.change_sockets)
        self._dyes = button(tr("save.page.dyes"), "plain", 34)
        self._dyes.clicked.connect(self.change_dyes)
        #: with an empty slot chosen: what can go in it
        self._see_fits = button(tr("save.page.see_fits"), "plain", 34)
        self._see_fits.clicked.connect(lambda: self.show_kind(BAG))
        self._add_for = button(tr("save.page.add_for_slot"), "plain", 34)
        self._add_for.clicked.connect(self.add_for_slot)
        self._wear = button(tr("save.page.put_on"), "plain", 34)
        self._wear.clicked.connect(self.wear_item)
        self._remove = button(tr("save.page.remove"), "plain", 34)
        self._remove.clicked.connect(self.remove_item)
        rows = QVBoxLayout()
        rows.setContentsMargins(22, 4, 22, 8)
        rows.setSpacing(6)
        rows.addWidget(self._see_fits)
        rows.addWidget(self._add_for)
        rows.addWidget(self._move)
        looks = QHBoxLayout()
        looks.setSpacing(8)
        looks.addWidget(self._sockets)
        looks.addWidget(self._dyes)
        rows.addLayout(looks)
        both = QHBoxLayout()
        both.setSpacing(8)
        both.addWidget(self._wear)
        both.addWidget(self._remove)
        rows.addLayout(both)
        col.addLayout(rows)
        for w, then in ((self._see_fits, self._add_for),
                        (self._add_for, self._move),
                        (self._move, self._sockets),
                        (self._sockets, self._dyes), (self._dyes, self._wear),
                        (self._wear, self._remove)):
            QWidget.setTabOrder(w, then)
        return details

    def _build_side(self) -> QWidget:
        """The slots, the groups above them and the numbers below."""
        out = QWidget()
        side = QVBoxLayout(out)
        side.setContentsMargins(0, 4, 0, 6)
        side.setSpacing(5)
        self._groups = GroupBar(self._art)
        self._groups.setAccessibleName(tr("save.page.groups"))
        self._groups.chosen.connect(self._choose_group)
        side.addWidget(self._groups)
        #: shown while the lists only have what fits in an empty slot
        self._fits_row = QWidget()
        only = QHBoxLayout(self._fits_row)
        only.setContentsMargins(0, 2, 0, 2)
        only.setSpacing(12)
        self._fits_text = label("", "label", 14, bold=True, wrap=True)
        self._show_all = button(tr("save.page.show_all"), "plain", 28, 12)
        self._show_all.clicked.connect(self._look_at_all)
        only.addWidget(self._fits_text, 1)
        only.addWidget(self._show_all)
        self._fits_row.hide()
        side.addWidget(self._fits_row)
        self._list = SlotGrid(self._pictures, tr("save.page.items"),
                              art=self._art)
        self._list.chosen.connect(self._choose)
        self._list.doubleClicked.connect(lambda _i: self._wear_for_slot())
        side.addWidget(self._list, 1)
        self._found = label("", "dim", 12, wrap=True)
        side.addWidget(self._found)
        foot = QHBoxLayout()
        foot.setSpacing(12)
        self._group_name = label("", "", 14, bold=True)
        self._keys = label("", "dim", 13)
        self._seen = button(tr("save.page.mark_seen"), "plain", 28, 12)
        self._seen.clicked.connect(self.mark_seen)
        self._leftovers = button("", "plain", 28, 12)
        self._leftovers.clicked.connect(self.remove_leftovers)
        foot.addWidget(self._group_name)
        foot.addStretch(1)
        foot.addWidget(self._leftovers)
        foot.addWidget(self._seen)
        foot.addWidget(self._keys)
        side.addLayout(foot)
        self._room = _RoomText()
        side.addWidget(self._room)
        return out

    def _build_backups(self) -> QWidget:
        page, col = _scrolling()
        top = QHBoxLayout()
        top.setSpacing(12)
        top.addWidget(self._back_button(self.find_saves))
        self._kept_title = label("", "", 14, bold=True, wrap=True)
        parts.headline(self._kept_title)
        top.addWidget(self._kept_title, 1)
        col.addLayout(top)
        col.addSpacing(10)
        self._kept_text = label("", "dim", 13, wrap=True)
        col.addWidget(self._kept_text)
        col.addSpacing(12)
        self._kept = QVBoxLayout()
        self._kept.setSpacing(10)
        col.addLayout(self._kept)
        col.addStretch(1)
        return page

    @staticmethod
    def _back_button(do: Callable[[], None]) -> QPushButton:
        b = button(tr("save.page.all_saves"), "plain", 32, 13)
        b.setAccessibleName(tr("save.page.back_to_all_saves"))
        b.clicked.connect(lambda: do())
        return b

    def _build_bar(self) -> QWidget:
        """The bottom: the changes, and what just happened."""
        self._bar = QFrame()
        self._bar.setProperty("mm", "bar")
        col = QVBoxLayout(self._bar)
        col.setContentsMargins(36, 10, 22, 10)
        col.setSpacing(8)
        self._edits = QWidget()
        row = QHBoxLayout(self._edits)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        self._count = label("", "count", 14, bold=True)
        row.addWidget(self._count)
        self._see = PushButton(tr("save.page.show_changes"))
        self._see.clicked.connect(
            lambda: self._show_changes(self._changes.isHidden()))
        row.addWidget(self._see)
        row.addStretch(1)
        self._discard = PushButton(tr("save.page.discard"))
        self._discard.clicked.connect(self.discard)
        row.addWidget(self._discard)
        self._save = PrimaryPushButton(tr("save.page.save"))
        self._save.setMinimumWidth(110)
        self._save.clicked.connect(self.save)
        row.addWidget(self._save)
        for b in (self._see, self._discard, self._save):
            # a click leaves the focus, so what is typed is taken by
            # finish_typing(), which can say no
            b.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        col.addWidget(self._edits)
        self._said_row = QWidget()
        said = QHBoxLayout(self._said_row)
        said.setContentsMargins(0, 0, 0, 0)
        said.setSpacing(10)
        self._said = label("", "good", 13, wrap=True)
        said.addWidget(self._said, 1)
        self._said_do: Callable[[], None] = lambda: None
        self._said_button = button("", "plain", 28, 12)
        self._said_button.clicked.connect(lambda: self._said_do())
        said.addWidget(self._said_button, 0, Qt.AlignmentFlag.AlignTop)
        said.addStretch()
        self._said_row.hide()
        col.addWidget(self._said_row)
        self._working = IndeterminateProgressBar(start=False)
        self._working.setAccessibleName(tr("save.page.working"))
        self._working.hide()
        col.addWidget(self._working)
        self._changes, inner = _scrolling((0, 0, 8, 0), _ChangeList())
        self._changes.setAccessibleName(tr("save.page.list_of_changes"))
        self._lines = QVBoxLayout()
        self._lines.setSpacing(4)
        inner.addLayout(self._lines)
        inner.addStretch(1)
        self._changes.set_high(_ONE_LINE)
        self._changes.hide()
        col.addWidget(self._changes)
        return self._bar

    def _restyle(self) -> None:
        self.setStyleSheet(stylesheet())
        self.update()

    def _go(self, page: int) -> None:
        """Show one of the four pages, and the buttons that go with it."""
        self._pages.setCurrentIndex(page)
        self._edits.setVisible(page == EDITOR)
        self._changes.hide()
        self._see.setText(tr("save.page.show_changes"))
        listing = page in (STATE, SLOTS)
        self._choose_folder.setVisible(listing)
        self._refresh.setVisible(listing)
        self._own_folder.setVisible(listing and self._folder is not None)
        self._fit_bar()

    def _fit_bar(self) -> None:
        self._bar.setVisible(not self._edits.isHidden()
                             or not self._said_row.isHidden())

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._fit_wide()
        self._fit_kinds()
        self._fit_tools()
        self._fit_changes()

    def _fit_wide(self) -> None:
        """Whether the worn gear has room beside the bag. Else it is a part
        of its own."""
        wide = self.width() >= WIDE
        if wide == self._wide:
            return
        of_worn = self._part() == WORN
        self._wide = wide
        self._kind_buttons[WORN].setHidden(wide)
        if self._doc is None:
            return
        if self._kind == WORN or of_worn:
            self.show_kind(WORN)
        elif self._kind == BAG:
            self._worn.setVisible(wide)
            if self._at[BAG] is not None:
                self._forget_worn()
            elif self._at[WORN] is not None:
                self._show_item()

    def _fit_kinds(self) -> None:
        """Put the names of the parts closer to each other when they don't
        fit in a line, then leave out how many things each has, and go on in
        a second line when that isn't enough either."""
        room = self.width() - 36 - 22
        all_of = {kind: b for kind, b in self._kind_buttons.items()
                  if kind != EVERYTHING}

        def width(kind: str, few: bool, closer: int) -> int:
            b, now = all_of[kind], self._kind_texts[kind]
            text = b.fontMetrics().horizontalAdvance
            return b.sizeHint().width() - text(b.text()) + text(now[few]) \
                + 2 * (self._closer - closer)
        # the window needn't get wider than its smallest for them
        self._kind_row.setMinimumWidth(min(_NARROW, 22 + sum(
            width(kind, False, 0) + 8 for kind, b in all_of.items()
            if not b.isHidden())))
        for closer, few in _CLOSER:
            need = {kind: width(kind, few, closer) + 8
                    for kind, b in all_of.items() if not b.isHidden()}
            if sum(need.values()) - 8 <= room:
                break
        for kind, b in all_of.items():
            b.setText(self._kind_texts[kind][few])
            if closer != self._closer:
                b.setProperty("closer", closer)
                b.style().unpolish(b)
                b.style().polish(b)
                b.updateGeometry()
        self._closer = closer
        used, fit = -8, 0
        for kind in all_of:
            used += need.get(kind, 0)
            if used > room:
                break
            fit += 1
        first, second = self._kind_lines
        if fit == first.count() - 1:
            return
        for b in all_of.values():
            first.removeWidget(b)
            second.removeWidget(b)
        for n, b in enumerate(all_of.values()):
            line = first if n < fit else second
            line.insertWidget(line.count() - 1, b)

    def _fit_tools(self) -> None:
        room = self.width() - 36 - 22
        shown = [w for w in (self._places, self._add, self._size)
                 if not w.isHidden()]
        need = sum(w.sizeHint().width() + 8 for w in shown) + 200
        self._tool_row.setDirection(
            QBoxLayout.Direction.LeftToRight if need <= room
            else QBoxLayout.Direction.TopToBottom)

    def _show_free(self) -> None:
        """The free slots, behind what is in the bag or the storage. None
        when the game may show the bag as full."""
        doc, free = self._doc, 0
        if not self._search.text().strip() and self._group == K.ALL \
                and self._for is None:
            if self._kind == BAG and not doc.bag_note:
                free = doc.bag_size - max(doc.bag_used, doc.fill().split)
            elif self._kind == STORAGE and not doc.storage_note:
                free = doc.storage_size - doc.storage_used
        self._list.set_free(max(0, free))

    def event(self, e: QEvent) -> bool:
        if e.type() == QEvent.Type.LayoutRequest:
            self._fit_changes()         # a part needs more room, or less
        return super().event(e)

    def focusNextPrevChild(self, on: bool) -> bool:
        self._order_stops()
        return super().focusNextPrevChild(on)

    def _order_stops(self) -> None:
        """Tab goes through the parts as they are on screen. The slots, the
        groups and the settings are made anew all the time, and Qt puts what
        is new at the end; so this is done when Tab is pressed."""
        if self._doc is None or self._kind in _VIEWS:
            return
        stops = [w for part in (self._search, self._worn, self._groups,
                                self._list, self._editor, self._move)
                 for w in (part, *part.findChildren(QWidget))
                 if w.focusPolicy() & Qt.FocusPolicy.TabFocus]
        for a, b in pairwise(stops):
            QWidget.setTabOrder(a, b)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        # the game may have saved since
        if self._doc is None and self._pages.currentIndex() != BACKUPS:
            self.find_saves()

    # ── the worker ─────────────────────────────────────────────────────

    def _run(self, work: Callable[[Task], object],
             then: Callable[[Task], None]) -> None:
        """One call at a time: what starts one is off, or asks ``_tasks``,
        meanwhile."""
        if self._tasks:
            return
        task = Task(work, self)
        self._tasks.append(task)
        self._then = then
        for w in self._idle:
            w.setEnabled(False)
        # a slot of this object, so it runs on the UI thread
        task.finished.connect(self._ended)
        task.start()

    def _ended(self) -> None:
        if not self._tasks or not self._tasks[0].isFinished():
            return                          # may_close() was here already
        task = self._tasks.pop()
        self._writing = False
        for w in self._idle:
            w.setEnabled(True)
        self._working.stop()
        self._working.hide()
        self._state_bar.stop()
        if not self._closed:
            self._then(task)
            if self._old_language:
                self.retranslate_ui()
        task.deleteLater()

    def _wait_text(self, title: str, text: str = "") -> None:
        self._state(title, text)
        self._state_bar.show()
        self._state_bar.start()

    def _state(self, title: str, text: str = "") -> None:
        self._state_title.setText(title)
        self._state_text.setText(text)
        self._state_bar.hide()
        self._go(STATE)

    def _write(self, text: str, work: Callable[[Task], object],
               then: Callable[[Task], None]) -> None:
        """Something that writes files, with the page still there."""
        self._say(text, "label")
        self._working.show()
        self._working.start()
        self._writing = True
        self._run(work, then)

    def _failed(self, e: Exception, text: str, more: str = "",
                do: Callable[[], None] | None = None) -> None:
        if not isinstance(e, S.SaveProblem):
            _log("failed", e)
        self._say(str(e) if isinstance(e, S.SaveProblem) else text, "bad",
                  more, do)

    def may_close(self) -> bool:
        """Whether the app may close now. A save being written is finished
        first; it stays open when that failed, and asks before changes are
        lost."""
        if self._writing:
            task = self._tasks[0]
            for v in self._readers.values():    # it waits for these
                for t in _loading(v):
                    t.cancel()
            task.wait()
            failed = task.error is not None
            self._ended()
            if failed:
                return False
        self._editor.settle()
        # restarting asks before the window closes, which asks again
        if not self._drop:
            if not self._ask_drop(tr("save.page.close_ask"),
                                  tr("save.page.close_yes")):
                return False
            self._drop = self._doc is not None and bool(self._doc.changes())
        return True

    def in_use(self) -> bool:
        """Whether a save is being written, or has changes that aren't."""
        self._editor.settle()
        return self._writing or (
            self._doc is not None and bool(self._doc.changes()))

    def stay_open(self) -> None:
        """The app isn't closing after all: ask again the next time."""
        self._drop = False

    def stop(self, timeout_ms: int = 60000) -> bool:
        """End the threads; the page is going away."""
        self._closed = True
        for t in self.findChildren(Task):   # all of them, then wait for each
            t.cancel()
        ok = self._skills.stop(timeout_ms) and self._art.stop(timeout_ms)
        for v in self._readers.values():
            ok &= v.stop(timeout_ms)
        return end_threads(self._tasks, self._pictures, timeout_ms) and ok

    # ── the saves ──────────────────────────────────────────────────────

    def choose_folder(self) -> None:
        got = pick_directory(self.window(),
                             tr("save.page.choose_folder_title"))
        if got:
            self._look_in(got)

    def _look_in(self, folder: str | None) -> None:
        self._folder = folder
        self.find_saves()

    def find_saves(self) -> None:
        """List the saves (again)."""
        if self._tasks or self._closed:
            return
        self._doc = self._slot = None
        folder = self._folder
        self._say("")
        if self._pages.currentIndex() != SLOTS:
            self._wait_text(tr("save.page.looking_for_saves"))
        self._run(lambda _t: [S.summary(s) for s in S.find_slots(folder)],
                  self._found_saves)

    def _found_saves(self, task: Task) -> None:
        if task.error is not None:
            _log("saves not listed", task.error)
            self._state(tr("save.page.saves_not_listed"),
                        tr("save.page.saves_not_listed_text"))
            return
        got: list[S.Summary] = task.result or []
        if not got:
            self._state(
                tr("save.page.no_saves"),
                tr("save.page.no_saves_in_folder")
                if self._folder is not None else
                tr("save.page.no_saves_unknown_place")
                if S.default_save_folder() is None and not IS_LINUX else
                tr("save.page.no_saves_in_game_folder"))
            return
        for card in list(self._slots.cards):
            self._slots.drop(card)
        newest = max((s.saved for s in got if s.saved is not None),
                     default=None)
        for s in got:
            card = _SlotCard(s, len(got) > 1 and s.saved is not None
                             and s.saved == newest, self._slots)
            card.open.clicked.connect(
                lambda _c=False, slot=s.slot: self.open_save(slot))
            card.backups.clicked.connect(
                lambda _c=False, slot=s.slot: self.show_backups(slot))
            self._slots.add(card)
        self._slots.place()
        self._slots_title.setText(
            tr("save.page.pick_save") if self._folder is None else
            tr("save.page.pick_save_from_folder"))
        self._go(SLOTS)

    def open_save(self, slot: S.Slot) -> None:
        if self._tasks or self._closed:
            return
        game, cdmods, catalog = self.game()
        if catalog is None and self._catalog is not None \
                and self._catalog.game_dir == game:
            catalog = self._catalog

        def work(task: Task) -> tuple:
            cat, why = catalog, ""
            if cat is not None and (dlc_gate.changed(cat)
                                    or D.speaks_another(cat)):
                # the game was updated by now, or the app's language changed
                cat = None
            if game is None:
                cat, why = None, tr("save.page.no_game_folder")
            elif cat is None:
                try:
                    cat = D.load_catalog(game, cdmods=cdmods,
                                         cancelled=task.cancelled)
                except D.LoadCancelled:
                    raise
                except Exception as e:  # noqa: BLE001 - money still works
                    _log("items not read", e)
                    why = tr("save.page.items_not_read")
                    if isinstance(e, D.MakerError):
                        why += f" {e}"
            doc = S.open_save(slot, cat)
            danger = ""
            try:
                danger = doc.danger(task.cancelled)
            except D.LoadCancelled:
                raise
            except Exception as e:  # noqa: BLE001 - the save opens without it
                _log("quests not looked at", e)
            try:
                doc.read_ahead()
            except Exception as e:  # noqa: BLE001 - it is read when needed
                _log("not read ahead", e)
            try:                            # for what a click on gear shows
                book = Z.load(cat)
            except D.LoadCancelled:
                raise
            except Exception as e:  # noqa: BLE001 - the gear works without
                _log("stats not read", e)
                book = None
            return doc, cat, "\n".join(filter(None, (danger, why))), \
                S.game_running(), book

        self._say("")
        self._wait_text(tr("save.page.opening_save"),
                        "" if catalog or not game else
                        tr("save.page.opening_first_time"))
        garbage.collect()                   # of the save that was open
        self._run(work, self._opened)

    def _opened(self, task: Task) -> None:
        if task.error is not None:
            self._go(SLOTS)
            self._failed(task.error, tr("save.page.save_not_opened"))
            return
        doc, cat, why, running, book = task.result
        self._book = book
        if cat is None or cat is not self._catalog:
            self._catalog = cat
            self._pictures.use(cat)
            self._art.use(cat)
        if running:
            why = "\n".join(filter(None, (
                tr("save.page.game_is_open"), why)))
        self._doc, self._no_items = doc, cat is None
        self._put_back = None
        self._at = dict.fromkeys(_KINDS)
        self._at[MONEY] = MONEY_ROW
        self._group = K.ALL
        self._look_for(None)
        self._search.clear()
        for v in self._readers.values():
            v.forget()
        # what is read for the save before goes on for a moment
        self._reading = [k for k in self._reading
                         if self._readers[k].loading is not None]
        self._show_doc(why)
        self.show_kind(MONEY)
        self._after_edit()
        garbage.left()                      # the save that was open

    def _show_doc(self, why: str) -> None:
        """The page of the open save, with what to know about it."""
        doc = self._doc
        self._groups.show_groups(K.groups(self._catalog))
        self._groups.choose(self._group)
        self._notice_text.setText(why)
        self._notice.setVisible(bool(why))
        self._doc_name.setText(doc.name or doc.slot.label)
        slot, when = doc.slot.label, _when(doc.saved)
        self._doc_about.setText(
            tr("save.page.slot_saved_on", slot=slot, when=when)
            if doc.name and doc.saved else slot if doc.name else
            tr("save.page.saved_on", when=when) if doc.saved else "")
        self._go(EDITOR)

    def close_save(self) -> None:
        """Back to the list of saves."""
        if self._may_leave():
            self.find_saves()

    def _may_leave(self) -> bool:
        self._editor.settle()
        return not self._tasks and self._ask_drop(
            tr("save.page.leave_ask"),
            tr("save.page.leave_yes"))

    def _ask_drop(self, title: str, yes: str) -> bool:
        n = len(self._doc.changes()) if self._doc is not None else 0
        if not n:
            return True
        window = self.window()
        if not window.isVisible() or window.isMinimized():
            # it hides or minimizes while the game runs
            window.show()
            window.setWindowState(
                window.windowState() & ~Qt.WindowState.WindowMinimized
                | Qt.WindowState.WindowActive)
            window.raise_()
            window.activateWindow()
        box = look.warn(MessageBox(
            title, trn("save.page.unsaved", n), window))
        box.yesButton.setText(yes)
        box.cancelButton.setText(tr("save.page.go_back"))
        try:
            return bool(box.exec())
        finally:
            box.deleteLater()

    # ── the items ──────────────────────────────────────────────────────

    def show_kind(self, kind: str) -> None:
        """One part of the save: the money, the bag, the storage, what is
        worn, the skills, the map, the people or the Journal."""
        self._editor.settle()
        if kind == WORN and self._wide:     # it is beside the bag
            kind = BAG
            if self._at[WORN] is not None:
                self._at[BAG] = None
        if kind not in (*_PLACES, WORN):
            self._look_for(None)
        self._kind = kind
        # the storage is a part of the bag's
        of = self._kind_buttons[BAG if kind == STORAGE else kind]
        of.setChecked(True)
        self._tools.setVisible(kind in (*_PLACES, WORN))
        self._places.setVisible(kind in _PLACES)
        if kind in _PLACES:
            self._place_buttons[kind].setChecked(True)
        at = self.focusWidget()
        # what goes first: two of them side by side, even for a moment, would
        # push the window wider for good
        for part, on in sorted(((self._parts, kind not in _VIEWS),
                                (self._editor, kind not in _VIEWS),
                                (self._side, kind in _PLACES),
                                (self._worn, kind == WORN or
                                 kind == BAG and self._wide),
                                (self._mounts, kind == MOUNTS),
                                (self._camp, kind == CAMP),
                                (self._skills, kind == SKILLS),
                                (self._map, kind == MAP),
                                (self._people, kind == PEOPLE),
                                (self._journal, kind == JOURNAL),
                                (self._everything, kind == EVERYTHING)),
                               key=lambda x: x[1]):
            if not on and at is not None and part.isAncestorOf(at):
                # or Qt gives it to the first button of the page
                of.setFocus()
            part.setVisible(on)
        self._reading = [k for k in self._reading
                         if self._readers[k].loading is not None]
        if kind in self._readers:
            if kind not in self._reading:
                self._reading.append(kind)
            self._readers[kind].waits = self._reading[0] != kind
        if kind == SKILLS:
            self._skills.show_skills(self._doc.skills, self._catalog)
        elif kind == MOUNTS:
            self._mounts.show_mounts(self._doc, self._catalog)
        elif kind == CAMP:
            self._camp.show_camp(self._doc, self._catalog)
        elif kind == MAP:
            self._map.show_map(self._doc, self._catalog)
        elif kind == PEOPLE:
            self._people.show_people(self._doc, self._catalog)
        elif kind == JOURNAL:
            self._journal.show_journal(self._doc, self._catalog)
        elif kind == EVERYTHING:
            self._everything.show_everything(self._doc, self._catalog)
        self._list.setAccessibleName(tr(_KINDS[kind]))
        self._add.setVisible(kind == BAG or kind == STORAGE
                             and not self._doc.storage_note)
        self._show_place()
        self._fill_list()
        self._show_item()

    def _entries(self) -> dict[str, list[D.Entry]]:
        """The rows of the lists that match the search, and with an empty
        slot chosen only what goes in it."""
        doc, text = self._doc, self._search.text()
        leaves = {it.id for it in doc.making_room()}
        out: dict[str, list[D.Entry]] = {BAG: [], STORAGE: [], WORN: []}
        for it in doc.search(text, only_shown=True):
            if it.worn and G.who_of(it.worn_at) != self._worn.who:
                continue
            if self._for is not None and not it.worn \
                    and not G.goes_in(self._catalog, it.key, self._for):
                continue
            can = {s.name for s in it.settings}
            shown = doc.shown(it)
            line = _LINES[(it.count > 1 or S.COUNT in can,
                           bool(it.refine or S.REFINE in can),
                           not can and not it.worn)]
            out[_kind_of(it)].append(Slot(
                D.ITEMS, _row(it.id), it.title, line and tr(
                    line, count=f"{it.count:,}", level=it.refine), it.key,
                tag=tr("save.page.tag_added") if it.added else
                tr("save.page.tag_moved") if it.moved or not it.worn
                and it.id.startswith(S.ON_SOMEBODY) else
                tr("save.page.tag_moves") if it.id in leaves else "",
                count=it.count, refine=it.refine, look=shown,
                said=", ".join(filter(None, (
                    shown.kind, shown.new and tr("save.page.slot_new"),
                    shown.unread and tr("save.page.slot_unread"))))))
        if self._for is None and (
                money := self._money_entry(text)) is not None:
            out[BAG].insert(0, money)       # first, to be found at once
        return out

    def _money_entry(self, text: str) -> Slot | None:
        """The money's slot in the bag. The game has one there too, but where
        in the list it stands isn't known."""
        doc = self._doc
        if doc.coins is None:
            return None
        title, said = tr(_KINDS[MONEY]), S.money_text(doc.coins)
        name = f"{title} {said}".casefold()
        if not all(w in name for w in text.casefold().split()):
            return None
        look = doc.shown_money()
        return Slot(D.ITEMS, MONEY_ROW, title, said, S.COPPER,
                    count=look.count, look=look, said=look.kind)

    def _in_group(self, rows: list[D.Entry]) -> list[D.Entry]:
        """Those in the group that is looked at."""
        return rows if self._group == K.ALL or self._for is not None else \
            [e for e in rows if self._group in e.look.tabs]

    def _choose_group(self, key: int) -> None:
        self._group = key
        self._groups.choose(key)
        self._group_name.setText(self._groups.name_of(key))
        if self._for is not None:
            self._look_at_all()
        self._fill_list()
        if self._list.current_key() is None:
            self._list.scrollToTop()

    def _part(self) -> str:
        """The part that the chosen thing is in: the worn gear can be beside
        the bag."""
        if self._wide and self._kind == BAG and self._at[BAG] is None \
                and self._at[WORN] is not None:
            return WORN
        return self._kind

    def _changed_rows(self) -> set[int]:
        """Worn things can't be changed, so only the others have any."""
        doc = self._doc
        if self._kind not in _PLACES:
            return set()
        rows = {_row(it.id) for it in (
            doc.bag if self._kind == BAG else doc.storage)
            if it.changed or it.moved or it.id.startswith(S.ON_SOMEBODY)
            or it.id in doc.new_sockets | doc.new_dyes}
        if self._kind == BAG and doc.money is not None and doc.money.changed:
            rows.add(MONEY_ROW)
        return rows

    def _show_place(self) -> None:
        """How full the bag or the storage is, and what can move there."""
        doc, kind = self._doc, self._kind
        self._room.setVisible(kind in _PLACES)
        text = ""
        if kind == STORAGE:
            self._room.setText(_room_text(doc))
            text = size_button(doc)
        elif kind == BAG:
            self._room.setText(bag_text(doc))
            text = _bag_button(doc)
        self._size.setText(text)
        self._size.setVisible(bool(text))
        self._group_name.setText(self._groups.name_of(self._group))
        self._keys.setText(tr("save.page.key_items_number",
                              n=f"{len(doc.key_items):,}"))
        self._keys.setVisible(kind == BAG)
        self._seen.setVisible(kind in _PLACES and doc.marked > 0
                              and not doc.seen)
        row = self._at[kind]
        it = doc.item(_card_of(row)) if kind in _PLACES \
            and row is not None else None
        back = it is not None and it.moved
        self._move.setText(tr("save.page.move_back" if back
                              else "save.page.move_to_storage"))
        # not for what is worn or can only be looked at
        self._move.setVisible(back or self._part() == BAG
                              and row != MONEY_ROW and not (
            it is None and self._for is not None) and not (
            it is not None and (it.only_shown or row >= SPECIAL_ROW)))
        self._move.setEnabled(it is not None)
        self._show_deeds()
        n = len(doc.leftovers) if kind in _PLACES and not self._no_items \
            else 0
        self._leftovers.setText(tr("save.page.leftovers", n=f"{n:,}"))
        self._leftovers.setVisible(n > 0)
        self._show_free()
        self._fit_tools()                   # the buttons say something else

    def _show_deeds(self) -> None:
        """What can be done with the chosen thing: put it on or take it off,
        and take it out of the save."""
        card = self._card()
        empty = self._for is not None and not card
        self._see_fits.setVisible(empty and self._kind == WORN)
        self._add_for.setVisible(empty)
        it = self._doc.item(card) if card and card != S.MONEY else None
        self._sockets.setVisible(
            it is not None and not self._no_items
            and self._doc.most_sockets(card) > 0)
        self._dyes.setVisible(it is not None and not self._no_items
                              and self._doc.dyeable(card))
        # what can't be put on because of how it is now says why when asked
        self._wear.setText(tr("save.page.take_off" if it is not None
                              and it.worn else "save.page.put_on"))
        self._wear.setVisible(it is not None and (
            it.worn or not it.moved and self._catalog is not None
            and self._is_gear(it.key)))
        # what is worn only has to come off: it is too easy to delete it
        # when only that was meant
        self._remove.setVisible(it is not None and self._catalog is not None
                                and not (it.worn and self._doc.comes_off(
                                    card)))

    def _is_gear(self, key: int) -> bool:
        return any(G.fit(self._catalog, key, who).slots
                   for who in self._doc.wearers)

    def _fill_list(self) -> None:
        if self._doc is None:
            return
        lists = self._entries()
        self._filled = _keys(lists)
        looked = bool(self._search.text().strip())
        for kind, found in lists.items():
            n = len(found)
            if kind == BAG and not looked and self._for is None:
                # as many as fill its slots
                n = len(self._doc.bag) + sum(
                    e.key == MONEY_ROW for e in found)
            text = tr("save.page.kind_with_number", part=tr(_KINDS[kind]),
                      n=f"{n:,}")
            if kind in self._place_buttons:
                self._place_buttons[kind].setText(text)
            if kind in self._kind_buttons:
                self._kind_texts[kind] = text, tr(_KINDS[kind])
        everywhere = lists.get(self._kind, [])
        rows = self._in_group(everywhere) if self._kind in _PLACES \
            else everywhere
        self._list.entries.show(rows, self._changed_rows())
        self._fit_kinds()                   # how many there are is in them
        self._show_free()
        self._list.select(self._at[self._kind])
        if self._list.current_key() is None:
            self._list.scrollToTop()
        other = next((k for k in _PLACES if self._kind in _PLACES
                      and k != self._kind and lists[k]), "")
        arrows = self._doc.ammo
        lit = {e.key for e in lists[WORN]}
        if arrows is not None and _row(arrows.id) in {
                e.key for e in lists[BAG]}:
            lit.add(K.AMMO)
        text = "" if rows or self._kind == WORN and (
            lit or self._for is not None) else (
            self._none_fit(len(lists[other]) if other else 0)
            if self._for is not None and not looked else
            tr("save.page.nothing_here") if not looked else
            tr("save.page.no_such_name") if not other else
            tr("save.page.no_such_name_storage_has" if other == STORAGE
               else "save.page.no_such_name_bag_has",
               n=f"{len(lists[other]):,}"))
        if looked and len(everywhere) > len(rows):
            text = " ".join(filter(None, (
                "" if rows else tr("save.page.no_such_name"),
                tr("save.page.other_groups_have",
                   n=f"{len(everywhere) - len(rows):,}"))))
        if looked and self._wide and self._kind in _PLACES and lists[WORN]:
            # no button says it in a wide page
            text = " ".join(filter(None, (text, tr(
                "save.page.worn_has", n=f"{len(lists[WORN]):,}"))))
        self._found.setText(text)
        # the line below says it when there is no storage yet
        self._found.setVisible(bool(text) and not (
            self._kind == STORAGE and self._doc.storage_note))
        self._worn.title.setText(tr(_KINDS[WORN]))
        self._worn.show_gear(self._doc, self._catalog)
        self._worn.show_found(
            {self._worn_card(n) for n in lit} if looked else None,
            text if self._kind == WORN else "")

    # ── the stats of the worn gear, and sets of it ─────────────────────

    def _read_stats(self) -> None:
        """Read what the numbers are worked out from."""
        catalog = self._catalog
        if self._doc is None or catalog is None or self._tasks:
            return
        self._say(tr("save.page.stats_reading"), "label")
        self._working.show()
        self._working.start()
        self._run(lambda _t: Z.load(catalog),
                  lambda task: self._stats_read(catalog, task))

    def _stats_read(self, catalog: D.Catalog, task: Task) -> None:
        self._after_edit()                  # Save is off without changes
        self._say("")
        if task.error is not None:
            _log("stats not read", task.error)
        self._book = task.result
        self._worn.stats.read(catalog, task.result)
        if self._worn.on_stats:
            self._worn.stats.show_worn()

    def choose_build(self) -> None:
        """Ask which set of gear to put on."""
        if self._tasks or self._doc is None or self._catalog is None:
            return
        self._editor.settle()
        self._with_offers(self._ask_build)

    def _ask_build(self) -> None:
        doc = self._doc
        if doc is None or self._tasks or self._closed:
            return
        who = self._worn.who
        box = BuildDialog(doc, self._catalog, self._pictures, _MONTHS,
                          self.window(), self._build_of.get(who, ""), who)
        try:
            done = box.exec()
            build, refine, gear = box.build, box.refine, box.gear
            known = {o.piece.key for o in box.outcomes if o.why}
        finally:
            box.deleteLater()               # the window would keep it
        self._worn.build.setFocus()
        if not done:
            return
        self._build_of[who] = build.id
        left = doc.load_build(build, refine, gear, who)
        self._look_for(None)
        self._at[WORN] = self._at[BAG] = None
        self._fill_list()
        self._after_edit()
        self._show_item()
        said = [tr("save.page.build_done", build=build_name(build))]
        if left:
            said.append(tr("save.page.build_left", items=I.in_a_row(
                self._catalog.item_title(o.piece.key) for o in left)))
            said += dict.fromkeys(o.why for o in left
                                  if o.piece.key not in known)
        self._say(" ".join(said), "label" if left else "good")

    def _turned(self) -> None:
        """Another character's gear is looked at."""
        self._editor.settle()
        self._look_for(None)
        if self._part() == WORN or self._at[BAG] is None:
            self._at[WORN] = None
        self._fill_list()
        self._show_item()

    # ── an empty slot of the worn gear ─────────────────────────────────

    def _none_fit(self, others: int) -> str:
        """That nothing in this list goes in the empty slot, and how many
        things in the other one do."""
        stored = self._kind == STORAGE
        said = tr("save.page.none_fit_storage" if stored
                  else "save.page.none_fit_bag")
        return said if not others else " ".join((said, tr(
            "save.page.fit_in_bag" if stored else "save.page.fit_in_storage",
            n=f"{others:,}")))

    def _look_for(self, slot: int | None) -> None:
        """Have only what goes in this empty slot in the lists, or all there
        is. They have to be filled after it."""
        self._for = slot
        self._worn.look_for(slot)
        self._fits_row.setVisible(slot is not None)
        self._groups.setVisible(slot is None)
        if slot is not None:
            self._fits_text.setText(tr("save.page.only_fits",
                                       slot=self._worn.name_of(slot)))
            for kind in (BAG, STORAGE):     # what isn't listed isn't chosen
                it = self._doc.item(_card_of(at)) if (
                    at := self._at[kind]) is not None else None
                if it is None or not G.goes_in(self._catalog, it.key, slot):
                    self._at[kind] = None

    def _look_at_all(self) -> None:
        """All there is again, with what is chosen still chosen."""
        at = self._show_all.hasFocus()
        self._look_for(None)
        self._fill_list()
        self._show_item()
        if at:
            self._list.setFocus()

    def _slot_hint(self) -> str:
        """What there is to do about the empty slot."""
        said = tr("save.page.slot_empty", slot=self._worn.name_of(self._for))
        n = 0 if self._kind == WORN else self._list.entries.rowCount()
        return "\n\n".join((said, tr("save.page.slot_how"))) if n else said

    def _wear_for_slot(self) -> None:
        """A double click puts on what is looked for."""
        if self._for is not None and not self._wear.isHidden():
            self.wear_item()

    def _take_first(self) -> None:
        if self._kind in _PLACES and self._list.entries.rowCount():
            self._list.setCurrentIndex(self._list.entries.index(0))
            self._list.setFocus()
        elif not self._worn.isHidden() and (self._search.text().strip()
                                            or self._kind == WORN):
            row = self._worn.first_found()
            if row is not None:
                self._choose_worn(_row(row) if isinstance(row, str) else row)
                self._worn.take_focus()

    def _choose(self, row: int) -> None:
        if self._at[self._kind] != row:
            self._editor.settle()
            self._at[self._kind] = row
            self._forget_worn()
            self._show_item()

    def _forget_worn(self) -> None:
        """Only one thing is chosen where the worn gear is beside the bag."""
        if self._kind == BAG and self._wide:
            self._at[WORN] = None

    def _choose_worn(self, row: int | None) -> None:
        """Something worn, ``K.AMMO`` for the arrows, or None: the slot is
        empty."""
        self._editor.settle()
        if self._kind == BAG:
            self._at[BAG] = None
            self._list.select(None)
        self._at[WORN] = row
        slot = self._worn.empty() if row is None \
            and self._catalog is not None else None
        if slot == K.AMMO:                  # no arrows lie in the bag
            slot = None
        if slot != self._for:
            said = self._worn.said()
            self._look_for(slot)
            self._fill_list()
            self._worn.select(self._worn_card(row))
            if slot is not None or row is not None:
                self._show_item()
                return
            self._editor.show_hint(said)
        elif row is not None or slot is not None:
            self._show_item()
            return
        self._show_place()
        self._editor.dress(None)
        self._editor.show_hint(self._worn.said() or tr(
            "save.page.slot_empty", slot=self._worn.name_of(K.AMMO)))

    def _card(self) -> str:
        """The engine's id of what is shown in the details."""
        part = self._part()
        row = self._at[part]
        if row is None:
            return ""
        if part == WORN and row == K.AMMO:  # they lie in the bag
            arrows = self._doc.ammo
            return arrows.id if arrows is not None else ""
        return _card_of(row)

    @staticmethod
    def _worn_card(row: int | None) -> str | int | None:
        """What the drawing of the worn gear calls it."""
        return row if row in (None, K.AMMO) else _card_of(row)

    def _model(self) -> D.RecordModel | None:
        """What is chosen, as the mod maker shows an item."""
        doc, card = self._doc, self._card()
        notes: tuple[str, ...] = ()
        more: tuple[D.Section, ...] = ()
        if not card:
            return None
        row = MONEY_ROW if card == S.MONEY else _row(card)
        if row == MONEY_ROW:
            title, key, settings = tr("save.page.kind_money"), S.COPPER, ()
            about, note = tr("save.page.in_bag"), doc.money_note
            if doc.money is not None:
                settings = _coins(doc.money)
                slots, stack = doc.money_slots()
                if slots > 1:
                    notes = (tr("save.page.money_slots", slots=f"{slots:,}",
                                silver=f"{stack // 100:,}"),)
            if self._kind == MONEY:         # in the bag it is only a slot
                more = (place := _place_section(doc),
                        time := _time_section(doc), _stock_section(
                    doc, self._no_items and self.game()[0] is not None))
                self._does |= {place.title: self.go_to_camp,
                               time.title: self.change_time}
        else:
            it = doc.item(card)
            if it is None:
                return None
            title, key, note = it.title, it.key, it.note
            own = card.startswith(S.ON_SOMEBODY)
            if own and it.settings and not it.only_shown:
                note = ""
            elif it.only_shown or own and (card.startswith(H.RIDDEN) or
                                           not it.worn):
                # in the language of now
                note = "" if it.only_shown and it.settings else tr(
                    "save.save.item_only_shown" if it.only_shown else
                          "save.save.item_worn" if it.worn else
                          "save.save.item_taken_off")
            about = tr("save.page.wearing_next" if it.worn and not own else
                       "save.page.wearing_this" if it.worn else
                       "save.page.taken_off_next" if own and not
                       it.only_shown else
                       "save.page.in_storage" if it.stored else
                       "save.page.special_good"
                       if it.only_shown == K.SPECIAL_GOODS else
                       "save.page.key_item" if it.only_shown else
                       "save.page.in_bag")
            if it.moved or own and it.stored:
                about = tr("save.page.moves_to_storage")
            elif it.id in {x.id for x in doc.making_room()}:
                about = tr("save.page.moves_for_rewards")
            if it.added:
                if not it.worn and not it.only_shown:
                    about = tr("save.page.new_in_storage" if it.stored else
                               "save.page.new_in_bag")
                note = "" if it.settings or doc.most_sockets(card) else \
                    note if it.only_shown else \
                    tr("save.page.nothing_to_choose")
                notes = (it.about,) if it.about else ()
            shown = doc.shown(it)
            if shown.colour != K.KEY and not shown.unread \
                    and (told := K.describe(self._catalog, it.key)):
                notes = (*notes, told)
            settings = tuple(replace(s, hint=" ".join(filter(None, (tr(
                _HINTS[s.name], lowest=s.lo, highest=f"{s.hi:,}"),
                # the engine's own is about the slots it takes
                s.name == S.COUNT and shown.slots > 1
                and (s.changed or it.added) and s.hint))))
                for s in it.settings)
            if self._no_items and not own:
                note = tr("save.page.only_money_now")
        shows = D.Card(D.ITEM_CARD, title, settings=settings)
        return D.RecordModel(
            D.ITEMS, row, title, about,
            (D.Section(note or tr("save.page.can_change"), (shows,)), *more),
            item_key=key, notes=notes)

    def _show_item(self) -> None:
        self._show_place()
        self._worn.select(self._worn_card(self._at[WORN])
                          if self._part() == WORN else None)
        m = self._model()
        self._dress()
        if m is None:
            self._editor.show_hint(
                tr("save.page.pick_something") if self._for is None
                else self._slot_hint())
        else:
            self._editor.show_record(m, {})
            self._tell()

    def _tell(self) -> None:
        """What the chosen thing gives, under what can be changed on it."""
        it = self._doc.item(self._card())
        self._editor.tell(told(self._book, it) if it is not None else None)

    def _dress(self) -> None:
        if self._kind == BAG and self._card() == S.MONEY:
            self._editor.dress(self._doc.shown_money())
            return
        it = self._doc.item(self._card())
        self._editor.dress(self._doc.shown(it) if it is not None else None)

    # ── changing ───────────────────────────────────────────────────────

    def _on_text(self, card: str, name: str, text: str) -> None:
        s = self._model().setting(card, name)
        self._edit(s, lambda: D.parse_text(s, text))

    def _on_step(self, card: str, name: str, n: int) -> None:
        self._editor.settle()
        s = self._model().setting(card, name)
        self._edit(s, lambda: max(s.lo, min(s.hi, s.value + n * s.step)))

    def _edit(self, s: D.Setting, new: Callable[[], int]) -> None:
        self._say("")
        try:
            card, name, value = self._card(), s.name, new()
            if name in (SILVER, COPPER):
                silver, copper = divmod(self._doc.money.value, 100)
                value = value * 100 + copper if name == SILVER \
                    else silver * 100 + value
                name = S.MONEY
            elif name.startswith(U.CARD):
                card, name = name, S.COUNT
            self._doc.set(card, name, value)
        except (D.MakerError, S.SaveProblem) as e:
            self._say(str(e), "bad")
        self._after_edit()

    def _after_edit(self) -> None:
        """Bring everything on screen in step with the changes."""
        now = self._doc.changes()
        if self._for is not None and self._doc.taken(self._for):
            self._look_at_all()             # something is in it now
        self._camp_said = self._camp_said and self._doc.moves_camp
        n = len(now)
        self._count.setText(_changes(n) if n else tr("save.page.no_changes"))
        mark(self._count, "mm", "count" if n else "dim")
        self._see.setEnabled(n > 0 or not self._changes.isHidden())
        self._discard.setEnabled(n > 0)
        self._save.setEnabled(n > 0)
        for kind in (*_PLACES, WORN):
            at = self._at[kind]
            if at in (None, MONEY_ROW):     # that is K.AMMO too
                continue
            it = self._doc.item(_card_of(at))
            if it is None or _kind_of(it) != kind:
                self._at[kind] = None       # it was undone, or moved
                if kind == WORN and it is not None and _kind_of(it) == BAG \
                        and self._kind == BAG and self._at[BAG] is None:
                    self._at[BAG] = at
                    self._list.select(at)
                self._show_item()
        if self._at[WORN] == K.AMMO and self._doc.ammo is None:
            self._at[WORN] = None
            self._show_item()
        self._show_place()
        lists = self._entries()
        rows = lists.get(self._kind, [])
        if self._kind in _PLACES:
            rows = self._in_group(rows)
        drawn = self._worn.show_gear(self._doc, self._catalog)  # its arrows
        if _keys(lists) != self._filled or drawn \
                and self._search.text().strip():
            self._fill_list()
        self._list.entries.renew(rows)
        self._list.entries.set_changed(self._changed_rows())
        m = self._model()
        shown = self._editor.model
        if m is not None and shown is not None and \
                (m.key, m.internal) != (shown.key, shown.internal):
            self._show_item()               # it moves now, or no more
        elif m is not None:
            self._dress()
            self._editor.refresh(m, {})
            self._tell()
        if self._kind == SKILLS:
            self._skills.refresh()
        elif self._kind == MOUNTS:
            self._mounts.refresh()
        elif self._kind == CAMP:
            self._camp.refresh()
        elif self._kind == MAP:
            self._map.refresh()
        elif self._kind == PEOPLE:
            self._people.refresh()
        elif self._kind == JOURNAL:
            self._journal.refresh()
        elif self._kind == EVERYTHING:
            self._everything.refresh()
        if not self._changes.isHidden():
            self._list_changes(now)
        if went := self._doc.went():
            self._say(went, "label")

    def _on_completed(self, before: tuple) -> None:
        """All that can be completed was put in the changes."""
        self._put_back = before
        self._kind_buttons[EVERYTHING].setFocus()   # its button is off now
        self._after_edit()
        said = tr("save.page.all_in_changes")
        self._say(f"{said} {self._new_place()}".rstrip(), "good",
                  tr("save.page.take_back"), self._take_back)

    def _take_back(self) -> None:
        self._doc.bring_back(self._put_back)
        self._after_edit()
        self._say(tr("save.page.changes_as_before"), "label")

    def go_to_camp(self) -> None:
        """Put the character in the camp, or take that back."""
        self._editor.settle()
        on = not self._doc.goes_to_camp
        try:
            self._doc.go_to_camp(on)
        except S.SaveProblem as e:
            self._say(str(e), "bad")
            return
        self._after_edit()
        if on:
            city = self._doc.camp_place.spot is L.CITY
            self._say(tr("save.page.goes_to_camp_city" if city else
                         "save.page.goes_to_camp_hill"),
                      "good", tr("save.page.take_back"), self.go_to_camp)
        else:
            self._say(tr("save.page.character_not_moved"), "label")

    def change_time(self) -> None:
        """Ask which hour the time is moved on to, or take that back."""
        self._editor.settle()
        doc = self._doc
        if doc.time_next is not None:
            doc.move_time(None)
            self._after_edit()
            self._say(tr("save.page.time_stays"), "label")
            return
        if self._tasks:
            return
        box = TimeDialog(doc, self.window())
        try:
            if not box.exec():
                return
            hour = box.hour
        finally:
            box.deleteLater()
        try:
            doc.move_time(hour)
        except S.SaveProblem as e:
            self._say(str(e), "bad")
            return
        self._after_edit()
        self._say(tr("save.page.time_moved", time=f"{hour:02d}:00"), "good",
                  tr("save.page.take_back"), self.change_time)

    def _on_told(self, text: str) -> None:
        """Something was done in the Journal."""
        moves = self._new_place()
        if moves and not self._doc.goes_to_camp \
                and not self._doc.why_not_go():
            self._say(f"{text} {moves}", "good",
                      tr("save.page.move_character"),
                      self.go_to_camp)
        else:
            self._say(f"{text} {moves}".rstrip())

    def _new_place(self) -> str:
        """That the changes move the camp, said once, or ""."""
        moves = self._doc.moves_camp
        said, self._camp_said = self._camp_said, moves
        if not moves or said:
            return ""
        return tr("save.page.camp_moves_city"
                  if self._doc.camp_place.spot is L.CITY else
                  "save.page.camp_moves_hill")

    def fill_camp(self) -> None:
        """Fill up the camp's resources."""
        self._editor.settle()
        was = {card: s.value for card, s in self._doc.stock.items()}
        self._doc.fill_stock()
        self._kind_buttons[self._kind].setFocus()   # the button is off now
        self._after_edit()
        self._say(tr("save.page.filled"), "good",
                  tr("save.page.take_back"), lambda: self._unfill(was))

    def _unfill(self, was: dict[str, int]) -> None:
        """Only these, as something else may have been changed since."""
        for card, n in was.items():
            self._doc.set(card, S.COUNT, n)
        self._after_edit()
        self._say(tr("save.page.resources_as_before"), "label")

    def _on_renamed(self) -> None:
        """The Journal's switch was turned."""
        if self._doc is not None and not self._changes.isHidden():
            self._list_changes(self._doc.changes())

    # ── adding an item ─────────────────────────────────────────────────

    def add_item(self) -> None:
        """Ask which one, after reading what can be added if need be."""
        doc = self._doc
        if self._tasks or doc is None:
            return
        self._editor.settle()
        why = tr("save.page.cant_add_unread") if self._no_items \
            else doc.cant_add()
        if why:
            self._say(why, "bad")
            return
        self._say("")
        self._adding = _PLACES.get(self._kind, I.BAG)
        self._with_offers(self._pick_item)

    def add_for_slot(self) -> None:
        """Ask for something new for the empty slot, and put it on."""
        doc, slot = self._doc, self._for
        if self._tasks or doc is None or slot is None:
            return
        if why := doc.cant_add():
            self._say(why, "bad")
            return
        self._say("")
        self._adding = S.WORN
        self._with_offers(lambda: self._pick_item(slot))

    def _with_offers(self, then: Callable[[], None]) -> None:
        """Do this once it is known what can be added."""
        doc = self._doc
        if I.known_offers(self._catalog) is not None:
            then()
            return
        self._say(tr("save.page.reading_offers"), "label")
        self._working.show()
        self._working.start()
        self._run(lambda _t: doc.read_offers(),
                  lambda task: self._offers_read(task, then))

    def _offers_read(self, task: Task, then: Callable[[], None]) -> None:
        self._after_edit()                  # Save is off without changes
        if task.error is not None:
            if isinstance(task.error, D.MakerError):
                self._say(str(task.error), "bad")
            else:
                self._failed(task.error, tr("save.page.offers_not_read"))
            return
        self._say("")
        QTimer.singleShot(0, self, then)

    def _pick_item(self, slot: int | None = None) -> None:
        if self._doc is None or self._tasks or self._closed:
            return
        picker = AddPicker(
            self._doc, self._catalog, self._pictures, self.window(),
            self._adding, slot, "" if slot is None else
            self._worn.name_of(slot))
        try:
            picker.exec()
            card = picker.card
        finally:
            picker.deleteLater()            # the window would keep it
        # the button lost it while the worker was at it
        (self._list if card else self._add if slot is None
         else self._add_for).setFocus()
        if card:
            self._go_to(card)
            self._after_edit()
            it = self._doc.item(card)
            if slot is not None:
                self._say(tr("save.page.added_and_worn", item=it.title))
                return
            self._say(tr("save.page.goes_to_place", item=it.title, place=tr(
                "save.page.key_items")) if it.only_shown else
                tr("save.page.added_to_storage" if it.stored else
                   "save.page.added_to_bag", item=it.title))

    def change_sockets(self) -> None:
        """Ask what is to be in the sockets of what is chosen."""
        card = self._card()
        if self._tasks or self._doc is None or not card:
            return
        self._editor.settle()
        if why := self._doc.why_not_sockets(card):
            self._say(why, "bad")
            return
        self._say("")
        self._with_offers(lambda: self._ask_sockets(card))

    def _ask_sockets(self, card: str) -> None:
        if self._doc is None or self._tasks or self._closed \
                or self._doc.item(card) is None:
            return
        box = SocketDialog(self._doc, self._catalog, self._pictures, card,
                           self.window())
        try:
            done = box.exec()
        finally:
            box.deleteLater()               # the window would keep it
        self._sockets.setFocus()
        if done:
            self._after_edit()
            self._show_item()
            # it may be as it was in the save again
            if any(c.id == f"{card}|{S.SOCKETS}"
                   for c in self._doc.changes()):
                self._say(tr("save.page.sockets_changed",
                             item=self._doc.item(card).title))

    def change_dyes(self) -> None:
        """Ask how what is chosen is to be dyed."""
        card = self._card()
        if self._tasks or self._doc is None or not card:
            return
        self._editor.settle()
        self._say(tr("save.page.dyes_reading"), "label")
        self._working.show()
        self._working.start()
        catalog = self._catalog
        self._run(lambda _t: Y.load_dyes(catalog),
                  lambda task: self._offers_read(
                      task, lambda: self._ask_dyes(card)))

    def _ask_dyes(self, card: str) -> None:
        if self._doc is None or self._tasks or self._closed \
                or self._doc.item(card) is None:
            return
        if why := self._doc.why_not_dye(card):
            self._say(why, "bad")
            return
        doc = self._doc
        box = DyeDialog(doc, self._catalog, card, self.window())
        try:
            done = box.exec()
        finally:
            box.deleteLater()               # the window would keep it
        if self._doc is not doc:
            return
        self._dyes.setFocus()
        if done:
            self._after_edit()
            self._show_item()
            if card in self._doc.new_dyes:
                self._say(tr("save.page.dyes_changed",
                             item=self._doc.item(card).title))

    def mark_seen(self) -> None:
        """Take the "!" from everything in the bag and the storage."""
        self._editor.settle()
        self._doc.mark_seen()
        self._after_edit()
        self._show_item()
        self._list.setFocus()               # the button is gone
        self._say(tr("save.page.marked_seen"))

    def move_item(self) -> None:
        """Move what is chosen to the storage, or take that back."""
        self._editor.settle()
        card = self._card()
        it = self._doc.item(card)
        if it is None:
            return
        try:
            if it.moved:
                self._doc.undo(f"{card}|{S.MOVED}")
            else:
                self._doc.move(card)
        except S.SaveProblem as e:
            self._say(str(e), "bad")
            return
        self._list.setFocus()
        self._after_edit()
        self._say(tr("save.page.stays_in_bag" if it.moved else
                     "save.page.goes_to_storage", item=it.title),
                  "label" if it.moved else "good")

    def _do(self, deed: Callable[[], None]) -> bool:
        """Change something about what is chosen, or say why that can't
        be."""
        try:
            deed()
        except S.SaveProblem as e:
            self._say(str(e), "bad")
            return False
        return True

    def _follow(self, card: str) -> None:
        """Show what is chosen where it is now, or nothing when it is
        gone."""
        part = self._part()
        self._at[part] = None
        it = self._doc.item(card)
        if it is not None:
            there = _kind_of(it)
            if there == WORN and self._wide and self._kind == BAG:
                self._at[BAG] = None
            if there == self._kind or there == WORN and self._wide:
                self._at[there] = _row(card)
        self._list.setFocus()               # the button may be gone
        self._after_edit()
        self._show_item()

    def wear_item(self) -> None:
        """Put what is chosen on, after asking where when there is more than
        one slot for it, or take it off."""
        self._editor.settle()
        card = self._card()
        it = self._doc.item(card)
        if it is None:
            return
        if it.worn:
            if self._do(lambda: self._doc.take_off(card)):
                self._follow(card)
                self._go_to(card)           # so that it is seen there
                self._say(self._what_came(card, it.title))
            return
        slots = self._doc.wear_slots(card, self._worn.who)
        if self._for in slots:              # it was looked for this one
            self.wear_in(card, self._for)
            return
        if len(slots) < 2:
            self.wear_in(card, None)
            return
        menu = QMenu(self)
        for slot in slots:
            now = self._doc.wearing(slot)
            name = self._worn.name_of(slot)
            menu.addAction(tr("save.page.slot_empty", slot=name)
                           if now is None else tr(
                "save.page.slot_holds", slot=name, item=now.title)
                ).triggered.connect(
                    lambda _c=False, s=slot: self.wear_in(card, s))
        menu.aboutToHide.connect(menu.deleteLater)
        menu.popup(self._wear.mapToGlobal(self._wear.rect().topLeft()))

    def wear_in(self, card: str, slot: int | None) -> None:
        """Put something on in this slot, or in the only one there is."""
        title = self._doc.item(card).title
        there = {it.id for it in self._doc.storage}
        if self._do(lambda: self._doc.wear(card, slot, self._worn.who)):
            self._follow(card)
            if self._card() != card:        # from where it isn't shown
                self._go_to(card)
            self._say(" ".join((self._what_came(card, title), *(
                tr("save.page.off_to_storage", item=it.title)
                for it in self._doc.storage if it.id not in there))))

    def _what_came(self, card: str, title: str) -> str:
        """What putting something on or taking it off comes to."""
        if not any(c.id.startswith(f"{card}|") for c in self._doc.changes()):
            return tr("save.page.as_in_save", item=title)
        it = self._doc.item(card)
        if it.worn:
            return tr("save.page.is_put_on", item=title)
        if it.only_shown:
            return tr("save.page.goes_to_place", item=title, place=tr(
                "save.page.special_good" if it.only_shown == K.SPECIAL_GOODS
                else "save.page.key_items"))
        return tr("save.page.off_to_storage" if it.stored else
                  "save.page.goes_to_bag", item=title)

    def remove_item(self) -> None:
        """Take what is chosen out of the save for good."""
        self._editor.settle()
        card = self._card()
        it = self._doc.item(card)
        if it is None:
            return
        if why := self._doc.why_not_remove(card):
            self._say(why, "bad")
            return
        # a quest may wait for some, and nobody sells them
        if not it.added and not self._ask(
                tr("save.page.remove_ask", item=it.title), " ".join((
                    tr("save.page.remove_text"),
                    tr("save.page.remove_key" if self._doc.asks_first(card)
                       else "save.page.remove_backup"))),
                tr("save.page.remove")):
            return
        if self._do(lambda: self._doc.remove(card)):
            self._follow(card)
            self._say(tr("save.page.undone_new" if it.added else
                         "save.page.is_removed", item=it.title), "label")

    def remove_leftovers(self) -> None:
        """Take out all that isn't in the game's list of items."""
        self._editor.settle()
        things = self._doc.leftovers
        if not things:
            return
        some = in_a_row([it.title for it in things[:8]]) if len(
            things) < 9 else tr("save.save.list_more", names=in_a_row(
                [it.title for it in things[:8]]), n=f"{len(things) - 8:,}")
        if not self._ask(tr("save.page.leftovers_ask"), tr(
                "save.page.leftovers_text", items=some),
                tr("save.page.remove")):
            return

        def deed() -> None:
            for it in things:
                self._doc.remove(it.id)
        was, card = self._doc.changes_now(), self._card()
        if not self._do(deed):
            self._doc.bring_back(was)
        elif card and self._doc.item(card) is None:
            self._follow(card)
        else:
            self._after_edit()

    def _ask(self, title: str, text: str, yes: str) -> bool:
        box = look.warn(MessageBox(title, text, self.window()))
        box.yesButton.setText(yes)
        box.cancelButton.setText(tr("save.page.go_back"))
        try:
            return bool(box.exec())
        finally:
            box.deleteLater()

    def change_size(self) -> None:
        """Give the storage all its slots, take that back, or only out of the
        changes."""
        doc = self._doc
        self._editor.settle()
        now = doc.camp_change
        full = not doc.camp_is_mine if now is None else not now
        if now is None:
            if why := doc.why_not_full() if full else doc.why_not_small():
                self._say(why, "bad")
                return
            box = CampDialog(doc, full, "", self.window())
            try:
                if not box.exec():
                    return
            finally:
                box.deleteLater()
        try:
            doc.set_camp(full)
        except S.SaveProblem as e:
            self._say(str(e), "bad")
            return
        self._after_edit()
        slots = f"{doc.storage_next:,}"
        if now is not None:
            self._say(tr("save.page.storage_stays", n=slots), "label")
        elif full:
            self._say(tr("save.page.storage_grows", n=slots))
        else:
            self._say(tr("save.page.storage_goes_back", n=slots))

    def change_bag(self) -> None:
        """Ask how big the bag is to be. The mod for more than the game
        gives can be saved from there too."""
        doc = self._doc
        self._editor.settle()
        if self._tasks:
            return
        try:
            box = BagDialog(doc, self._save_mod, self._no_mod(),
                            self.window())
        except S.SaveProblem as e:
            self._say(str(e), "bad")
            return
        try:
            if not box.exec():
                return
            slots = box.slots
        finally:
            box.deleteLater()
        self._set_bag(slots)

    def _no_mod(self) -> str:
        """Why no mod can help here, or ""."""
        game = self.game()[0]
        return tr("save.page.mod_not_on_mac") \
            if game is not None and is_mac_game(game) else ""

    def _save_mod(self) -> Path | None:
        """Ask where the mod is to go, and save it there."""
        to = pick_new_file(
            self.window(), tr("save.page.bag_save_mod", mod=B.MOD_NAME),
            B.MOD_FILE, "Mod (*.json)")
        if not to:
            return None
        B.save_mod(Path(to))
        return Path(to)

    def _set_bag(self, slots: int) -> None:
        doc = self._doc
        try:
            doc.set_bag_size(slots)
        except (S.SaveProblem, D.MakerError) as e:
            self._after_edit()
            self._say(str(e), "bad")
            return
        self._after_edit()
        if doc.bag_change:
            self._say(tr("save.page.bag_grows", n=f"{slots:,}"))
        else:
            self._say(tr("save.page.bag_stays", n=f"{slots:,}"), "label")

    # ── the list of changes ────────────────────────────────────────────

    def _show_changes(self, on: bool) -> None:
        self._editor.settle()
        self._changes.setVisible(on)
        self._see.setText(tr("save.page.hide_changes" if on else
                             "save.page.show_changes"))
        self._after_edit()

    def _list_changes(self, now: list[S.Change]) -> None:
        _clear(self._lines)
        for c in now:
            line = ChangeLine()
            line.show_change(c.text, "")
            line.undo.clicked.connect(
                lambda _x=False, i=c.id: self._undo(i))
            line.undo.setVisible(not c.follows)
            line.go.clicked.connect(
                lambda _x=False, card=c.card: self._go_to(card))
            self._lines.addWidget(line)
            line.show()                     # or it has no height yet, below
        self._fit_changes()

    def _fit_changes(self) -> None:
        if self._changes.isHidden():
            return
        w = max(200, self.width() - 70)
        h = sum(self._lines.itemAt(i).widget().height_at(w)
                + self._lines.spacing() for i in range(self._lines.count()))
        # what the rest of the page can spare
        self._bar.layout().activate()
        free = self.height() + self._changes.minimumHeight() \
            - self.layout().minimumSize().height()
        if not self._said_row.isHidden():   # the lines after its first
            free -= max(0, self._said_row.heightForWidth(
                self._edits.width()) - self._said_row.minimumSizeHint(
                ).height())
        # in a low window the lists above need some of it
        room = max(64, min(170, self.height() // 4,
                           (self.height() - 400) // 3))
        high = min(room, h + 2, max(_ONE_LINE, free))
        if high != self._changes.high:
            self._changes.set_high(high)

    def _undo(self, change: str) -> None:
        self._say("")
        def count() -> int:
            # what only follows from others needn't be told
            return sum(not c.follows for c in self._doc.changes())
        n = count()
        try:
            self._doc.undo(change)
        except S.SaveProblem as e:
            self._say(str(e), "bad")
            return
        more = n - count() - 1
        said = trn("save.page.undone_too", more) if more > 0 else ""
        if said := " ".join(filter(None, (said, self._doc.went()))):
            self._say(said, "label")
        self._after_edit()

    def _go_to(self, card: str) -> None:
        """Show what a change is on: the money, the camp and its resources,
        the bag's size, a skill, the map, somebody, the Journal, or something
        in the bag or the storage."""
        if kind := {S.MONEY: MONEY, L.CARD: MONEY,
                    TM.CARD: MONEY, C.CARD: STORAGE,
                    B.CARD: BAG, S.SEEN: BAG}.get(card):
            self.show_kind(kind)
            if card == L.CARD:
                self._editor.go_to(tr(PLACE))
            elif card == TM.CARD:
                self._editor.go_to(tr(TIME))
            return
        if card.startswith(U.CARD):
            self.show_kind(MONEY)
            self._editor.go_to(f"{D.ITEM_CARD}/{card}")
            return
        if card.startswith(T.CARD):
            self.show_kind(SKILLS)
            self._skills.show_change(card)
            return
        if card.startswith(M.CARD):
            self.show_kind(MAP)
            self._map.go_to(card)
            return
        if self._camp.part_of(card):
            self.show_kind(CAMP)
            self._camp.go_to(card)
            return
        if card.startswith(H.CARD):
            self.show_kind(MOUNTS)
            self._mounts.go_to(card)
            return
        if card.startswith(P.CARD):
            self.show_kind(PEOPLE)
            self._people.go_to(card)
            return
        if card.startswith((N.CARD, FI.CARD)):
            self.show_kind(JOURNAL)
            self._journal.go_to(card)
            return
        it = self._doc.item(card)
        kind = _kind_of(it) if it is not None else BAG
        if self._for is not None:
            self._look_for(None)
            self._fill_list()
        if it is not None:
            if it.worn:
                self._worn.turn_to(G.who_of(it.worn_at))
            self._at[kind] = _row(card)
            if kind == BAG:
                self._at[WORN] = None
            if self._group not in (K.ALL, *self._doc.shown(it).tabs):
                self._group = K.ALL
                self._groups.choose(K.ALL)
                self._show_place()
                self._fill_list()
        if self._kind != kind or it is not None and \
                self._list.entries.index_of(self._at[kind]).row() < 0:
            self._search.clear()
        self.show_kind(kind)

    def discard(self) -> None:
        self._editor.settle()
        self._put_back = self._doc.discard()
        self._after_edit()
        self._show_item()                   # a number that wasn't taken too
        self._say(tr("save.page.discarded"), "label",
                  tr("save.page.bring_back"), self._bring_back)

    def _bring_back(self) -> None:
        self._doc.bring_back(self._put_back)
        self._say(tr("save.page.changes_back"))
        self._after_edit()

    # ── saving ─────────────────────────────────────────────────────────

    def save(self) -> None:
        doc = self._doc
        bad = self._editor.finish_typing()
        if bad:
            self._say(tr("save.page.fix_first", field=bad), "bad")
            return
        if not doc.changes():
            return
        names = self._journal.hold_names()  # nobody waits for those
        reading = {k: of for k, v in self._readers.items()
                   if (of := [t for t in _loading(v) if t not in names])}
        waits = [t.over for t in (*chain(*reading.values()), *names)]
        text = tr("save.page.saving")

        def work(task: Task) -> tuple[S.OpenSave, S.Backup]:
            # not two at the game's files
            for over in waits:
                over.wait()
            if reading:
                task.progress.emit(0, text)
            return S.save(doc)
        self._write(
            tr("save.page.saving_waits",
               what=_joined("save.page.and_joined",
                            [tr(_WAITED[k]) for k in reading]))
            if reading else text, work, self._saved)
        self._tasks[0].progress.connect(self._goes_on)

    def _goes_on(self, _n: int, text: str) -> None:
        if self._writing:
            self._say(text, "label")

    def _saved(self, task: Task) -> None:
        e = task.error
        if e is not None:
            self._journal.go_on_with_names()
        if isinstance(e, S.SaveChanged):
            self._failed(e, "", tr("save.page.open_again"), self._open_again)
            return
        if e is not None:
            self._failed(e, tr("save.page.save_failed"))
            return
        places = {kind: self._doc.place_of(_card_of(at))
                  for kind in (*_PLACES, WORN)
                  # MONEY_ROW is K.AMMO too
                  if (at := self._at[kind]) not in (None, MONEY_ROW)}
        self._map.saved(self._doc)
        self._doc, _backup = task.result
        garbage.left()                      # the save before
        self._put_back = None
        for kind, at in places.items():     # places move up for a new item
            card = self._doc.in_slot(*at) if at is not None and (
                at[1] == S.WORN) == (kind == WORN) and (
                at[1] == _PLACES[STORAGE]) == (kind == STORAGE) else None
            self._at[kind] = _row(card) if card else None
        self.show_kind(self._kind)
        self._journal.go_on_with_names()
        self._show_changes(False)
        said = [tr("save.page.saved_in", slot=self._doc.slot.label),
                tr("save.page.find_it_in_game"), tr(_STEAM)]
        self._say(" ".join(said), "good", tr("save.page.show_backups"),
                  self._backups_of_open)

    def _open_again(self) -> None:
        if self._ask_drop(tr("save.page.open_again_ask"),
                          tr("save.page.open_again")):
            slot, self._doc = self._doc.slot, None
            self.open_save(slot)

    # ── backups ────────────────────────────────────────────────────────

    def _backups_of_open(self) -> None:
        if self._may_leave():
            self.show_backups(self._doc.slot)

    def show_backups(self, slot: S.Slot) -> None:
        if self._tasks or self._closed:
            return
        self._doc, self._slot = None, slot
        self._say("")
        self._wait_text(tr("save.page.looking_for_backups"))
        self._run(lambda _t: S.list_backups(slot), self._found_backups)

    def _found_backups(self, task: Task) -> None:
        if task.error is not None:
            _log("backups not listed", task.error)
            self._state(tr("save.page.backups_not_listed"),
                        tr("save.page.backups_not_listed_text"))
            return
        self._show_backups(task.result)

    def _show_backups(self, got: list[S.Backup]) -> None:
        self._kept_title.setText(
            tr("save.page.backups_of_slot", slot=self._slot.label))
        self._kept_text.setText(
            tr("save.page.backups_about" if got else
               "save.page.no_backups"))
        _clear(self._kept)
        for b in got:
            row = _BackupRow(b)
            row.restore.clicked.connect(
                lambda _c=False, b=b: self.restore(b))
            self._kept.addWidget(row)
        self._go(BACKUPS)

    def restore(self, backup: S.Backup) -> None:
        slot = self._slot

        def work(_t: Task) -> list[S.Backup]:
            S.restore(slot, backup)
            return S.list_backups(slot)
        self._write(tr("save.page.restoring"), work,
                    lambda task: self._restored(task, backup))

    def _restored(self, task: Task, backup: S.Backup) -> None:
        if task.error is not None:
            self._failed(task.error, tr("save.page.restore_failed"))
            return
        self._show_backups(task.result)
        slot = self._slot
        said = tr("save.page.restored", when=_when(backup.made))
        self._say(f"{said} {tr(_STEAM)}", "good",
                  tr("save.page.open_this_save"), lambda: self.open_save(slot))

    # ── messages ───────────────────────────────────────────────────────

    def _say(self, text: str, kind: str = "good", more: str = "",
             do: Callable[[], None] | None = None) -> None:
        self._said.setText(text)
        self._said.setAccessibleName(text)
        mark(self._said, "mm", kind)
        # no wider than its words, so the button is beside them
        self._said.setMaximumWidth(
            self._said.fontMetrics().horizontalAdvance(text) + 8)
        self._said_button.setText(more)
        self._said_button.setVisible(bool(more))
        self._said_do = do or (lambda: None)
        self._said_row.setVisible(bool(text))
        self._fit_bar()
        self._fit_changes()


# ── pieces ─────────────────────────────────────────────────────────────


def _when(d: datetime | None) -> str:
    return tr("save.page.date", day=d.day,
              month=tr(_MONTHS[d.month - 1]), year=f"{d:%Y}",
              time=f"{d:%H:%M}") if d is not None else ""


def _joined(joiner: str, texts: list[str]) -> str:
    """The texts as one, with the key of what goes between two of them."""
    out = texts[0] if texts else ""
    for text in texts[1:]:
        out = tr(joiner, first=out, last=text)
    return out


def _room_text(doc: S.OpenSave) -> str:
    """How full the storage is, and how big it can get."""
    if doc.storage_note:
        return doc.storage_note
    size, fills = doc.storage_size, doc.storage_fills
    used = {"used": f"{doc.storage_used:,}", "size": f"{size:,}"}
    n = len(doc.making_room())
    text = trn("save.page.room_used_moves", n, **used) if n else \
        tr("save.page.room_used", **used)
    more = ""
    if doc.camp_change is not None:
        more = tr("save.page.room_grows" if doc.camp_change else
                  "save.page.room_next", n=f"{doc.storage_next:,}")
    elif doc.camp_doubt:
        more = doc.camp_doubt
        if fills < size:
            more += " " + tr("save.page.room_until_then", n=f"{fills:,}")
    elif fills < size:
        more = tr("save.page.room_fills", n=f"{fills:,}")
    elif size < C.FULL_SIZE and (why := doc.why_not_full()):
        more = tr("save.page.room_can_have", n=f"{C.FULL_SIZE:,}") + f" {why}"
    return tr("save.page.room_and_more", room=text, more=more) if more else text


def _bag_button(doc: S.OpenSave) -> str:
    """What the button for the size of the bag says, or "" when nothing is
    known of it."""
    return "" if doc.bag_note else tr("save.page.change_bag_size")


def _changes(n: int) -> str:
    return trn("save.page.changes", n)


def _row(card: str) -> int:
    """The row of an item (``SavedItem.id``)."""
    if card.startswith(H.RIDDEN):
        if card not in _RIDDEN:
            _RIDDEN.append(card)
        return RIDDEN_ROW + _RIDDEN.index(card)
    kind, _, n = card.partition("/")
    return MONEY_ROW - int(n) if kind == "new" else int(n) + {
        "store": STORE_ROW, "special": SPECIAL_ROW, "key": KEY_ROW,
        "worn": WORN_ROW}.get(kind, 0)


def _card_of(row: int) -> str:
    """:func:`_row` the other way round, and the money's own."""
    return S.MONEY if row == MONEY_ROW else \
        f"new/{MONEY_ROW - row}" if row < 0 else \
        f"bag/{row}" if row < STORE_ROW else \
        f"store/{row - STORE_ROW}" if row < SPECIAL_ROW else \
        f"special/{row - SPECIAL_ROW}" if row < KEY_ROW else \
        f"key/{row - KEY_ROW}" if row < WORN_ROW else \
        f"worn/{row - WORN_ROW}" if row < RIDDEN_ROW else \
        _RIDDEN[row - RIDDEN_ROW]


def _keys(lists: dict[str, list[D.Entry]]) -> dict[str, list[int]]:
    """Which rows there are."""
    return {kind: [e.key for e in rows] for kind, rows in lists.items()}


def _kind_of(it: S.SavedItem) -> str:
    """The part of the page that something is in."""
    return WORN if it.worn else STORAGE if it.stored else BAG


def _log(what: str, e: Exception) -> None:
    """Where an error came from. Not its text, which can hold a path."""
    tb = e.__traceback__
    while tb is not None and tb.tb_next is not None:
        tb = tb.tb_next
    at = f"{Path(tb.tb_frame.f_code.co_filename).name}:{tb.tb_lineno}" \
        if tb is not None else "?"
    logger.warning("save editor: %s: %s at %s", what, type(e).__name__, at)


def _coins(money: D.Setting) -> tuple[D.Setting, D.Setting]:
    """The money as Silver, and the Copper left over."""
    silver, copper = divmod(money.value, 100)
    was_silver, was_copper = divmod(money.original, 100)
    most_silver, most_copper = (money.hi - copper) // 100, \
        min(99, money.hi - silver * 100)
    # each leaves less room for the other near the limit: say so
    most = S.money_text(money.hi)
    return (
        D.Setting(SILVER, tr("save.page.silver"), silver, was_silver, 0,
                  most_silver,
                  hint=tr("save.page.money_most", most=most)
                  if most_silver == money.hi // 100 else
                  tr("save.page.money_most_lower_copper", most=most,
                     copper=money.hi % 100)),
        D.Setting(COPPER, tr("save.page.copper"), copper, was_copper, 0,
                  most_copper,
                  hint=money.hint if most_copper == 99 else
                  tr("save.page.money_most_lower_silver", most=most)))


def _place_section(doc: S.OpenSave) -> D.Section:
    """Where the camp is, under the money."""
    there = doc.camp_place.spot is not None
    return D.Section(
        tr(PLACE), (), notes=place_texts(doc),
        button=place_button(doc) if there else "",
        button_on=doc.goes_to_camp or not doc.why_not_go())


def _time_section(doc: S.OpenSave) -> D.Section:
    """The time of day, under the money."""
    can = not doc.clock.why
    return D.Section(
        tr(TIME), (), notes=time_texts(doc),
        button=time_button(doc) if can else "", button_on=can)


def _stock_section(doc: S.OpenSave, unread: bool) -> D.Section:
    """The camp's resources under the money. ``unread``: there is a game, but
    its items couldn't be read."""
    title = tr("save.page.camp_resources")
    if doc.stock_note:
        return D.Section(title, (), notes=(
            tr("save.page.resources_unread") if unread
            else doc.stock_note,))
    card = D.Card(STOCK, title, settings=tuple(
        replace(s, name=of) for of, s in doc.stock.items()))
    return D.Section(title, (card,), notes=(
        tr("save.page.resources_not_crates"),
        *(tr("save.page.resource_missing", name=name, why=why)
          for name, why in doc.stock_missing)),
        button=tr("save.page.fill_all"), button_on=not doc.stock_full)


def _clear(col: QVBoxLayout) -> None:
    while col.count():
        w = col.takeAt(0).widget()
        w.hide()
        w.deleteLater()


class _Pages(QStackedWidget):
    """The pages have all that the bar below leaves. Its list of changes
    would get no more than one line if they said what they'd like."""

    def sizeHint(self) -> QSize:
        return self.minimumSizeHint()

    def hasHeightForWidth(self) -> bool:
        return False


class _Parts(QWidget):
    """The worn gear, the details and the slots, next to each other. It
    gives each its width itself: with widths of their own they would hold
    the window open while it gets narrower."""

    #: between two of them, where a line is
    _GAP = 25

    def __init__(self, worn: QWidget, details: QWidget, slots: QWidget):
        super().__init__()
        self._worn, self._details, self._slots = worn, details, slots
        self._lines: list[int] = []
        for w in (worn, details, slots):
            w.setParent(self)

    def _ends(self) -> tuple[int, int]:
        """What stays free before the first and after the last one. The page
        has a margin on the left in every language."""
        return (22, 0) if self.isRightToLeft() else (0, 14)

    def _widths(self) -> list[tuple[QWidget, int]]:
        room = self.width() - sum(self._ends())
        worn, slots = (not w.isHidden() for w in (self._worn, self._slots))
        out = [(self._details, 0)]
        if slots:
            # six of the game's slots, and the details get what they need
            wide = max(456, min(700, room * (39 if worn else 50) // 100))
            out.append((self._slots, max(230, min(wide, room - 310))))
        if worn:
            out.insert(0, (self._worn, max(230, min(
                room * (28 if slots else 48) // 100, 440, room - 310))))
        rest = room - sum(w for _p, w in out) - self._GAP * (len(out) - 1)
        return [(p, w or max(200, rest)) for p, w in out]

    def place(self) -> None:
        self._lines = []
        parts_, (x, _end) = self._widths(), self._ends()
        if len(parts_) == 1:                # its bar is at the edge
            x, parts_ = 0, [(self._details, self.width())]
        for n, (part, wide) in enumerate(parts_):
            if n:
                self._lines.append(x - self._GAP // 2 - 1)
            part.setGeometry(QStyle.visualRect(
                self.layoutDirection(), self.rect(),
                QRect(x, 0, wide, self.height())))
            x += wide + self._GAP
        self.update()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self.place()

    def event(self, e: QEvent) -> bool:
        if e.type() in (QEvent.Type.LayoutRequest,
                        QEvent.Type.LayoutDirectionChange):
            self.updateGeometry()
            self.place()
        return super().event(e)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        colour = QColor(colours()["line"])
        for x in self._lines:
            p.fillRect(QStyle.visualRect(
                self.layoutDirection(), self.rect(),
                QRect(x, 0, 1, self.height())), colour)
        p.end()

    def minimumSizeHint(self) -> QSize:
        return QSize(560, max((w.minimumSizeHint().height() for w in (
            self._worn, self._details, self._slots) if not w.isHidden()),
            default=0))

    def sizeHint(self) -> QSize:
        return self.minimumSizeHint()


class _ChangeList(SmoothScrollArea):
    """As high as it is told to be, but the window needn't grow for it."""

    high = 0

    def set_high(self, high: int) -> None:
        self.high = high
        self.setMinimumHeight(min(high, _ONE_LINE))
        self.setMaximumHeight(high)
        self.updateGeometry()

    def sizeHint(self) -> QSize:
        return QSize(super().sizeHint().width(), self.high)


class _RoomText(SmoothScrollArea):
    """How full a place is: all of it when the window has the room, else its
    start, and the rest to scroll to."""

    def __init__(self):
        super().__init__()
        self._label = label("", "dim", 12, wrap=True)
        self._label.setAlignment(Qt.AlignmentFlag.AlignTop)
        _scrolling((0, 0, 0, 0), self)[1].addWidget(self._label)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

    def text(self) -> str:
        return self._label.text()

    def setText(self, text: str) -> None:
        if text != self.text():
            self._label.setText(text)
            self.verticalScrollBar().setValue(0)
        self._fit()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._fit()

    def _fit(self) -> None:
        high = self._label.heightForWidth(self.width())
        self.setMinimumHeight(min(
            high, 3 * self._label.fontMetrics().lineSpacing()))
        self.setMaximumHeight(high)
        self.updateGeometry()

    def sizeHint(self) -> QSize:
        return QSize(0, self.maximumHeight())


def _scrolling(margins: tuple[int, int, int, int] = (36, 14, 22, 22),
               area: SmoothScrollArea | None = None
               ) -> tuple[SmoothScrollArea, QVBoxLayout]:
    area = area or SmoothScrollArea()
    area.setWidgetResizable(True)
    area.setFrameShape(QFrame.Shape.NoFrame)
    area.setHorizontalScrollBarPolicy(
        Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    inner = QWidget()
    inner.setObjectName("saveEditorInner")
    col = QVBoxLayout(inner)
    col.setContentsMargins(*margins)
    col.setSpacing(0)
    area.setWidget(inner)
    area.enableTransparentBackground()
    inner.setStyleSheet("#saveEditorInner { background: transparent; }")
    return area, col


def _loading(view: QWidget) -> list[Task]:
    """The workers of a part of the page that read now."""
    if isinstance(view, CampView):
        return view.all_loading
    return [] if view.loading is None else [view.loading]


class AddPicker(ItemPicker):
    """The mod maker's picker, with the count or refine level to choose.
    ``card`` is the engine's id of what was added, "" when nothing was.
    Add is off while the chosen item can't be added, and the reason shows.

    With a ``slot`` of the worn gear, whose name is ``where``, it only has
    what goes in it, and puts that on."""

    _choice: QWidget | None = None          # until it is built

    def __init__(self, doc: S.OpenSave, catalog: D.Catalog,
                 pictures: Pictures, parent: QWidget, place: int = I.BAG,
                 slot: int | None = None, where: str = ""):
        known = I.offers(catalog)
        self._slot = slot
        whys = doc.read_offers(place)
        self._full = doc.no_room(place)
        self._place = place
        chest = place == R.STORAGE
        same: dict[str, list[int]] = {}
        for e in catalog.entries(D.ITEMS):
            if whys.get(e.key) == "":
                same.setdefault(e.title, []).append(e.key)

        def line(e: D.Entry) -> str:
            o = known.items[e.key]
            text = tr("save.page.add_stack", n=f"{o.stack:,}") \
                if o.stack > 1 else \
                tr("save.page.add_refine", level=o.level,
                   most=o.refine) if o.refine else \
                tr("save.page.add_single")
            if o.warning:
                text = tr("save.page.add_careful", why=o.careful,
                          line=text)
            elif o.origin:
                text = tr("save.page.add_origin", line=text,
                          origin=o.origin.rstrip(".\u3002"))
            twins = same[e.title]
            return text if len(twins) == 1 else \
                tr("save.page.add_twin", i=twins.index(e.key) + 1,
                   n=len(twins), line=text)

        def find(text: str) -> list[D.Entry]:
            """The ones that can be added, then the others, of both the
            item with just that name first."""
            wanted, words = text.strip().casefold(), text.casefold().split()
            # only by the name that shows, so also none without one
            got = [e for e in catalog.search(D.ITEMS, text)
                   if catalog.is_named(e.key)
                   and (not self._homely.isChecked() or e.key in homely)
                   and (slot is None or G.goes_in(catalog, e.key, slot))
                   and all(w in e.title.casefold() for w in words)]
            out = [replace(e, internal=line(e)) for e in got
                   if whys.get(e.key) == ""]
            out.sort(key=lambda e: bool(known.items[e.key].warning))
            if wanted and not self._only.isChecked():
                no = tr("save.page.cant_be_added")
                out += [replace(e, internal=f"{no} {whys[e.key]}")
                        for e in got if whys.get(e.key)]
                out.sort(key=lambda e: (bool(whys[e.key]),
                                        e.title.casefold() != wanted))
            return out
        self._doc = doc
        self.card = ""
        self._only = CheckBox(tr("save.page.only_addable"))
        #: only what can be placed in a house
        self._homely = CheckBox(tr("save.page.only_furniture"))
        homely = HO.furniture(catalog) if slot is None else ()
        super().__init__(
            catalog, pictures,
            tr("save.page.add_for_about", slot=where)
            if slot is not None else
            tr("save.page.add_to_storage_about" if chest else
               "save.page.add_to_bag_about"),
            lambda key: self._put_in(key), parent, find)
        if slot is not None:
            self.yesButton.setText(tr("save.page.add_and_wear"))
        if self._full:
            more = tr("save.page.full_storage" if chest else
                      "save.page.full_bag")
            self.viewLayout.insertWidget(
                self.viewLayout.indexOf(self.search),
                label(f"{self._full} {more}", "bad", 13, wrap=True))
        self.list.setFixedHeight(max(150, min(
            380, parent.window().height() - (560 if self._full else 480)
            - 40 * look.on())))
        ticks = QHBoxLayout()
        ticks.setSpacing(18)
        self.viewLayout.insertLayout(
            self.viewLayout.indexOf(self.list), ticks)
        for tick in (self._only, self._homely):
            ticks.addWidget(tick)
            tick.toggled.connect(lambda _on: self._find(self.search.text()))
        ticks.addStretch(1)
        self._homely.setVisible(bool(homely))
        self._setting: D.Setting | None = None
        self._field: NumberField | None = None
        self._choice = QWidget()
        # as high as with a number in it, so the window stays as it is
        self._choice.setMinimumHeight(86)
        col = QVBoxLayout(self._choice)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(6)
        self._warning = label("", "bad", 12, wrap=True)
        self._note = label("", "dim", 12, wrap=True)
        col.addWidget(self._warning)
        col.addWidget(self._note)
        col.addStretch(1)
        self.viewLayout.insertWidget(
            self.viewLayout.indexOf(self.message), self._choice)
        self.list.chosen.connect(self._show_choice)
        self._show_choice(None)

    def _find(self, text: str) -> None:
        super()._find(text)
        rows, wanted = self.list.entries, text.strip().casefold()
        if not rows.rowCount() and self._homely.isChecked():
            self._say(tr("save.page.no_furniture"))
        elif not rows.rowCount() and not wanted:
            self._say(tr("save.page.nothing_addable"))
        elif not rows.rowCount() and self._only.isChecked():
            self._say(tr("save.page.name_not_addable",
                         box=self._only.text()))
        if self._choice is None:
            return
        if wanted:
            # a whole name is the one that is meant, also when it's refused
            for i in range(rows.rowCount()):
                if str(rows.index(i).data(Qt.ItemDataRole.DisplayRole)
                       ).casefold() == wanted:
                    self.list.setCurrentIndex(rows.index(i))
                    break
        self._show_choice(self.list.current_key())

    def accept(self) -> None:
        # Enter and a double click come here even when Add is off
        if self.item is not None or self.yesButton.isEnabled():
            super().accept()
        elif self.list.current_key() is None and not self.message.text():
            self._say(tr("save.page.click_item_first"))

    def _show_choice(self, key: int | None) -> None:
        """What there is to choose for the item, or why it can't be added."""
        if self._field is not None:
            self._field.hide()
            self._field.deleteLater()
        self._setting = self._field = None
        self._note.setText("")
        self._warning.hide()
        self._choice.show()
        self.yesButton.setEnabled(key is not None)
        if key is None:
            return
        try:
            p = self._doc.plan(key, self._place)
        except S.SaveProblem as e:
            self._choice.hide()
            self.yesButton.setEnabled(False)
            self._say(tr("save.page.not_added_see_top")
                      if str(e) == self._full else
                      tr("save.page.not_added") + f" {e}")
            return
        self._note.setText(p.note)
        self._warning.setText(p.warning)
        self._warning.setVisible(bool(p.warning))
        if look.on():                       # its lines are higher there
            self._warning.setMinimumHeight(max(
                0, self._warning.heightForWidth(max(
                    200, self._choice.width()))) if p.warning else 0)
        self._setting = s = p.setting
        if s is None:
            return
        self._field = f = NumberField(
            s, self.list.currentIndex().data(Qt.ItemDataRole.DisplayRole))
        f.typed.connect(lambda t: self._set(D.parse_text(self._setting, t)))
        f.stepped.connect(lambda n: self._set(max(s.lo, min(
            s.hi, self._setting.value + n))))
        self._choice.layout().insertWidget(0, f)

    def _set(self, value: int) -> None:
        self._setting = replace(self._setting, value=value)
        self._field.show_setting(self._setting)

    def _put_in(self, key: int) -> str:
        f, s = self._field, self._setting
        if f is not None and not f.finish():
            return f.bad
        try:
            value = s.value if s is not None else None
            self.card = self._doc.add(key, value, self._place) \
                if self._slot is None \
                else self._doc.add_worn(key, value, self._slot)
        except (S.SaveProblem, D.MakerError) as e:
            return str(e)
        return ""


class _SlotCard(QFrame):
    """A save to pick."""

    resized = Signal()

    def __init__(self, s: S.Summary, newest: bool, parent: QWidget):
        super().__init__(parent)
        self.setProperty("mm", "card")
        name = s.name or s.slot.label
        self.setAccessibleName(name)
        col = QVBoxLayout(self)
        col.setContentsMargins(14, 12, 14, 14)
        col.setSpacing(3)
        top = QHBoxLayout()
        top.addWidget(label(name, "", 15, bold=True, wrap=True), 1)
        if newest:
            last = label(tr("save.page.newest"), "good", 12)
            parts.badge(last)
            top.addWidget(last, 0,
                          Qt.AlignmentFlag.AlignTop)
        col.addLayout(top)
        for text in (s.slot.label if s.name else "",
                     tr("save.page.saved_on", when=_when(s.saved))
                     if s.saved else ""):
            if text:
                col.addWidget(label(text, "dim", 12, wrap=True))
        if s.money is not None:
            col.addWidget(label(S.money_text(s.money), "label", 13))
        if s.problem:
            col.addWidget(label(s.problem, "bad", 12, wrap=True))
        col.addStretch(1)
        col.addSpacing(8)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.open = button(tr("save.page.open"), "plain", 32, 13)
        self.open.setAccessibleName(tr("save.page.open_named", name=name))
        self.open.setEnabled(not s.problem)
        self.backups = button(tr("save.page.backups"), "flat", 32, 13)
        self.backups.setAccessibleName(
            tr("save.page.backups_of", name=name))
        row.addWidget(self.open, 1)
        row.addWidget(self.backups, 1)
        col.addLayout(row)


class _BackupRow(QFrame):
    """A backup, and the button that puts it back."""

    def __init__(self, b: S.Backup):
        super().__init__()
        self.setProperty("mm", "card")
        row = QHBoxLayout(self)
        row.setContentsMargins(14, 10, 14, 11)
        row.setSpacing(12)
        words = QVBoxLayout()
        words.setSpacing(2)
        made = _when(b.made)
        words.addWidget(label(made, "", 14, bold=True, wrap=True))
        words.addWidget(label(b.why, "label", 12, wrap=True))
        about = _joined("save.page.comma_joined", list(filter(None, (
            b.about.name,
            S.money_text(b.about.money) if b.about.money is not None else "",
            tr("save.page.saved_in_game", when=_when(b.about.saved))
            if b.about.saved else ""))))
        if about:
            words.addWidget(label(about, "dim", 12, wrap=True))
        if b.about.problem:
            words.addWidget(label(b.about.problem, "bad", 12, wrap=True))
        row.addLayout(words, 1)
        self.restore = button(tr("save.page.restore"), "plain", 32, 13)
        self.restore.setAccessibleName(
            tr("save.page.restore_from", when=made))
        row.addWidget(self.restore, 0, Qt.AlignmentFlag.AlignVCenter)
