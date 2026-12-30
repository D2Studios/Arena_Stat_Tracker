"""Open the app's real window on Windows with made-up games and click through it (the build machine runs this).

It needs WebView2, ``pip install .[app]`` and ``pip install playwright`` (no browser download: it drives the
window's own WebView2). It fails if the page doesn't come up, a script breaks or a button doesn't answer.
"""

from __future__ import annotations

import os
import json
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import traceback

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [HERE, os.path.join(HERE, "tests")]
folder = tempfile.mkdtemp(prefix="window check é ")
os.environ["ARENA_STATS_DATA_DIR"] = os.path.join(folder, "data")
os.environ["ARENA_STATS_ARENA_LOG_DIR"] = os.path.join(folder, "arena")
PORT = 9333

from arena_stat_tracker.tracker import app, appwindow, winstate  # noqa: E402
from synthetic_log import build  # noqa: E402

problems: list[str] = []
opened: list[str] = []


def pick_file(path: str) -> None:
    """Type a path in Windows' own Open window and press Open."""
    import ctypes
    user32 = ctypes.windll.user32
    end = time.monotonic() + 30
    while time.monotonic() < end:
        dialog = user32.FindWindowW("#32770", "Open")
        if dialog:
            time.sleep(1)
            box = dialog
            for kind in ("ComboBoxEx32", "ComboBox", "Edit"):
                box = user32.FindWindowExW(box, None, kind, None)
            user32.SendMessageW(box, 0x000C, 0, ctypes.c_wchar_p(path))     # WM_SETTEXT
            user32.PostMessageW(dialog, 0x0111, 1, 0)
            return
        time.sleep(0.2)
    raise RuntimeError("no Open window")


def press_save(name: str, folder: str = "Downloads", keep: str = "") -> None:
    """Press Save in Windows' own save window, and check that the file lands on the disk."""
    import ctypes
    user32 = ctypes.windll.user32
    target = os.path.join(os.path.expanduser("~"), folder, name)
    end = time.monotonic() + 30
    while time.monotonic() < end:
        dialog = user32.FindWindowW("#32770", "Save As")
        if dialog:
            time.sleep(1)                       # it needs a moment before it takes the press
            user32.PostMessageW(dialog, 0x0111, 1, 0)       # WM_COMMAND, IDOK
            break
        time.sleep(0.2)
    else:
        raise RuntimeError(f"no save window for {name}")
    while time.monotonic() < end:
        if os.path.exists(target) and os.path.getsize(target):
            print("saved:", name, os.path.getsize(target), "bytes")
            shutil.move(target, keep) if keep else os.remove(target)
            return
        time.sleep(0.2)
    raise RuntimeError(f"{target} wasn't saved")


def click_through(api) -> None:
    from playwright.sync_api import sync_playwright
    if not api._ready.wait(60):
        raise RuntimeError("the page didn't answer")
    with sync_playwright() as pw:
        browser = pw.chromium.connect_over_cdp(f"http://127.0.0.1:{PORT}")
        # Playwright takes over downloads when it connects: hand them back to the app.
        browser.new_browser_cdp_session().send("Browser.setDownloadBehavior", {"behavior": "default"})
        page = browser.contexts[0].pages[0]
        page.set_default_timeout(15_000)
        page.on("pageerror", lambda e: problems.append(f"script error: {e}"))
        print("WebView2", browser.version, page.url)
        page.wait_for_function("document.getElementById('watchtext').textContent !== 'Starting...'")
        print("menu says:", page.inner_text("#watchtext"))
        assert page.evaluate("localStorage.getItem('welcomed')") == "1", "nothing is remembered"
        for button in page.locator("nav button:visible").all():
            button.click()
        assert page.is_visible("#settings"), "Settings isn't the last page in the menu"
        page.click("nav [data-s=stream]")
        page.click("#s-stream")
        page.wait_for_function("document.getElementById('s-streamstate').textContent.includes('is on')")
        page.wait_for_selector("#streamon:visible")
        page.click("#s-copy")
        page.wait_for_function("document.getElementById('appsay').textContent === 'Copied.'")
        page.click("nav [data-s=settings]")
        page.click("#settings [data-do=open_folder]")
        page.click("#settings [data-do=read_games]")
        page.wait_for_function("document.getElementById('appsay').textContent.startsWith('Past games read')", timeout=60_000)
        assert page.is_visible("#settings"), "the page moved after Read past games"
        from arena_stat_tracker.tracker import backup
        kept = os.path.join(folder, "backup.zip")
        page.click("#settings [data-do=make_backup]")
        press_save(backup.file_name(), "Documents", kept)
        page.wait_for_function("document.getElementById('appsay').textContent.startsWith('Backed up 1 game to')")
        page.click("#settings [data-do=restore_backup]")
        pick_file(kept)
        page.wait_for_function("document.getElementById('appsay').textContent.startsWith('Restored. Every game')", timeout=30_000)
        assert appwindow._running(api._watcher), "restoring stopped the tracking"
        print("backed up and restored:", os.path.getsize(kept), "bytes")
        page.click("nav [data-s=history]")
        page.fill("#matchfind", "nothing has this")
        assert not page.is_visible("#matchlist .matches")
        page.fill("#matchfind", "")
        page.click("#matchlist a")
        page.wait_for_selector("#play:visible")
        print("replay:", page.inner_text("#title"), "| can encode video:",
              page.evaluate("canEncode(1280, 720)"))
        page.click("#video")
        page.click("#vmake")
        page.wait_for_function("document.getElementById('vstatus').textContent.startsWith('Pick where')", timeout=60_000)
        press_save(page.inner_text("#vstatus").split("keep ")[1].split(" in the")[0])
        page.click("#vclose")
        page.click("text=Back to stats")
        page.wait_for_selector("#history:visible")
        page.wait_for_function("document.getElementById('watchtext').textContent !== 'Starting...'")
        page.evaluate("window.before = true")
        page.wait_for_timeout(45_000)               # two looks at the stamp file
        assert page.evaluate("window.before"), "the page reloads with nothing new"
        from arena_stat_tracker.tracker import dashboard
        news = dashboard.dashboard_path().replace(".html", "-stamp.js")
        assert os.path.exists(news)
        with open(news, "w", encoding="utf-8") as fh:
            fh.write('window.pageStamp="new";')
        page.wait_for_function("window.before === undefined", timeout=45_000)
        page.wait_for_function("document.getElementById('watchtext').textContent !== 'Starting...'")
        print("reloaded only when there was something new")
        page.click("nav [data-s=export]")
        page.click(".excsv[data-t=matches]", no_wait_after=True)
        press_save("arena-matches.csv")
        page.click("nav [data-s=statcard]")
        page.click("#ccopy")
        page.wait_for_function("document.getElementById('cstatus').textContent.startsWith('Copied')")
    if not opened:
        problems.append("Data folder didn't open anything")


finished: list[bool] = []
PLACE, MOVED = [60, 40, 1000, 700], [90, 70, 1090, 740]


def check_place_and_second_start(api, hwnd: int) -> None:
    """It opened where window.json said, and starting the app again brings this window up instead of a second one."""
    import ctypes
    user32 = winstate._user32()

    def rect() -> list[int]:
        p = winstate._placement()
        user32.GetWindowPlacement(hwnd, ctypes.byref(p))
        return [p.normal.left, p.normal.top, p.normal.right, p.normal.bottom]
    assert rect() == PLACE, f"opened at {rect()}, not {PLACE}"
    user32.ShowWindow(hwnd, 6)          # minimize
    time.sleep(1)
    assert user32.IsIconic(hwnd)
    again = subprocess.run([sys.executable, "-m", app.__name__], cwd=HERE, timeout=30)
    assert again.returncode == 0, f"the second start ended with {again.returncode}"
    assert not user32.IsIconic(hwnd), "the window didn't come back up"
    left, top, right, bottom = MOVED
    ctypes.windll.user32.SetWindowPos(ctypes.c_void_p(hwnd), None, left, top, right - left, bottom - top, 0x14)
    time.sleep(1)
    print("place kept, second start answered")
    # Closing it leaves the app running behind its icon, and a new start brings it back.
    # The X sends SC_CLOSE. A bare WM_CLOSE counts as Task Manager ending the app, which really closes it.
    ctypes.windll.user32.PostMessageW(ctypes.c_void_p(hwnd), 0x0112, 0xF060, 0)
    time.sleep(1)
    assert not ctypes.windll.user32.IsWindowVisible(ctypes.c_void_p(hwnd)), "closing didn't hide the window"
    assert appwindow._running(api._watcher), "closing stopped the tracking"
    subprocess.run([sys.executable, "-m", app.__name__], cwd=HERE, timeout=30, check=True)
    assert ctypes.windll.user32.IsWindowVisible(ctypes.c_void_p(hwnd)), "it didn't come back from the icon"
    print("kept tracking while closed")


def report_downloads() -> None:
    from webview.platforms.edgechromium import EdgeChrome
    ask = EdgeChrome.on_download_starting

    def on_download(self, sender, args):
        ask(self, sender, args)
        print("download:", args.ResultFilePath, "cancelled" if args.Cancel else "accepted")
        operation = args.DownloadOperation
        operation.StateChanged += lambda *_: print("download is", operation.State, operation.InterruptReason)
    EdgeChrome.on_download_starting = on_download


def window_handle() -> int:
    import webview
    return webview.windows[0].native.Handle.ToInt64()


def started(api) -> None:
    def go() -> None:
        try:
            click_through(api)
            check_place_and_second_start(api, window_handle())
            finished.append(True)
        except Exception:
            problems.append(traceback.format_exc())
        finally:
            api._close()
    threading.Thread(target=go, daemon=True).start()


def main() -> int:
    os.makedirs(os.environ["ARENA_STATS_ARENA_LOG_DIR"])
    with open(os.path.join(os.environ["ARENA_STATS_ARENA_LOG_DIR"], "Player.log"), "w", encoding="utf-8") as fh:
        # One made-up game from two hours ago, read in with Read past games.
        fh.write("".join(build()).replace("18000000", str(int(time.time()) - 7200)[:8]))
    os.makedirs(os.path.dirname(winstate.place_path()))
    with open(winstate.place_path(), "w", encoding="utf-8") as fh:
        json.dump({"rect": PLACE, "maximized": False}, fh)
    app.open_file = opened.append           # don't open Explorer on the build machine
    if not appwindow.available():
        print("WebView2 or pywebview is missing here")
        return 1
    import webview
    report_downloads()
    webview.settings["REMOTE_DEBUGGING_PORT"] = PORT
    begun = time.monotonic()
    if not appwindow.run(copy=winstate.claim(), started=started):
        problems.append("the window gave up, so the browser would be used")
    print(f"window closed after {time.monotonic() - begun:.0f} s")
    if (winstate.load_place() or {}).get("rect") != MOVED and not problems:
        problems.append(f"closed at {MOVED}, but remembered {winstate.load_place()}")
    if not finished and not problems:
        problems.append("the window closed before every check had run")
    for p in problems:
        print("PROBLEM:", p)
    shutil.rmtree(folder, ignore_errors=True)
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
