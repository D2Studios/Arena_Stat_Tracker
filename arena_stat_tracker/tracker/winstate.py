"""Two Windows helpers for the app's window: only one copy runs at a time, and the window opens
where it was closed. Elsewhere they do nothing."""

from __future__ import annotations

import hashlib
import json
import os
import sys
import time
from typing import Optional

from .. import paths

ANSWER_S = 2.5          # a running copy answers within half a second; one that's stuck doesn't


# ---------------- one copy at a time ----------------
class OneCopy:
    """Held by the running app. A second start asks it to come to the front."""

    def __init__(self, handle=None) -> None:
        self._handle = handle
        self._quit = _kernel32().CreateEventW(None, False, False, copy_name() + "-quit") if handle else None

    def asked(self, wait_ms: int = 0) -> bool:
        """Did another start ask for the window since the last call?"""
        h = self._handle
        if not h:
            time.sleep(wait_ms / 1000)
            return False
        return _kernel32().WaitForSingleObject(h, wait_ms) == 0

    def told_to_quit(self) -> bool:
        """Did the uninstaller ask the app to quit (see ``ask_to_quit``)?"""
        return bool(self._quit) and _kernel32().WaitForSingleObject(self._quit, 0) == 0

    def release(self) -> None:
        """Let the next start open its own window (called as soon as this one closes)."""
        h, self._handle = self._handle, None
        q, self._quit = self._quit, None
        for each in (h, q):
            if each:
                _kernel32().CloseHandle(each)


def _kernel32():
    import ctypes
    from ctypes import wintypes
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateEventW.restype = wintypes.HANDLE
    k.CreateEventW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
    k.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    k.SetEvent.argtypes = k.CloseHandle.argtypes = [wintypes.HANDLE]
    return k


def copy_name() -> str:
    """One name per data folder: two copies on the same stats are the problem, not two apps."""
    folder = os.path.normcase(os.path.abspath(paths.data_dir()))
    return "Local\\ArenaStatTracker-" + hashlib.sha256(folder.encode("utf-8")).hexdigest()[:16]


def claim(quiet: bool = False) -> Optional[OneCopy]:
    """This start's claim, or None if another copy is running (it was asked to show its window, unless
    ``quiet``: a start with Windows shouldn't pop one up)."""
    if sys.platform != "win32":
        return OneCopy()
    import ctypes
    k = _kernel32()
    ctypes.set_last_error(0)
    handle = k.CreateEventW(None, False, False, copy_name())        # it resets itself once someone has seen it
    running = ctypes.get_last_error() == 183                        # ERROR_ALREADY_EXISTS
    if not handle or not running:
        return OneCopy(handle)
    if not quiet:
        ctypes.windll.user32.AllowSetForegroundWindow(-1)           # or Windows only flashes its taskbar button
        k.SetEvent(handle)
        time.sleep(ANSWER_S)
        if k.WaitForSingleObject(handle, 0) == 0:                   # nobody took it: that copy is stuck or closing
            return OneCopy(handle)
    k.CloseHandle(handle)
    return None


def ask_to_quit(wait_s: float = 15) -> bool:
    """Ask the running copy to quit and wait until it has. False if it's still there after ``wait_s``."""
    if sys.platform != "win32":
        return True
    import ctypes
    k = _kernel32()
    end = time.monotonic() + wait_s
    while True:
        ctypes.set_last_error(0)
        quit_event = k.CreateEventW(None, False, False, copy_name() + "-quit")
        running = ctypes.get_last_error() == 183                    # ERROR_ALREADY_EXISTS: a copy holds it
        if running:
            k.SetEvent(quit_event)
        k.CloseHandle(quit_event)
        if not running:
            time.sleep(1)                                           # its log watcher stops right after it
            return True
        if time.monotonic() > end:
            return False
        time.sleep(0.5)


# ---------------- the window's size and place ----------------
def place_path() -> str:
    return os.path.join(paths.data_dir(), "tracker", "window.json")


def _placement():
    import ctypes
    from ctypes import wintypes

    class Placement(ctypes.Structure):
        _fields_ = [("length", wintypes.UINT), ("flags", wintypes.UINT), ("showCmd", wintypes.UINT),
                    ("min", wintypes.POINT), ("max", wintypes.POINT), ("normal", wintypes.RECT)]
    p = Placement()
    p.length = ctypes.sizeof(p)
    p.min.x = p.min.y = p.max.x = p.max.y = -1
    return p


def _user32():
    import ctypes
    from ctypes import wintypes
    u = ctypes.WinDLL("user32")
    for f in (u.GetWindowPlacement, u.SetWindowPlacement):
        f.argtypes = [wintypes.HWND, ctypes.c_void_p]
    u.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    u.IsIconic.argtypes = u.SetForegroundWindow.argtypes = [wintypes.HWND]
    return u


def load_place() -> Optional[dict]:
    """{"rect": [left, top, right, bottom], "maximized": bool}, or None if there's none that makes sense."""
    try:
        with open(place_path(), encoding="utf-8") as fh:
            d = json.load(fh)
        left, top, right, bottom = (int(x) for x in d["rect"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if right - left < 300 or bottom - top < 200:
        return None
    return {"rect": [left, top, right, bottom], "maximized": bool(d.get("maximized"))}


def save_place(hwnd: int) -> None:
    import ctypes
    p = _placement()
    if not _user32().GetWindowPlacement(hwnd, ctypes.byref(p)):
        return
    # 3 = maximized; 2 = minimized, and then flag 2 says it goes back to maximized
    d = {"rect": [p.normal.left, p.normal.top, p.normal.right, p.normal.bottom],
         "maximized": p.showCmd == 3 or (p.showCmd == 2 and bool(p.flags & 2))}
    os.makedirs(os.path.dirname(place_path()), exist_ok=True)
    with open(place_path(), "w", encoding="utf-8") as fh:
        json.dump(d, fh)


def restore_place(hwnd: int) -> None:
    """Put the window, still hidden, where it was. Windows moves it back if that screen is gone."""
    import ctypes
    from ctypes import wintypes
    d = load_place()
    if not d:
        return
    p = _placement()
    p.showCmd = 0               # SW_HIDE: the app shows it a moment later
    p.normal = wintypes.RECT(*d["rect"])
    _user32().SetWindowPlacement(hwnd, ctypes.byref(p))


def maximize(hwnd: int) -> None:
    _user32().ShowWindow(hwnd, 3)


def bring_up(hwnd: int) -> None:
    u = _user32()
    if u.IsIconic(hwnd):
        u.ShowWindow(hwnd, 9)   # SW_RESTORE, back to maximized if it was
    u.SetForegroundWindow(hwnd)
