"""The "Start with Windows" switch in Settings, for the installed app.

* Microsoft Store version: Windows' own startup task (in packaging/msix/AppxManifest.xml, off at first).
* Regular installer: its shortcut in the Startup folder if there is one, else an entry in the user's Run key.

Someone can also turn the app off in Task Manager > Startup apps. The switch shows that as off; the Store
version isn't allowed to turn it back on by itself, so it says where to do it ("blocked").
"""

from __future__ import annotations

import os
import subprocess
import sys

from . import update

NAME = "Arena Stat Tracker"
TASK = "ArenaStatTrackerStartup"        # the TaskId in AppxManifest.xml
RUN = r"Software\Microsoft\Windows\CurrentVersion\Run"
APPROVED = r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved"


def available() -> bool:
    return sys.platform == "win32" and bool(getattr(sys, "frozen", False))


def state() -> str:
    """"on", "off", "blocked" (only Windows' settings can turn it on), or "" where there's no switch."""
    if not available():
        return ""
    try:
        return _store_state() if update.store_package() else _regular_state()
    except Exception as exc:
        print(f"startup: {type(exc).__name__}: {exc}")
        return ""


def set_on(on: bool) -> str:
    """Turn it on or off; returns the new state."""
    if not available():
        return ""
    if update.store_package():
        _store_set(on)
    else:
        _regular_set(on)
    return state()


# ---------------- Microsoft Store version ----------------
def _store_task(then=None) -> str:
    import asyncio

    from winrt.runtime import ApartmentType, init_apartment
    from winrt.windows.applicationmodel import StartupTask, StartupTaskState as State
    try:
        init_apartment(ApartmentType.MULTI_THREADED)
    except (OSError, RuntimeError):
        pass                    # this thread already has one

    async def go() -> str:
        task = await StartupTask.get_async(TASK)
        if then is True:
            await task.request_enable_async()
        elif then is False:
            task.disable()
        now = task.state
        if now in (State.ENABLED, State.ENABLED_BY_POLICY):
            return "on"
        return "off" if now == State.DISABLED else "blocked"
    return asyncio.run(go())


def _store_state() -> str:
    return _store_task()


def _store_set(on: bool) -> None:
    _store_task(on)


def started_by_windows() -> bool:
    """Did the Store version's startup task start this? (It can't pass --minimized.)"""
    if not available() or not update.store_package():
        return False
    try:
        from winrt.windows.applicationmodel import AppInstance
        from winrt.windows.applicationmodel.activation import ActivationKind
        args = AppInstance.get_activated_event_args()
        return args is not None and args.kind == ActivationKind.STARTUP_TASK
    except Exception as exc:
        print(f"startup: {type(exc).__name__}: {exc}")
        return False


# ---------------- regular installer ----------------
def shortcut() -> str:
    return os.path.join(os.environ.get("APPDATA", ""), "Microsoft", "Windows", "Start Menu", "Programs", "Startup", NAME + ".lnk")


def _value(key: str, name: str):
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as k:
            return winreg.QueryValueEx(k, name)[0]
    except OSError:
        return None


def _forget(key: str, name: str) -> None:
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key, 0, winreg.KEY_SET_VALUE) as k:
            winreg.DeleteValue(k, name)
    except OSError:
        pass


def _allowed(kind: str, name: str) -> bool:
    """Task Manager notes an app it turned off here, with an odd first byte."""
    v = _value(APPROVED + "\\" + kind, name)
    return not (isinstance(v, bytes) and v and v[0] & 1)


def _regular_state() -> str:
    on = (os.path.exists(shortcut()) and _allowed("StartupFolder", NAME + ".lnk")) or (
        _value(RUN, NAME) is not None and _allowed("Run", NAME))
    return "on" if on else "off"


def _regular_set(on: bool) -> None:
    import winreg
    _forget(APPROVED + r"\StartupFolder", NAME + ".lnk")
    _forget(APPROVED + r"\Run", NAME)
    if on and not os.path.exists(shortcut()):
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN) as k:
            winreg.SetValueEx(k, NAME, 0, winreg.REG_SZ, subprocess.list2cmdline([sys.executable, "--minimized"]))
    elif not on:
        _forget(RUN, NAME)
        if os.path.exists(shortcut()):
            os.remove(shortcut())
