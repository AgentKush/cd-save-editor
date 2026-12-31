"""Choose a set of gear that a guide recommends, and see what comes of each
piece before it is put on."""
from __future__ import annotations

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QPushButton,
    QVBoxLayout,
    QWidget,
)
from qfluentwidgets import CheckBox, SmoothScrollArea, SubtitleLabel

from cdse.engine import game_data as D
from cdse.engine import save_builds as V
from cdse.engine import save_gear as G
from cdse.engine import save_look as K
from cdse.engine.save_editor import OpenSave
from cdse.engine.save_items import in_a_row
from cdse.gui.pages.widgets import (
    Dialog,
    PictureBox,
    Pictures,
    button,
    font,
    label,
    stylesheet,
)
from cdse.i18n import tr

__all__ = ["BuildDialog", "build_name"]

#: what each set is called and what it is for
_TEXTS = {
    "capped": ("save.build.capped", "save.build.capped_about"),
    "greatsword": ("save.build.greatsword", "save.build.greatsword_about"),
    "lightning": ("save.build.lightning", "save.build.lightning_about"),
    "halberd": ("save.build.halberd", "save.build.halberd_about"),
    "spear": ("save.build.spear", "save.build.spear_about"),
    "fists": ("save.build.fists", "save.build.fists_about"),
    "arrows": ("save.build.arrows", "save.build.arrows_about"),
    "starter": ("save.build.starter", "save.build.starter_about"),
    "musket": ("save.build.musket", "save.build.musket_about"),
    "laser": ("save.build.laser", "save.build.laser_about"),
    "marni": ("save.build.marni", "save.build.marni_about"),
    "whirlwind": ("save.build.whirlwind", "save.build.whirlwind_about"),
    "cannon": ("save.build.cannon", "save.build.cannon_about"),
    "thief": ("save.build.thief", "save.build.thief_about"),
    "void": ("save.build.void", "save.build.void_about"),
}
_STATES = {
    V.WORN: ("save.page.build_worn", "good"),
    V.HAS: ("save.page.build_has", "good"),
    V.NEW: ("save.page.build_new", "label"),
    V.NOT: ("save.page.build_not", "bad"),
}
#: narrower than this, the sets stand above the pieces
_BESIDE = 620


def build_name(build: V.Build) -> str:
    return tr(_TEXTS[build.id][0])


class _Piece(QFrame):
    """A piece of the set, and what comes of it."""

    def __init__(self, catalog: D.Catalog, pictures: Pictures,
                 o: V.Outcome):
        super().__init__()
        self.setProperty("mm", "card")
        p = o.piece
        row = QHBoxLayout(self)
        row.setContentsMargins(10, 6, 10, 6)
        row.setSpacing(10)
        row.addWidget(PictureBox(40, pictures, p.key), 0,
                      Qt.AlignmentFlag.AlignTop)
        words = QVBoxLayout()
        words.setSpacing(0)
        slot = G.slot_of(p.slot)
        said = [K.slot_name(catalog, slot)
                or tr("save.page.slot_number", n=slot),
                catalog.item_title(p.key)]
        words.addWidget(label(said[0], "dim", 12, wrap=True))
        words.addWidget(label(said[1], "text", 14, wrap=True))
        if p.gear:
            said.append(in_a_row(map(catalog.item_title, p.gear)))
            words.addWidget(label(said[-1], "label", 12, wrap=True))
        if o.why:
            words.addWidget(label(o.why, "bad", 12, wrap=True))
        row.addLayout(words, 1)
        text, kind = _STATES[o.state]
        self.state = label(tr(text), kind, 12, bold=True)
        row.addWidget(self.state, 0, Qt.AlignmentFlag.AlignTop)
        self.setAccessibleName(", ".join(filter(None, (
            *said, self.state.text(), o.why))))


class BuildDialog(Dialog):
    """``build`` is what was chosen once it is accepted, with ``refine`` and
    ``gear`` as they were ticked. It is for the character ``who``.
    ``months`` are the keys of their names."""

    def __init__(self, doc: OpenSave, catalog: D.Catalog, pictures: Pictures,
                 months: tuple[str, ...], parent: QWidget,
                 chosen: str = "", who: int = G.KLIFF):
        super().__init__(parent)
        self._who = who
        builds = V.builds_for(who)
        self._doc, self._catalog, self._pictures = doc, catalog, pictures
        self._months = months
        self._seen: dict[str, list[V.Outcome]] = {}
        wide = min(820, max(320, parent.width() - 60))
        beside = wide >= _BESIDE
        self.widget.setFixedWidth(wide)
        self.widget.setStyleSheet(stylesheet())
        self.setAccessibleName(tr("save.page.builds_title"))
        self.viewLayout.addWidget(SubtitleLabel(self.accessibleName()))
        self.viewLayout.addWidget(label(
            tr("save.page.builds_about", who=G.NAMES[who]), "label", 13, wrap=True))
        middle = QHBoxLayout() if beside else QVBoxLayout()
        middle.setSpacing(14)
        high = max(150, min(430, parent.height() - 330))
        names, col = self._scroll(high if beside else 96)
        if beside:
            names.setFixedWidth(230)
        middle.addWidget(names)
        self._one = QButtonGroup(self)
        self.names: dict[str, QPushButton] = {}
        for b in builds:
            w = button(build_name(b), "tab", 34, 13)
            w.setCheckable(True)
            w.clicked.connect(lambda _c=False, b=b: self.choose(b))
            self._one.addButton(w)
            self.names[b.id] = w
            col.addWidget(w)
        col.addStretch(1)
        right = QVBoxLayout()
        right.setSpacing(4)
        self._about = label("", "text", 14, wrap=True)
        right.addWidget(self._about)
        line = QHBoxLayout()
        line.setSpacing(10)
        self._from = label("", "dim", 12, wrap=True)
        line.addWidget(self._from, 1)
        self.guide = button(tr("save.page.build_guide"), "plain", 28, 12)
        self.guide.clicked.connect(lambda: QDesktopServices.openUrl(
            QUrl(self.build.url)))
        line.addWidget(self.guide)
        right.addLayout(line)
        self._area, self._col = self._scroll(
            high - 60 if beside else max(120, high - 150))
        right.addWidget(self._area, 1)
        middle.addLayout(right, 1)
        self.viewLayout.addLayout(middle)
        self._refine = CheckBox(tr("save.page.build_refine"))
        self._gear = CheckBox(tr("save.page.build_gear"))
        for box in self._refine, self._gear:
            box.setChecked(True)
            box.setFont(font(13))
            self.viewLayout.addWidget(box)
        self.yesButton.setText(tr("save.page.build_load"))
        self.cancelButton.setText(tr("main.cancel"))
        self.pieces: list[_Piece] = []
        self.choose(next((b for b in builds if b.id == chosen), builds[0]))
        self.first = self.names[self.build.id]

    @staticmethod
    def _scroll(high: int) -> tuple[SmoothScrollArea, QVBoxLayout]:
        area = SmoothScrollArea()
        area.setWidgetResizable(True)
        area.setFrameShape(QFrame.Shape.NoFrame)
        area.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        area.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        area.setFixedHeight(high)
        inside = QWidget()
        inside.setObjectName("buildList")
        inside.setStyleSheet("#buildList { background: transparent; }")
        col = QVBoxLayout(inside)
        col.setContentsMargins(0, 0, 12, 0)
        col.setSpacing(5)
        area.setWidget(inside)
        area.enableTransparentBackground()
        return area, col

    @property
    def refine(self) -> bool:
        return self._refine.isChecked()

    @property
    def gear(self) -> bool:
        return self._gear.isChecked()

    @property
    def outcomes(self) -> list[V.Outcome]:
        return self._seen[self.build.id]

    def choose(self, build: V.Build) -> None:
        """Show what is in this set."""
        self.build = build
        self.names[build.id].setChecked(True)
        if build.id not in self._seen:
            self._seen[build.id] = self._doc.look_at_build(
                build, self._who)
        self._about.setText(tr(_TEXTS[build.id][1]))
        self._from.setText(tr(
            "save.page.build_from", source=build.source, year=build.year,
            month=tr(self._months[build.month - 1])))
        while (it := self._col.takeAt(0)) is not None:
            if (w := it.widget()) is not None:
                w.hide()
                w.deleteLater()
        self.pieces = [_Piece(self._catalog, self._pictures, o)
                       for o in self.outcomes]
        for w in self.pieces:
            self._col.addWidget(w)
        self._col.addStretch(1)
        self._area.verticalScrollBar().setValue(0)
        self.yesButton.setEnabled(any(o.state != V.NOT
                                      for o in self.outcomes))
