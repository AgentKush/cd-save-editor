"""Finds out when the window doesn't answer, and why.

Only runs when the environment variable ``CDSE_WATCH`` names a file. Each time
the window's own thread is busy for longer than ``SLOW`` seconds, a line of
JSON goes in the file: when, for how long, and what of the app was running.
Nothing of the saves is in it, and it isn't sent anywhere.
"""
from __future__ import annotations

import faulthandler
import gc
import json
import os
import re
import threading
import time
from collections import Counter
from pathlib import Path
from tempfile import TemporaryFile
from typing import BinaryIO

ENV = "CDSE_WATCH"
SLOW = 0.1
_TICK, _LOOK = 0.02, 0.01


_THREAD = re.compile(r"(?:Current thread|Thread) 0x([0-9a-f]+)")
_CALL = re.compile(r'  File "(.*)", line (\d+) in (.*)')


def _stacks(room: BinaryIO) -> dict[int, tuple[str, ...]]:
    """What each thread is at, from the inside out: the innermost call, and
    those of the app that led to it. ``room`` is a file to write that to.

    Not with ``sys._current_frames()``: who has a frame keeps what is in it,
    and a painter that outlives its ``paintEvent`` makes Qt crash.
    """
    room.seek(0)
    faulthandler.dump_traceback(room, all_threads=True)
    end = os.lseek(room.fileno(), 0, os.SEEK_CUR)
    room.seek(0)
    out: dict[int, list[str]] = {}
    calls: list[str] = []
    for line in room.read(end).decode("utf-8", "replace").splitlines():
        if (m := _THREAD.match(line)):
            calls = out[int(m[1], 16)] = []
        elif (m := _CALL.match(line)):
            ours = re.split(r"[\\/]", m[1])
            if not calls or "cdse" in ours:
                calls.append(f"{ours[-1]}:{m[2]} {m[3]}")
    return {k: tuple(v[:14]) for k, v in out.items()}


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
            with TemporaryFile(dir=self._file.parent, buffering=0) as room:
                self._look(room)
        finally:
            gc.callbacks.remove(self._collects)

    def _look(self, room: BinaryIO) -> None:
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
                stacks = _stacks(room)
                seen[stacks.pop(self._of, ())] += 1
                stacks.pop(me, None)
                others.update(stacks.values())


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
