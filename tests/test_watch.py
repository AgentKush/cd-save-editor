"""The watcher that says when the window doesn't answer."""
from __future__ import annotations

import json
import sys
import threading
import time

import pytest
from PySide6.QtCore import QCoreApplication
from PySide6.QtWidgets import QApplication

from cdse import watch


@pytest.fixture
def app():
    return QCoreApplication.instance() or QApplication([])


def _go_on(seconds: float) -> None:
    end = time.perf_counter() + seconds
    while time.perf_counter() < end:
        QCoreApplication.processEvents()
        time.sleep(.005)


def a_slow_thing(seconds: float) -> None:
    end = time.perf_counter() + seconds
    while time.perf_counter() < end:
        time.sleep(.005)


def test_a_slow_moment_is_written_down(app, tmp_path, monkeypatch):
    file = tmp_path / "watch.jsonl"
    monkeypatch.setenv(watch.ENV, str(file))
    w = watch.start(app)
    try:
        _go_on(.2)
        a_slow_thing(.4)
        _go_on(.2)
    finally:
        w.stop()
        w.join(5)
    lines = [json.loads(x) for x in file.read_text("utf-8").splitlines()]
    assert lines[0]["started"]
    worst = max(lines[1:], key=lambda x: x["ms"])
    assert worst["ms"] >= 390
    # the test isn't the app's, so only the innermost call is told
    assert "a_slow_thing" in str(worst["doing"])


def test_it_keeps_nothing_of_what_it_looks_at(app, tmp_path, monkeypatch):
    """A painter that lives on after its paintEvent makes Qt crash."""
    class Painter:
        gone_on = None

        def __del__(self):
            Painter.gone_on = threading.get_ident()

    def paint():
        p = Painter()
        end = time.perf_counter() + .002
        while time.perf_counter() < end:
            pass
        return bool(p)
    monkeypatch.setattr(watch, "_TICK", 0)
    monkeypatch.setattr(watch, "_LOOK", .0002)
    monkeypatch.setenv(watch.ENV, str(tmp_path / "watch.jsonl"))
    looked = []
    stacks = watch._stacks
    monkeypatch.setattr(watch, "_stacks",
                        lambda room: looked.append(1) or stacks(room))
    w = watch.start(app)
    often = sys.getswitchinterval()
    sys.setswitchinterval(.0005)
    try:
        for _ in range(1000):
            Painter.gone_on = None
            paint()
            assert Painter.gone_on == threading.get_ident()
    finally:
        sys.setswitchinterval(often)
        w.stop()
        w.join(5)
    assert len(looked) > 50


def test_nobody_is_watched_who_did_not_ask(app, monkeypatch):
    monkeypatch.delenv(watch.ENV, raising=False)
    assert watch.start(app) is None
