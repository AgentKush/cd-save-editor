"""How big the bag should be: a number and a Max button, and what goes with it.

Up to 240 slots the save alone is enough. For more the game needs a mod, which
is saved to a file from here (``engine.save_bag``).
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QWidget
from qfluentwidgets import SubtitleLabel

from cdse.engine import game_data as D
from cdse.engine import save_bag as B
from cdse.engine.save_editor import OpenSave, SaveProblem
from cdse.engine.save_items import in_a_row
from cdse.gui.pages.quest_dialogs import UNTRIED
from cdse.gui.pages.widgets import (
    Dialog,
    NumberField,
    button,
    label,
    stylesheet,
)
from cdse.i18n import tr, trn
from cdse.platform import open_path

__all__ = ["BagDialog", "bag_text"]


def bag_text(doc: OpenSave) -> str:
    """How full the bag is, and what is past the slots the game gives."""
    if doc.bag_note:
        return doc.bag_note
    size, past = doc.bag_size, doc.bag_past
    used = doc.bag_used
    # the game counts a stack that is too big as several slots, and picks
    # nothing up while they are more than the bag has
    fill = doc.fill()
    large = fill.split > fill.things
    used = max(used, fill.split)
    text = tr("save.page.bag_overfull" if used > size else
              "save.page.room_used", used=f"{used:,}", size=f"{size:,}")
    more = [tr("save.page.bag_large")] if large else []
    if full := large and fill.tight:
        more += [tr("save.page.bag_most", items=in_a_row(
                     f"{name} ({n:,})" for name, n in doc.takes_most())),
                 tr("save.page.bag_full")]
    if doc.bag_change:
        more.append(tr("save.page.room_next", n=f"{doc.bag_next:,}"))
    if past and doc.bag_mod:
        more.append(trn("save.page.bag_past_mod", past,
                        most=f"{doc.bag_own_most:,}"))
    elif past and not full:             # that one says it already
        more.append(trn("save.page.bag_past", past, size=f"{size:,}"))
    return tr("save.page.room_and_more", room=text, more=" ".join(more)) \
        if more else text


class BagDialog(Dialog):
    """``slots`` is what was chosen once it is accepted. ``save_mod`` asks
    where the mod is to go and gives the file, or None when there is none;
    what it raises is shown. ``no_mod`` is why no mod can help here, or ""."""

    def __init__(self, doc: OpenSave, save_mod: Callable[[], Path | None],
                 no_mod: str, parent: QWidget):
        super().__init__(parent)
        self._doc, self._save_mod = doc, save_mod
        self._file: Path | None = None
        try:
            self._setting = doc.bag_setting()
        except SaveProblem:
            if doc.bag_note:
                raise
            self._setting = None            # it has all there is
        self.widget.setFixedWidth(min(560, max(320, parent.width() - 60)))
        self.widget.setStyleSheet(stylesheet())
        self.setAccessibleName(tr("save.page.bag_size_ask"))
        self.viewLayout.addWidget(SubtitleLabel(self.accessibleName()))
        if self._setting is not None:
            self._add_number()
        else:
            self.viewLayout.addWidget(label(
                tr("save.page.bag_has_all", n=f"{doc.bag_size:,}"), "label",
                13, wrap=True))
        self._add_mod(no_mod)
        self.yesButton.setText(tr("save.page.bag_size_set"))
        self.yesButton.setVisible(self._setting is not None)
        self.cancelButton.setText(tr("save.page.bag_size_cancel")
                                  if self._setting is not None
                                  else tr("main.close"))
        self._show()

    def _add_number(self) -> None:
        self.field = NumberField(self._setting, tr("save.page.bag_size_of"))
        self.field.typed.connect(
            lambda text: self._set(D.parse_text(self._setting, text)))
        self.field.stepped.connect(
            lambda n: self._set(self._setting.value + n))
        self.field.settled.connect(self._show)
        self.field.edit.textEdited.connect(lambda _text: self._show())
        self.most = button(tr("save.page.bag_size_max",
                              n=f"{self._setting.hi:,}"), "plain", 32, 13)
        self.most.clicked.connect(self._max)
        self.field.row.addWidget(self.most)     # in line with the number
        self.first = self.field.edit
        self.viewLayout.addWidget(self.field)
        self._about = label("", "label", 13, wrap=True)
        self.viewLayout.addWidget(self._about)
        self.viewLayout.addWidget(label(tr(UNTRIED), "dim", 12, wrap=True))

    def _add_mod(self, no_mod: str) -> None:
        """What can give more than the game does by itself."""
        doc = self._doc
        most, own = f"{B.MOST:,}", f"{doc.bag_own_most:,}"
        self.viewLayout.addSpacing(8)
        if not no_mod and not doc.bag_mod:
            self.viewLayout.addWidget(label(
                tr("save.page.bag_up_to", n=most), "text", 15))
        self._mod = label("", "label", 13, wrap=True)
        self.viewLayout.addWidget(self._mod)
        self._bad = label("", "bad", 13, wrap=True)
        self.viewLayout.addWidget(self._bad)
        self._bad.hide()
        self.get_mod = button(tr("save.page.bag_save_mod", mod=B.MOD_NAME),
                              "plain", 32, 13)
        self.get_mod.clicked.connect(self._get_mod)
        self.viewLayout.addWidget(self.get_mod, 0, Qt.AlignmentFlag.AlignLeft)
        self.get_mod.setVisible(not no_mod and not doc.bag_mod)
        off = tr("save.page.bag_mod_off", n=own)
        if no_mod:
            self._points = [no_mod]
        elif doc.bag_mod:
            self._points = [tr("save.page.bag_mod_on"), off]
        else:
            self._points = [
                "", tr("save.page.bag_mod_how"), off,
                tr("save.page.bag_point_one_mod")]

    def _get_mod(self) -> None:
        if self._file is not None:
            open_path(self._file.parent)
            return
        self._bad.hide()
        try:
            self._file = self._save_mod()
        except D.MakerError as e:
            self._bad.setText(str(e))
            self._bad.show()
            return
        if self._file is not None:
            self._points[1] = tr("save.page.bag_mod_saved")
            self.get_mod.setText(tr("gamedata.open_folder"))
            self._show()

    @property
    def slots(self) -> int:
        return self._doc.bag_size if self._setting is None \
            else self._setting.value

    def _max(self) -> None:
        self.field.edit.clearFocus()
        self._set(self._setting.hi)
        if self.field.bad:              # what was typed wrong is over
            self.field.bad = ""
            self.field.edit.setText(self._setting.text)
            self.field._style()

    def _set(self, slots: int) -> None:
        s = self._setting
        if slots != s.original:
            slots = max(s.lo, min(s.hi, slots))
        self._setting = replace(s, value=slots)
        self.field.show_setting(self._setting)
        self._show()

    def _show(self) -> None:
        doc, s = self._doc, self._setting
        if not self._points[0] or len(self._points) == 4:
            # the slots that are chosen count with the mod too
            now = doc.bag_with_mod + self.slots - doc.bag_next
            self._points[0] = tr(
                "save.page.bag_mod_gives", mod=B.MOD_NAME, more=f"{B.MORE:,}",
                now=f"{min(now, B.MOST):,}")
        self._mod.setText(_listed(self._points))
        if s is None:
            return
        self.most.setEnabled(s.value < s.hi)
        most = f"{s.hi:,}"
        points = [] if doc.bag_mod else [
            tr("save.page.bag_point_no_mod", n=most)]
        points += [
            tr("save.page.backpacks_keep") if s.value == s.hi
            else tr("save.page.backpacks_add", n=most),
            tr("save.page.bag_point_final")]
        self._about.setText(_listed(points))
        self.yesButton.setEnabled(not self.field.bad)

    def validate(self) -> bool:
        return self._setting is not None and self.field.finish() \
            and self.yesButton.isEnabled()


def _listed(points: list[str]) -> str:
    return "\n".join(f"\u2022  {x}" for x in points) if len(points) > 1 \
        else points[0]
