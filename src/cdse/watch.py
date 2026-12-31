"""Finds out when the window doesn't answer, and why.

Only runs when the environment variable ``CDSE_WATCH`` names a file. Each time
the window's own thread is busy for longer than ``SLOW`` seconds, a line of
JSON goes in the file: when, for how long, and what of the app was running.
Nothing of the saves is in it, and it isn't sent anywhere.
"""
from __future__ import annotations

import gc
import json
import os
import sys
import threading
import time
from collections import Counter
from pathlib import Path
from types import FrameType

ENV = "CDSE_WATCH"
SLOW = 0.1
_TICK, _LOOK = 0.02, 0.01


def _stack(frame: FrameType | None) -> tuple[str, ...]:
    """What a thread is at, from the inside out: the innermost call, and
    those of the app that led to it."""
    out: list[str] = []
    while frame is not None:
        code = frame.f_code
        ours = Path(code.co_filename).parts
        if not out or "cdse" in ours:
            out.append(f"{ours[-1]}:{frame.f_lineno} {code.co_qualname}")
        frame = frame.f_back
    return tuple(out[:14])


class Watcher(threading.Thread):
    """Looks at the thread that made it."""

    def __init__(self, file: Path) -> None:
        super().__init__(name="watch", daemon=True)
        self._file, self._of = file, threading.get_ident()
        self._last = time.perf_counter()
        self._over = threading.Event()
        #: seconds that Python looked for garbage since it was last told,
        #: when no thread goes on
        self._garbage, self._began = 0.0, 0.0

    def _collects(self, phase: str, _info: dict) -> None:
        now = time.perf_counter()
        if phase == "start":
            self._began = now
        else:
            self._garbage += now - self._began

    def tick(self) -> None:
        """The window's thread is free."""
        self._last = time.perf_counter()

    def stop(self) -> None:
        self._over.set()

    def _write(self, **what: object) -> None:
        with self._file.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"at": time.strftime("%H:%M:%S"), **what},
                               ensure_ascii=False) + "\n")

    def run(self) -> None:
        self._write(started=True)
        gc.callbacks.append(self._collects)
        try:
            self._look()
        finally:
            gc.callbacks.remove(self._collects)

    def _look(self) -> None:
        seen, others, free = Counter(), Counter(), self._last
        me = threading.get_ident()
        while not self._over.wait(_LOOK):
            last, now = self._last, time.perf_counter()
            if last != free:
                # it is back, and was away since ``free``
                if (gap := last - free) > SLOW and seen:
                    self._write(ms=round(gap * 1000), looks=seen.total(),
                                garbage=round(self._garbage * 1000),
                                doing=[{"n": n, "stack": s} for s, n in
                                       seen.most_common(6)],
                                # one of these may have held it up: only one
                                # thread of Python runs at a time
                                beside=[{"n": n, "stack": s} for s, n in
                                        others.most_common(4)])
                free, seen, others = last, Counter(), Counter()
                self._garbage = 0.0
            if now - free > 3 * _TICK:
                frames = sys._current_frames()
                seen[_stack(frames.pop(self._of, None))] += 1
                frames.pop(me, None)
                others.update(_stack(f) for f in frames.values())


def start(parent: object) -> Watcher | None:
    """Watch this thread's window from now on, if that was asked for."""
    if not (name := os.environ.pop(ENV, "")):
        return None
    from PySide6.QtCore import Qt, QTimer
    w = Watcher(Path(name))
    timer = QTimer(parent)
    timer.setTimerType(Qt.TimerType.PreciseTimer)
    timer.timeout.connect(w.tick)
    timer.start(int(_TICK * 1000))
    w.start()
    return w
