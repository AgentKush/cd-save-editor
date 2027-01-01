"""What the app is, where its files are, and who made what it is made of."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QRectF
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget
from qfluentwidgets import (
    BodyLabel,
    CaptionLabel,
    CardWidget,
    PushButton,
    SmoothScrollArea,
    StrongBodyLabel,
    SubtitleLabel,
    isDarkTheme,
)

from cdse import APP_NAME, __version__
from cdse.engine.save_editor import backups_folder
from cdse.gui import news
from cdse.gui.look import art
from cdse.gui.page_texts import PageTexts
from cdse.i18n import tr
from cdse.platform import app_data_dir, open_path


class _Emblem(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.setFixedSize(96, 96)

    def paintEvent(self, _e) -> None:
        p = QPainter(self)
        art.emblem(p, QRectF(self.rect()), rim=isDarkTheme())
        p.end()


class AboutPage(SmoothScrollArea):
    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("AboutPage")
        self.setWidgetResizable(True)
        self._text = PageTexts()
        self._inside = QWidget()
        self._rows = QVBoxLayout(self._inside)
        self._rows.setContentsMargins(36, 20, 36, 20)
        self._rows.setSpacing(12)

        card, words = self._card(_Emblem())
        words.addWidget(SubtitleLabel(APP_NAME, card))
        version = StrongBodyLabel(card)
        self._text.do(lambda: version.setText(
            tr("about.version", version=__version__)))
        words.addWidget(version)
        self.news = PushButton(card)
        self._text(self.news.setText, "update.news")
        self.news.clicked.connect(lambda: news.show(self.window()))
        card.layout().addWidget(self.news)
        self._line(words, "about.what")
        self._line(words, "about.not_official")

        for key, folder in (("about.backups", backups_folder),
                            ("about.log", app_data_dir)):
            card, words = self._card()
            title = StrongBodyLabel(card)
            self._text(title.setText, key)
            words.addWidget(title)
            self._line(words, f"{key}_desc")
            show = PushButton(card)
            self._text(show.setText, "gamedata.open_folder")
            show.clicked.connect(
                lambda _c=False, folder=folder: self._show(folder()))
            card.layout().addWidget(show)

        for key, lines in (
                ("about.credits", ("about.from_cdumm",)),
                ("about.license", ("about.license_name",
                                   "about.license_desc"))):
            title = SubtitleLabel(self._inside)
            self._text(title.setText, key)
            self._rows.addSpacing(8)
            self._rows.addWidget(title)
            _card, words = self._card()
            for line in lines:
                self._line(words, line)
        self._rows.addStretch(1)
        self.setWidget(self._inside)
        self.enableTransparentBackground()

    def _card(self, *before: QWidget) -> tuple[CardWidget, QVBoxLayout]:
        card = CardWidget(self._inside)
        row = QHBoxLayout(card)
        row.setContentsMargins(24, 16, 24, 16)
        row.setSpacing(20)
        for w in before:
            row.addWidget(w)
        words = QVBoxLayout()
        words.setSpacing(4)
        row.addLayout(words, 1)
        self._rows.addWidget(card)
        return card, words

    def _line(self, to: QVBoxLayout, key: str) -> None:
        kind = CaptionLabel if key.endswith("_desc") else BodyLabel
        line = kind(self._inside)
        line.setWordWrap(True)
        self._text(line.setText, key)
        to.addWidget(line)

    @staticmethod
    def _show(folder: Path) -> None:
        folder.mkdir(parents=True, exist_ok=True)
        open_path(folder)

    def retranslate_ui(self) -> None:
        self._text.again()
