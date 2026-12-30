"""Looks for a new version of the app, says so over the page, and installs it
when the player wants that. ``cdse.update`` does the work, here on a thread
of its own."""
from __future__ import annotations

import logging
import sys
import threading
from collections.abc import Callable

from PySide6.QtCore import QObject, Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QMessageBox, QWidget
from qfluentwidgets import (
    InfoBar,
    InfoBarIcon,
    InfoBarPosition,
    PrimaryPushButton,
    PushButton,
)

from cdse import APP_NAME, settings, update
from cdse.i18n import tr

logger = logging.getLogger(__name__)

#: what is going on
IDLE, LOOKS, NONE, OUT, GETS, READY, FAILED = range(7)


def at_start() -> bool:
    return settings.get("updates", "on", ("on", "off")) == "on"


class Updates(QObject):
    #: there is something else to say
    changed = Signal()
    _found = Signal(object, bool)
    _part = Signal(object, int)
    _done = Signal(object, object)

    def __init__(self, window: QWidget, game: Callable) -> None:
        super().__init__(window)
        self._window, self._game = window, game
        self.state, self._update, self._error = IDLE, None, None
        self._percent, self._install = 0, False
        self._stop = threading.Event()
        self._work: threading.Thread | None = None
        self._bar: InfoBar | None = None
        self._found.connect(self._on_found)
        self._part.connect(self._on_part)
        self._done.connect(self._on_done)

    # ── what is said ───────────────────────────────────────────────────

    def text(self) -> str:
        """What is going on, for the bar and the settings."""
        if self.state == FAILED:
            return self._why(self._error)
        key = {LOOKS: "update.looks", NONE: "update.none",
               OUT: "update.out", GETS: "update.gets",
               READY: "update.ready"}.get(self.state)
        if key is None:
            return tr("update.version", version=update.__version__)
        return tr(key, version=self._update.version if self._update else "",
                  percent=f"{self._percent / 100:.0%}")

    @staticmethod
    def _why(e: update.UpdateError) -> str:
        why = tr(e.key, **e.fields)
        return why if e.key in (
            "update.not_told", "update.none_here", "update.lost") else tr(
            "update.failed", why=why)

    @property
    def told(self) -> bool:
        """Whether GitHub has answered."""
        return self.state in (NONE, OUT)

    @property
    def by_hand(self) -> bool:
        """Whether the player gets a new version from its page: the app is
        the one for Nexus Mods, or runs from its source."""
        return self.state in (OUT, FAILED) and (
            bool(update.nexus()) or update.program() is None)

    @property
    def page_key(self) -> str:
        return "update.nexus" if update.nexus() else "update.page"

    @property
    def busy(self) -> bool:
        return self.state in (LOOKS, GETS)

    def _set(self, state: int, show: bool = True) -> None:
        self.state = state
        if show:
            self._show()
        self.changed.emit()

    def again(self) -> None:
        """In another language."""
        if self._bar is not None:
            self._show()

    def _show(self) -> None:
        """A bar over the page: what there is, and what can be done."""
        if self._bar is not None:
            self._bar.close()
            self._bar = None
        kind = {OUT: InfoBarIcon.INFORMATION, GETS: InfoBarIcon.INFORMATION,
                READY: InfoBarIcon.SUCCESS, FAILED: InfoBarIcon.ERROR
                }.get(self.state)
        if kind is None:
            return
        bar = InfoBar(kind, "", self.text(), Qt.Orientation.Horizontal,
                      isClosable=self.state != GETS, duration=-1,
                      position=InfoBarPosition.TOP, parent=self._window)
        for primary, key, then in self._ways():
            b = (PrimaryPushButton if primary else PushButton)(tr(key), bar)
            b.clicked.connect(then)
            bar.addWidget(b)
        # by itself it counts letters, and neither their width nor the
        # buttons: it would be wider than the window
        bar._adjustText = lambda: self._fit(bar)
        bar.closedSignal.connect(lambda: self._closed(bar))
        self._bar = bar
        bar.show()

    def _fit(self, bar: InfoBar) -> None:
        """Also when the window gets another size."""
        words = bar.contentLabel
        words.setWordWrap(False)
        words.setMinimumSize(0, 0)
        words.setMaximumSize(16777215, 16777215)
        words.setText(bar.content)
        wide = words.sizeHint().width()
        if self.state == GETS:               # room for the longest number
            wide += words.fontMetrics().horizontalAdvance("00")
        # the icon, the cross, the buttons, and what is between them
        others = 120 + sum(b.sizeHint().width() + 16
                           for b in bar.findChildren(PushButton))
        room = self._window.width() - 60 - others
        if wide > room:
            wide = max(room, 120)
            words.setWordWrap(True)
        words.setFixedSize(wide, words.heightForWidth(wide)
                           if words.wordWrap() else words.sizeHint().height())
        for row in (bar.textLayout, bar.widgetLayout, bar.hBoxLayout):
            row.invalidate()
        bar.hBoxLayout.activate()
        bar.adjustSize()

    def _closed(self, bar: InfoBar) -> None:
        if self._bar is bar:
            self._bar = None

    def _ways(self) -> list[tuple[bool, str, Callable]]:
        if self.by_hand:
            return [(True, self.page_key, self.open_page)]
        page = (False, "update.page", self.open_page)
        if self.state == GETS:
            return [(False, "main.cancel", self.cancel)]
        if self.state == READY:
            return [(True, "update.install", self.install)]
        if self.state == FAILED:
            return [page]
        return [(True, "update.now", self.get),
                (False, "update.news", self.open_page)]

    # ── what is done ───────────────────────────────────────────────────

    def look(self, asked: bool = True) -> None:
        """Ask GitHub. Unless the player ``asked`` for it, only a new version
        is told of."""
        if self.busy or self.state == READY:
            return
        self._set(LOOKS, False)
        self._run(self._look, asked)

    def _look(self, asked: bool) -> None:
        try:
            got = update.look()
        except update.UpdateError as e:
            got = e
        except Exception:                    # or it would look for ever
            logger.exception("update: not told")
            got = update.UpdateError("update.not_told")
        self._found.emit(got, asked)

    def _on_found(self, got, asked: bool) -> None:
        if isinstance(got, update.UpdateError):
            self._error = got
            self._set(FAILED if asked else IDLE, False)
            return
        self._update = got
        self._set(NONE if got is None else OUT, got is not None)
        if got is not None and update.trial() and "--check" in sys.argv:
            self.get()                       # a build tries itself with this

    def get(self) -> None:
        if self.busy or self._update is None or update.nexus():
            return
        self._percent = 0
        self._stop = threading.Event()       # one for each time
        self._set(GETS)
        self._work = self._run(self._get, self._stop, self._work)

    def _get(self, stop: threading.Event,
             before: threading.Thread | None) -> None:
        if before is not None:               # a cancelled one may still end
            before.join()
        error = None
        try:
            update.get(self._update, lambda n: self._part.emit(stop, n),
                       stop.is_set, self._game())
        except update.Cancelled:
            return
        except update.UpdateError as e:
            error = e
        except Exception:
            logger.exception("update: not here")
            error = update.UpdateError("update.why_download")
        self._done.emit(stop, error)

    def _on_part(self, of: threading.Event, percent: int) -> None:
        if of is not self._stop or of.is_set():
            return
        self._percent = percent
        if self._bar is not None:            # it sets its own words again
            self._bar.content = self.text()  # when the window gets a size
            self._fit(self._bar)
        self.changed.emit()

    def _on_done(self, of: threading.Event,
                 e: update.UpdateError | None) -> None:
        if of is not self._stop or of.is_set():
            return                           # cancelled meanwhile
        if e is not None:
            self._error = e
            self._set(FAILED)
        else:
            self._set(READY)
            self.install()

    def cancel(self) -> None:
        if self.state == GETS:
            self._stop.set()
            self._set(OUT)

    def install(self) -> None:
        """Close as ever, which may be refused: then the bar stays. What
        starts the app puts it in place, see :meth:`finish`."""
        self._install = True
        self._window.close()
        # its answer is yes also when it was being closed and still asks
        self._install = not self._window.isVisible()

    def finish(self) -> None:
        """The window is closed: put the new version in place, if there is
        one to install."""
        self._stop.set()
        if not self._install:
            if self._work is not None:       # it cleans up
                self._work.join(20)
            return
        try:
            update.put_in_place(
                *(["--check"] if "--check" in sys.argv else []))
        except update.UpdateError as e:
            if "--check" in sys.argv:
                return
            QMessageBox.warning(None, APP_NAME, self._why(e))
            if e.key != "update.lost":
                try:
                    update.start("--again")  # the one from before
                except OSError:
                    logger.exception("update: not started again")

    def tell_done(self) -> None:
        """After an update, once."""
        InfoBar.success("", tr("update.done", version=update.__version__),
                        duration=6000, position=InfoBarPosition.TOP,
                        parent=self._window)

    def open_page(self) -> None:
        QDesktopServices.openUrl(QUrl(
            self._update.page if self._update
            else update.nexus() or update.PAGE))

    @staticmethod
    def _run(work: Callable, *args) -> threading.Thread:
        def go() -> None:
            try:
                work(*args)
            except RuntimeError:
                logger.debug("the app was closed meanwhile")
        t = threading.Thread(target=go, daemon=True, name="update")
        t.start()
        return t
