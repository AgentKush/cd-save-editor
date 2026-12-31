"""When Python looks through all of its memory for what nobody needs.

It does that by itself every now and then, and nothing else goes on for a
quarter of a second with the game's tables in memory: the window stops. Here it
happens when nobody sees it.

What was found to be needed is put aside (``gc.freeze``), and the next look
skips it: that takes a few milliseconds. All of it is looked at when a save is
opened, when the player waits anyway, and the first time that he leaves the
window after one was opened or written: the save before is what goes then.
"""
from __future__ import annotations

import gc
import sys

_NEVER = 1 << 30
#: so many saves may lie around until the player leaves the window
_MOST = 3
#: how many do
_left = 0


def start(app: object) -> None:
    """From now on it is only done by :func:`collect`, and each time the
    player looks at another window. What is young is still looked through, which
    takes no time. ``app`` is the ``QApplication``."""
    from PySide6.QtCore import Qt
    collect()
    gc.set_threshold(10_000, 20, _NEVER)
    # A thread that works lets the window go on at once. Windows rounds 1 ms
    # and more up to 15 ms, and the window waits several times for each thing
    # that it does: 77 ms for 5 of them, and 0.4 ms with this.
    sys.setswitchinterval(.0005)

    def changed(state: Qt.ApplicationState) -> None:
        if state == Qt.ApplicationState.ApplicationActive:
            return
        if _left:
            collect()
        else:
            gc.collect()
            gc.freeze()
    app.applicationStateChanged.connect(changed)


def collect() -> None:
    """Now, when the player waits anyway. Only on the window's own thread:
    what goes may be parts of the window."""
    global _left
    _left = 0
    gc.unfreeze()
    gc.collect()
    keep()


def left() -> None:
    """Something big isn't needed any more, and it may go later."""
    global _left
    _left += 1
    if _left >= _MOST:
        collect()
    else:
        keep()


def keep() -> None:
    """What is there now is needed for longer: don't look through it before
    the next :func:`collect`."""
    gc.freeze()
