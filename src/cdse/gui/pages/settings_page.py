"""The settings: how the app looks, its language, and where the game is."""
from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

from PySide6.QtCore import QProcess, Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QVBoxLayout, QWidget
from qfluentwidgets import (
    ColorDialog,
    ComboBox,
    FluentIcon,
    InfoBar,
    InfoBarPosition,
    PrimaryPushButton,
    PushButton,
    PushSettingCard,
    SettingCard,
    SettingCardGroup,
    SmoothScrollArea,
    SubtitleLabel,
    SwitchButton,
    setTheme,
    setThemeColor,
)

from cdse import i18n, settings
from cdse.gui import accent, look, setting_rows, theme
from cdse.gui.file_dialogs import pick_directory
from cdse.gui.page_texts import PageTexts
from cdse.gui.updates import OUT, READY, Updates, at_start
from cdse.i18n import tr
from cdse.storage.game_finder import resolve_game_directory

logger = logging.getLogger(__name__)


class SettingsPage(SmoothScrollArea):
    game_chosen = Signal(Path)
    language_chosen = Signal(str)

    def __init__(self, game: Path | None, parent: QWidget | None = None,
                 updates: Updates | None = None):
        super().__init__(parent)
        self.setObjectName("SettingsPage")
        self.setWidgetResizable(True)
        self._text = PageTexts()
        self._game = game
        inside = QWidget()
        rows = QVBoxLayout(inside)
        rows.setContentsMargins(36, 20, 36, 20)
        rows.setSpacing(20)
        self._title = SubtitleLabel()
        self._text(self._title.setText, "settings.title")
        rows.addWidget(self._title)

        self._looks = SettingCardGroup("", inside)
        self._text(self._looks.titleLabel.setText, "settings.personalization")
        self.theme = self._choice(FluentIcon.BRUSH, "settings.theme")
        self.theme.addItems([""] * len(settings.THEMES))
        self._text.do(self._theme_names)
        self.theme.setCurrentIndex(settings.THEMES.index(
            settings.get("theme", "dark", settings.THEMES)))
        self.theme.currentIndexChanged.connect(self._set_theme)

        self.language = self._choice(FluentIcon.LANGUAGE, "settings.language")
        for code, name in i18n.available_languages():
            self.language.addItem(name, userData=code)
        self.language.setCurrentIndex(
            self.language.findData(i18n.current_language()))
        self.language.currentIndexChanged.connect(self._set_language)

        card = self._card(FluentIcon.PALETTE, "settings.accent_color")
        self._swatch = QWidget(card)
        self._swatch.setFixedSize(22, 22)
        self._show_accent()
        self.accent = PushButton(card)
        self.accent.setMinimumWidth(110)
        self._text(self.accent.setText, "settings.accent_color_pick")
        self.accent.clicked.connect(self._pick_accent)
        self._put(card, self._swatch, self.accent)

        card = self._card(FluentIcon.ZOOM, "settings.interface_zoom")
        # Qt scales what it draws from the start on, not later
        self.restart = PrimaryPushButton(card)
        self._text(self.restart.setText, "settings.restart_now")
        self.restart.clicked.connect(self._restart)
        self.restart.hide()
        self.zoom = ComboBox(card)
        self.zoom.setMinimumWidth(140)
        self.zoom.addItems([f"{float(s):.0%}" for s in settings.SCALES])
        self.zoom.setCurrentIndex(settings.SCALES.index(
            settings.get("zoom", "1.0", settings.SCALES)))
        self.zoom.currentIndexChanged.connect(self._set_zoom)
        self._put(card, self.restart, self.zoom)
        rows.addWidget(self._looks)

        group = SettingCardGroup("", inside)
        self._text(group.titleLabel.setText, "settings.game")
        self.folder = PushSettingCard("", FluentIcon.FOLDER, "", "", group)
        self._text(self.folder.setTitle, "settings.game_dir")
        self._text(self.folder.button.setText, "settings.browse")
        self._text.do(self._show_folder)
        self.folder.button.setMinimumWidth(140)
        self.folder.clicked.connect(self._pick_folder)
        group.addSettingCard(self.folder)
        rows.addWidget(group)
        if updates is not None:
            rows.addWidget(self._update_rows(inside, updates))
        rows.addStretch(1)
        setting_rows.wrap(inside)
        self.setWidget(inside)
        self.enableTransparentBackground()

    def _update_rows(self, inside: QWidget, of: Updates) -> SettingCardGroup:
        self._updates = of
        group = SettingCardGroup("", inside)
        self._text(group.titleLabel.setText, "update.title")
        self.update_card = card = SettingCard(FluentIcon.UPDATE, "", " ",
                                              group)
        self._text(card.setTitle, "update.app")
        self.update_button = PushButton(card)
        self.update_button.setMinimumWidth(140)
        self.update_button.clicked.connect(self._update)
        self._put(card, self.update_button)
        group.addSettingCard(card)
        self._text.do(self._show_update)
        of.changed.connect(self._show_update)

        card = SettingCard(FluentIcon.SYNC, "", " ", group)
        self._text(card.setTitle, "update.at_start")
        self._text(card.setContent, "update.at_start_desc")
        self.look_at_start = SwitchButton(card)
        self.look_at_start.setOnText("")
        self.look_at_start.setOffText("")
        self.look_at_start.setChecked(at_start())
        self.look_at_start.checkedChanged.connect(
            lambda on: settings.put("updates", "on" if on else "off"))
        self._put(card, self.look_at_start)
        group.addSettingCard(card)
        return group

    def _show_update(self) -> None:
        of = self._updates
        self.update_card.setContent(of.text())
        self.update_button.setText(tr(
            of.page_key if of.state == OUT and of.by_hand else
            "update.now" if of.state == OUT else
            "update.install" if of.state == READY else "update.look"))
        self.update_button.setEnabled(not of.busy)

    def _update(self) -> None:
        of = self._updates
        (of.install if of.state == READY else of.get
         if of.state == OUT and not of.by_hand
         else of.open_page if of.state == OUT else of.look)()

    # ── the rows ───────────────────────────────────────────────────────

    def _card(self, icon: FluentIcon, key: str) -> SettingCard:
        card = SettingCard(icon, "", " ", self._looks)
        self._text(card.setTitle, key)
        self._text(card.setContent, f"{key}_desc")
        self._looks.addSettingCard(card)
        return card

    def _choice(self, icon: FluentIcon, key: str) -> ComboBox:
        card = self._card(icon, key)
        box = ComboBox(card)
        box.setMinimumWidth(140)
        self._put(card, box)
        return box

    @staticmethod
    def _put(card: SettingCard, *what: QWidget) -> None:
        for w in what:
            card.hBoxLayout.addWidget(w, 0, Qt.AlignmentFlag.AlignRight)
            card.hBoxLayout.addSpacing(10)
        card.hBoxLayout.addSpacing(6)

    def _theme_names(self) -> None:
        for i, key in enumerate(("settings.theme_light", "settings.theme_dark",
                                 "settings.theme_auto")):
            self.theme.setItemText(i, tr(key))

    def _show_folder(self) -> None:
        self.folder.setContent(
            str(self._game) if self._game else
            tr("settings.game_dir_not_configured"))

    def _show_accent(self) -> None:
        self._swatch.setStyleSheet(
            f"background: {look.c()['gold']}; border-radius: 3px;")

    def retranslate_ui(self) -> None:
        self._text.again()

    # ── what they do ───────────────────────────────────────────────────

    def _set_theme(self, at: int) -> None:
        name = settings.THEMES[at]
        settings.put("theme", name)
        setTheme(theme.of(name))
        self._show_accent()

    def _set_language(self, _at: int) -> None:
        code = self.language.currentData()
        settings.put("language", code)
        self.language_chosen.emit(code)
        self._bar(InfoBar.success, "settings.language_applied")

    def _pick_accent(self) -> None:
        box = ColorDialog(QColor(look.c()["gold"]),
                          tr("settings.accent_color"), self.window(),
                          enableAlpha=False)
        box.colorChanged.connect(self._set_accent)
        box.exec()
        box.deleteLater()

    def _set_accent(self, colour: QColor) -> None:
        settings.put("accent", colour.name())
        setThemeColor(colour.name())
        self._show_accent()
        accent.notify_changed()

    def _set_zoom(self, at: int) -> None:
        settings.put("zoom", settings.SCALES[at])
        self.restart.show()

    def _restart(self) -> None:
        """Close as ever, which may be refused, and then start again."""
        window = self.window()
        if not window.close():
            return
        os.environ.pop("QT_SCALE_FACTOR", None)
        frozen = getattr(sys, "frozen", False)
        # what the program file unpacked goes away with this process
        os.environ["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
        QProcess.startDetached(
            sys.executable, [*([] if frozen else ["-m", "cdse"]), "--again"])

    def _pick_folder(self) -> None:
        got = pick_directory(self.window(), tr("setup.browse_dialog_title"),
                             str(self._game or ""))
        if not got:
            return
        try:
            game = resolve_game_directory(Path(got))
        except OSError:
            game = None
        if game is None:
            self._bar(InfoBar.error, "settings.invalid_dir")
            return
        self._game = game
        settings.put("game", str(game))
        self._show_folder()
        self.game_chosen.emit(game)

    def _bar(self, make, key: str) -> None:
        make(title=tr(f"{key}_title"), content=tr(f"{key}_body"),
             duration=5000, position=InfoBarPosition.TOP,
             parent=self.window())
