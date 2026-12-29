"""The app's one window: the stats page with the app's buttons and a Settings page in it.

It shows the same ``dashboard.html`` a browser would, inside a window made with pywebview and
Microsoft's WebView2 (part of Windows 11 and nearly every Windows 10). There is no server: the page is
opened from the file, and its Settings page (settings_page.py) calls the methods of ``Api`` below. A PC
without WebView2, or where the page doesn't come up, gets the small window and the browser instead
(see app.run_window).
"""

from __future__ import annotations

import faulthandler
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Callable, Optional

from .. import paths
from . import PRIVACY_URL, share, startup, stream, update, winstate

TITLE = "Arena Stat Tracker"
SIZE, MIN_SIZE = (1240, 860), (760, 480)
WAIT_S = 60             # the page answers within a second or two; after this the browser is used
# Microsoft's registry key for the WebView2 Runtime (learn.microsoft.com, "Distribute your app and the WebView2 Runtime")
RUNTIME = r"Microsoft\EdgeUpdate\Clients\{F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}"


def runtime_version() -> str:
    """The installed WebView2 Runtime, or '' if this PC has none."""
    if sys.platform != "win32":
        return ""
    import winreg
    for root, key in ((winreg.HKEY_LOCAL_MACHINE, "SOFTWARE\\WOW6432Node\\" + RUNTIME),
                      (winreg.HKEY_LOCAL_MACHINE, "SOFTWARE\\" + RUNTIME),
                      (winreg.HKEY_CURRENT_USER, "Software\\" + RUNTIME)):
        try:
            with winreg.OpenKey(root, key) as k:
                version = str(winreg.QueryValueEx(k, "pv")[0])
        except OSError:
            continue
        if version and version != "0.0.0.0":
            return version
    return ""


def available() -> bool:
    """Can this PC show the stats page in the app's window?"""
    if not runtime_version():
        return False
    try:
        import clr  # noqa: F401  (pythonnet, which pywebview needs on Windows)
        import webview  # noqa: F401
    except Exception as exc:
        print(f"window: can't be used here ({type(exc).__name__}: {exc})")
        return False
    return True


def window_height() -> int:
    """Tall enough for the whole menu, unless the screen is smaller than that."""
    try:
        import ctypes
        room = ctypes.windll.user32.GetSystemMetrics(17)        # SM_CYFULLSCREEN: without the taskbar and title bar
    except (AttributeError, OSError):
        room = 0
    return max(MIN_SIZE[1], min(SIZE[1], room)) if room else SIZE[1]


def storage_dir() -> str:
    """Where WebView2 keeps what the page remembers (the picked filters, the welcome)."""
    return os.path.join(paths.data_dir(), "window")


class Api:
    """What the page's Settings can ask for. Each call runs on its own thread and answers with plain
    data. Names starting with _ are not reachable from the page."""

    def __init__(self) -> None:
        self._watcher: Optional[subprocess.Popen] = None
        self._overlay = stream.Updater()
        self._overlay_lock, self._job_lock = threading.Lock(), threading.Lock()
        self._job = ""
        self._release: Optional[update.Release] = None
        self._ready = threading.Event()
        self._begun = time.monotonic()
        self._closed = threading.Event()
        self._close: Callable[[], None] = lambda: None
        self._tray = None           # tray.Tray once the window is up
        self._window = None         # pywebview's window, for its file dialogs

    # ---------------- what Settings shows ----------------
    def state(self) -> dict:
        from .app import ARENA_HELP, check_setup
        self._hello()
        s, sharing, overlay = check_setup(), share.load(), stream.load_settings()
        w, h = stream.SIZES[overlay["layout"]]
        return {
            "log_found": s.log_found, "log_path": s.log_path, "detailed": s.detailed, "arena_help": ARENA_HELP,
            "games": s.games, "watching": _running(self._watcher), "job": self._job,
            "version": update.__version__, "store": update.store_package(),
            "update": ({"version": self._release.version, "install": update.can_self_update()} if self._release else None),
            "sharing": {"available": share.available(), "on": bool(sharing.get("enabled")), "sent": len(sharing.get("sent", []))},
            "stream": {**overlay, "path": stream.page_path(), "how": stream.HOW_TO.format(w=w, h=h)},
            "styles": self._styles(), "meta_days": _meta_days(),
            "keep": keep_tracking(), "startup": startup.state(),
        }

    def _styles(self) -> list[dict]:
        from .app import met_decks
        from .stats import deck_style, style_overrides
        have = style_overrides()
        try:
            return [{"deck": d, "guess": deck_style(d), "set": have.get(d.lower(), "")} for d in met_decks()]
        except Exception:
            return []

    # ---------------- longer jobs, one at a time ----------------
    def read_games(self) -> dict:
        from .app import build_dashboard
        return self._run("Reading your Arena logs", lambda: build_dashboard(update=True), "Past games read.")

    def update_meta(self) -> dict:
        from .app import build_dashboard, update_meta
        return self._run("Updating the meta", lambda: (update_meta(), build_dashboard()), "Meta updated.")

    def set_style(self, deck: str, style: str) -> dict:
        from .app import build_dashboard
        from .stats import STYLES, save_style_overrides
        if style and style not in STYLES:
            return {"ok": False, "text": "That isn't a deck style."}
        return self._run("Saving", lambda: (save_style_overrides({str(deck): style}), build_dashboard()), "Saved.")

    def make_backup(self) -> dict:
        from . import backup
        said = [""]

        def go() -> None:
            path = backup.ask_where(self._window, save=True)
            if path:
                said[0] = f"Backed up {backup.count(backup.make(path))} to {os.path.basename(path)}."
        r = self._run("Backing up", go, "")
        return {**r, "text": r["text"] or said[0]}

    def restore_backup(self) -> dict:
        from . import backup
        from .app import build_dashboard
        said = [""]

        def go() -> None:
            path = backup.ask_where(self._window, save=False)
            if not path:
                return
            watching = _running(self._watcher)
            _stop(self._watcher)        # it saves games in the same files
            try:
                added = backup.restore(path)
                build_dashboard()
            finally:
                if watching:
                    self._start_watcher()
            said[0] = f"Restored. {backup.count(added, 'new game')} added." if added else "Restored. Every game in it was already here."
        r = self._run("Restoring a backup", go, "")
        return {"ok": r["ok"] and bool(said[0]), "text": r["text"] or said[0]}

    def install_update(self) -> dict:
        rel = self._release
        if not rel:
            return {"ok": False, "text": "There is no update to install."}
        if not update.can_self_update():
            return self._open(rel.page)

        def go() -> None:
            update.run_installer(update.download(rel))
            self._close()
        return self._run(f"Downloading {rel.version}", go, "Installing the update. The app will reopen.")

    def _run(self, name: str, job: Callable[[], object], done: str) -> dict:
        from .app import MetaError
        from .backup import BackupError
        if not self._job_lock.acquire(blocking=False):
            return {"ok": False, "text": f"Still busy: {self._job.lower()}. Try again in a moment."}
        self._job = name
        try:
            job()
            return {"ok": True, "text": done}
        except MetaError as exc:
            return {"ok": False, "text": f"Meta not updated: {exc}."}
        except BackupError as exc:
            return {"ok": False, "text": f"{exc}."}
        except PermissionError:
            return {"ok": False, "text": "Windows didn't allow that file. Pick another folder, or close the file if it's open."}
        except Exception as exc:
            return {"ok": False, "text": f"Something went wrong: {type(exc).__name__}: {exc}"[:160]}
        finally:
            self._job = ""
            self._job_lock.release()

    # ---------------- things that open outside the window ----------------
    def open_browser(self) -> dict:
        from .app import build_dashboard
        try:
            return self._open(build_dashboard())
        except Exception as exc:
            return {"ok": False, "text": f"Something went wrong: {type(exc).__name__}: {exc}"[:160]}

    def open_folder(self) -> dict:
        return self._open(paths.data_dir())

    def open_privacy(self) -> dict:
        return self._open(PRIVACY_URL)

    def open_overlay(self) -> dict:
        return self._open(stream.page_path())

    def sharing_example(self) -> dict:
        from .app import write_sharing_example
        return self._open(write_sharing_example())

    def _open(self, path: str) -> dict:
        from .app import open_file
        open_file(path)
        return {"ok": True, "text": ""}

    # ---------------- switches ----------------
    def set_sharing(self, on: bool) -> dict:
        if not on:
            share.turn_off()
            return {"ok": True, "text": "Sharing is off. Nothing more will be sent."}
        if not share.available():
            return {"ok": False, "text": "Sharing isn't available in this version."}
        share.turn_on()
        threading.Thread(target=_quiet(share.share_from_history), daemon=True).start()
        return {"ok": True, "text": "Sharing is on. Your games will be sent after each game."}

    def delete_shared(self) -> dict:
        try:
            share.delete_and_turn_off()
            return {"ok": True, "text": "Sharing is off and a deletion request was sent."}
        except Exception as exc:
            return {"ok": False, "text": f"Sharing is off, but the deletion request failed ({type(exc).__name__}). Try again later."}

    def set_stream(self, changes: dict) -> dict:
        ok = {"on": lambda v: isinstance(v, bool), "ranked_only": lambda v: isinstance(v, bool),
              "scope": stream.SCOPES.__contains__, "layout": stream.LAYOUTS.__contains__}
        keep = {k: v for k, v in dict(changes).items() if k in ok and ok[k](v)}
        if dict(changes).get("reset"):
            keep["since_ms"] = int(time.time() * 1000)
        stream.save_settings(**keep)
        self._tick()
        return {"ok": True, "text": ""}

    def set_keep(self, on: bool) -> dict:
        stream.save_app(keep_tracking=bool(on))
        if self._tray:
            self._tray.refresh()
        return {"ok": True, "text": ""}

    def set_startup(self, on: bool) -> dict:
        try:
            now = startup.set_on(bool(on))
        except Exception as exc:
            return {"ok": False, "text": f"Windows didn't allow that ({type(exc).__name__})."}
        if on and now == "blocked":
            return {"ok": False, "text": "Windows has this turned off. Turn on Arena Stat Tracker in Windows Settings > Apps > Startup."}
        return {"ok": True, "text": ""}

    def quit(self) -> dict:
        threading.Thread(target=self._close, daemon=True).start()
        return {"ok": True, "text": ""}

    # ---------------- background work ----------------
    def _hello(self) -> None:
        if not self._ready.is_set():
            print(f"window: the stats page is up in the app ({time.monotonic() - self._begun:.0f} s)")
            self._ready.set()

    def _start_watcher(self) -> None:
        from .app import start_watcher
        _stop(self._watcher)
        self._watcher = start_watcher()

    def _tick(self) -> None:
        with self._overlay_lock:
            self._overlay.tick()

    def _start(self) -> None:
        self._start_watcher()
        threading.Thread(target=self._overlay_loop, daemon=True).start()
        if not update.store_package():
            threading.Thread(target=self._update_loop, daemon=True).start()

    def _overlay_loop(self) -> None:
        while not self._closed.wait(stream.TICK_MS / 1000):
            _quiet(self._tick)()        # does nothing until the stream overlay is turned on

    def _update_loop(self) -> None:
        while True:
            try:
                self._release = update.check() or self._release
            except Exception:
                pass                    # offline or GitHub busy: try again tomorrow
            if self._closed.wait(24 * 3600):
                return

    def _stop_all(self) -> None:
        self._closed.set()
        _stop(self._watcher)


def keep_tracking() -> bool:
    """Closing the window leaves the app running behind an icon by the clock, unless that's turned off."""
    return bool(stream._app_settings().get("keep_tracking", True))


def _first_close() -> bool:
    """True once: the first close says where the app went."""
    if stream._app_settings().get("told_about_icon"):
        return False
    stream.save_app(told_about_icon=True)
    return True


def _meta_days() -> Optional[int]:
    """How old the downloaded meta list is, in whole days (None if there is none)."""
    try:
        from ..guesser.meta import load_meta
        meta = load_meta(None, include_custom=False)
        return int(meta.age_days) if meta.archetypes and meta.age_days is not None else None
    except Exception:
        return None


def _running(p: Optional[subprocess.Popen]) -> bool:
    return p is not None and p.poll() is None


def _stop(p: Optional[subprocess.Popen]) -> None:
    if _running(p):
        p.terminate()
        try:
            p.wait(timeout=5)
        except subprocess.TimeoutExpired:
            pass


def _quiet(job: Callable[[], object]) -> Callable[[], None]:
    def run() -> None:
        try:
            job()
        except Exception:
            pass
    return run


def _prepare_view(failed: Callable[[], None]) -> None:
    """Switch off SmartScreen before the first page loads: it would send the address of every page to
    Microsoft, and this window only opens the app's own files. Also hear at once if WebView2 can't start."""
    from webview.platforms.edgechromium import EdgeChrome
    ready = EdgeChrome.on_webview_ready
    if getattr(ready, "prepared", False):
        return

    def on_ready(self, sender, args):
        if args.IsSuccess:
            sender.CoreWebView2.Settings.IsReputationCheckingRequired = False
        else:
            failed()
        ready(self, sender, args)
    on_ready.prepared = True
    EdgeChrome.on_webview_ready = on_ready


def run(minimized: bool = False, copy: Optional[winstate.OneCopy] = None, wait_s: float = WAIT_S,
        started: Optional[Callable[[Api], None]] = None) -> bool:
    """Show the window until it's closed. False if the page never came up, so the caller can fall back.
    ``copy`` is this start's claim to be the only one running.
    ``started`` is called with the Api once the window runs (for the build machine's check)."""
    import webview

    from . import tray
    from .app import build_dashboard
    from .dashboard import dashboard_path, skip_welcome
    # The welcome is for new users: not for a PC that already had the stats page before this window.
    known = os.path.exists(dashboard_path()) and not os.path.isdir(storage_dir())
    try:
        path = build_dashboard()
    except Exception as exc:
        path = dashboard_path()
        print(f"window: the stats page wasn't renewed ({type(exc).__name__}: {exc})")
        if not os.path.exists(path):
            raise
    if known:
        _quiet(lambda: skip_welcome(path))()
    os.makedirs(storage_dir(), exist_ok=True)
    webview.settings["ALLOW_DOWNLOADS"] = True          # Save video, Save picture and the CSV files
    webview.settings["ALLOW_FILE_URLS"] = False         # the page reads no other files, same as in a browser
    api = Api()
    window = webview.create_window(TITLE, Path(path).absolute().as_uri(), js_api=api,
                                   width=SIZE[0], height=window_height(), min_size=MIN_SIZE, minimized=minimized,
                                   background_color="#0D121B", text_select=True)
    api._window = window
    failed: list[bool] = []
    broken = threading.Event()

    def background() -> None:
        faulthandler.cancel_dump_traceback_later()
        api._start()
        if started:
            started(api)
        end = time.monotonic() + wait_s
        while not (api._ready.wait(0.2) or api._closed.is_set() or broken.is_set() or time.monotonic() > end):
            pass
        if not api._ready.is_set() and not api._closed.is_set():
            print("window: the stats page didn't come up, so the browser is used instead")
            failed.append(True)
            api._close()
        elif minimized and keep_tracking() and not api._closed.is_set():
            api._tray.hide()            # started with Windows: only the icon by the clock
    hwnd = [0]

    def place(*_) -> None:
        hwnd[0] = window.native.Handle.ToInt64()
        winstate.restore_place(hwnd[0])
        api._tray = tray.Tray(window.native, keep_tracking, window.destroy, _first_close)
        api._close = api._tray.quit

    def shown(*_) -> None:
        if not minimized and (winstate.load_place() or {}).get("maximized"):
            winstate.maximize(hwnd[0])

    def closed(*_) -> None:
        api._closed.set()
        if copy and not failed:
            copy.release()          # the background work takes a moment to stop; a new start needn't wait for it

    def answer_other_starts() -> None:
        while not api._closed.is_set():
            if copy.asked(500):
                api._tray.open()
            if copy.told_to_quit():
                api._close()
    window.events.before_show += place
    window.events.shown += shown
    window.events.closing += lambda *_: _quiet(lambda: winstate.save_place(hwnd[0]))()
    window.events.closed += closed
    if copy:
        threading.Thread(target=answer_other_starts, daemon=True).start()
    try:
        _prepare_view(broken.set)
        webview.start(background, gui="edgechromium", private_mode=False, storage_path=storage_dir())
    except Exception as exc:
        print(f"window: {type(exc).__name__}: {exc}")
        failed.append(True)
    finally:
        api._stop_all()
    return not failed
