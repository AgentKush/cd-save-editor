"""The player's camp, a part of the save editor: the comrades and their jobs,
the animals, the houses of the DLC's, and the camp from above.

What a save has and what can be changed is in ``cdse.engine.save_comrades``,
``save_mounts``, ``save_houses`` and ``save_buildings``. All but the plan are
shown the way the mounts are.
"""
from __future__ import annotations

from collections.abc import Callable
from typing import NamedTuple

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import (
    QHBoxLayout,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from cdse.engine import camp_plan as CP
from cdse.engine import quest_edits as E
from cdse.engine import save_buildings as BD
from cdse.engine import save_comrades as CR
from cdse.engine import save_houses as HO
from cdse.engine import save_mounts as H
from cdse.engine import save_place as L
from cdse.engine import save_plot as PL
from cdse.engine.game_data import Catalog
from cdse.engine.save_editor import OpenSave
from cdse.gui.pages.camp_3d import Camp3D
from cdse.gui.pages.camp_canvas import CAN, NEW, NOT, THERE, CampCanvas, Mark
from cdse.gui.pages.mounts_view import MountsView, _Portrait
from cdse.gui.pages.people_canvas import Face
from cdse.gui.pages.people_view import _QSS, _Row
from cdse.gui.pages.quest_dialogs import UNTRIED
from cdse.gui.pages.skill_tree_view import _end, game_font, put_in_tab_order
from cdse.gui.pages.widgets import Pictures, Task
from cdse.i18n import tr, trn

__all__ = ["CampView", "ComradesView", "HousesView", "PlanView"]

_HOW = {CR.HERE: "save.comrades.how_here", CR.SHOP: "save.comrades.how_shop",
        CR.GONE: "save.comrades.how_gone"}


class _Shown(NamedTuple):
    """What the panel says of what is chosen."""

    title: str
    picture: str
    gold: str = ""
    #: (text, part) under the title
    lines: tuple[tuple[str, str], ...] = ()
    #: (text, what it does, whether it can be) for each button
    buttons: tuple[tuple[str, Callable[[], object], bool], ...] = ()
    #: (text, part) under all that
    below: tuple[tuple[str, str], ...] = ()


class _Part(MountsView):
    """A list with a panel that has a picture, some sentences and buttons."""

    _NO_GAME, _LOADING = "save.camp.no_game", "save.camp.loading"
    #: whether the panel has a picture
    _PORTRAIT = True

    def __init__(self, pictures: Pictures):
        super().__init__(pictures)
        self.add_one.hide()

    @property
    def _chooser(self) -> QWidget:
        """Where one of them is chosen."""
        return self.list

    @staticmethod
    def _read(doc: OpenSave, cancelled: Callable[[], bool]) -> object | None:
        return doc if doc.open_camp(cancelled) else None

    def _rows(self) -> list[_Row]:
        raise NotImplementedError

    def _shown(self) -> _Shown | None:
        """What is chosen, None when there is nothing."""
        raise NotImplementedError

    def refresh(self) -> None:
        if self.edits is None or self._pages.currentIndex() != 1:
            return
        rows = self._rows()
        if self._card not in {r.id for r in rows}:
            self._card = rows[0].id if rows else ""
        self.list.show_rows(rows, self._card)
        self._show_panel()

    def _show_panel(self) -> None:
        shown = self._shown()
        state = id(self.edits), self._card, shown and (
            shown._replace(buttons=()), [(t, on) for t, _do, on
                                         in shown.buttons])
        if state == self._built:
            return
        had = self.focusWidget()
        inside = had is not None and self._scroll.widget().isAncestorOf(had)
        self._built = state
        self._clear()
        self._scroll.verticalScrollBar().setValue(0)
        col = self._col
        if shown is None:
            col.addWidget(self._label(tr("save.houses.none"), 15, "dim"))
            col.addStretch(1)
            self._fit()
            return
        head = QWidget()
        top = QHBoxLayout(head)
        top.setContentsMargins(0, 0, 0, 0)
        top.setSpacing(18)
        if self._PORTRAIT:
            picture = _Portrait(self)
            picture.face = Face(name=shown.title, picture=shown.picture)
            top.addWidget(picture, 0, Qt.AlignmentFlag.AlignTop)
        words = QVBoxLayout()
        words.setSpacing(3)
        words.addWidget(self._label(shown.title, 22))
        if shown.gold:
            words.addWidget(self._label(shown.gold, 14, "gold"))
        for text, part in shown.lines:
            words.addWidget(self._label(text, 14, part))
        words.addSpacing(4)
        self.does: list[QPushButton] = []
        for text, do, on in shown.buttons:
            b = self._button(text, "", 13, 30)
            b.setEnabled(on)
            b.clicked.connect(lambda _c=False, do=do: do())
            words.addWidget(b, 0, Qt.AlignmentFlag.AlignLeft)
            self.does.append(b)
        words.addStretch(1)
        top.addLayout(words, 1)
        col.addWidget(head)
        for text, part in shown.below:
            col.addWidget(self._label(text, 13, part))
        col.addStretch(1)
        self._fit()
        put_in_tab_order(self)
        if inside:                          # what had it is gone
            next((b for b in self.does if b.isEnabled()),
                 self._chooser).setFocus()

    def _undo(self, card: str, name: str) -> None:
        self._do(lambda: self._doc.undo(f"{card}|{name}"))


class ComradesView(_Part):
    """The comrades, and the jobs that some of them are on."""

    #: a change is shown on another part of the save editor
    elsewhere = Signal(str)

    _READING, _UNREAD = "save.comrades.reading", "save.comrades.not_read"

    def __init__(self, pictures: Pictures):
        super().__init__(pictures)
        self.list.setAccessibleName(tr("save.comrades.list"))
        self.top_all.setText(tr("save.comrades.show_names"))
        self.top_all.setCheckable(True)
        self.top_all.clicked.disconnect()
        self.top_all.clicked.connect(self.refresh)
        self.top_all.show()

    def _named(self, c: CR.Comrade) -> bool:
        """Whether the player may read who it is: those who haven't joined
        yet belong to the story."""
        return c.how != CR.NOT_YET or c.new or self.top_all.isChecked() \
            or c.who.key == CR.MACHINE \
            and not self._doc.comrades.why_not_add(c.card)

    def _rows(self) -> list[_Row]:
        of, rows = self._doc.comrades, []
        for j in of.jobs():
            title, picture = self._place(j.place)
            rows.append(_Row(j.card, Face(
                name=title, picture=picture, changed=j.done), tr(
                "save.comrades.row_job_done") if j.done else tr(
                "save.comrades.row_job", n=j.percent)))
        people = of.comrades()
        people.sort(key=lambda c: (c.how != CR.GONE, c.how == CR.NOT_YET))
        for c in people:
            named = self._named(c)
            how = tr("save.comrades.how_new") if c.new else \
                tr("save.comrades.how_away", place=self._place(c.place)[0]) \
                if c.how == CR.AWAY else self._quest_line(c) \
                if c.how == CR.NOT_YET else tr(_HOW[c.how])
            rows.append(_Row(c.card, Face(
                name=c.who.name if named else tr("save.comrades.unnamed"),
                picture=c.who.picture if named else "", changed=c.new,
                unmet=c.how in (CR.NOT_YET, CR.GONE) and not c.new), how))
        self.count.setText(tr("save.comrades.count", n=of.count[0],
                              most=of.count[1]))
        self.top_all.setVisible(any(
            c.how == CR.NOT_YET and not c.new for c in people))
        return rows

    def _place(self, place: int) -> tuple[str, str]:
        """What a place is called, and its picture."""
        entry = self._doc.journal.book.entries.get(
            self._doc.comrades.crew.places.get(place, 0))
        return self._doc.place_name(place), entry.picture if entry else ""

    def _quest(self, key: int) -> str:
        """What a quest is called, "" when the Journal doesn't have it."""
        quests = self._doc.journal.quests
        q = quests.book.quests.get(key) if quests is not None else None
        return q.title if q else ""

    def _quest_line(self, c: CR.Comrade) -> str:
        if c.who.key == CR.MACHINE:
            return tr("save.comrades.how_machine")
        if title := self._quest(c.who.quest):
            return tr("save.comrades.how_quest", quest=title)
        return tr("save.comrades.how_not_yet")

    def _shown(self) -> _Shown | None:
        if self._card.startswith(CR.JOB):
            return self._job()
        doc, c = self._doc, self._doc.comrades.comrade(self._card)
        if c is None:
            return None
        if not self._named(c):
            return _Shown(tr("save.comrades.unnamed"), "", "", (
                (self._quest_line(c), ""),), self._to_quest(c), (
                (tr("save.comrades.names_hidden"), "dim"),))
        lines, buttons, below = [], [], []
        if c.new:
            lines.append((tr("save.comrades.is_new"), "good"))
            buttons.append((tr("save.mounts.take_back"),
                            lambda: self._undo(c.card, CR.BACK), True))
            below.append((tr(UNTRIED), "dim"))
        elif c.how == CR.NOT_YET:
            lines.append((self._quest_line(c), ""))
            why = doc.comrades.why_not_add(c.card)
            if c.who.key == CR.MACHINE and not why:
                buttons.append((tr("save.comrades.add_machine"),
                                lambda: self._add(c.card), True))
                below.append((tr("save.comrades.machine_about"), "dim"))
                if not doc.journal.is_known(CR.TAUGHT):
                    below.append((tr("save.comrades.machine_entry",
                                     name=c.who.name), "dim"))
                below.append((tr(UNTRIED), "dim"))
            else:
                below.append((why, "dim"))
                buttons += self._to_quest(c)
        elif c.how == CR.GONE:
            why = doc.comrades.why_not_add(c.card)
            lines.append((tr("save.comrades.is_gone", name=c.who.name), ""))
            buttons.append((tr("save.comrades.put_back"),
                            lambda: self._add(c.card), not why))
            below += [(why, "bad")] if why else [
                (tr("save.comrades.put_back_about"), "dim"),
                (tr(UNTRIED), "dim")]
        elif c.how == CR.AWAY:
            lines.append((tr("save.comrades.how_away",
                             place=self._place(c.place)[0]), ""))
        else:
            lines.append((tr(_HOW[c.how]), ""))
        if c.how not in (CR.NOT_YET, CR.GONE):
            below.append((tr("save.comrades.nothing_to_change"), "dim"))
        return _Shown(c.who.name, c.who.picture, c.who.role, tuple(lines),
                      tuple(buttons), tuple(below))

    def _to_quest(self, c: CR.Comrade) -> tuple:
        if not c.who.quest or not self._quest(c.who.quest):
            return ()
        return ((tr("save.comrades.to_quest"), lambda: self.elsewhere.emit(
            f"{E.FINISH}{c.who.quest}"), True),)

    def _add(self, card: str) -> None:
        name = self._doc.comrades.comrade(card).who.name
        if self._do(lambda: self._doc.add_comrade(card)):
            self.told.emit(tr("save.mounts.told_added", mount=name))

    def _job(self) -> _Shown | None:
        of = self._doc.comrades
        j = next((j for j in of.jobs() if j.card == self._card), None)
        if j is None:
            return None
        title, picture = self._place(j.place)
        why = of.why_not_finish(j.card)
        people = ", ".join(sorted(
            of.crew.people[k].name for k in j.people if k in of.crew.people))
        below = [(tr("save.comrades.job_people", names=people), "")] \
            if people else []
        if why:
            below.append((why, "bad"))
        else:
            below.append((tr("save.comrades.job_repeats" if j.repeats else
                             "save.comrades.job_about"), "dim"))
            below.append((tr(UNTRIED), "dim"))
        return _Shown(title, picture, tr("save.comrades.job"), ((
            tr("save.comrades.job_nearly") if j.done else tr(
                "save.comrades.job_percent", n=j.percent),
            "good" if j.done else ""),), ((
                tr("save.comrades.job_undo"),
                lambda: self._undo(j.card, CR.DONE), True) if j.done else (
                tr("save.comrades.job_finish"), lambda: self._do(
                    lambda: self._doc.finish_job(j.card)), not why),),
            tuple(below))


class HousesView(_Part):
    """The extra houses that come with the DLC."""

    _READING, _UNREAD = "save.houses.reading", "save.houses.not_read"

    def __init__(self, pictures: Pictures):
        super().__init__(pictures)
        self.list.setAccessibleName(tr("save.houses.list"))
        self.top_all.setText(tr("save.houses.build_all"))
        self.top_all.clicked.disconnect()
        self.top_all.clicked.connect(self._build_all)

    @staticmethod
    def _read(doc: OpenSave, cancelled: Callable[[], bool]) -> object | None:
        doc.open_camp(cancelled)
        return doc if doc.houses is not None and doc.comrades is not None \
            else None

    def _named(self, key: int) -> bool:
        of = self._doc.houses
        return of.has(key) or of.working(key) \
            or self._doc.journal.is_known(of.houses[key].know)

    def _title(self, key: int) -> tuple[str, str, str]:
        """What a house is called, its picture, and what the game says of
        it."""
        if not self._named(key):
            return tr("save.houses.unnamed"), "", ""
        e = self._doc.journal.book.entries.get(
            self._doc.houses.houses[key].know)
        return (e.name, e.picture, next(iter(e.levels), "")) if e else (
            tr("save.comrades.a_place"), "", "")

    def _how(self, key: int) -> str:
        of = self._doc.houses
        return tr("save.houses.how_yours" if of.has(key) else
                  "save.houses.how_new" if of.builds(key) else
                  "save.houses.how_built" if of.working(key) else
                  "save.houses.how_can" if not of.why_not(key) else
                  "save.houses.how_not")

    def _rows(self) -> list[_Row]:
        of = self._doc.houses
        rows = []
        if self._doc.house_stayed:
            on = self._doc.moves_house
            rows.append(_Row(PL.CARD, Face(
                name=tr("save.plot.title"), changed=on, unmet=not on),
                self._where()))
        for key in sorted(of.houses, key=lambda k: not self._named(k)):
            title, picture, _about = self._title(key)
            mine = of.has(key) or of.builds(key)
            rows.append(_Row(f"{HO.CARD}{key}", Face(
                name=title, picture=picture, changed=of.builds(key),
                unmet=not mine), self._how(key)))
        self.count.setText(tr("save.houses.count", n=sum(map(
            of.has, of.houses)), most=len(of.houses)) if of.houses else "")
        self.top_all.setVisible(bool(of.houses))
        self.top_all.setEnabled(bool(of.open()))
        return rows

    def _where(self) -> str:
        return tr("save.plot.how_moves" if self._doc.moves_house
                  else "save.plot.how_stayed")

    def _plot(self) -> _Shown:
        """The house at the camp, which didn't move along with it."""
        on = self._doc.moves_house
        return _Shown(tr("save.plot.title"), "", self._where(), (), ((
            tr("save.plot.undo" if on else "save.plot.move"),
            lambda: self._do(lambda: self._doc.move_house(not on)), True),),
            ((tr("save.plot.why"), ""), (tr("save.plot.about"), "dim"),
             (tr(UNTRIED), "dim")))

    def _shown(self) -> _Shown | None:
        if not self._card:
            return None
        if self._card == PL.CARD:
            return self._plot()
        of, key = self._doc.houses, int(self._card.removeprefix(HO.CARD))
        title, picture, about = self._title(key)
        below = [(about, "")] if about else []
        if of.has(key):
            return _Shown(title, picture, self._how(key), (), (), tuple(
                below + [(tr("save.houses.furnish"), "dim")]))
        on, why = of.builds(key), of.why_not(key)
        if why:
            below.append((why, "bad"))
        below += [(tr("save.houses.about"), "dim"),
                  (tr("save.houses.castles"), "dim"), (tr(UNTRIED), "dim")]
        return _Shown(title, picture, self._how(key), (), ((
            tr("save.houses.undo") if on else tr("save.houses.build"),
            lambda: self._do(lambda: self._doc.build_house(key, not on)),
            on or not why),), tuple(below))

    def _build_all(self) -> None:
        keys = self._doc.houses.open()

        def build() -> None:
            for key in keys:
                self._doc.build_house(key)
        if self._do(build):
            self.list.setFocus()            # the button is off now
            self.told.emit(trn("save.houses.told_all", len(keys)))


class PlanView(_Part):
    """The camp from above. What is there, and what can be built, is chosen
    on it."""

    _READING = "save.plan.reading"
    _PORTRAIT = False

    def __init__(self, pictures: Pictures):
        self.canvas = CampCanvas()
        self.canvas.setAccessibleName(tr("save.plan.help"))
        #: the same as it is in the game, where the computer can show it
        self.solid: Camp3D | None = None
        self._tried = False
        self._scene = ""                    # the camp it shows or reads
        self._scenes: list[Task] = []
        #: which camp is shown, "" for the one where the camp is
        self._at = ""
        super().__init__(pictures)
        self.canvas.chosen.connect(self._choose)
        self.destroyed.connect(lambda *_a, t=self._scenes: _end(t, 60000))

    @property
    def _chooser(self) -> QWidget:
        return self.view

    @property
    def view(self) -> CampCanvas | Camp3D:
        """The one that is shown."""
        return self.solid or self.canvas

    def _build(self) -> None:
        super()._build()
        self._side.hide()
        row = self._pages.widget(1).layout()
        self._panel = row.itemAt(1).widget()
        row.insertWidget(0, self.canvas, 1)
        row.setStretch(2, 0)
        inside = self._panel.layout()
        camps = QHBoxLayout()
        camps.setSpacing(4)
        self.camps: dict[str, QPushButton] = {}
        for name in CP.PLANS:
            b = self._button(tr(CP.NAMES[name]), "tab", 13, 30)
            b.setCheckable(True)
            b.setAutoExclusive(True)
            b.clicked.connect(lambda _c=False, n=name: self.show_camp(n))
            camps.addWidget(b)
            self.camps[name] = b
        camps.addStretch(1)
        inside.insertLayout(0, camps)
        self._help = self._label(tr("save.plan.help"), 12, "dim")
        inside.addWidget(self._help)
        self.top_all.setText(tr("save.plan.build_all"))
        self.top_all.clicked.disconnect()
        self.top_all.clicked.connect(self._build_all)
        inside.addWidget(self.top_all)
        inside.setContentsMargins(16, 8, 8, 10)

    def resizeEvent(self, event) -> None:
        self._panel.setFixedWidth(max(250, min(380, self.width() * 3 // 10)))
        super().resizeEvent(event)

    def _read(self, doc: OpenSave, cancelled: Callable[[], bool]
              ) -> object | None:
        doc.open_plan(cancelled, self.solid is None)
        return doc

    def forget(self) -> None:
        super().forget()
        self._at = ""

    def _use_art(self, art, catalog) -> None:
        super()._use_art(art, catalog)
        self.canvas.family = self.family
        if self.solid is not None:
            self.solid.family = self.family

    # -- as it is in the game -------------------------------------------

    def show_mounts(self, doc: OpenSave | None, catalog: Catalog | None
                    ) -> None:
        if doc is not None and catalog is not None and not self._tried:
            self._tried = True
            self._use_solid(Camp3D.make())
        if catalog is not self.catalog:
            self._scene = ""                # another game
        super().show_mounts(doc, catalog)

    def _use_solid(self, solid: Camp3D | None) -> None:
        if solid is None:
            return
        self.solid = solid
        solid.family = self.family
        solid.setAccessibleName(tr("save.plan.help_3d"))
        self._help.setText(tr("save.plan.help_3d"))
        solid.chosen.connect(self._choose)
        solid.failed.connect(self._flat)
        row = self._pages.widget(1).layout()
        row.insertWidget(0, solid, 1)
        self.setTabOrder(self.canvas, solid)
        self.canvas.hide()

    def _flat(self) -> None:
        """Go on with the flat plan."""
        if self.solid is None or self._closed:
            return
        for t in self._scenes:
            t.cancel()
        solid, self.solid = self.solid, None
        solid.hide()
        solid.deleteLater()
        self._help.setText(tr("save.plan.help"))
        self.canvas.show()
        self.edits = None
        super().show_mounts(self._doc, self.catalog)

    def _want(self, camp: str) -> None:
        """Have that camp shown."""
        if self._scene == camp or self._closed:
            return
        self._scene = camp
        self.solid.wait(tr("save.plan.reading"))
        for t in self._scenes:
            t.cancel()
        doc = self._doc
        task = Task(lambda task: (camp, doc.open_scene(
            camp, task.cancelled)), self)
        task.camp = camp
        self._scenes.append(task)
        task.finished.connect(self._scene_read)
        task.start()

    def _scene_read(self) -> None:
        done = [t for t in self._scenes if t.isFinished()]
        for task in done:
            self._scenes.remove(task)
            task.deleteLater()
            if self._closed or self.solid is None:
                continue
            if task.cancelled():
                if task.camp == self._scene and not self._scenes:
                    self._scene = ""        # the app stays open after all
                    self.refresh()
                continue
            camp, scene = task.result or (self._scene, None)
            if camp != self._scene:
                continue
            if scene is None:
                self._flat()
            else:
                self.solid.show_scene(scene)

    @property
    def loading(self) -> Task | None:
        return next(iter((*self._tasks, *self._scenes)), None)

    def stop(self, timeout_ms: int = 60000) -> bool:
        ok = super().stop(timeout_ms)
        return _end(self._scenes, timeout_ms) and ok

    # -- what is there --------------------------------------------------

    @property
    def camp(self) -> str:
        """The camp that is shown."""
        now = self._doc.camp_place.spot
        return self._at or (now or L.HILL).name

    def _here(self) -> bool:
        """Whether that is where the camp is."""
        now = self._doc.camp_place.spot
        return now is not None and now.name == self.camp

    def _level(self) -> int:
        """The level of the first camp with the changes."""
        return len(BD.LEVELS) if self._doc.camp_change \
            else self._doc.buildings.level()

    def _how(self, name: str) -> tuple[str, str]:
        """How a spot is drawn, and what is said of it."""
        doc = self._doc
        if name == CP.CAMP and self.camp == L.HILL.name:
            n = self._level()
            return THERE if n else NOT, tr(
                "save.plan.how_level", n=n, most=len(BD.LEVELS))
        if name in (CP.CAMP, CP.TRAINING, CP.HOUSE):
            here = self.camp == L.HILL.name if name == CP.HOUSE \
                and doc.house_stayed and not doc.moves_house \
                else self._here() or name == CP.TRAINING \
                and self.camp == L.HILL.name and self._level()
            new = here and name == CP.HOUSE and doc.moves_house
            return (NEW if new else THERE, tr(
                "save.plan.how_new" if new else "save.plan.how_there")) \
                if here else (NOT, tr("save.plan.how_away"))
        # the first farm and the ranch stay when the camp moves on
        if not self._here() and L.CITY.name in BD.BUILDINGS[name].jobs \
                and (doc.camp_place.spot is not None
                     and name != "farm2"):
            return NOT, tr("save.plan.how_away")
        if doc.buildings.has(name):
            return THERE, tr("save.plan.how_there")
        if doc.buildings.builds(name):
            return NEW, tr("save.plan.how_new")
        return (NOT, tr("save.plan.how_not")) if doc.why_not_building(name) \
            else (CAN, tr("save.plan.how_can"))

    def _open(self) -> list[str]:
        """The buildings of this camp that can be built and aren't yet."""
        return [n for n in CP.SPOTS[self.camp] if n in BD.BUILDINGS
                and self._how(n)[0] == CAN]

    def refresh(self) -> None:
        if self.edits is None or self._pages.currentIndex() != 1:
            return
        camp = self.camp
        if self.solid is None and camp not in self._doc.plans:
            # it was read for the other view, which is gone by now
            self.edits = None
            super().show_mounts(self._doc, self.catalog)
            return
        self.camps[camp].setChecked(True)
        spots = CP.SPOTS[camp]
        if self._card not in spots:
            self._card = next(iter(self._open()), CP.CAMP)
        marks = {}
        for name in spots:
            how, _text = self._how(name)
            shown = (0,) if how in (THERE, NEW) else ()
            if name == CP.CAMP and camp == L.HILL.name \
                    and (n := self._level()) < len(BD.LEVELS):
                shown = tuple(range(1, n + 1))
            marks[name] = Mark(tr(CP.NAMES[name]), how, shown)
        if self.solid is None:
            self.canvas.show_plan(self._doc.plans[camp])
        else:
            self._want(camp)
        self.view.show_marks(marks, self._card)
        self.top_all.setEnabled(bool(self._open()))
        self._show_panel()

    def _shown(self) -> _Shown:
        name, doc = self._card, self._doc
        how, says = self._how(name)
        lines, buttons, below = (), [], []
        if name in BD.BUILDINGS:
            on = doc.buildings.builds(name)
            away = says == tr("save.plan.how_away")
            if not doc.buildings.has(name) and not away:
                why = doc.why_not_building(name)
                buttons.append((
                    tr("save.plan.undo" if on else "save.plan.build"),
                    lambda: self._do(lambda: doc.set_building(name, not on)),
                    on or not why))
                if why and not on:
                    below.append((why, "bad"))
                below.append((tr("save.plan.pays", n=doc.buildings.pays(
                    name, self.camp)), ""))
                below.append((tr("save.plan.fixed"), "dim"))
                below.append((tr(UNTRIED), "dim"))
            elif not away:
                below.append((tr("save.plan.fixed"), "dim"))
        elif name == CP.CAMP and self.camp == L.HILL.name:
            if doc.camp_place.why:
                below.append((doc.camp_place.why, ""))
            if self._level() < len(BD.LEVELS):
                below.append((tr("save.plan.bigger"), "dim"))
        elif name == CP.HOUSE:
            if doc.house_stayed:
                on = doc.moves_house
                buttons.append((
                    tr("save.plot.undo" if on else "save.plot.move"),
                    lambda: self._do(lambda: doc.move_house(not on)), True))
                below += [(tr("save.plot.why"), ""),
                          (tr("save.plot.about"), "dim"),
                          (tr(UNTRIED), "dim")]
            elif how == THERE:
                below.append((tr("save.houses.furnish"), "dim"))
        elif how == THERE:
            below.append((tr("save.plan.nothing"), "dim"))
        return _Shown(tr(CP.NAMES[name]), "", says, lines,
                      tuple(buttons), tuple(below))

    # -- what is asked for ------------------------------------------------

    def _choose(self, name: str) -> None:
        self._card = name
        self.refresh()

    def show_camp(self, name: str) -> None:
        """Show this one of the two camps."""
        self._at = name
        self.refresh()

    def go_to(self, card: str) -> None:
        """Show what a change is on."""
        name = CP.HOUSE if card == PL.CARD else card.removeprefix(BD.CARD)
        if self._doc is not None and name not in CP.SPOTS[self.camp]:
            self._at = next(c for c in CP.PLANS if name in CP.SPOTS[c])
        super().go_to(name)

    def _build_all(self) -> None:
        names = self._open()

        def build() -> None:
            for name in names:
                self._doc.set_building(name)
        if self._do(build):
            self.view.setFocus()            # the button is off now


COMRADES, HOUSES, PLAN = "comrades", "houses", "plan"
#: the parts, in the order of their tabs
_PARTS = {COMRADES: "save.camp.tab_comrades", H.PETS: "save.camp.tab_pets",
          H.FARM: "save.camp.tab_farm", H.FISH: "save.camp.tab_fish",
          H.INSECTS: "save.camp.tab_insects", HOUSES: "save.camp.tab_houses",
          PLAN: "save.camp.tab_plan"}


class _Animals(MountsView):
    """The pets, farm animals, fish or insects."""

    _READING, _UNREAD = "save.camp.reading", "save.camp.not_read"
    _NO_GAME, _LOADING = "save.camp.no_game", "save.camp.loading"


class CampView(QWidget):
    """The parts, one at a time."""

    changed = Signal()
    said = Signal(str)
    told = Signal(str)
    elsewhere = Signal(str)

    def __init__(self, pictures: Pictures, parent: QWidget | None = None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setStyleSheet(_QSS.replace("PeopleView", "CampView"))
        self._doc: OpenSave | None = None
        self._catalog: Catalog | None = None
        #: another part of the save editor reads the game's files first
        self.waits = False
        col = QVBoxLayout(self)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(0)
        self._line = QWidget()
        # the tabs must not keep the window wide
        self._line.setSizePolicy(QSizePolicy.Policy.Ignored,
                                 QSizePolicy.Policy.Fixed)
        row = QHBoxLayout(self._line)
        row.setContentsMargins(10, 4, 10, 4)
        row.setSpacing(4)
        self.tabs: dict[str, QPushButton] = {}
        self._pages = QStackedWidget()
        self.parts: dict[str, MountsView] = {}
        for name, text in _PARTS.items():
            b = QPushButton(tr(text))
            b.setProperty("part", "tab")
            b.setCheckable(True)
            b.setAutoExclusive(True)
            b.setFixedHeight(34)
            b.setFont(game_font("", 15))
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _c=False, n=name: self.show_part(n))
            row.addWidget(b)
            self.tabs[name] = b
            v = ComradesView(pictures) if name == COMRADES else \
                HousesView(pictures) if name == HOUSES else \
                PlanView(pictures) if name == PLAN else \
                _Animals(pictures, group=name)
            v.changed.connect(self.changed)
            v.said.connect(self.said)
            v.told.connect(self.told)
            self._pages.addWidget(v)
            self.parts[name] = v
        self.parts[COMRADES].elsewhere.connect(self.elsewhere)
        row.addStretch(1)
        col.addWidget(self._line)
        col.addWidget(self._pages, 1)
        self.part = COMRADES
        self.tabs[COMRADES].setChecked(True)

    def sizeHint(self) -> QSize:
        return QSize(700, 520)

    @property
    def shown(self) -> MountsView:
        return self.parts[self.part]

    @property
    def loading(self) -> Task | None:
        """The worker, while one reads."""
        return next(iter(self.all_loading), None)

    @property
    def all_loading(self) -> list[Task]:
        """Each part has a worker of its own."""
        return [t for v in self.parts.values()
                if (t := v.loading) is not None]

    def show_camp(self, doc: OpenSave | None, catalog: Catalog | None
                  ) -> None:
        """A save's camp, or that there is nothing to show."""
        self._doc, self._catalog = doc, catalog
        self.show_part(self.part)

    def show_part(self, name: str) -> None:
        self.part = name
        self.tabs[name].setChecked(True)
        self._pages.setCurrentWidget(self.parts[name])
        self.shown.waits = self.waits or any(
            v.loading is not None for n, v in self.parts.items() if n != name)
        self.shown.show_mounts(self._doc, self._catalog)

    def refresh(self) -> None:
        self.shown.refresh()

    def forget(self) -> None:
        """Another save is opened."""
        self._doc = None
        for v in self.parts.values():
            v.forget()

    def stop(self, timeout_ms: int = 60000) -> bool:
        """End the threads; the view is going away."""
        ok = True
        for v in self.parts.values():
            ok &= v.stop(timeout_ms)
        return ok

    def part_of(self, card: str) -> str:
        """Which part a change is on, "" when none of these."""
        if card == H.PLACES:
            return H.PETS
        if card.startswith(CR.CARD):
            return COMRADES
        if card.startswith(BD.CARD):
            return PLAN
        if card.startswith(HO.CARD) or card == PL.CARD:
            return HOUSES
        if card.startswith(H.CARD) and self._mounts() is not None \
                and (m := self._mounts().mount(card)) is not None \
                and m.kind.group != H.MOUNTS:
            return m.kind.group
        return ""

    def _mounts(self) -> H.MountEdits | None:
        return self._doc.mounts if self._doc is not None else None

    def go_to(self, card: str) -> None:
        """Show what a change is on."""
        if part := self.part_of(card):
            self.show_part(part)
            if card != H.PLACES:
                self.shown.go_to(card)
