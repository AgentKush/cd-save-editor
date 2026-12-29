"""The main window: the Save Editor, the settings, and what the app is."""
from __future__ import annotations

import logging
from pathlib import Path

from PySide6.QtCore import (
    Property,
    QByteArray,
    QEasingCurve,
    QEvent,
    QPropertyAnimation,
    QSize,
    Qt,
)
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication, QWidget
from qfluentwidgets import (
    FluentWindow,
    NavigationItemPosition,
    NavigationWidget,
    qconfig,
    setTheme,
)

from cdse import APP_NAME, __version__, i18n, settings
from cdse.gui import look, theme
from cdse.gui.look.art import LookIcon
from cdse.gui.pages.about_page import AboutPage
from cdse.gui.pages.save_editor_page import SaveEditorPage
from cdse.gui.pages.settings_page import SettingsPage
from cdse.gui.updates import Updates
from cdse.i18n import tr

logger = logging.getLogger(__name__)


class Logo(NavigationWidget):
    """The emblem at the top of the sidebar, with the app's name beside it
    while the sidebar is open. The look draws it (``look.skin``)."""

    _LOW, _HIGH = 36, 100

    def __init__(self) -> None:
        super().__init__(isSelectable=False)
        self.setFixedSize(40, self._LOW)
        self._grow = QPropertyAnimation(self, b"high", self)
        self._grow.setDuration(350)
        self._grow.setEasingCurve(QEasingCurve.Type.OutCubic)

    def _set_high(self, h: int) -> None:
        self.setFixedHeight(h)

    high = Property(int, QWidget.height, _set_high)

    def setCompacted(self, isCompacted: bool) -> None:
        if isCompacted == self.isCompacted:
            return
        self.isCompacted = isCompacted
        self.setFixedWidth(40 if isCompacted else self.EXPAND_WIDTH)
        self._grow.stop()
        self._grow.setStartValue(self.height())
        self._grow.setEndValue(self._LOW if isCompacted else self._HIGH)
        self._grow.start()


class Window(FluentWindow):
    def __init__(self, game: Path | None) -> None:
        super().__init__()
        # Windows would tint it with the wallpaper, and dim it without focus
        self.setMicaEffectEnabled(False)
        # with the version, so that a picture of the window says which one it is
        self.setWindowTitle(f"{APP_NAME} {__version__}")
        self._fit_screen()
        self.restoreGeometry(QByteArray.fromBase64(
            settings.get("window").encode("ascii", "ignore")))
        self.titleBar.iconLabel.hide()
        self.titleBar.titleLabel.setAttribute(
            Qt.WidgetAttribute.WA_TransparentForMouseEvents)

        self._game = game
        self.save_editor = SaveEditorPage(self)
        self.save_editor.game = lambda: (self._game, None, None)
        self.updates = Updates(self, lambda: self._game)
        self.settings_page = SettingsPage(game, self, self.updates)
        self.settings_page.game_chosen.connect(self._new_game)
        self.settings_page.language_chosen.connect(self._new_language)
        self.about = AboutPage(self)
        self.pages = [self.save_editor, self.settings_page, self.about]

        self.logo = Logo()
        nav = self.navigationInterface
        nav.addWidget("logo", self.logo, lambda: self.switchTo(self.about),
                      NavigationItemPosition.TOP)
        for page, icon, key, at in zip(
                self.pages, ("save", "settings", "about"), _NAMES,
                (NavigationItemPosition.TOP, NavigationItemPosition.BOTTOM,
                 NavigationItemPosition.BOTTOM), strict=True):
            self.addSubInterface(page, LookIcon(icon), tr(key), at)
        nav.setMinimumExpandWidth(1400)
        nav.setAcrylicEnabled(False)
        nav.setReturnButtonVisible(False)
        nav.panel.expandAni.setDuration(350)
        nav.panel.expandAni.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._fit_navigation()
        look.dress(self)
        qconfig.themeChanged.connect(self._new_theme)
        QApplication.styleHints().colorSchemeChanged.connect(
            self._system_theme)

    def _fit_screen(self) -> None:
        """A good size, or less where the screen has no room for it: the
        button that saves is at the bottom."""
        room = self.screen().availableGeometry()
        if QGuiApplication.platformName().startswith("wayland"):
            # Qt doesn't know there how high the desktop's bar is
            bar = round(60 / self.screen().devicePixelRatio())
            room.setHeight(room.height() - bar)
        least = QSize(1000, 700).boundedTo(room.size())
        first = QSize(1240, 820).boundedTo(room.size())
        self.setMinimumSize(least)
        self.resize(first)
        self.move(room.center() - self.rect().center())

    def _fit_navigation(self) -> None:
        """Make the open sidebar as wide as its longest label needs."""
        panel = self.navigationInterface.panel
        rows = [panel.widget(p.objectName()) for p in self.pages]
        # around the text: 44 before, 13 after, 10 for the panel's edges
        need = max(r.itemWidget.fontMetrics().horizontalAdvance(r.text())
                   for r in rows) + 71
        wide = min(max(220, need), 340)
        if wide == panel.expandWidth:
            return
        panel.setExpandWidth(wide)
        if not panel.isCollapsed():
            for r in rows:
                r.setFixedWidth(wide - 10)
                r.itemWidget.setFixedWidth(wide - 10)
            panel.resize(wide, panel.height())

    def _new_game(self, game: Path) -> None:
        self._game = game
        look.use_game(game)

    def _new_language(self, code: str) -> None:
        i18n.load(code)
        look.language_changed()
        QApplication.setLayoutDirection(
            Qt.LayoutDirection.RightToLeft if i18n.is_rtl()
            else Qt.LayoutDirection.LeftToRight)
        for page, key in zip(self.pages, _NAMES, strict=True):
            row = self.navigationInterface.widget(page.objectName())
            row.setText(tr(key))
            row.setToolTip(tr(key))
            page.retranslate_ui()
        self.updates.again()
        self._fit_navigation()

    def _system_theme(self) -> None:
        if settings.get("theme") == "auto":
            setTheme(theme.of("auto"))

    def _new_theme(self) -> None:
        for w in (self, self.titleBar):
            w.style().unpolish(w)
            w.style().polish(w)
            w.update()

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        # Windows sends one while the window is still being made
        title = getattr(self.titleBar, "titleLabel", None)
        if title is None:
            return
        title.adjustSize()
        title.move((self.width() - title.width()) // 2,
                   (self.titleBar.height() - title.height()) // 2)

    def closeEvent(self, e: QEvent) -> None:
        """The editor's changes aren't kept: ask before anything is ended."""
        if not self.save_editor.may_close():
            e.ignore()
            return
        settings.put("window", bytes(
            self.saveGeometry().toBase64()).decode("ascii"))
        self.hide()
        self.save_editor.stop()
        super().closeEvent(e)


#: what ``Window.pages`` are called in the sidebar
_NAMES = ("nav.save_editor", "nav.settings", "nav.about")
