"""When memory is looked through."""
from __future__ import annotations

import gc
import sys
import weakref

import pytest
from PySide6.QtCore import QObject, Qt, Signal

from cdse import garbage


class App(QObject):
    applicationStateChanged = Signal(Qt.ApplicationState)


class Thing:
    pass


@pytest.fixture
def app():
    was, often = gc.get_threshold(), sys.getswitchinterval()
    app = App()
    garbage.start(app)
    yield app
    gc.set_threshold(*was)
    sys.setswitchinterval(often)
    gc.unfreeze()


def _lost():
    """Something that only a look through all of the memory finds."""
    a = Thing()
    a.me = a
    gc.collect(1)
    return weakref.ref(a)


def test_it_waits_until_nobody_looks(app):
    old = _lost()
    state = Qt.ApplicationState
    app.applicationStateChanged.emit(state.ApplicationActive)
    assert old() is not None
    app.applicationStateChanged.emit(state.ApplicationInactive)
    assert old() is None


def test_what_was_looked_at_is_left_out(app):
    state = Qt.ApplicationState
    big = [[] for _ in range(1000)]
    app.applicationStateChanged.emit(state.ApplicationInactive)
    assert gc.get_freeze_count() > 1000
    # but not for good: the next save that is opened looks at all of it
    old = _lost()
    garbage.keep()
    app.applicationStateChanged.emit(state.ApplicationInactive)
    assert old() is not None and big
    garbage.collect()
    assert old() is None


def test_a_save_that_was_written_goes_when_nobody_looks(app):
    old = _lost()
    garbage.left()
    gc.collect()
    assert old() is not None
    app.applicationStateChanged.emit(
        Qt.ApplicationState.ApplicationInactive)
    assert old() is None
    # or after a few of them
    old = _lost()
    for _ in range(garbage._MOST - 1):
        garbage.left()
        assert old() is not None
    garbage.left()
    assert old() is None


def test_it_can_be_asked_for(app):
    old = _lost()
    garbage.collect()
    assert old() is None
