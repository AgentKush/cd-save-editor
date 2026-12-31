"""Which hour the time of day is moved on to. What a save says of the time is
in ``cdse.engine.save_time``."""
from __future__ import annotations

from PySide6.QtWidgets import QHBoxLayout, QPushButton, QWidget
from qfluentwidgets import SubtitleLabel

from cdse.engine import save_time as TM
from cdse.engine.save_editor import OpenSave
from cdse.gui.pages.quest_dialogs import UNTRIED
from cdse.gui.pages.widgets import Dialog, button, label, stylesheet
from cdse.i18n import tr

__all__ = ["TimeDialog", "time_button", "time_texts"]

_NAMES = ("save.page.time_morning", "save.page.time_noon",
          "save.page.time_evening", "save.page.time_night")


def time_button(doc: OpenSave) -> str:
    """What the button for the time says."""
    return tr("save.page.time_stay" if doc.time_next is not None
              else "save.page.time_change")


def time_texts(doc: OpenSave) -> tuple[str, ...]:
    """What time it is, and what it will be or why it stays."""
    now = doc.clock
    is_now = (tr("save.page.time_now", time=now.text),) if now.text else ()
    if now.why:
        return *is_now, now.why
    return (*is_now, _goes(doc, doc.time_next)
            if doc.time_next is not None else tr("save.page.time_can"),
            tr("save.page.time_weather"))


def _goes(doc: OpenSave, hour: int) -> str:
    """What time it is after the change, and how much later that is."""
    was = TM.to_clock(doc.clock.raw)
    then = TM.to_clock(TM.next_at(doc.clock.raw, hour))
    late = (then[0] - was[0]) * 24 * 60 + (then[1] - was[1]) // 60_000
    return tr("save.page.time_goes_next_day" if then[0] > was[0] else
              "save.page.time_goes", time=f"{hour:02d}:00",
              hours=late // 60, minutes=late % 60)


class TimeDialog(Dialog):
    """``hour`` is the one that was chosen."""

    def __init__(self, doc: OpenSave, parent: QWidget):
        super().__init__(parent)
        self._doc, self.hour = doc, TM.HOURS[0]
        self.widget.setFixedWidth(min(560, max(320, parent.width() - 60)))
        self.widget.setStyleSheet(stylesheet())
        self.setAccessibleName(tr("save.page.time_ask"))
        self.viewLayout.addWidget(SubtitleLabel(self.accessibleName()))
        self.viewLayout.addWidget(label(
            tr("save.page.time_now", time=doc.clock.text), "label", 13,
            wrap=True))
        self.buttons: dict[int, QPushButton] = {}
        names = QHBoxLayout()
        names.setSpacing(6)
        for hour, name in zip(TM.HOURS, _NAMES, strict=True):
            names.addWidget(self._add(hour, tr(name)), 1)
        self.viewLayout.addLayout(names)
        others = [h for h in range(24) if h not in TM.HOURS]
        for i in range(0, len(others), 10):
            line = QHBoxLayout()
            line.setSpacing(4)
            for hour in others[i:i + 10]:
                b = self._add(hour, f"{hour:02d}")
                b.setMinimumWidth(38)
                line.addWidget(b, 1)
            self.viewLayout.addLayout(line)
        self._goes = label("", "text", 14, wrap=True)
        self.viewLayout.addWidget(self._goes)
        self.viewLayout.addWidget(label(
            tr("save.page.time_moves_all"), "label", 13, wrap=True))
        self.viewLayout.addWidget(label(tr(UNTRIED), "dim", 12, wrap=True))
        self.yesButton.setText(tr("save.page.time_set"))
        self.cancelButton.setText(tr("save.page.time_stay"))
        self.first = self.buttons[self.hour]
        self._choose(self.hour)

    def _add(self, hour: int, text: str) -> QPushButton:
        b = button(text, "pill", 32, 13)
        b.setCheckable(True)
        b.setAccessibleName(f"{hour:02d}:00")
        b.setToolTip(f"{hour:02d}:00")
        b.clicked.connect(lambda: self._choose(hour))
        self.buttons[hour] = b
        return b

    def _choose(self, hour: int) -> None:
        self.hour = hour
        for h, b in self.buttons.items():
            b.setChecked(h == hour)
        self._goes.setText(_goes(self._doc, hour))
