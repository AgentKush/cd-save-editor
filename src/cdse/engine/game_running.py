"""Is the game running?"""
from __future__ import annotations

import ctypes
import logging
import ntpath

import psutil

from cdse.platform import IS_LINUX, IS_WINDOWS

logger = logging.getLogger(__name__)

GAME_EXE_NAME = "CrimsonDesert.exe"
#: what the game's program is called where it isn't started by Windows, in
#: small letters: in Wine or Proton, and the two of the macOS version
NON_WINDOWS_GAME_EXE_NAMES = frozenset({
    "crimsondesert.exe", "crimsondesert_steam", "crimsondesert"})


def find_game_process() -> int | None:
    """The number of the game's process, or None."""
    if not IS_WINDOWS:
        for proc in psutil.process_iter(["pid", "cmdline"]):
            try:
                if _is_games(proc.info.get("cmdline")):
                    return proc.info["pid"]
            except (psutil.Error, IndexError):
                continue
        return None
    psapi, k32 = _dlls()
    pids = (ctypes.c_ulong * 4096)()
    needed = ctypes.c_ulong()
    if not psapi.EnumProcesses(ctypes.byref(pids), ctypes.sizeof(pids),
                               ctypes.byref(needed)):
        return None
    buf = ctypes.create_string_buffer(260)
    for pid in pids[:needed.value // ctypes.sizeof(ctypes.c_ulong)]:
        handle = k32.OpenProcess(0x0410, False, pid) if pid else None
        if not handle:
            continue
        found = psapi.GetModuleBaseNameA(handle, None, buf, 260) and \
            buf.value.decode("ascii", "replace").lower() == \
            GAME_EXE_NAME.lower()
        k32.CloseHandle(handle)
        if found:
            return pid
    return None


def _is_games(line: list[str] | None) -> bool:
    """Whether a process with this command line is the game. In Wine the
    first part is a path of Windows, also on Linux. psutil cuts a line that is
    nothing but that path at its spaces, and "Crimson Desert" has one."""
    if not line:
        return False
    whole, exe, _rest = " ".join(line).lower().partition(".exe")
    return any(ntpath.basename(path) in NON_WINDOWS_GAME_EXE_NAMES
               for path in (line[0].lower(), whole + exe))


def _dlls():
    psapi = ctypes.WinDLL("psapi", use_last_error=True)
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    # a handle is as long as a pointer
    k32.OpenProcess.restype = ctypes.c_void_p
    k32.CloseHandle.argtypes = (ctypes.c_void_p,)
    psapi.GetModuleBaseNameA.argtypes = (
        ctypes.c_void_p, ctypes.c_void_p, ctypes.c_char_p, ctypes.c_ulong)
    return psapi, k32


def is_game_running(name: str = GAME_EXE_NAME) -> bool:
    """Whether a process has this name. It asks for the names only, which is
    fast, and also sees a game that was started as administrator. Linux keeps
    only the first 15 letters of a name."""
    end = 15 if IS_LINUX else None
    try:
        return any((p.info.get("name") or "").lower()[:end]
                   == name.lower()[:end]
                   for p in psutil.process_iter(["name"]))
    except (psutil.Error, OSError) as e:
        logger.debug("is_game_running: %s", e)
        return False
