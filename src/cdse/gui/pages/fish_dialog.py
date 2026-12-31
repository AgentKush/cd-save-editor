"""How big the biggest catch of a fish is. What a save says of it is in
``cdse.engine.save_fishing``."""
from __future__ import annotations

from PySide6.QtWidgets import QDoubleSpinBox, QWidget
from qfluentwidgets import SubtitleLabel

from cdse.engine import save_fishing as FI
from cdse.gui.pages.quest_dialogs import UNTRIED
from cdse.gui.pages.widgets import Dialog, label, stylesheet
from cdse.i18n import tr

__all__ = ["FishDialog"]


class FishDialog(Dialog):
    """``tenths`` is the size that was typed in; ``most`` the biggest that
    can be, both in tenths of a centimetre."""

    def __init__(self, name: str, now: int, most: int, parent: QWidget):
        super().__init__(parent)
        self.widget.setFixedWidth(min(480, max(320, parent.width() - 60)))
        self.widget.setStyleSheet(stylesheet())
        self.setAccessibleName(tr("save.fish.ask", fish=name))
        title = SubtitleLabel(self.accessibleName())
        title.setWordWrap(True)
        self.viewLayout.addWidget(title)
        self.box = QDoubleSpinBox()
        self.box.setDecimals(1)
        self.box.setRange(.1, most / 10)
        self.box.setSuffix(tr("save.fish.cm"))
        self.box.setAccessibleName(tr("save.fish.size"))
        if now:
            self.box.setValue(now / 10)
        self.box.setMinimumHeight(34)
        self.viewLayout.addWidget(self.box)
        for text, part in ((tr("save.fish.limit", n=f"{FI.MOST // 10}"),
                            "label"), (tr("save.fish.for_show"), "label"),
                           (tr(UNTRIED), "dim")):
            self.viewLayout.addWidget(label(text, part, 13, wrap=True))
        self.yesButton.setText(tr("save.fish.set"))
        self.cancelButton.setText(tr("save.journalui.go_back"))
        self.first = self.box

    @property
    def tenths(self) -> int:
        self.box.interpretText()
        return FI.tenths(self.box.value())
