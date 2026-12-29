"""Arena Stat Tracker: the app the Windows installer starts.

One window with your stats, the app's buttons and its Settings (appwindow.py). While it's open it checks
your setup (Arena log found, Detailed Logs on) and keeps the free log watcher running. Where Windows can't
show the stats inside the app, a small window has the buttons and the stats open in the browser. No play
advice and no Claude. The opponent deck guess is off unless you turn on its switch (see
guesswin.py), and the Microsoft Store version leaves it out. Your games stay on
this PC unless you turn on sharing for the shuffle study (off by default; see share.py). The app's other web requests are the Update meta
button, which downloads the public Standard meta from MTGGoldfish, and a daily check of this
app's GitHub releases page for updates (see update.py).

``arena-tracker`` runs it from a source install; the installer's ``ArenaStatTracker.exe`` is the
same thing. ``--minimized`` starts it in the taskbar (the installer's "start with Windows").
"""

from __future__ import annotations

import os
import subprocess
import sys
import threading
from dataclasses import dataclass
from typing import Optional

from .. import paths
from . import FAN_NOTICE, PRIVACY_URL, guesswin, share, stream, update

ARENA_HELP = ("In Arena: Options (gear) > Account > tick \"Detailed Logs (Plugin Support)\", "
              "then restart Arena.")


@dataclass
class Setup:
    log_path: str
    log_found: bool
    detailed: Optional[bool]       # None = no log yet, can't tell
    games: int

    @property
    def ready(self) -> bool:
        return self.log_found and self.detailed is not False


def detailed_logs_status(log_path: str, max_lines: int = 5000) -> Optional[bool]:
    """True/False from Arena's "DETAILED LOGS: ..." line near the top of the log; None if unknown."""
    from ..logreader.parser import _DETAILED
    try:
        with open(log_path, encoding="utf-8", errors="replace") as fh:
            for i, line in enumerate(fh):
                if line.startswith(_DETAILED):
                    return line.split(":", 1)[1].strip().upper().startswith("ENABLED")
                if i >= max_lines:
                    break
    except OSError:
        return None
    return None


def check_setup() -> Setup:
    from . import db
    log = paths.player_log()
    found = os.path.exists(log)
    games = 0
    try:
        conn = db.connect()
        db.sync_files(conn)
        games = db.count_games(conn)
        conn.close()
    except Exception:
        pass
    return Setup(log, found, detailed_logs_status(log) if found else None, games)


def app_command(*args: str) -> list[str]:
    """This same program with other arguments (works from source and from the installed .exe)."""
    if getattr(sys, "frozen", False):
        return [sys.executable, *args]
    return [sys.executable, "-m", "arena_stat_tracker.tracker.app", *args]


def watcher_command(guess: bool = False) -> list[str]:
    return app_command("--watcher", *(["--guess"] if guess else []))


def start_watcher(guess: bool = False) -> Optional[subprocess.Popen]:
    os.makedirs(paths.data_dir(), exist_ok=True)
    log = open(os.path.join(paths.data_dir(), "watch.log"), "a", encoding="utf-8")
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    try:
        return subprocess.Popen(watcher_command(guess), stdout=log, stderr=subprocess.STDOUT, creationflags=flags)
    except OSError:
        return None


def build_dashboard(update: bool = False) -> str:
    """Write the dashboard (reading the logs first if asked) and return its path."""
    from . import db
    from .dashboard import write_dashboard
    if update:
        from ..recap.cli import _update
        _update()
    conn = db.connect()
    try:
        db.sync_files(conn)
        return write_dashboard(conn)
    finally:
        conn.close()


class MetaError(Exception):
    pass


def update_meta() -> None:
    """Download the current Standard meta from MTGGoldfish (only when you press Update meta).
    docs/privacy.md lists every web request the app makes."""
    from ..guesser.cli import main as deck_main
    if deck_main(["update"]):           # the reason is in tracker.log
        raise MetaError("the deck website could not be read. Check your internet connection, or try again later")


def open_file(path: str) -> None:
    import webbrowser
    if path.startswith(("https://", "http://")):
        webbrowser.open(path)
        return
    webbrowser.open("file:///" + os.path.abspath(path).replace("\\", "/").lstrip("/"))


# ---------------- window ----------------
BG, CARD, FG, MUTED, BLUE, GREEN, RED = "#0d121b", "#151c28", "#e6ebf2", "#aab4c3", "#4c8dff", "#5fd39a", "#ff8a7a"


def icon_path() -> str:
    """app.ico: packed beside the code in the installed app, in packaging/ in a source checkout."""
    here = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(getattr(sys, "_MEIPASS", "") or os.path.join(here, "..", "..", "packaging"), "app.ico")


def set_icon(root) -> None:
    """The app's icon on this window and its dialogs, instead of Tk's feather."""
    if sys.platform != "win32":
        return
    try:
        root.iconbitmap(default=icon_path())
    except Exception:
        pass                    # only the picture is missing


def run_window(minimized: bool = False) -> int:
    """The app's window (appwindow.py), or the small one where Windows can't show pages inside an app."""
    from . import appwindow, startup, winstate
    minimized = minimized or startup.started_by_windows()
    copy = winstate.claim(quiet=minimized)
    if copy is None:
        return 0            # it's already open, and has come to the front
    if appwindow.available() and appwindow.run(minimized, copy):
        return 0
    return small_window(minimized, copy)


def small_window(minimized: bool = False, copy=None) -> int:
    """Status and buttons only; the stats page opens in the browser."""
    import tkinter as tk
    root = tk.Tk()
    root.title("Arena Stat Tracker")
    set_icon(root)
    root.configure(bg=BG)
    root.minsize(700, 320)
    font = ("Segoe UI", 10)
    tk.Label(root, text="Arena Stat Tracker", bg=BG, fg="#ffffff", font=("Segoe UI", 16, "bold")).pack(
        anchor="w", padx=20, pady=(18, 2))
    tk.Label(root, text="Watch your games again, check what's luck, and keep your stats on this PC.", bg=BG, fg=MUTED, font=font).pack(
        anchor="w", padx=20)
    box = tk.Frame(root, bg=CARD, padx=16, pady=12)
    box.pack(fill="x", padx=20, pady=14)
    lines = {k: tk.Label(box, bg=CARD, fg=FG, font=font, justify="left", anchor="w", wraplength=400)
             for k in ("log", "detailed", "games", "watcher", "share", "version")}
    for w in lines.values():
        w.pack(fill="x", pady=2)
    buttons, more = tk.Frame(root, bg=BG), tk.Frame(root, bg=BG)
    buttons.pack(fill="x", padx=20, pady=(0, 8))
    more.pack(fill="x", padx=20, pady=(0, 18))
    status = tk.Label(root, text="", bg=BG, fg=MUTED, font=font, anchor="w")
    status.pack(fill="x", padx=20, pady=(0, 12))
    small = ("Segoe UI", 8)
    foot = tk.Frame(root, bg=BG)
    foot.pack(side="bottom", fill="x", padx=20, pady=(0, 10))
    tk.Label(foot, text=FAN_NOTICE, bg=BG, fg=MUTED, font=small, justify="left", anchor="w",
             wraplength=520).pack(side="left", fill="x", expand=True)
    tk.Button(foot, text="Privacy", command=lambda: open_file(PRIVACY_URL), font=small, relief="flat",
              cursor="hand2", bg=BG, fg=MUTED, activebackground=CARD, activeforeground="#ffffff").pack(side="right")
    watcher: list[Optional[subprocess.Popen]] = [None]
    overlay = stream.Updater()

    def overlay_tick() -> None:
        try:
            overlay.tick()          # does nothing until the stream overlay is turned on
        finally:
            root.after(stream.TICK_MS, overlay_tick)

    def refresh() -> None:
        s = check_setup()
        lines["log"].config(text=("Arena log: found" if s.log_found else
                                  f"Arena log: not found yet. Start Arena once, then reopen this.\n{s.log_path}"),
                            fg=GREEN if s.log_found else RED)
        if s.detailed is False:
            lines["detailed"].config(text="Detailed Logs: OFF. " + ARENA_HELP, fg=RED)
        else:
            lines["detailed"].config(text="Detailed Logs: on" if s.detailed else
                                     "Detailed Logs: can't tell yet. " + ARENA_HELP, fg=GREEN if s.detailed else MUTED)
        lines["games"].config(text=f"Games tracked: {s.games}")
        w = watcher[0]
        running = w is not None and w.poll() is None
        lines["watcher"].config(text="Watching Arena: yes, new games are saved as they end" if running
                                else "Watching Arena: no", fg=GREEN if running else RED)
        lines["share"].config(text=share.status_text(), fg=MUTED)
        root.after(30_000, refresh)

    def in_background(job, done_text: str, then_open: bool) -> None:
        status.config(text="Working... reading your Arena logs can take a minute.")

        def run():
            try:
                path = job()
                msg = done_text
            except MetaError as exc:
                path, msg = None, f"Meta not updated: {exc}."
            except Exception as exc:
                path, msg = None, f"Something went wrong: {type(exc).__name__}: {exc}"[:120]
            root.after(0, lambda: (status.config(text=msg), then_open and path and open_file(path)))
        threading.Thread(target=run, daemon=True).start()

    def btn(text, cmd, primary=False, row=None):
        b = tk.Button(row or buttons, text=text, command=cmd, font=font, relief="flat", padx=14, pady=8, cursor="hand2",
                      bg=BLUE if primary else CARD, fg="#ffffff", activebackground="#3a72d6",
                      activeforeground="#ffffff")
        b.pack(side="left", padx=(0, 8))
        return b

    btn("Open my stats", lambda: in_background(build_dashboard, "Dashboard opened in your browser.", True), True)
    btn("Read past games", lambda: in_background(lambda: build_dashboard(update=True),
                                                 "Past games read. Dashboard updated.", True))
    btn("Update meta", lambda: in_background(lambda: (update_meta(), build_dashboard())[1],
                                             "Meta updated. Dashboard updated.", True))
    btn("Deck styles...", lambda: styles_dialog(
        root, font, lambda: in_background(build_dashboard, "Deck styles saved. Your stats page shows them within a minute.", False)))
    btn("Sharing...", lambda: sharing_dialog(root, font, status, refresh), row=more)
    btn("Stream overlay...", lambda: stream.open_dialog(root, font, overlay.tick, open_file), row=more)
    btn("Data folder", lambda: open_file(paths.data_dir()), row=more)
    guess_btn = btn("Deck guess: off", lambda: toggle_guess(), row=more) if guesswin.available() else None
    guess_win: list = [None]

    def show_guess_window() -> None:
        w = guess_win[0]
        if w is None or not w.winfo_exists():
            guess_win[0] = guesswin.open_window(root)
        else:
            w.deiconify()
            w.lift()

    def restart_watcher() -> None:
        w = watcher[0]
        if w is not None and w.poll() is None:
            w.terminate()
            try:
                w.wait(timeout=5)
            except Exception:
                pass
        watcher[0] = start_watcher(guesswin.guess_enabled())

    def toggle_guess() -> None:
        on = not guesswin.guess_enabled()
        guesswin.set_guess_enabled(on)
        guess_btn.config(text=f"Deck guess: {'on' if on else 'off'}")
        restart_watcher()
        if on:
            show_guess_window()
            status.config(text="Deck guess on: the small window shows the opponent's likely deck during games.")
        else:
            if guess_win[0] is not None and guess_win[0].winfo_exists():
                guess_win[0].destroy()
            status.config(text="Deck guess off.")

    def on_close() -> None:
        w = watcher[0]
        if w is not None and w.poll() is None:
            w.terminate()
        root.destroy()

    root.protocol("WM_DELETE_WINDOW", on_close)
    upd = tk.Frame(root, bg=BG)
    upd_btn = tk.Button(upd, text="Update now", font=font, relief="flat", padx=14, pady=8, cursor="hand2",
                        bg=GREEN, fg="#0d121b", activebackground="#4cbf86")
    lines["version"].config(text=f"Version {update.__version__}", fg=MUTED)

    def offer(rel) -> None:
        lines["version"].config(text=f"Version {update.__version__}. Update available: {rel.version}", fg=GREEN)
        if update.can_self_update():
            upd_btn.config(command=lambda: install(rel))
        else:
            upd_btn.config(text="See what's new", command=lambda: open_file(rel.page))
        upd_btn.pack(side="left")
        upd.pack(fill="x", padx=20, pady=(0, 12), before=status)

    def check_updates() -> None:
        if update.store_package():
            lines["version"].config(text=f"Version {update.__version__} (updates come from the Microsoft Store)")
            return

        def run():
            try:
                rel = update.check()
            except Exception:
                rel = None          # offline or GitHub busy: try again tomorrow
            if rel:
                root.after(0, lambda: offer(rel))
        threading.Thread(target=run, daemon=True).start()
        root.after(24 * 3600 * 1000, check_updates)

    def install(rel) -> None:
        upd_btn.config(state="disabled")
        status.config(text=f"Downloading {rel.version}...")

        def run():
            try:
                path = update.download(rel)
            except Exception as exc:
                msg = f"Update failed: {exc}"[:140]
                root.after(0, lambda: (status.config(text=msg), upd_btn.config(state="normal")))
                return

            def go():
                status.config(text="Installing the update; the app will reopen.")
                update.run_installer(path)
                on_close()
            root.after(0, go)
        threading.Thread(target=run, daemon=True).start()

    watcher[0] = start_watcher(guesswin.guess_enabled())
    if guesswin.guess_enabled():
        guess_btn.config(text="Deck guess: on")
        show_guess_window()
    try:
        build_dashboard()        # so the watcher keeps it current after each game
    except Exception:
        pass
    refresh()
    overlay_tick()
    check_updates()

    def answer_other_starts() -> None:
        if copy.asked():
            root.deiconify()
            root.lift()
            root.focus_force()
        root.after(500, answer_other_starts)
    if copy:
        answer_other_starts()
    if minimized:
        root.iconify()
    root.mainloop()
    return 0


def write_sharing_example() -> str:
    """A file with exactly what sharing would send for the last games."""
    import json
    from ..shuffle.collect import load_records, records_path
    sample = share.preview([r.to_dict() for r in load_records(records_path())])[-3:]
    out = os.path.join(paths.data_dir(), "tracker", "sharing-preview.json")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="utf-8") as fh:
        json.dump(sample, fh, indent=1)
    return out


def guess_window() -> int:
    """The deck guess in a program of its own, for the app's main window."""
    import tkinter as tk
    root = tk.Tk()
    root.withdraw()
    set_icon(root)
    guesswin.open_window(root).protocol("WM_DELETE_WINDOW", root.destroy)
    root.mainloop()
    return 0


def sharing_dialog(root, font, status, refresh) -> None:
    """Consent screen for the optional shuffle-study sharing."""
    import tkinter as tk
    from tkinter import messagebox
    win = tk.Toplevel(root)
    win.title("Share games for the shuffle study")
    win.configure(bg=BG)
    win.transient(root)
    s = share.load()
    on = bool(s.get("enabled"))
    text = share.CONSENT_TEXT
    if not share.available():
        text += "\n\nSharing isn't available in this version yet."
    elif on:
        text = (f"Sharing is ON. {len(s.get('sent', []))} games sent so far.\n\n" + text)
    tk.Label(win, text=text, bg=BG, fg=FG, font=font, justify="left", anchor="w", wraplength=440).pack(
        fill="x", padx=20, pady=(18, 12))
    row = tk.Frame(win, bg=BG)
    row.pack(fill="x", padx=20, pady=(0, 18))

    def b(label, cmd, primary=False):
        tk.Button(row, text=label, command=cmd, font=font, relief="flat", padx=12, pady=7, cursor="hand2",
                  bg=BLUE if primary else CARD, fg="#ffffff", activebackground="#3a72d6",
                  activeforeground="#ffffff").pack(side="left", padx=(0, 8))

    def privacy():
        open_file(PRIVACY_URL)

    def show_me():
        open_file(write_sharing_example())

    def done(msg):
        status.config(text=msg)
        refresh_line()
        win.destroy()

    def refresh_line():
        try:
            refresh()
        except Exception:
            pass

    def turn_on():
        share.turn_on()
        done("Sharing is on. Your games will be sent after each game.")
        threading.Thread(target=lambda: _quiet(share.share_from_history), daemon=True).start()

    def turn_off():
        share.turn_off()
        done("Sharing is off. Nothing more will be sent.")

    def delete():
        if not messagebox.askyesno("Turn off and delete",
                                   "Stop sharing and ask the study to delete every game you sent?", parent=win):
            return
        try:
            share.delete_and_turn_off()
            done("Sharing is off and a deletion request was sent.")
        except Exception as exc:
            done(f"Sharing is off, but the deletion request failed ({type(exc).__name__}). Try again later.")

    b("Show me an example", show_me)
    b("Privacy note", privacy)
    if share.available() and not on:
        b("Share my games", turn_on, True)
        if s.get("sent"):
            b("Delete what I sent", delete)
        b("Not now", win.destroy)
    elif on:
        b("Turn off", turn_off)
        b("Turn off and delete", delete)
        b("Close", win.destroy)
    else:
        b("Close", win.destroy)


def met_decks() -> list[str]:
    """The named opponent decks you've met, most met first."""
    from collections import Counter
    from . import db
    from .history import match_rows
    from .stats import known_deck
    conn = db.connect()
    try:
        return [d for d, _ in Counter(known_deck(r["opp_deck"]) for r in match_rows(conn)).most_common() if d]
    finally:
        conn.close()


def styles_dialog(root, font, saved) -> None:
    """The "Deck styles..." window: say whether an opponent deck is control, aggro, combo or midrange."""
    import tkinter as tk
    from tkinter import ttk
    from .stats import STYLE_LABELS, deck_style, save_style_overrides, style_overrides
    win = tk.Toplevel(root)
    win.title("Deck styles")
    win.configure(bg=BG)
    win.transient(root)
    win.resizable(False, False)
    tk.Label(win, text="Match history shows your win rate against each style of deck. The style is guessed from the deck's name. "
                       "If a guess is wrong, pick the deck and the right style.",
             bg=BG, fg=FG, font=font, justify="left", anchor="w", wraplength=440).pack(fill="x", padx=20, pady=(18, 10))
    decks = met_decks()
    changed: dict[str, str] = {}
    GUESS = "guess"             # not "": Tk draws every choice as half picked for an empty value
    if decks:
        have = style_overrides()
        box = tk.Frame(win, bg=CARD, padx=16, pady=12)
        box.pack(fill="x", padx=20)
        deck, style = tk.StringVar(win, decks[0]), tk.StringVar(win)
        pick = ttk.Combobox(box, textvariable=deck, values=decks, state="readonly", width=40, font=font)
        pick.pack(anchor="w", pady=(0, 8))

        def show(_event=None) -> None:
            d = deck.get()
            style.set(changed.get(d, have.get(d.lower(), "")) or GUESS)
            guess.config(text=f"Guess from the name ({STYLE_LABELS[deck_style(d)]})")

        def choose() -> None:
            changed[deck.get()] = "" if style.get() == GUESS else style.get()
        look = dict(variable=style, command=choose, bg=CARD, fg=FG, selectcolor=BG, activebackground=CARD,
                    activeforeground="#ffffff", font=font, highlightthickness=0)
        guess = tk.Radiobutton(box, value=GUESS, **look)
        guess.pack(anchor="w")
        for value, name in STYLE_LABELS.items():
            tk.Radiobutton(box, text=name, value=value, **look).pack(anchor="w")
        pick.bind("<<ComboboxSelected>>", show)
        show()
    else:
        tk.Label(win, text="No opponent decks with a known name yet. Play a few Standard matches first.",
                 bg=BG, fg=MUTED, font=font, anchor="w").pack(fill="x", padx=20)

    def save() -> None:
        if changed:
            save_style_overrides(changed)
            saved()
        win.destroy()
    row = tk.Frame(win, bg=BG)
    row.pack(fill="x", padx=20, pady=(12, 18))
    for text, cmd, main_one in ([("Save", save, True), ("Cancel", win.destroy, False)] if decks else [("Close", win.destroy, False)]):
        tk.Button(row, text=text, command=cmd, font=font, relief="flat", padx=12, pady=7, cursor="hand2", fg="#ffffff",
                  bg=BLUE if main_one else CARD, activebackground="#3a72d6", activeforeground="#ffffff").pack(side="left", padx=(0, 8))


def _quiet(job) -> None:
    try:
        job()
    except Exception:
        pass


def _ensure_streams() -> None:
    """The installed .exe has no console, so print() would fail: send output to tracker.log."""
    if sys.stdout is not None and sys.stderr is not None:
        return
    os.makedirs(paths.data_dir(), exist_ok=True)
    log = os.path.join(paths.data_dir(), "tracker.log")
    big = os.path.exists(log) and os.path.getsize(log) > 1_000_000
    fh = open(log, "w" if big else "a", encoding="utf-8", buffering=1)
    if sys.stdout is None:
        sys.stdout = fh
    if sys.stderr is None:
        sys.stderr = fh


def main(argv: Optional[list[str]] = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    paths.adopt_installer_data()        # before anything creates the data folder
    _ensure_streams()
    if "--watcher" in argv:
        from ..logreader.cli import main as log_main
        guess = "--guess" in argv and guesswin.available()
        return log_main(["--offline", *(["--guess"] if guess else []), "watch", "--quiet"]) or 0
    if "--startup" in argv:             # "on", "off" or nothing: the switch in Settings, for the build machine's check
        from . import startup
        want = argv[-1]
        print("startup is", startup.set_on(want == "on") if want in ("on", "off") else startup.state())
        return 0
    if "--guess-window" in argv:
        return guess_window() if guesswin.available() else 0
    return run_window(minimized="--minimized" in argv)


if __name__ == "__main__":
    raise SystemExit(main())
