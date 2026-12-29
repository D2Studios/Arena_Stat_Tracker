"""Export: your matches and games as spreadsheet files, and a summary to paste into an AI chatbot.

Everything is made on this PC. Opponents' names are left out unless asked for, and the summary never
has any player names.
"""

from __future__ import annotations

import csv
import datetime as dt
import html
import io
import json
import sqlite3
from typing import Callable, Iterable, Optional

from .stats import _deck_label, _g1_hashes, _version_cards

E = html.escape
OPPONENT = "Opponent name"
MATCH_COLS = ["Date", "Time", "Queue", "Game type", "Ranked", "Rank", "My deck", "Deck version", "Opponent deck", "Game 1",
              "Games won", "Games lost", "Result", "Damage done", "Damage taken", OPPONENT]
GAME_COLS = ["Date", "Time", "Queue", "My deck", "Opponent deck", "Game", "Result", "Play or draw", "Mulligans", "Lands in kept hand",
             "Turns", "Damage done", "Damage taken", OPPONENT]
FIRST = {1: "play", 0: "draw"}


def _when(ms: Optional[int]) -> list[str]:
    if not ms:
        return ["", ""]
    t = dt.datetime.fromtimestamp(ms / 1000)
    return [t.strftime("%Y-%m-%d"), t.strftime("%H:%M")]


def tables(conn: sqlite3.Connection, rows: list[dict], decks: list[dict]) -> dict:
    """{"matches": ..., "games": ...}, each {"cols", "rows"}, oldest first. ``decks``: stats.deck_stats()."""
    version = {(d["deck"], v["deck_hash"]): v["version"] for d in decks for v in d["versions"]}
    g1 = _g1_hashes(conn)
    rows = sorted(rows, key=lambda r: r["started_ms"] or 0)
    by = {r["match_id"]: r for r in rows}
    matches = [_when(r["started_ms"]) + [
        r["queue"], r["type"], "yes" if r["ranked"] else "no", r["rank"] or "", _deck_label(r),
        version.get((_deck_label(r), g1.get(r["match_id"]) or r["deck_hash"] or "?"), ""), r["opp_deck"] or "", FIRST.get(r["on_play_g1"], ""),
        r["game_wins"] or 0, r["game_losses"] or 0, r["result"], r["damage_done"], r["damage_taken"], r["opponent"] or ""] for r in rows]
    games = []
    for g in conn.execute("SELECT * FROM games ORDER BY started_ms, match_id, game_number"):
        m = by.get(g["match_id"])
        if m:
            games.append(_when(g["started_ms"]) + [
                m["queue"], _deck_label(m), m["opp_deck"] or "", g["game_number"], g["result"], FIRST.get(g["on_play"], ""), g["mulligans"],
                g["kept_lands"] if (g["kept_lands"] or 0) >= 0 else None, g["turns"], g["damage_done"], g["damage_taken"], g["opponent"] or ""])
    clean = lambda t: [["" if x is None else x for x in r] for r in t]  # noqa: E731
    return {"matches": {"cols": MATCH_COLS, "rows": clean(matches)}, "games": {"cols": GAME_COLS, "rows": clean(games)}}


def _cell(x):
    """Text a spreadsheet would run as a formula (a deck called "=1+1") gets a leading quote."""
    return "'" + x if isinstance(x, str) and x[:1] in ("=", "+", "-", "@", "\t", "\r") else x


def to_csv(table: dict, names: bool = False) -> str:
    out = io.StringIO()
    w = csv.writer(out)
    keep = [i for i, c in enumerate(table["cols"]) if names or c != OPPONENT]
    for r in [table["cols"]] + table["rows"]:
        w.writerow([_cell(r[i]) for i in keep])
    return out.getvalue()


# ---------------- summary ----------------
MAX_DECKS = 5
MAX_MATCHUPS = 12


def _rec(d: dict) -> str:
    return f"{d['wins']}-{d['losses']}" + (f" ({100 * d['winrate']:.0f}%)" if d["matches"] else "")


def summary(conn: sqlite3.Connection, view: dict, name_of: Optional[Callable[[int], str]] = None) -> str:
    """Plain text about one game type's matches (a dashboard view), with no player names."""
    from .insights import _line, headline
    s = view["scopes"]["all"]
    if not s["record"]["matches"]:
        return ""
    out = ["These are my own Magic: The Gathering Arena results, exported from Arena Stat Tracker.",
           "Using only this data and what you know about Magic, tell me what looks worth changing in my decks or play. "
           "Say when there are too few matches to be sure, and don't treat small gaps as proof.", "",
           f"Game type: {view['label']}", f"Record: {_rec(s['record'])} over {s['record']['matches']} matches",
           f"On the play: {_rec(s['play'])}. On the draw: {_rec(s['draw'])}."]
    if s["rank"]:
        out.append(f"Rank: {s['rank']} (peak {s['peak']})")
    for d in view["decks"][:MAX_DECKS]:
        out += ["", f"Deck: {d['deck']}", f"Record: {_rec(d)}. On the play {_rec(d['on_play'])}, on the draw {_rec(d['on_draw'])}."]
        mus = [m for m in view["matchups"] if m["deck"] == d["deck"]][:MAX_MATCHUPS]
        if mus:
            out.append("Against: " + "; ".join(f"{m['opponent']} {m['wins']}-{m['losses']}" for m in mus))
        last = d["versions"][-1]
        cards = _version_cards(conn, last["deck_hash"], name_of) if last["deck_hash"] != "?" else {}
        if cards and not any(c.startswith("#") for c in cards):
            out.append(f"Latest list (version {last['version']}): " + ", ".join(f"{n} {c}" for c, n in sorted(cards.items(), key=lambda x: (-x[1], x[0]))))
    ins = view.get("insights")
    if ins and ins["checks"]:
        out += ["", headline(ins)] + ["- " + _line(c) for c in ins["clear"] + ins["near"]] + ["- " + x for x in ins["cards"]]
    return "\n".join(out) + "\n"


# ---------------- dashboard ----------------
CSS = """
.sumtext{width:100%;height:300px;background:#0d121b;color:#e6ebf2;border:1px solid #2d3a50;border-radius:8px;padding:12px;font:13px/1.5 ui-monospace,Consolas,monospace;resize:vertical}
.sumtext:focus-visible{outline:2px solid #7fb0ff}
"""

# Shared by the pages that copy text. Falls back to the old way where the browser blocks the new one.
COPY_JS = r"""
const copyText=async t=>{try{await navigator.clipboard.writeText(t);return true}catch(e){
const a=document.createElement('textarea');a.value=t;a.style.position='fixed';a.style.opacity=0;document.body.append(a);a.select();
let ok=false;try{ok=document.execCommand('copy')}catch(e){}a.remove();return ok}};
"""

JS = r"""
(()=>{
const box=document.getElementById('exdata');if(!box)return;const D=JSON.parse(box.textContent),$=id=>document.getElementById(id);
const cell=x=>{if(typeof x==='string'&&/^[=+\-@\t\r]/.test(x))x="'"+x;x=String(x);return /[",\r\n]/.test(x)?'"'+x.replace(/"/g,'""')+'"':x};
document.querySelectorAll('.excsv').forEach(b=>b.addEventListener('click',()=>{
  const t=D[b.dataset.t],keep=t.cols.map((c,i)=>i).filter(i=>$('exnames').checked||t.cols[i]!=='Opponent name');
  const csv='\ufeff'+[t.cols,...t.rows].map(r=>keep.map(i=>cell(r[i])).join(',')).join('\r\n')+'\r\n';
  const a=document.createElement('a'),u=URL.createObjectURL(new Blob([csv],{type:'text/csv;charset=utf-8'}));
  a.href=u;a.download='arena-'+b.dataset.t+'.csv';document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(u),60000);
  $('exstatus').textContent='Saved to your Downloads folder as '+a.download+'. It opens in Excel or Google Sheets.'}));
document.querySelectorAll('.sumcopy').forEach(b=>b.addEventListener('click',()=>copyText(b.closest('.card').querySelector('textarea').value)
  .then(ok=>{b.nextElementSibling.textContent=ok?'Copied.':'This browser would not copy it. Click in the text, then press Ctrl+A and Ctrl+C.'})));
})();
"""


def csv_card(data: dict) -> str:
    if not data["matches"]["rows"]:
        return ""
    js = json.dumps(data, separators=(",", ":")).replace("<", "\\u003c")
    n, g = len(data["matches"]["rows"]), len(data["games"]["rows"])
    return ('<div class="card"><h2>Spreadsheet</h2><div class="sub">Every match and game you have saved, whatever game type is picked above.</div>'
            f'<div class="cardform"><button class="cbtn main excsv" data-t="matches">Save {n:,} match{"" if n == 1 else "es"}</button>'
            f'<button class="cbtn excsv" data-t="games">Save {g:,} game{"" if g == 1 else "s"}</button>'
            '<label><input type="checkbox" id="exnames"> Include opponents\' names</label></div><div class="sub" id="exstatus" role="status"></div>'
            '<div class="muted">CSV files. A best of 3 is one row under matches and two or three under games.</div>'
            f'<script type="application/json" id="exdata">{js}</script></div>')


def summary_card(text: str) -> str:
    if not text:
        return '<div class="card muted">No finished matches yet. Play a match, then come back.</div>'
    return ('<div class="card"><h2>Summary for an AI chatbot</h2><div class="sub">Copy this and paste it into the chatbot you use, then ask your own question. '
            'The tracker doesn\'t send it anywhere.</div>'
            f'<textarea class="sumtext" readonly aria-label="Summary of your results">{E(text)}</textarea>'
            '<div class="cardform"><button class="cbtn main sumcopy">Copy summary</button><span class="sub" role="status"></span></div>'
            '<div class="muted">It has your records, deck lists and insights, and no player names. A chatbot can be wrong about cards, so check what it says.</div></div>')
