"""What the newest version has changed and fixed, shown once after an update
and from the About page. Only that version: the others are on the web."""
from __future__ import annotations

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QHBoxLayout, QWidget
from qfluentwidgets import SubtitleLabel

from cdse import __version__, settings, update
from cdse.gui.pages.widgets import Dialog, button, label, stylesheet
from cdse.i18n import tr

__all__ = ["NEWS", "OF", "NewsDialog", "is_new", "show"]

#: the version that ``NEWS`` is about. A test holds on to it: a new version
#: needs new texts, and the old ones go.
OF = "0.1.11"
NEWS = ("update.new_shown", "update.new_own_line")


def is_new(updated: bool) -> bool:
    """Whether this version runs for the first time in place of an older one:
    the app has ``updated`` itself, or its file was replaced by hand. Somebody
    who has only just got the app has had no other version."""
    seen = settings.get("seen")
    if seen != __version__:
        settings.put("seen", __version__)
    # those before 0.1.11 kept no "seen", but where their window was
    return updated or seen != __version__ and bool(
        seen or settings.get("window"))


class NewsDialog(Dialog):
    def __init__(self, parent: QWidget, updated: bool = False):
        super().__init__(parent)
        self.widget.setFixedWidth(min(560, max(320, parent.width() - 60)))
        self.widget.setStyleSheet(stylesheet())
        self.setAccessibleName(tr("update.news"))
        self.viewLayout.addWidget(SubtitleLabel(self.accessibleName()))
        self.viewLayout.addWidget(label(
            tr("update.done" if updated else "about.version",
               version=__version__), "label", 13, wrap=True))
        for key in NEWS:
            line = QHBoxLayout()
            line.setSpacing(8)
            mark = label("•", "label", 14)
            line.addWidget(mark, 0, Qt.AlignmentFlag.AlignTop)
            line.addWidget(label(tr(key), "text", 14, wrap=True), 1)
            self.viewLayout.addLayout(line)
        self.all = button(tr("update.all"), "plain", 32, 13)
        self.all.clicked.connect(lambda: QDesktopServices.openUrl(
            QUrl(update.nexus() or update.ALL)))
        row = QHBoxLayout()
        row.addWidget(self.all)
        row.addStretch(1)
        self.viewLayout.addLayout(row)
        self.yesButton.setText(tr("main.close"))
        self.cancelButton.hide()
        self.first = self.yesButton


def show(window: QWidget, updated: bool = False) -> NewsDialog:
    """Over ``window``, which goes on meanwhile."""
    box = NewsDialog(window, updated)
    box.finished.connect(box.deleteLater)
    box.open()
    return box
