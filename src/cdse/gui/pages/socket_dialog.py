"""The sockets of a piece of gear: open them, and put abyss gear in, swap it
or take it out. Nothing is changed in the save before "Use these"."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QPushButton,
    QVBoxLayout,
    QWidget,
)
from qfluentwidgets import SubtitleLabel

from cdse.engine import game_data as D
from cdse.engine import save_sockets as X
from cdse.engine.save_editor import OpenSave, SaveProblem
from cdse.engine.save_items import in_a_row
from cdse.gui.pages.widgets import (
    Dialog,
    ItemPicker,
    PictureBox,
    Pictures,
    button,
    label,
    stylesheet,
)
from cdse.i18n import tr

__all__ = ["GearPicker", "SocketDialog"]


class GearPicker(ItemPicker):
    """The abyss gear that fits. ``item`` is the one that was picked."""

    def __init__(self, doc: OpenSave, catalog: D.Catalog, pictures: Pictures,
                 card: str, parent: QWidget):
        whys = doc.for_sockets(card)

        def find(text: str) -> list[D.Entry]:
            got = [replace(e, internal=whys[e.key] or X.about(catalog, e.key))
                   for e in catalog.search(D.ITEMS, text) if e.key in whys]
            return sorted(got, key=lambda e: bool(whys[e.key]))
        super().__init__(
            catalog, pictures, tr("save.page.sockets_pick_about"),
            whys.__getitem__, parent, find)
        self.viewLayout.itemAt(0).widget().setText(tr(
            "save.page.sockets_pick", item=doc.item(card).title))
        self.yesButton.setText(tr("save.page.sockets_put"))


class _Row(QFrame):
    """One socket."""

    def __init__(self, dialog: SocketDialog, n: int, key: int | None):
        super().__init__()
        self.setProperty("mm", "card")
        name = tr("save.page.socket_n", n=n + 1)
        what = tr("save.page.socket_closed") if key is None else \
            dialog.catalog.item_title(key) if key else \
            tr("save.page.socket_is_empty")
        row = QHBoxLayout(self)
        row.setContentsMargins(10, 6, 10, 6)
        row.setSpacing(10)
        if key:
            row.addWidget(PictureBox(40, dialog.pictures, key))
        else:
            row.addSpacing(50)
        words = QVBoxLayout()
        words.setSpacing(0)
        words.addWidget(label(name, "dim", 12))
        self.what = label(what, "text" if key else "label", 14, wrap=True)
        words.addWidget(self.what)
        row.addLayout(words, 1)
        self.setMinimumHeight(54)
        self.buttons: list[QPushButton] = []

        def add(text: str, do: Callable[[int], None]) -> None:
            b = button(text, "plain", 30, 13)
            b.setAccessibleName(f"{name}: {text}")
            b.clicked.connect(lambda: do(n))
            row.addWidget(b, 0, Qt.AlignmentFlag.AlignVCenter)
            self.buttons.append(b)
        if key is None:
            add(tr("save.page.socket_open"), dialog.open_to)
        elif key:
            add(tr("save.page.socket_swap"), dialog.pick)
            add(tr("save.page.socket_out"), dialog.take_out)
        else:
            add(tr("save.page.socket_put"), dialog.pick)


class SocketDialog(Dialog):
    """``held`` is what is in each open socket. Accepting it puts that in the
    save's changes; why that can't be is shown."""

    def __init__(self, doc: OpenSave, catalog: D.Catalog, pictures: Pictures,
                 card: str, parent: QWidget):
        super().__init__(parent)
        self._doc, self.catalog, self.pictures = doc, catalog, pictures
        self._card = card
        it = doc.item(card)
        self.held, self._most = list(it.sockets), max(
            doc.most_sockets(card), len(it.sockets))
        self._was = it.sockets
        self.widget.setFixedWidth(min(560, max(320, parent.width() - 60)))
        self.widget.setStyleSheet(stylesheet())
        self.setAccessibleName(tr("save.page.sockets_of", item=it.title))
        title = SubtitleLabel(self.accessibleName())
        title.setWordWrap(True)
        self.viewLayout.addWidget(title)
        self.viewLayout.addWidget(label(
            tr("save.page.sockets_about"), "label", 13, wrap=True))
        self._col = QVBoxLayout()
        self._col.setSpacing(6)
        self.viewLayout.addLayout(self._col)
        self.rows: list[_Row] = []
        self.open_all = button(tr("save.page.socket_open_all"), "plain", 30,
                               13)
        self.open_all.clicked.connect(lambda: self.open_to(self._most - 1))
        self.viewLayout.addWidget(self.open_all, 0,
                                  Qt.AlignmentFlag.AlignLeft)
        self._out = label("", "label", 13, wrap=True)
        self.viewLayout.addWidget(self._out)
        self.bad = label("", "bad", 13, wrap=True)
        self.viewLayout.addWidget(self.bad)
        self.yesButton.setText(tr("save.page.sockets_use"))
        self.cancelButton.setText(tr("main.cancel"))
        self._show()
        self.first = self.rows[0].buttons[0]

    def _show(self, focus: int | None = None) -> None:
        for row in self.rows:
            self._col.removeWidget(row)
            row.hide()
            row.deleteLater()
        self.rows = [_Row(self, n, self.held[n] if n < len(self.held)
                          else None) for n in range(self._most)]
        for row in self.rows:
            self._col.addWidget(row)
        # one more has its own button
        self.open_all.setVisible(self._most - len(self.held) > 1)
        out = self._doc.leaves_sockets(self._card, tuple(self.held))
        self._out.setText(tr("save.page.sockets_to_bag", items=in_a_row(
            map(self.catalog.item_title, out))) if out else "")
        self._out.setVisible(bool(out))
        self.bad.hide()
        self.yesButton.setEnabled(tuple(self.held) != self._was)
        if focus is not None:
            self.rows[focus].buttons[0].setFocus()

    def open_to(self, n: int) -> None:
        """Open this socket and those before it."""
        first = len(self.held)
        self.held += [0] * (n + 1 - first)
        self._show(first)

    def take_out(self, n: int) -> None:
        self.held[n] = 0
        self._show(n)

    def pick(self, n: int) -> None:
        """Ask what goes in this socket."""
        picker = GearPicker(self._doc, self.catalog, self.pictures,
                            self._card, self.window())
        try:
            picker.exec()
            key = picker.item
        finally:
            picker.deleteLater()            # the window would keep it
        if key is not None:
            self.held[n] = key
        self._show(n)

    def validate(self) -> bool:
        try:
            self._doc.set_sockets(self._card, tuple(self.held))
        except (SaveProblem, D.MakerError) as e:
            self.bad.setText(str(e))
            self.bad.show()
            return False
        return True
