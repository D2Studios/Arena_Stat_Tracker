"""Stream overlay: your record, streak and rank as a page for OBS (or any browser source).

Turned on in the app's "Stream overlay..." window (off by default). While the app is open it keeps
two small files current in ``<data dir>\\tracker``: ``stream-overlay.html``, the page OBS shows, and
``stream-overlay.js``, the numbers the page reads again every two seconds. The record moves when a
match ends and the rank when Arena reports it, a few seconds later.

Only your own results are shown: nothing about the opponent, and no play advice. No server and no web requests.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import sqlite3
import time
from pathlib import Path
from typing import Optional

from .. import paths
from . import db
from .history import match_rows
from .stats import SESSION_GAP_MS, _wl, current_session

SCOPES = {"session": "This session", "today": "Today", "month": "This month"}
LAYOUTS = {"bar": "Wide bar", "card": "Small card"}
SIZES = {"bar": (700, 110), "card": (270, 300)}         # browser source size to type into OBS
DEFAULTS = {"on": False, "scope": "session", "ranked_only": False, "layout": "bar", "since_ms": 0}
TICK_MS = 2000


def settings_path() -> str:
    return os.path.join(paths.data_dir(), "tracker", "app.json")


def live_state_path() -> str:
    return os.path.join(paths.data_dir(), "live_state.json")


def read_snapshot() -> Optional[dict]:
    try:
        with open(live_state_path(), encoding="utf-8") as fh:
            s = json.load(fh)
        return s if isinstance(s, dict) else None
    except (OSError, ValueError):
        return None


def page_path() -> str:
    return os.path.join(os.path.dirname(settings_path()), "stream-overlay.html")


def data_path() -> str:
    return os.path.join(os.path.dirname(settings_path()), "stream-overlay.js")


# ---------------- settings (in app.json, beside the app's other switches) ----------------
def _app_settings() -> dict:
    try:
        with open(settings_path(), encoding="utf-8") as fh:
            s = json.load(fh)
        return s if isinstance(s, dict) else {}
    except (OSError, ValueError):
        return {}


def save_app(**changes) -> None:
    """Change the app's switches in app.json and keep the rest."""
    os.makedirs(os.path.dirname(settings_path()), exist_ok=True)
    _replace(settings_path(), json.dumps({**_app_settings(), **changes}, indent=1))


def load_settings() -> dict:
    saved = _app_settings().get("stream")
    s = {**DEFAULTS, **(saved if isinstance(saved, dict) else {})}
    if s["scope"] not in SCOPES:
        s["scope"] = DEFAULTS["scope"]
    if s["layout"] not in LAYOUTS:
        s["layout"] = DEFAULTS["layout"]
    return s


def save_settings(**changes) -> dict:
    app = _app_settings()
    app["stream"] = {**load_settings(), **changes}
    os.makedirs(os.path.dirname(settings_path()), exist_ok=True)
    _replace(settings_path(), json.dumps(app, indent=1))
    return app["stream"]


# ---------------- the numbers ----------------
def _playing(row: dict, snap: Optional[dict]) -> bool:
    """A best-of-3 still being played: its games so far aren't a match result yet."""
    return bool(snap and row["best_of"] > 1 and row["match_id"] == snap.get("match_id")
                and row["match_result"] in ("", "unfinished", None)
                and max(row["game_wins"], row["game_losses"]) <= row["best_of"] // 2)


def scope_rows(rows: list[dict], settings: dict, now_ms: int) -> list[dict]:
    """The matches the overlay counts, oldest first."""
    rows = sorted((r for r in rows if r["started_ms"]), key=lambda r: r["started_ms"])
    now = dt.datetime.fromtimestamp(now_ms / 1000)
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    if settings["scope"] == "today":
        start = midnight.timestamp() * 1000
    elif settings["scope"] == "month":
        start = midnight.replace(day=1).timestamp() * 1000
    else:       # a break as long as the one that ends a session: the next match starts from 0-0
        rows = current_session(rows)
        start = 0 if rows and now_ms - rows[-1]["started_ms"] <= SESSION_GAP_MS else now_ms
    start = max(start, settings.get("since_ms") or 0)
    # The session is found from every match; the queue only decides which of them count.
    return [r for r in rows if r["started_ms"] >= start and (r["ranked"] or not settings["ranked_only"])]


def streak(rows: list[dict]) -> str:
    """'W3' or 'L2' from the latest finished matches (oldest first); '' before the first."""
    done = [r["result"] for r in rows if r["result"] in ("win", "loss")]
    n = 0
    for res in reversed(done):
        if res != done[-1]:
            break
        n += 1
    return f"{'W' if done[-1] == 'win' else 'L'}{n}" if done else ""


def rank_now(snap: Optional[dict], rows: list[dict], now_ms: int) -> dict:
    """The rank Arena last reported, else the one going into this month's last ranked match."""
    live = (snap or {}).get("my_rank") or {}
    if live.get("rank"):
        return {"rank": live["rank"], "step": live.get("step"), "steps": live.get("steps")}
    now = dt.datetime.fromtimestamp(now_ms / 1000)
    ranked = [r for r in rows if r["ranked"] and r["rank"] and r["started_ms"]]
    if ranked:
        last = max(ranked, key=lambda r: r["started_ms"])
        when = dt.datetime.fromtimestamp(last["started_ms"] / 1000)
        if (when.year, when.month) == (now.year, now.month):        # ranks reset every month
            return {"rank": last["rank"], "step": None, "steps": None}
    return {"rank": "", "step": None, "steps": None}


def build(conn: sqlite3.Connection, settings: dict, snap: Optional[dict] = None,
          now_ms: Optional[int] = None) -> dict:
    now_ms = now_ms or int(time.time() * 1000)
    rows = [r for r in match_rows(conn) if not _playing(r, snap)]
    mine = scope_rows(rows, settings, now_ms)
    rec = _wl(mine)
    return {"on": bool(settings["on"]), "layout": settings["layout"], "label": SCOPES[settings["scope"]],
            "wins": rec["wins"], "losses": rec["losses"],
            "pct": None if rec["winrate"] is None else round(100 * rec["winrate"]),
            "streak": streak(mine), **rank_now(snap, rows, now_ms)}


# ---------------- the page ----------------
_PAGE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>Arena Stat Tracker stream overlay</title>
<style>
html,body{margin:0;background:transparent;overflow:hidden}
#o{display:none;margin:8px;width:max-content;background:rgba(13,18,27,.92);border:1px solid #2a3446;border-radius:14px;
 font-family:"Segoe UI",system-ui,sans-serif;color:#e6ebf2;font-variant-numeric:tabular-nums}
#o.bar{display:flex}
#o.card{display:block;width:240px}
.b{padding:12px 22px;white-space:nowrap}
.bar .b+.b{border-left:1px solid #2a3446}
.card .b{padding:12px 20px}
.card .b+.b{border-top:1px solid #2a3446}
.k{font-size:14px;line-height:18px;font-weight:600;color:#aab4c3}
.v{font-size:32px;line-height:40px;font-weight:700;color:#fff}
.s{font-size:18px;font-weight:600;color:#aab4c3;margin-left:10px}
.win{color:#5fd39a}.loss{color:#ff8a7a}
.p{display:inline-flex;gap:5px;margin-left:12px;vertical-align:middle}
.p i{width:9px;height:9px;border-radius:50%;background:#3a465c}.p i.f{background:#4c8dff}
.card .p{display:flex;margin:2px 0 4px}
</style></head><body><div id="o"></div><script>
"use strict";
var VERSION=__VERSION__,shown="";
function el(tag,cls,text,to){var e=document.createElement(tag);e.className=cls;if(text!==null)e.textContent=text;to.appendChild(e);return e}
function overlay(d){
  if(d.version!==VERSION){location.reload();return}
  var sig=JSON.stringify(d);if(sig===shown)return;shown=sig;
  var o=document.getElementById("o");o.textContent="";o.className=d.on?d.layout:"";
  if(!d.on)return;
  function box(k){var b=el("div","b",null,o);el("div","k",k,b);return el("div","v",null,b)}
  var v=box(d.label);el("span","",d.wins+"\\u2013"+d.losses,v);if(d.pct!==null)el("span","s",d.pct+"%",v);
  el("span",d.streak?(d.streak[0]==="W"?"win":"loss"):"",d.streak||"\\u2013",box("Streak"));
  if(d.rank){v=box("Rank");el("span","",d.rank,v);
    if(d.steps){var p=el("span","p",null,v);for(var i=0;i<d.steps;i++)el("i",i<d.step?"f":"",null,p)}}
}
overlay(__DATA__);
setInterval(function(){
  var s=document.createElement("script");s.src="stream-overlay.js?"+Date.now();
  s.onload=function(){s.remove()};s.onerror=function(){location.reload()};
  document.head.appendChild(s)},__TICK__);
</script></body></html>
"""
PAGE_VERSION = 1        # raise it when the page changes, so an open OBS source loads the new one


def _js(data: dict) -> str:
    return json.dumps({**data, "version": PAGE_VERSION}, sort_keys=True).replace("<", "\\u003c")


def render_page(data: dict) -> str:
    return (_PAGE.replace("__VERSION__", str(PAGE_VERSION)).replace("__TICK__", str(TICK_MS))
            .replace("__DATA__", _js(data)))


def _replace(path: str, text: str) -> None:
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(text)
    paths.replace_file(tmp, path)


def write(data: dict) -> None:
    os.makedirs(os.path.dirname(page_path()), exist_ok=True)
    _replace(page_path(), render_page(data))        # first, so a page that reloads finds the new one
    _replace(data_path(), f"overlay({_js(data)});\n")


class Updater:
    """Rewrites the files when something they show changed. ``tick`` is cheap when nothing did."""

    def __init__(self) -> None:
        self._sig: object = None
        self._data: Optional[dict] = None

    def tick(self, now_ms: Optional[int] = None) -> bool:
        """True if the files were written."""
        now_ms = now_ms or int(time.time() * 1000)
        settings = load_settings()
        if not settings["on"] and not os.path.exists(data_path()):
            return False
        sig = (settings, _mtime(db.db_path()), _mtime(live_state_path()), now_ms // 60_000)
        if sig == self._sig:
            return False
        try:
            # Read-only, so it never holds up the watcher saving a game.
            conn = sqlite3.connect(Path(db.db_path()).absolute().as_uri() + "?mode=ro", uri=True, timeout=1)
            conn.row_factory = sqlite3.Row
            try:
                data = build(conn, settings, read_snapshot(), now_ms)
            finally:
                conn.close()
            changed = data != self._data
            if changed:
                write(data)
        except (OSError, sqlite3.Error):
            return False            # a file was in use: try again on the next tick
        self._sig, self._data = sig, data
        return changed


def _mtime(path: str) -> Optional[int]:
    try:
        return os.stat(path).st_mtime_ns
    except OSError:
        return None


# ---------------- the app's window ----------------
HOW_TO = ("In OBS: Sources > + > Browser. Tick \"Local file\", paste the path below, and set the "
          "width to {w} and the height to {h}.")


def open_dialog(root, font, update_now, open_file) -> None:
    """The "Stream overlay..." window. ``update_now`` rewrites the files with the new settings."""
    import tkinter as tk
    from .app import BG, BLUE, CARD, FG, GREEN, MUTED
    win = tk.Toplevel(root)
    win.title("Stream overlay")
    win.configure(bg=BG)
    win.transient(root)
    win.resizable(False, False)
    s = load_settings()
    tk.Label(win, text="Show your record, streak and rank on your stream. Only your own results are shown, "
                       "never the opponent. Keep Arena Stat Tracker open while you stream.",
             bg=BG, fg=FG, font=font, justify="left", anchor="w", wraplength=460).pack(fill="x", padx=20, pady=(18, 10))
    state = tk.Label(win, bg=BG, font=font, anchor="w")
    state.pack(fill="x", padx=20)
    box = tk.Frame(win, bg=CARD, padx=16, pady=10)
    box.pack(fill="x", padx=20, pady=10)
    scope, layout = tk.StringVar(win, s["scope"]), tk.StringVar(win, s["layout"])
    ranked = tk.BooleanVar(win, bool(s["ranked_only"]))
    look = dict(bg=CARD, fg=FG, selectcolor=BG, activebackground=CARD, activeforeground="#ffffff", font=font,
                highlightthickness=0)

    def apply(**changes) -> None:
        save_settings(**changes)
        update_now()
        show()

    def choices(row: int, name: str, var, options: dict, key: str) -> None:
        tk.Label(box, text=name, bg=CARD, fg=MUTED, font=font, anchor="w").grid(row=row, column=0, sticky="w", padx=(0, 12))
        for i, (value, text) in enumerate(options.items(), 1):
            tk.Radiobutton(box, text=text, value=value, variable=var, command=lambda: apply(**{key: var.get()}),
                           **look).grid(row=row, column=i, sticky="w")
    choices(0, "Record", scope, SCOPES, "scope")
    choices(1, "Shape", layout, LAYOUTS, "layout")
    tk.Checkbutton(box, text="Count ranked matches only", variable=ranked,
                   command=lambda: apply(ranked_only=ranked.get()), **look).grid(row=2, column=1, columnspan=3, sticky="w")
    how = tk.Label(win, bg=BG, fg=FG, font=font, justify="left", anchor="w", wraplength=460)
    how.pack(fill="x", padx=20, pady=(4, 6))
    path = tk.Entry(win, font=font, bg=CARD, fg=FG, readonlybackground=CARD, relief="flat")
    path.insert(0, page_path())
    path.config(state="readonly")
    path.pack(fill="x", padx=20, ipady=5)
    row = tk.Frame(win, bg=BG)
    row.pack(fill="x", padx=20, pady=(12, 18))

    def b(label, cmd, primary=False):
        w = tk.Button(row, text=label, command=cmd, font=font, relief="flat", padx=12, pady=7, cursor="hand2",
                      bg=BLUE if primary else CARD, fg="#ffffff", activebackground="#3a72d6",
                      activeforeground="#ffffff", disabledforeground=MUTED)
        w.pack(side="left", padx=(0, 8))
        return w

    def copy() -> None:
        root.clipboard_clear()
        root.clipboard_append(page_path())
        copy_btn.config(text="Copied")
        win.after(1500, lambda: copy_btn.winfo_exists() and copy_btn.config(text="Copy path"))

    switch = b("Turn on", lambda: apply(on=not load_settings()["on"]), True)
    copy_btn = b("Copy path", copy)
    preview = b("Preview", lambda: open_file(page_path()))
    b("Reset record", lambda: apply(since_ms=int(time.time() * 1000)))

    def show() -> None:
        now = load_settings()
        w, h = SIZES[now["layout"]]
        state.config(text="The overlay is on." if now["on"] else "The overlay is off.", fg=GREEN if now["on"] else MUTED)
        switch.config(text="Turn off" if now["on"] else "Turn on", bg=CARD if now["on"] else BLUE)
        preview.config(state="normal" if now["on"] else "disabled")
        how.config(text=HOW_TO.format(w=w, h=h))
    show()
