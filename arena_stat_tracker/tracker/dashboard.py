"""The stat tracker dashboard: one HTML page built from the game database.

``arena-dashboard`` writes ``<data dir>\\tracker\\dashboard.html`` and opens it in your browser.
The watcher rebuilds it after each game once it exists. An open page looks every 20 seconds if that
happened (``dashboard-stamp.js``) and reloads itself only then. Everything is in the one file: no
server, no web requests, no account, no Claude.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import html
import json
import os
import sqlite3
from typing import Optional

from . import FAN_NOTICE, cardstats, db, export, forecast, highlights, insights, replays, settings_page, statcard, versions, whatif
from .. import paths
from ..gametypes import is_standard
from ..guesser.guess import OFF_META, OFF_META_JACE
from .history import match_rows
from .stats import (MIN_LUCK_MATCHES, OFF_P, STYLE_LABELS, STYLES, _deck_label, _wl, current_session, damage_totals, deck_stats,
                    even_odds_p, luck_pct, matchup_stats, opponent_repeats, rank_history, rank_value, repeats_line,
                    style_overrides, style_summary, type_stats)

# The menu: groups in the order people use them, with the everyday pages first.
GROUPS = [("", [("overview", "Overview")]),
          ("Games", [("history", "Match history"), ("highlights", "Highlights"), ("rank", "Rank")]),
          ("Decks", [("decks", "My decks"), ("cards", "Card win rates"), ("whatif", "What-if"), ("meta", "Meta")]),
          ("Analysis", [("insights", "Insights"), ("luck", "Luck"), ("allstats", "All stats"), ("lab", "Lab vs real")]),
          ("Share", [("statcard", "Stat card"), ("export", "Export")])]
SECTIONS = [s for _, group in GROUPS for s in group]
PERIODS = [("all", "All time"), ("week", "This week"), ("ranked", "Ranked only")]


def lab_available() -> bool:
    """Lab vs real needs Matchup Lab (arena_stat_tracker.matchup), which isn't part of every install."""
    import importlib.util
    try:
        return importlib.util.find_spec("arena_stat_tracker.matchup") is not None
    except (ImportError, ValueError):
        return False


def sections() -> list[tuple[str, str]]:
    """The sections this install shows."""
    hidden = set()
    if not lab_available():
        hidden.add("lab")
    return [s for s in SECTIONS if s[0] not in hidden]


def dashboard_path() -> str:
    return os.path.join(os.path.dirname(db.db_path()), "dashboard.html")


# ---------------- data ----------------
def _pct(x: Optional[float]) -> str:
    return f"{100 * x:.0f}%" if x is not None else "-"


_LUCK = "Chance by luck = how often luck alone gives a result at least this far off. Under 5% is unusual."
_RATE = ("% chance = how often 50/50 matches would end up at least this far from even by luck alone "
         "(shown from 10 matches, highlighted under 5%).")
_MANY = "With this many stats, about 1 in 20 falls under 5% by luck, so one low number isn't proof."


def _luck_tag(d: dict) -> str:
    """'30% chance' after a win rate with enough matches; highlighted when it's under 5%."""
    p = even_odds_p(d["wins"], d["losses"])
    if p is None or d["wins"] == d["losses"] or d["wins"] + d["losses"] < MIN_LUCK_MATCHES:
        return ""
    return f' <span class="{"tag" if p < OFF_P else "muted"}">{luck_pct(p)} chance</span>'


def _rec(d: dict) -> str:
    return f"{d['wins']}-{d['losses']}" if d["matches"] else "-"


def _rec_pct(d: dict) -> str:
    return f"{_rec(d)} ({_pct(d['winrate'])})" if d["matches"] else "-"


def _day(d: Optional[dt.date]) -> str:
    return d.strftime("%b %d").replace(" 0", " ") if d else "?"


def _when(ms: Optional[int]) -> str:
    if not ms:
        return "?"
    t = dt.datetime.fromtimestamp(ms / 1000)
    return t.strftime("%b %d, %I:%M %p").replace(" 0", " ")


def _short_rank(r: str) -> str:
    return (r or "").replace("Platinum", "Plat")


def _shuffle_recs(conn: sqlite3.Connection, keys: Optional[set] = None) -> list:
    from ..shuffle.collect import GameRecord
    out = []
    for mid, gn, js in conn.execute("SELECT match_id, game_number, shuffle_json FROM games "
                                    "WHERE shuffle_json IS NOT NULL ORDER BY started_ms"):
        if keys is None or mid in keys:
            out.append(GameRecord.from_dict(json.loads(js)))
    return out


def _acc_games(conn: sqlite3.Connection) -> list:
    from ..accuracy.collect import AccuracyGame
    return [AccuracyGame.from_dict(json.loads(js)) for (js,) in
            conn.execute("SELECT accuracy_json FROM games WHERE accuracy_json IS NOT NULL ORDER BY started_ms")]


def _luck(conn: sqlite3.Connection, match_ids: set) -> dict:
    try:
        from ..shuffle.analyze import tally
        return tally(_shuffle_recs(conn, match_ids))
    except Exception:
        return {}


def _luck_word(t: dict) -> tuple[str, str]:
    """'Normal' / 'Unlucky' / 'Lucky' from the screw and flood tallies (p < 0.05 counts)."""
    if not t or not t.get("games"):
        return "No data", "Play a few games first"
    screw, flood = t.get("screw") or {}, t.get("flood") or {}
    s = f"{screw.get('count', 0)} screw games, {screw.get('expected', 0):.0f} expected from a fair shuffle"
    for k in (screw, flood):
        if k.get("p") is not None and k["p"] < 0.05 and k.get("count", 0) > k.get("expected", 0):
            return "Unlucky", s
    return "Normal", s


_ODD_NAMES = {"screw": "Too few lands (mana screw)", "flood": "Too many lands (flood)", "odd": "Odd draws"}


def odd_results(recs: list) -> list[str]:
    """Only the land-luck results that look unusual, as plain sentences ([] when all is normal).

    Flood / screw / odd-draw counts: chance under 0.05 (at least 2 games judged). The full
    shuffle checks (opening hands, every draw, ...): chance under 0.01 with enough data."""
    out: list[str] = []
    if not recs:
        return out
    try:
        from ..shuffle.analyze import analyze, tally
        t = tally(recs)
        for key, name in _ODD_NAMES.items():
            k = t.get(key) or {}
            if k.get("judged", 0) >= 2 and k.get("p") is not None and k["p"] < 0.05:
                more = "more" if k["count"] > k["expected"] else "fewer"
                out.append(f"{name}: {k['count']} of {k['judged']} games, {more} than the "
                           f"{k['expected']:.1f} a fair shuffle gives ({luck_pct(k['p'])} by luck)")
        for c in analyze(recs).overall:
            if c.enough and c.p < 0.01:
                unit = f" {c.unit}" if c.unit else ""
                out.append(f"{c.title}: {c.observed:.0f}{unit} vs {c.expected:.1f} expected "
                           f"from a fair shuffle ({luck_pct(c.p)} by luck)")
    except Exception:
        pass
    return out


def _scope(conn: sqlite3.Connection, label: str, since: Optional[dt.date], ranked: bool,
           game_type: Optional[str] = None) -> dict:
    rows = [r for r in match_rows(conn, since=since, ranked_only=ranked, game_type=game_type) if r["result"] in ("win", "loss")]
    life = _wl(rows)
    play = _wl([r for r in rows if r["on_play_g1"] == 1])
    draw = _wl([r for r in rows if r["on_play_g1"] == 0])
    ranked_rows = sorted((r for r in rows if r["ranked"] and r["rank"]), key=lambda r: r["started_ms"] or 0)
    peak = max(ranked_rows, key=lambda r: rank_value(r["rank"]) or -1, default=None)
    first = ranked_rows[0]["rank"] if ranked_rows else ""
    luck = _luck(conn, {r["match_id"] for r in rows})
    sess = current_session(rows)
    sess_ids = {r["match_id"] for r in sess}
    all_recs = _shuffle_recs(conn, {r["match_id"] for r in rows})
    odd = odd_results(all_recs)
    sess_odd = odd_results([r for r in all_recs if r.match_id in sess_ids])
    decks = {}
    for r in rows:
        decks.setdefault(_deck_label(r), []).append(r)
    deck_rows = sorted(({"deck": k, **_wl(v), "on_play": _wl([r for r in v if r["on_play_g1"] == 1]),
                         "on_draw": _wl([r for r in v if r["on_play_g1"] == 0]),
                         "last": max(r["started_ms"] or 0 for r in v)} for k, v in decks.items()),
                       key=lambda d: (-d["matches"], d["deck"]))
    top = deck_rows[0]["deck"] if deck_rows else ""
    mu: dict = {}
    for r in rows:
        if _deck_label(r) == top:
            mu.setdefault(r["opp_deck"] or "", []).append(r)
    unclear = sum(r["format"] == "Standard" for r in mu.pop("", []))
    mu_rows = sorted(({"opp": k, **_wl(v)} for k, v in mu.items()), key=lambda d: (-d["matches"], d["opp"]))
    return {"label": label, "damage": damage_totals(rows), "record": life, "play": play, "draw": draw,
            "rank": ranked_rows[-1]["rank"] if ranked_rows else "", "first_rank": first,
            "peak": peak["rank"] if peak else "", "luck": luck, "decks": deck_rows, "top_deck": top,
            "session": _wl(sess), "session_start": sess[0]["started_ms"] if sess else 0,
            "session_play": _wl([r for r in sess if r["on_play_g1"] == 1]),
            "session_draw": _wl([r for r in sess if r["on_play_g1"] == 0]),
            "odd": odd, "session_odd": sess_odd,
            "matchups": mu_rows, "unclear": unclear,
            "recent": sorted(rows, key=lambda r: -(r["started_ms"] or 0))[:8],
            "last_ms": max((r["started_ms"] or 0 for r in rows), default=0)}


def _view(conn: sqlite3.Connection, label: str, game_type: Optional[str], acc: list, today: dt.date,
          week: dt.date, card_info) -> dict:
    """Everything the page shows that can be split by game type, for one type (None = all of them)."""
    gt = game_type
    data: dict = {"label": label, "scopes": {
        "all": _scope(conn, "All time", None, False, gt),
        "week": _scope(conn, "This week", week, False, gt),
        "ranked": _scope(conn, "Ranked only", None, True, gt)}}
    name_of = lambda g: card_info(g)[0]  # noqa: E731
    ov = style_overrides()

    def part(since: Optional[dt.date], ranked: bool) -> dict:
        """What the time buttons change, for one of them."""
        rows = match_rows(conn, since=since, ranked_only=ranked, game_type=gt)
        sess = current_session(rows)
        recs = _shuffle_recs(conn, {r["match_id"] for r in rows})
        cards = cardstats.card_stats(recs, card_info)
        whole = gt is None and since is None and not ranked
        return {"history": rows, "repeats": opponent_repeats(rows),
                "history_stats": {"all": style_summary(rows, ov), "session": style_summary(sess, ov),
                                  "session_start": sess[0]["started_ms"] if sess else 0},
                "decks": deck_stats(conn, ranked_only=ranked, name_of=name_of, game_type=gt, since=since),
                "matchups": matchup_stats(conn, ranked_only=ranked, game_type=gt, since=since),
                "cards": cards, "insights": insights.insights(rows, recs, cards, ov),
                "all": _all_stats(conn, acc, today, None if whole else {r["match_id"] for r in rows}),
                # The meta list is Standard's, so other formats are left out of it.
                "meta": meta_view(conn, game_type=gt or "standard", since=since, ranked_only=ranked)}
    data["parts"] = {"all": part(None, False), "week": part(week, False), "ranked": part(None, True)}
    data.update(data["parts"]["all"])
    for r in data["history"] + [r for s in data["scopes"].values() for r in s["recent"]]:
        r["opp_in_a_row"] = data["repeats"]["position"].get(r["match_id"], 0)
    data["versions"] = versions.deck_versions(conn, name_of, gt)
    data["summary"] = export.summary(conn, data, name_of)
    data["standard"] = gt is None or any(r["format"] == "Standard" for r in data["history"])
    return data


def build_data(conn: sqlite3.Connection, today: Optional[dt.date] = None, my_rank: Optional[dict] = None,
               card_info=None) -> dict:
    """The page's data (``my_rank``: forecast.read_rank()): ``views["all"]`` (also at the top level) plus one view per game type played."""
    today = today or dt.date.today()
    week = today - dt.timedelta(days=today.weekday())
    acc = _acc_games(conn)
    card_info = card_info or cardstats.card_info()
    every = _view(conn, "All game types", None, acc, today, week, card_info)
    data = {**every, "built": dt.datetime.now(), "types": type_stats(every["history"])}
    data["views"] = {"all": every}
    if len(data["types"]) > 1:
        for t in data["types"]:
            data["views"][t["key"]] = _view(conn, t["type"], t["type"], acc, today, week, card_info)
    data["whatif"] = whatif.deck_data(conn, every["history"])
    data["export"] = export.tables(conn, every["history"], every["decks"])
    data["rank"] = rank_history(conn)
    data["forecast"] = forecast.forecast(conn, my_rank)
    data["statcard"] = statcard.card_data(data["views"], _shuffle_recs(conn), today)
    standard = [a for a in acc if is_standard(a.event_id)]
    data["lab"] = _lab(standard, [d["deck"] for d in data["decks"][:6]])
    return data


def meta_view(conn: sqlite3.Connection, meta_path: Optional[str] = None,
              game_type: Optional[str] = "standard", since: Optional[dt.date] = None, ranked_only: bool = False) -> dict:
    """The Standard meta from the deck guesser's MTGGoldfish cache, next to your own games:
    how often you met each deck and your record against it. No Untapped data."""
    try:
        from ..guesser.meta import load_meta
        meta = load_meta(meta_path, include_custom=False)
    except Exception:
        return {"decks": [], "source": "", "age_days": None, "faced_total": 0, "off_meta": None}
    rows = [r for r in match_rows(conn, since=since, ranked_only=ranked_only, game_type=game_type) if r["result"] in ("win", "loss")]
    called = [r for r in rows if r["opp_deck"]]
    faced: dict[str, list[dict]] = {}
    for r in called:
        faced.setdefault(r["opp_deck"].lower(), []).append(r)
    decks = []
    for i, a in enumerate(sorted(meta.archetypes, key=lambda a: -a.meta_share), 1):
        mine = faced.pop(a.name.lower(), [])
        decks.append({"rank": i, "name": a.name, "colors": a.colors, "share": a.meta_share,
                      "faced": len(mine), "faced_share": len(mine) / len(called) if called else None,
                      "record": _wl(mine), "key_cards": a.key_cards[:4]})
    jace = faced.pop(OFF_META_JACE.lower(), [])
    off = faced.pop(OFF_META.lower(), []) + jace
    return {"decks": decks, "source": meta.source or "MTGGoldfish", "age_days": meta.age_days,
            "faced_total": len(called), "off_meta": {"faced": len(off), "record": _wl(off), "jace": len(jace), "jace_record": _wl(jace)},
            "others": sorted(({"name": k, "faced": len(v), "record": _wl(v)} for k, v in faced.items()),
                             key=lambda d: -d["faced"])}


def _all_stats(conn: sqlite3.Connection, acc: list, today: dt.date, match_ids: Optional[set] = None) -> dict:
    """Every stat the other tools collect, for the Luck and All stats sections (shuffle checks, streaks,
    play/draw, mulligans, opening hands, time of day)."""
    out: dict = {}
    recs = _shuffle_recs(conn, match_ids)
    if match_ids is not None:
        from ..shuffle.collect import add_streaks
        add_streaks(recs)               # win streaks within this game type only
        acc = [a for a in acc if a.match_id in match_ids]
    try:
        from ..recap.build import Period, recap
        out["recap"] = recap(recs, Period(dt.date(2000, 1, 1), today, "all"), acc, lifetime=recs)
    except Exception:
        out["recap"] = {}
    try:
        from ..shuffle.analyze import analyze
        a = analyze(recs)
        out["checks"] = [c.to_dict() for c in a.overall]
        out["after_streak"] = a.win_rates
        out["play_draw"] = a.play_draw
        out["games"] = a.games
    except Exception:
        out.update(checks=[], after_streak=[], play_draw=[], games=0)
    return out


def _lab(acc: list, decks: list[str]) -> list[dict]:
    try:
        from ..matchup.grid import load_history
        from ..recap.simvsreal import compare
        hist = load_history()
    except Exception:
        return []
    out = []
    for d in decks:
        try:
            c = compare(d, acc, history=hist)
        except Exception:
            continue
        if c["sim_opponents"]:
            out.append(c)
    return out


# ---------------- HTML ----------------
E = html.escape

CSS = """
*{box-sizing:border-box}body{margin:0;background:#0d121b;color:#e6ebf2;font:14px/1.45 Inter,"Segoe UI",system-ui,sans-serif}
a{color:#7fb0ff}a:hover{color:#a9c9ff}
.wrap{min-height:100vh;display:flex}
nav{flex:0 0 216px;position:sticky;top:0;align-self:flex-start;height:100vh;overflow-y:auto;padding:18px 14px;display:flex;flex-direction:column;gap:1px;border-right:1px solid #1e2736}
.brand{font-size:18px;font-weight:700;color:#fff;padding:0 14px 10px}
.navh{font-size:11px;letter-spacing:.08em;text-transform:uppercase;color:#8d98aa;padding:12px 14px 3px}
nav button{all:unset;cursor:pointer;display:block;padding:6px 14px;border-radius:8px;color:#aab4c3}
nav button:hover{color:#fff}
nav button[aria-current=true]{background:#1d2a3f;color:#fff;font-weight:600}
nav button:focus-visible,.pill:focus-visible{outline:2px solid #7fb0ff}
.foot{margin-top:auto;padding-top:14px;border-top:1px solid #1e2736;font-size:12px;color:#8d98aa}
main{flex:1 1 0;min-width:0;min-height:100vh;padding:0 32px 24px;display:flex;flex-direction:column;gap:22px;max-width:1180px}
h1{margin:0;font-size:28px;color:#fff}h2{margin:0;font-size:16px;font-weight:600;color:#fff}
.sub{font-size:14px;color:#aab4c3}.muted{font-size:13px;color:#aab4c3}
.head{display:flex;flex-wrap:wrap;justify-content:space-between;align-items:flex-end;gap:12px}
.pills{display:flex;gap:8px;flex-wrap:wrap}
.filters{position:sticky;top:0;z-index:5;background:#0d121b;margin:0 -32px;padding:16px 32px 12px;border-bottom:1px solid #1e2736;display:flex;flex-wrap:wrap;gap:8px 24px;justify-content:space-between;align-items:center}
main:has(>.filters[hidden]){padding-top:24px}
.filters.off{display:none}main:has(>.filters.off){padding-top:24px}
.filters button:disabled{opacity:.4;cursor:default}
#fnote{flex-basis:100%}#fnote:empty{display:none}
.link{all:unset;cursor:pointer;color:#7fb0ff}.link:hover{color:#a9c9ff}.link:focus-visible{outline:2px solid #7fb0ff}
.pager{display:flex;gap:12px;align-items:center;flex-wrap:wrap}.pager .btn,.morebtn{font:inherit;cursor:pointer}.pager .btn:disabled{opacity:.4;cursor:default}
#matchfind{background:#0d121b;color:#e6ebf2;border:1px solid #2d3a50;border-radius:8px;padding:9px 12px;font:inherit;max-width:380px}#matchfind:focus-visible{outline:2px solid #7fb0ff}
.morebtn{align-self:flex-start}
.why{display:grid;grid-template-columns:repeat(auto-fit,minmax(230px,1fr));gap:14px 24px}.why h3{margin:0 0 4px;font-size:14px;color:#fff}
.steps{margin:0;padding-left:20px;display:flex;flex-direction:column;gap:6px}
.pill{background:transparent;color:#aab4c3;border:1px solid #2d3a50;border-radius:8px;padding:7px 12px;font:inherit;cursor:pointer}
.pill[aria-pressed=true]{background:#1d2a3f;color:#e6ebf2}
.gtb{background:transparent;color:#aab4c3;border:1px solid #2d3a50;border-radius:8px;padding:7px 12px;font:inherit;cursor:pointer}
.gtb[aria-pressed=true]{background:#4c8dff;border-color:#4c8dff;color:#0d121b;font-weight:600}
.gtb:focus-visible{outline:2px solid #7fb0ff}
.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:14px}
.kpi,.card{background:#151c28;border:1px solid #263041;border-radius:12px}
.kpi{padding:18px 20px;display:flex;flex-direction:column;gap:6px}
.kl{font-size:12px;letter-spacing:.06em;text-transform:uppercase;color:#8d98aa}
.kb{font-size:30px;font-weight:700;color:#fff}.blue{color:#7fb0ff}.green{color:#5fd39a}.red{color:#ff8a7a}
.row{display:flex;flex-wrap:wrap;gap:14px}
.card{padding:20px;display:flex;flex-direction:column;gap:14px;min-width:0}
.big{flex:2 1 520px}.small{flex:1 1 300px}
.scroll{overflow-x:auto}
.matches td:nth-child(3),.matches td:nth-child(4){white-space:normal;overflow-wrap:anywhere;min-width:96px}
.matches th,.matches td{padding-left:8px;padding-right:8px}
.small tbody th{white-space:normal}.small th,.small td{padding-left:8px;padding-right:8px}
main>section,.scope,.gt,.carddeck{display:flex;flex-direction:column;gap:18px}
table{width:100%;border-collapse:separate;border-spacing:0}
th,td{text-align:left;padding:9px 12px;border-bottom:1px solid #263041;white-space:nowrap}
thead th{color:#8d98aa;font-weight:500}tbody th{font-weight:600}
tbody tr:last-child>*{border-bottom:none}
.tag{display:inline-block;padding:1px 7px;border-radius:6px;background:#1d2a3f;color:#7fb0ff;font-size:12px;white-space:nowrap}
.bars{display:flex;align-items:flex-end;gap:12px;height:200px}
.bar{flex:1;display:flex;flex-direction:column;align-items:center;gap:6px;min-width:0}
.bar i{display:block;width:100%;max-width:56px;background:#4c8dff;border-radius:6px 6px 0 0}
.bar b{font-size:12px;color:#cfd7e3}.bar span{font-size:12px;color:#aab4c3}
.hls{display:grid;grid-template-columns:repeat(auto-fill,minmax(320px,1fr));gap:14px}
.hl{gap:10px}.hl h2{font-size:19px}.hl .muted{overflow-wrap:anywhere}.hl ul{margin:0;padding:0;list-style:none;display:flex;flex-direction:column;gap:6px}
.hl .go{margin-top:auto;padding-top:6px;display:flex;gap:10px}
.btn{border:1px solid #2d3a50;border-radius:8px;padding:8px 14px;color:#e6ebf2;text-decoration:none;background:#1d2a3f}.btn:hover{color:#fff}
.btn.main{background:#4c8dff;border-color:#4c8dff;color:#0d121b;font-weight:600}.btn:focus-visible{outline:2px solid #7fb0ff;outline-offset:2px}
@media (max-width:820px){.wrap{display:block}nav{position:static;height:auto;flex-direction:row;flex-wrap:wrap;align-items:center;border-right:0;border-bottom:1px solid #1e2736}
.brand{flex-basis:100%}.navh{padding:0 0 0 12px}main{padding:0 16px 24px}.filters{margin:0 -16px;padding:12px 16px}}
[hidden]{display:none!important}
"""

JS = """
const show=(id)=>{if(!document.getElementById(id))id='overview';document.querySelectorAll('main>section').forEach(s=>s.hidden=s.id!==id);
document.querySelectorAll('nav button').forEach(b=>b.setAttribute('aria-current',b.dataset.s===id));
// The buttons stay in place on every page; the ones that can't change this page are greyed out.
const sec=document.getElementById(id),T=!sec.querySelector('.gt'),P=!sec.querySelector('.scope');
document.querySelectorAll('.gtb').forEach(b=>b.disabled=T);document.querySelectorAll('.pill').forEach(b=>b.disabled=P);
document.querySelector('.filters').classList.toggle('off',id==='settings'||id==='stream');
document.getElementById('fnote').textContent=T&&P?"These buttons don't change this page.":P?"The time buttons don't change this page.":'';};
const now={gt:'all',scope:'all'};let page=+sessionStorage.getItem('page')||0;
// The match list is one table, filtered here and shown a page at a time.
const PER=25,list=document.getElementById('matchlist'),find=document.getElementById('matchfind');
const matches=()=>{if(!list)return;const rows=[...list.querySelectorAll('tbody tr')];
const words=find.value.toLowerCase().split(' ').filter(Boolean),has=r=>{r.t=r.t||r.textContent.toLowerCase();return words.every(w=>/^[0-9]+$/.test(w)?r.t.split(/[^0-9:]+/).includes(w):r.t.includes(w))};      // "dec 29" is the day, not 9:29 AM
const hit=rows.filter(r=>(now.gt==='all'||r.dataset.type===now.gt)&&(now.scope==='all'||r.dataset[now.scope]==='1')&&has(r));
list.querySelector('.none').textContent=words.length?'No match has that. Try part of a deck name, or pick All time or another game type above.':'No matches of this kind yet. Pick All time or another game type above.';
const last=Math.max(0,Math.ceil(hit.length/PER)-1);page=Math.max(0,Math.min(page,last));
const on=new Set(hit.slice(page*PER,page*PER+PER));rows.forEach(r=>r.hidden=!on.has(r));
list.querySelector('h2').textContent=hit.length===1?'1 match':hit.length.toLocaleString()+' matches';
list.querySelector('.matches').hidden=!hit.length;list.querySelector('.none').hidden=!!hit.length;
const pg=list.querySelector('.pager');pg.hidden=!last;pg.querySelector('span').textContent=(page*PER+1)+' to '+Math.min(hit.length,(page+1)*PER)+' of '+hit.length;
pg.querySelector('.newer').disabled=!page;pg.querySelector('.older').disabled=page===last;};
const turn=(by)=>{page+=by;matches();sessionStorage.setItem('page',page);list.scrollIntoView();};
if(list){find.value=sessionStorage.getItem('find')||'';find.addEventListener('input',()=>{page=0;sessionStorage.setItem('page',0);sessionStorage.setItem('find',find.value);matches()});
list.querySelector('.newer').addEventListener('click',()=>turn(-1));list.querySelector('.older').addEventListener('click',()=>turn(1));}
const gtype=(id)=>{if(![...document.querySelectorAll('.gtb')].some(b=>b.dataset.gt===id))id='all';
document.querySelectorAll('.gt').forEach(s=>s.hidden=s.dataset.gt!==id);
document.querySelectorAll('.gtb').forEach(b=>b.setAttribute('aria-pressed',b.dataset.gt===id));now.gt=id;matches();};
const scope=(id)=>{if(!document.querySelector(`.pill[data-scope="${id}"]`))id='all';document.querySelectorAll('.scope').forEach(s=>s.hidden=s.dataset.scope!==id);
document.querySelectorAll('.pill').forEach(b=>b.setAttribute('aria-pressed',b.dataset.scope===id));now.scope=id;matches();};
// Long tables show their first rows, with a button for the rest.
document.querySelectorAll('.more').forEach((m,i)=>{const n=+m.dataset.n,rows=[...m.querySelectorAll('tbody tr')];if(rows.length<=n)return;
const b=document.createElement('button'),key='more:'+m.dataset.key;b.className='btn morebtn';
const set=(open)=>{rows.forEach((r,j)=>r.hidden=!open&&j>=n);b.textContent=open?'Show fewer':'Show all '+rows.length;b.setAttribute('aria-expanded',open)};
b.addEventListener('click',()=>{const open=b.getAttribute('aria-expanded')!=='true';set(open);sessionStorage.setItem(key,open?1:'')});
m.after(b);set(!!sessionStorage.getItem(key));});
// The welcome shows once ever: this tab keeps it through the page's own reloads until Got it or another page is picked.
const welcome=document.querySelector('.welcome'),bye=()=>{welcome.hidden=true;sessionStorage.removeItem('welcome')};
try{if('known' in document.documentElement.dataset)localStorage.setItem('welcomed','1');if(!localStorage.getItem('welcomed')){localStorage.setItem('welcomed','1');sessionStorage.setItem('welcome','1')}
welcome.hidden=!sessionStorage.getItem('welcome')}catch(e){}
welcome.querySelector('button').addEventListener('click',bye);
document.querySelectorAll('nav button').forEach(b=>b.addEventListener('click',()=>{if(b.dataset.s!=='overview')bye();show(b.dataset.s);
scrollTo(0,0);sessionStorage.setItem('s',b.dataset.s)}));
document.querySelectorAll('.pill').forEach(b=>b.addEventListener('click',()=>{page=0;scope(b.dataset.scope);
sessionStorage.setItem('page',0);sessionStorage.setItem('scope',b.dataset.scope)}));
document.querySelectorAll('.gtb').forEach(b=>b.addEventListener('click',()=>{page=0;gtype(b.dataset.gt);
sessionStorage.setItem('page',0);sessionStorage.setItem('gt',b.dataset.gt)}));
// Look for a newly written page (its stamp file) and load that one, but never while something is being typed or picked, on the Settings and Stream overlay pages or during a job.
setInterval(()=>{const a=document.activeElement;if(!window.appBusy&&document.getElementById('settings').hidden&&document.getElementById('stream').hidden&&!(a&&a.closest('input,select,textarea,.wi'))){
  const s=document.createElement('script');s.src='__STAMP__?'+Date.now();s.onerror=()=>s.remove();
  s.onload=()=>{s.remove();const got=window.pageStamp;
    // Once per stamp: if the app and its watcher wrote at the same time, the page may never match it.
    if(got!==document.documentElement.dataset.stamp&&sessionStorage.getItem('stamp')!==got){sessionStorage.setItem('stamp',got);location.reload()}};
  document.head.append(s)}},20000);
gtype(sessionStorage.getItem('gt')||'all');show(sessionStorage.getItem('s')||'overview');scope(sessionStorage.getItem('scope')||'all');
"""


def _more(key: str, n: int, table: str) -> str:
    """A long table that starts with its first ``n`` rows (``key`` keeps it open through reloads)."""
    return f'<div class="more" data-key="{E(key)}" data-n="{n}">{table}</div>'


def _table(head: list[str], rows: list[list[str]], row_header: bool = True, attrs: Optional[list[str]] = None) -> str:
    """Cells are HTML already escaped by the caller. ``attrs``: extra attributes per row."""
    th = "".join(f'<th scope="col">{h}</th>' for h in head)
    body = []
    for i, r in enumerate(rows):
        cells = [f'<th scope="row">{r[0]}</th>' if row_header else f"<td>{r[0]}</td>"]
        cells += [f"<td>{c}</td>" for c in r[1:]]
        body.append(f"<tr{' ' + attrs[i] if attrs else ''}>" + "".join(cells) + "</tr>")
    return f'<div class="scroll"><table><thead><tr>{th}</tr></thead><tbody>{"".join(body)}</tbody></table></div>'


def _result(r: str) -> str:
    return {"win": '<b class="green">WIN</b>', "loss": '<b class="red">LOSS</b>'}.get(r, E(r))


def _kpi(label: str, big: str, sub: str, cls: str = "") -> str:
    return f'<div class="kpi"><div class="kl">{label}</div><div class="kb {cls}">{big}</div><div class="sub">{sub}</div></div>'


MATCH_COLS = ["When", "Queue", "My deck", "Opponent deck", "Game 1", "Games", "Result", "Rank", "Replay"]


def _match_table(rows: list[dict], attrs: Optional[list[str]] = None) -> str:
    """Matches, newest first. The Games column (2-1...) only shows when there's a best-of-three,
    and the Replay column once a match in the table has one."""
    show = {"Games": any((r["best_of"] or 1) > 1 for r in rows), "Replay": any(r.get("replays") for r in rows)}
    keep = [i for i, c in enumerate(MATCH_COLS) if show.get(c, True)]
    return '<div class="matches">' + _table([MATCH_COLS[i] for i in keep],
                                            [[r[i] for i in keep] for r in _match_rows(rows)], row_header=False, attrs=attrs) + "</div>"


def _match_list(rows: list[dict], week: set) -> str:
    """Every match, once: the page's buttons filter it and show 25 at a time."""
    attrs = [f'data-type="{E(r["type_key"])}" data-week="{int(r["match_id"] in week)}" data-ranked="{int(bool(r["ranked"]))}"'
             for r in rows]
    return (f'<div class="card" id="matchlist"><h2>{len(rows)} matches</h2>'
            '<input type="search" id="matchfind" placeholder="Find a deck, opponent deck or date" aria-label="Find a match">'
            f'{_match_table(rows, attrs)}'
            '<div class="none muted" hidden></div>'
            '<div class="pager"><button class="btn newer">Newer</button><button class="btn older">Older</button><span class="muted"></span></div></div>')


def _replay_cell(r: dict) -> str:
    games = r.get("replays") or []
    one = len(games) == 1
    return " ".join(f'<a href="{E(replays.link(r["match_id"], n))}">{"Watch" if one else f"Game {n}"}</a>'
                    for n in games)


def _highlight_card(r: dict, game: int, h: dict) -> str:
    mid, opp = r["match_id"], r["opp_deck"]
    where = f", game {game}" if (r["best_of"] or 1) > 1 else ""
    tags = "".join(f'<li><span class="tag">{E(t["kind"])}</span> {E(t["text"])}</li>' for t in h["tags"])
    return (f'<div class="card hl"><h2>{E(h["title"])}</h2>'
            f'<div class="muted">{E(_when(r["started_ms"]))}{where}. {E(_deck_label(r))}{f" vs {E(opp)}" if opp else ""}</div>'
            f'<ul>{tags}</ul><div class="go"><a class="btn main" href="{E(highlights.video_link(mid, game, h))}">Save video</a>'
            f'<a class="btn" href="{E(highlights.link(mid, game, h))}">Watch</a></div></div>')


def _highlights(rows: list[dict], limit: int = 30) -> str:
    """The best games first, each with links to watch it and to save its best turns as a video."""
    found = sorted(((h["score"], r["started_ms"] or 0, r, n, h) for r in rows
                    for n, h in (r.get("highlights") or {}).items()), key=lambda x: (-x[0], -x[1]))
    if not found:
        return ""
    return '<div class="hls">' + "".join(_highlight_card(r, n, h) for _, _, r, n, h in found[:limit]) + "</div>"


def _opp_cell(r: dict) -> str:
    n = r.get("opp_in_a_row") or 0
    if not r["opp_deck"] and r.get("format", "Standard") != "Standard":
        return '<span class="muted">not named</span>'
    return E(r["opp_deck"] or "unclear") + (f' <span class="tag">{n} in a row</span>' if n > 1 else "")


def _repeats_card(d: dict) -> str:
    """Same opponent deck in back-to-back matches: how often, against chance, and each run."""
    cur = d["current"]
    now = f'<div>Right now: <b>{E(cur["opponent"])}</b>, {cur["length"]} in a row.</div>' if cur else ""
    runs = _table(["Opponent deck", "In a row", "From", "To", "Your W-L"],
                  [[E(r["opponent"]), str(r["length"]), E(_when(r["start_ms"])), E(_when(r["end_ms"])), _rec(r)]
                   for r in d["runs"][:10]]) if d["runs"] else ""
    more = f" Showing the latest 10 of {len(d['runs'])}." if len(d["runs"]) > 10 else ""
    longest = f" Longest run: {d['longest']} (luck gives one that long {luck_pct(d['longest_p'])} of the time)." if d["runs"] else ""
    return (f'<div class="card"><h2>Same opponent deck in a row</h2><div>{E(repeats_line(d))}{longest}</div>{now}{runs}'
            f'<div class="muted">Only matches where the cards they showed made their deck clear can count; an unclear '
            f'or off-meta deck ends a run. {_LUCK}{more}</div></div>')


def _match_rows(rows: list[dict]) -> list[list[str]]:
    return [[E(_when(r["started_ms"])), E(r["queue"]), E(_deck_label(r)), _opp_cell(r),
             {1: "Play", 0: "Draw"}.get(r["on_play_g1"], "?"),
             f"{r['game_wins']}-{r['game_losses']}" if (r["best_of"] or 1) > 1 else "",
             _result(r["result"]), E(_short_rank(r["rank"])), _replay_cell(r)] for r in rows]


def _rank_bars(days: list[dict]) -> str:
    if not days:
        return '<div class="muted">No ranked matches yet.</div>'
    vals = [rank_value(d["end"]) or 0 for d in days[-8:]]
    lo = min(vals) - 1
    hi = max(max(vals) - lo, 1)
    bars = "".join(f'<div class="bar"><b>{E(_short_rank(d["end"]))}</b><i style="height:{int(20 + 110 * (v - lo) / hi)}px"></i>'
                   f'<span>{_day(d["day"])}</span><span>{_rec(d)}</span></div>' for d, v in zip(days[-8:], vals))
    return f'<div class="bars">{bars}</div>'


def _forecast_card(f: dict) -> str:
    """How many more matches to Mythic: at your win rate, and at a few others."""
    first, *rest = forecast.lines(f)
    body = f"<div><b>{E(first)}</b></div>" + "".join(f"<div>{E(x)}</div>" for x in rest)
    if f.get("table"):
        ends = f["matches_left"] is not None
        rows = [("Yours: ", f["mine"])] if f.get("mine") else []
        rows += [("", r) for r in f["table"]]
        body += _table(["Win rate", "Matches to Mythic", "Lucky", "Unlucky"] + (["Chance this season"] if ends else []),
                       [[f"{who}{100 * r['winrate']:.0f}%", f"<b>{forecast.about(r['median'])}</b>",
                         forecast.about(r["low"]), forecast.about(r["high"])]
                        + ([forecast.chance(r["by_end"])] if ends else []) for who, r in rows])
        body += ('<div class="muted">Half of all climbs take fewer matches than the bold number and half take more. '
                 'Lucky and unlucky are the fastest and slowest 1 in 10. It assumes your win rate stays the same, but '
                 'opponents usually get tougher as you climb. A best-of-three counts as one match.</div>')
    return f'<div class="card"><h2>Forecast to Mythic</h2>{body}</div>'


def _types_card(types: list[dict]) -> str:
    """Your record per game type, side by side."""
    return ('<div class="card"><h2>By game type</h2>' + _table(
        ["Game type", "Matches", "W-L", "Win%", "On play", "On draw", "Last played"],
        [[E(t["type"]), str(t["matches"]), _rec(t), f"<b>{_pct(t['winrate'])}</b>", _rec(t["on_play"]),
          _rec(t["on_draw"]), _day(t["last"])] for t in types])
        + '<div class="muted">All time. A best-of-three counts as one match. Pick a game type at the top of the page '
          'to see only its stats.</div></div>')


def _damage_kpis(d: dict) -> str:
    """Total damage done and taken, with the average per game and how many games it covers."""
    if not d["games"]:
        return (_kpi("Total damage done", "-", "No games with damage recorded yet")
                + _kpi("Total damage taken", "-", "No games with damage recorded yet"))
    cover = f"{d['games']} games" if d["games"] == d["of"] else f"{d['games']} of {d['of']} games"
    return "".join(_kpi(f"Total damage {k}", f"{d[k]:,}", f"{d[k] / d['games']:.1f} a game over {cover}")
                   for k in ("done", "taken"))


def _overview(s: dict, rank: dict, types: str = "", new: str = "", climb: str = "") -> str:
    rec = s["record"]
    rank_sub = (f"Peak {E(s['peak'])}. Started at {E(s['first_rank'])}" if s["rank"] else "No ranked matches")
    if s["rank"] and climb:
        rank_sub += f". {E(climb)}"
    k = (_kpi("Record", _rec(rec), f"{_pct(rec['winrate'])} over {rec['matches']} matches")
         + _kpi("Rank", E(s["rank"] or "-"), rank_sub, "blue")
         + _kpi("Play vs draw", f"{_pct(s['play']['winrate'])} / {_pct(s['draw']['winrate'])}",
                f"{_rec(s['play'])} on the play, {_rec(s['draw'])} on the draw")
         + _kpi("This session", _rec(s["session"]),
                f"{_pct(s['session']['winrate'])} since {E(_when(s['session_start']))}" if s["session_start"]
                else "No games yet")
         + _damage_kpis(s["damage"]))
    odd = [("", x) for x in s["odd"]] + [("This session: ", x) for x in s["session_odd"] if x not in s["odd"]]
    odd_card = ('<div class="card odd"><h2>Odd results</h2><ul>'
                + "".join(f"<li>{E(a + b)}</li>" for a, b in odd)
                + '</ul><div class="muted">Results a fair shuffle rarely gives; the % is how often luck alone gives a gap this big. '
                + _MANY + ' Land luck shows only when '
                  'something looks unusual; the Luck page has the full numbers.</div></div>') if odd else ""
    decks = _table(["Deck", "Matches", "W-L", "Win%", "On play", "On draw", "Last played"],
                   [[E(d["deck"]), str(d["matches"]), _rec(d), f"<b>{_pct(d['winrate'])}</b>", _rec(d["on_play"]),
                     _rec(d["on_draw"]), _day(dt.date.fromtimestamp(d["last"] / 1000) if d["last"] else None)]
                    for d in s["decks"][:6]])
    recent = _match_table(s["recent"])
    mu = _table(["Opponent deck", "Matches", "W-L", "Win%"],
                [[E(m["opp"]), str(m["matches"]), _rec(m), f"<b>{_pct(m['winrate'])}</b>"] for m in s["matchups"][:6]])
    return (f'<div class="kpis">{k}</div>{new}{odd_card}{types}<div class="row"><div class="card big"><h2>Your decks</h2>{decks}</div>'
            f'<div class="card small"><h2>Rank by day</h2>{_rank_bars(rank["days"])}'
            f'<div class="muted">Rank at the end of each day, every ranked queue.</div></div></div>'
            f'<div class="row"><div class="card big"><h2>Recent matches</h2>{recent}</div>'
            f'<div class="card small"><h2>{E(s["top_deck"] or "Top deck")} vs</h2>{mu}'
            f'<div class="muted">Worked out from the cards they showed. {s["unclear"]} match(es) ended too early to call. Only Standard decks can be named.</div></div></div>')


def _num(x, nd: int = 1) -> str:
    return "-" if x is None else (f"{x:.{nd}f}" if isinstance(x, float) else str(x))


def _wlp(d: Optional[dict]) -> str:
    if not d or not d.get("games"):
        return "-"
    return f"{d['wins']}-{d['losses']} ({_pct(d.get('winrate'))})"


def _check_row(c: dict) -> list:
    """One Shuffle checks row. Mulligans have no fair-shuffle number (they depend on your
    keeps), and the card check compares a chi-square ("spread score") with its degrees of freedom,
    which is what a fair shuffle averages."""
    if c.get("key") == "mulligans":
        rate = c["observed"] / c["n"] if c.get("n") else None
        return [E(c["title"]), f"{c['n']} games", f"{_num(c['observed'], 0)} ({_pct(rate)})",
                "depends on your keeps", "-", "not a shuffle test"]
    # The odds are in the column before it, so "(less than 1 in 20 by chance)" would only make the table too wide.
    verdict = E(c["verdict"].split(" (")[0].replace("UNUSUAL", "very unusual").replace("normal for a fair shuffle", "normal"))
    if c.get("key") == "cards":
        return [E(c["title"]), f"{c['n']} draws", f"spread score {_num(c['observed'])}",
                f"about {_num(c['expected'], 0)}", luck_pct(c["p"] if c["n"] else None), verdict]
    return [E(c["title"]), str(c["n"]), _num(c["observed"]), _num(c["expected"]), luck_pct(c["p"] if c["n"] else None),
            verdict]


def _all_html(a: dict) -> str:
    r = a.get("recap") or {}
    cards = []
    mull = r.get("mulligans") or {}
    oh = r.get("opening_hands") or {}
    dr = r.get("draws") or {}
    st = r.get("streaks") or {}
    rk = r.get("rank") or {}
    tm = r.get("time") or {}
    basics = [["Record", _wlp(r.get("record"))], ["On the play", _wlp(r.get("on_play"))],
              ["On the draw", _wlp(r.get("on_draw"))],
              ["Games with a mulligan", f"{mull.get('games', 0)}: {_wlp(mull.get('record'))}"],
              ["Kept 7", _wlp(mull.get("kept_seven"))],
              ["Lands in opening 7 (average)", f"{_num(oh.get('avg_lands'), 2)} (fair shuffle {_num(oh.get('fair_avg'), 2)})"],
              ["Lands drawn after the opener", f"{_num(dr.get('lands'), 0)} of {dr.get('draws', 0)} (fair shuffle {_num(dr.get('fair_lands'), 0)})"],
              ["Stuck on lands (screw)", f"{(r.get('screw') or {}).get('count', 0)} games, {_wlp((r.get('screw') or {}).get('record'))}"],
              ["Flooded", f"{(r.get('flood') or {}).get('count', 0)} games"],
              ["Best win streak / worst loss streak", f"{st.get('best_win', 0)} / {st.get('worst_loss', 0)}"],
              ["Rank start / now / peak", f"{E(rk.get('start') or '-')} / {E(rk.get('end') or '-')} / {E(rk.get('peak') or '-')}"],
              ["Days played", str(tm.get("active_days", 0))]]
    cards.append('<div class="card"><h2>Your numbers</h2>' + _table(["Stat", "Value"], basics) + "</div>")
    kl = r.get("kept_lands") or {}
    if kl:
        cards.append('<div class="card"><h2>Win rate by lands in the hand you kept</h2>' + _table(
            ["Lands kept", "Record"], [[E(k), _wlp(v)] for k, v in sorted(kl.items(), key=lambda kv: int(kv[0]))]) + "</div>")
    pd = a.get("play_draw") or []
    if pd:
        cards.append('<div class="card"><h2>Play vs draw, in detail</h2>' + _table(
            ["", "Games", "Win%", "Mulligan rate", "Lands drawn (fair)"],
            [[E(x["label"]), str(x["games"]), _pct(x.get("rate")), _pct(x.get("mulligan_rate")),
              f"{_num(x.get('lands_drawn'), 0)} ({_num(x.get('lands_expected'), 0)})"] for x in pd]) + "</div>")
    bh = r.get("by_hour") or {}
    if bh:
        cards.append('<div class="card"><h2>Win rate by hour of day</h2>' + _table(
            ["Hour", "Record"], [[f"{int(h) % 12 or 12} {'AM' if int(h) < 12 else 'PM'}", _wlp(v)]
                                 for h, v in sorted(bh.items(), key=lambda kv: int(kv[0]))]) + "</div>")
    bd = r.get("by_day") or {}
    if bd:
        cards.append('<div class="card"><h2>Record by day</h2>' + _more("byday", 14, _table(
            ["Day", "Record"], [[E(d), _wlp(v)] for d, v in sorted(bd.items(), reverse=True)])) + "</div>")
    return "".join(cards)


def _luck_html(a: dict, tally: dict) -> str:
    """The Luck section: every fair-shuffle check in one table, and whether wins are followed by losses."""
    rows = [_check_row(c) for c in a.get("checks", [])]
    odd = tally.get("odd") or {}
    if odd.get("judged"):
        off = odd["p"] < OFF_P
        rows.append(["Games with an odd draw", str(odd["judged"]), _num(float(odd["count"])), _num(float(odd["expected"])),
                     luck_pct(odd["p"]), "a bit unusual" if off else "normal"])
    out = ""
    if rows:
        out += ('<div class="card"><h2>Is the shuffle fair?</h2>' + _table(
            ["Check", "Sample", "Yours", "Fair shuffle", "Chance by luck", "Verdict"], rows)
            + '<div class="muted">Stuck = fewer than 4 lands in your kept hand and first 4 draws. Flooded = 5 or more lands in your '
              'first 6 draws. An odd draw = a land count a fair shuffle gives only about 1 time in 20. ' + _LUCK + ' ' + _MANY + '</div></div>')
    ws = a.get("after_streak") or []
    if ws:
        out += ('<div class="card"><h2>Do losses follow a winning streak?</h2>' + _table(
            ["Going in", "Matches", "Win%", "All other matches", "Chance by luck"],
            [[E(x["bucket"]), str(x["matches"]), _pct(x.get("rate")), _pct(x.get("others_rate")),
              luck_pct(x.get("p") if x["matches"] else None)] for x in ws])
            + '<div class="muted">Tests whether Arena hands out losses after a run of wins. ' + _LUCK + '</div></div>')
    return out


EMPTY = {
    "overview": "",
    "history": "Every match you finish is listed here, newest first, with a Watch link to replay each game.",
    "highlights": "After each game the tracker looks for comebacks, close calls and huge turns, and puts them here to watch or save as a video.",
    "decks": "Each deck you play gets its record, its matchups and a history of the changes you make to it.",
    "cards": "After a few games with a deck, this shows how often you win when you draw each card.",
    "meta": "Once you play Standard matches, this shows how often you meet each top deck and how you do against it.",
    "insights": "This checks your matches for patterns, like play or draw, matchups and long sessions, and says which ones are more than luck.",
    "luck": "This compares the lands and cards you draw with what a fair shuffle gives the same deck.",
    "allstats": "Mulligans, opening hands, play and draw, and your record by hour and by day show up here as you play.",
    "rank": "Play a ranked match and your rank for each day shows up here, with about how many more matches you need to reach Mythic.",
}
NO_PART = {"week": "No matches this week yet. Pick All time above to see the rest.",
           "ranked": "No ranked matches here yet. Pick All time above to see the rest."}


def _empty(text: str) -> str:
    return f'<div class="card"><h2>Nothing here yet</h2><div class="sub">{E(text)}</div></div>'


def _welcome() -> str:
    """What the tracker does that others don't. The script shows it the first time the page is opened, then never again."""
    return ('<div class="card welcome" hidden><h2>Welcome to Arena Stat Tracker</h2><div class="why">'
            '<div><h3>Watch your games again</h3><div class="sub">Replay any saved game move by move, and use Save video to turn the best turns into a clip.</div></div>'
            '<div><h3>Honest luck checks</h3><div class="sub">See whether a win rate, a card or your land draws are really unusual, or just luck.</div></div>'
            '<div><h3>Your stats stay on your PC</h3><div class="sub">No account and no ads. Your games are only sent anywhere if you turn on sharing.</div></div></div>'
            '<div><button class="btn">Got it</button></div></div>')


# Without these a new user never gets any stats, so they stay until the first match.
SETUP = ('<div class="card"><h2>To get started</h2><ol class="steps"><li>In Arena, open Options (the gear), then Account, and tick '
         '<b>Detailed Logs (Plugin Support)</b>. Then restart Arena.</li><li>Keep Arena Stat Tracker running and play a match.</li>'
         '<li>Your stats show up here a little after it ends. Already played today? <span class="inweb">Press <b>Read past games</b> in the tracker window.</span>'
         '<button class="btn morebtn inapp" data-do="read_games">Read past games</button></li></ol>'
         '<div class="setrow inapp"><span class="sub">Have a backup from before?</span><button class="btn morebtn" data-do="restore_backup">Restore a backup</button></div></div>')


def render_html(data: dict) -> str:
    last = data["scopes"]["all"]["last_ms"]
    views = data["views"]
    pills = "".join(f'<button class="pill" data-scope="{k}" aria-pressed="false">{E(v["label"])}</button>'
                    for k, v in data["scopes"].items())

    played = len(data["history"])

    def by_type(body) -> str:
        """The section's body once per game type; the buttons at the top show one of them."""
        return "".join(f'<div class="gt" data-gt="{E(k)}"{"" if k == "all" else " hidden"}>{body(v)}</div>'
                       for k, v in views.items())

    def by_part(sid: str, body) -> str:
        """The body once per game type and per time button. ``body``: (part, view, time key) -> HTML."""
        if not played:
            return _empty(EMPTY[sid])
        return by_type(lambda v: "".join(
            f'<div class="scope" data-scope="{k}"{"" if k == "all" else " hidden"}>'
            + (body(v["parts"][k], v, k) if v["parts"][k]["history"] else _empty(NO_PART.get(k, EMPTY[sid]))) + "</div>" for k, _ in PERIODS))

    climb = forecast.short_line(data["forecast"])

    def overview_body(v: dict) -> str:
        types = _types_card(data["types"]) if v is views["all"] and len(data["types"]) > 1 else ""
        since = v["history_stats"]["session_start"]
        cards = _highlights([r for r in v["history"] if (r["started_ms"] or 0) >= since], 3) if since else ""
        new = f"<h2>Highlights from this session</h2>{cards}" if cards else ""
        return "".join(f'<div class="scope" data-scope="{k}">{_overview(s, data["rank"], types if k == "all" else "", new if k == "all" else "", climb)}</div>'
                       for k, s in v["scopes"].items())
    types_bar = ('<div class="pills" id="types" role="group" aria-label="Game type">'
           + "".join(f'<button class="gtb" data-gt="{E(k)}" aria-pressed="false">{E(v["label"])}</button>'
                     for k, v in views.items()) + "</div>") if len(views) > 1 else ""
    bar = (f'<div class="filters"{"" if played else " hidden"}>{types_bar}<div class="pills" id="periods" role="group" aria-label="Time">{pills}</div>'
           '<div class="muted" id="fnote" role="status"></div></div>')
    shown = dict(sections())
    nav = ""
    for name, group in GROUPS:
        items = "".join(f'<button data-s="{k}">{E(v)}</button>' for k, v in group if k in shown)
        items += settings_page.STREAM_NAV if name == "Share" else ""
        nav += (f'<div class="navh">{E(name)}</div>' if name and items else "") + items

    nav += settings_page.NAV

    def section(sid: str, title: str, sub: str, body: str, extra: str = "") -> str:
        return (f'<section id="{sid}" hidden><div class="head"><div><h1>{E(title)}</h1><div class="sub">{sub}</div>'
                f'</div>{extra}</div>{body}</section>')

    overview = section("overview", "Overview",
                       f"Last game {E(_when(last))}." if last else "No games yet.",
                       settings_page.meta_old("overview") + _welcome() + (by_type(overview_body) if played else SETUP))

    def _cell(d: dict) -> str:
        if not d["matches"]:
            return "0 matches"
        return (f"<b>{d['matches']} match{'es' if d['matches'] != 1 else ''}</b> &middot; "
                f"{_rec(d)} &middot; {_pct(d['winrate'])} won{_luck_tag(d)}")
    lines = ([("All matches", "record")] + [(f"vs {STYLE_LABELS[st]}", st) for st in STYLES]
             + [("vs off-meta / unclear", "unknown"), ("On the play", "play"), ("On the draw", "draw")])

    def _get(x: dict, k: str) -> dict:
        return x["styles"][k] if k in x["styles"] else x[k]

    def history_body(v: dict, *_) -> str:
        hs = v["history_stats"]
        sess_head = f"This session (since {_when(hs['session_start'])})" if hs["session_start"] else "This session"
        stat_card = ('<div class="card"><h2>Win rate</h2>' + _table(
            ["", "All these matches", sess_head],
            [[E(name), _cell(_get(hs["all"], k)), _cell(_get(hs["session"], k))] for name, k in lines])
            + '<div class="muted">Deck styles are guessed from the opponent deck\'s name (worked out from the cards they showed); '
              'off-meta or unclear means it didn\'t match a known meta deck. A session is matches with no break over 2 hours. ' + _RATE + ' ' + _MANY + ' To change a deck\'s style, '
              '<span class="inweb">press Deck styles in the tracker window.</span><span class="inapp">go to Settings.</span></div></div>')
        return stat_card + _repeats_card(v["repeats"])
    week = {r["match_id"] for r in data["parts"]["week"]["history"]}
    hist = section("history", "Match history", "Newest first.",
                   (_match_list(data["history"], week) if played else "") + by_part("history", history_body))

    best = section("highlights", "Highlights", "Your wildest games, best first: comebacks, wins on your last few life points, huge turns "
                   "and near misses. Found by itself after each game.", by_part("highlights", lambda v, *_: _highlights(v["history"]) or
                                                      _empty("No comebacks, close calls or huge turns in these games. " + EMPTY["highlights"])))

    def decks_body(v: dict) -> str:
        """All decks side by side, then one deck at a time: its matchups, versions and comparison."""
        parts = v["parts"]
        scope = lambda k, body: f'<div class="scope" data-scope="{k}"{"" if k == "all" else " hidden"}>{body}</div>'  # noqa: E731
        out = ""
        for k, _ in PERIODS:
            rows = [[f'<button class="link deckgo" data-deck="{E(d["deck"])}">{E(d["deck"])}</button>', str(d["matches"]), _rec(d),
                     f"<b>{_pct(d['winrate'])}</b>{_luck_tag(d)}", _rec_pct(d["on_play"]), _rec_pct(d["on_draw"]), _day(d["last"])]
                    for d in parts[k]["decks"]]
            out += scope(k, '<div class="card"><h2>All your decks</h2>' + _more("decks", 10, _table(
                ["Deck", "Matches", "W-L", "Win%", "On play", "On draw", "Last played"], rows))
                + f'<div class="muted">Pick a deck to see it below. {_RATE} {_MANY}</div></div>' if rows else _empty(NO_PART.get(k, EMPTY["decks"])))
        if not v["decks"]:
            return out
        options = "".join(f'<option value="{E(d["deck"])}">{E(d["deck"])} ({d["matches"]} match{"" if d["matches"] == 1 else "es"})</option>'
                          for d in v["decks"])
        out += f'<div id="onedeck-{E(v["label"])}" class="onedeck"><select class="cardpick" aria-label="Deck">{options}</select></div>'
        for i, d in enumerate(v["decks"]):
            one = ""
            for k, _ in PERIODS:
                mu = [[E(m["opponent"]), str(m["matches"]), _rec(m), _pct(m["winrate"]), _rec(m["on_play"]), _rec(m["on_draw"])]
                      for m in parts[k]["matchups"] if m["deck"] == d["deck"]]
                one += scope(k, f'<div class="card"><h2>{E(d["deck"])}: matchups</h2>' + (_more("matchups", 10, _table(
                    ["Opponent deck", "Matches", "W-L", "Win%", "Play", "Draw"], mu)) if mu
                    else '<div class="muted">No matches with this deck here. Pick All time above to see the rest.</div>') + "</div>")
            if len(d["versions"]) > 1:
                one += f'<div class="card"><h2>{E(d["deck"])}: versions, all time</h2>' + _more("versions", 10, _table(
                    ["Version", "Played", "W-L", "Win%", "Changes from the version before"],
                    [[f"v{x['version']}", f"{_day(x['first'])} - {_day(x['last'])}", _rec(x), _pct(x["winrate"]),
                      E(x["changes"] or ("first list" if x["version"] == 1 else "list unknown"))] for x in reversed(d["versions"])])) + "</div>"
                one += "".join(versions.compare_html(c, f"{v['label']}:{c['deck']}") for c in v["versions"] if c["deck"] == d["deck"])
            out += f'<div class="carddeck" data-deck="{E(d["deck"])}"{" hidden" if i else ""}>{one}</div>'
        return out

    decks = section("decks", "My decks", "Arena copies like \u201cName (3)\u201d count with the original. "
                    "A changed list is a new version.", by_type(decks_body) if played else _empty(EMPTY["decks"]))
    cards = section("cards", "Card win rates", "How often you win when you draw each card, from your own games. "
                    "Lands are left out: you draw some in nearly every game.",
                    by_part("cards", lambda v, *_: cardstats.cards_html(v["cards"], _table)))
    ins = section("insights", "Insights", "What stands out in your own matches, checked against luck.",
                  by_part("insights", lambda v, *_: insights.body(v["insights"], _table)))
    swap = section("whatif", "What-if", "Swap cards in a deck and see how its land, color and curve odds change.", whatif.body(data["whatif"]))
    exp = section("export", "Export", "Take your numbers with you. The files are made on this PC.",
                  export.csv_card(data["export"]) + by_type(lambda v: export.summary_card(v["summary"])))
    rk = data["rank"]
    rank_tbl = _table(["Day", "Started", "Ended", "W-L", "Win%"],
                      [[_day(d["day"]), E(d["start"]), E(d["end"]) + ("" if d["end_known"] else " *"), _rec(d),
                        _pct(d["winrate"])] for d in reversed(rk["days"])])
    rank = section("rank", "Rank", f"Peak {E(rk['peak'] or '-')} ({_day(rk['peak_day'])})." if rk["peak"] else "No ranked matches yet.",
                   (_forecast_card(data["forecast"]) if played else "")
                   + (f'<div class="card">{_rank_bars(rk["days"])}</div><div class="card">{_more("rankdays", 14, rank_tbl)}'
                   f'<div class="muted">* rank going into that day\'s last match. Ranks reset each month.</div></div>' if rk["days"] else _empty(EMPTY["rank"])))

    luck = section("luck", "Luck", "Your draws and streaks against what a fair shuffle gives the same decks.",
                   by_part("luck", lambda v, view, k: _luck_html(v["all"], view["scopes"][k]["luck"] or {}) or _empty(EMPTY["luck"])))
    lab_cards = []
    for c in data["lab"]:
        rows = [[E(x["opp"]), f"{_pct(x['sim'])} ({x['sim_games']})" if x["sim"] is not None else "not simmed",
                 f"{x['real_wins']}-{x['real_losses']}" if x["real_wins"] + x["real_losses"] else "not met"]
                for x in c["rows"]]
        pred = f"Matchup Lab predicted {_pct(c['predicted'])}; real {_rec({**c['real'], 'matches': c['real']['wins'] + c['real']['losses']})} ({_pct(c['real']['winrate'])})."
        lab_cards.append(f'<div class="card"><h2>{E(c["deck"])}</h2><div class="sub">{pred}</div>'
                         f'{_table(["Opponent deck", "Sim win rate (games)", "Your Arena record"], rows)}</div>')
    lab = section("lab", "Lab vs real", "Simulated games from Matchup Lab next to your real results.",
                  "".join(lab_cards) or '<div class="card muted">No sims for your decks yet. Run one in Matchup Lab, then come back.</div>')
    if not lab_available():
        lab = ""
    def meta_part(v: dict, view: dict, _k: str) -> str:
        if not view["standard"]:
            return '<div class="card muted">The meta list only covers Standard, so there is nothing to compare here.</div>'
        mv = v["meta"]
        if mv["decks"]:
            age = mv["age_days"]
            when = (f"updated {age:.0f} day(s) ago" if age is not None and age >= 1 else "updated today") if age is not None else ""
            mrows = [[str(d["rank"]), E(d["name"]), E(d["colors"] or "-"), f"{100 * d['share']:.1f}%",
                      f"{d['faced']} ({_pct(d['faced_share'])})" if d["faced"] else "0",
                      _rec(d["record"]), f"<b>{_pct(d['record']['winrate'])}</b>" if d["record"]["matches"] else "-",
                      E(", ".join(d["key_cards"]))] for d in mv["decks"][:30]]
            om = mv["off_meta"]
            meta_body = (f'<div class="card">{_more("meta", 15, _table(["#", "Deck", "Colors", "Meta share", "You faced it", "Your W-L", "Your win%", "Key cards"], mrows))}'
                         f'<div class="muted">Meta share comes from a public deck website, not from your games ({E(when)}). "You faced it" counts matches '
                         f'where the cards they showed made their deck clear: {mv["faced_total"]} of your matches. Off-meta decks: '
                         f'{om["faced"]} ({_rec(om["record"])})'
                         + (f', of which {om["jace"]} with a Jace planeswalker ({_rec(om["jace_record"])})' if om["jace"] else "")
                         + '.</div></div>')
        else:
            meta_body = ('<div class="card muted">No meta list yet. Press <b>Update meta</b> <span class="inweb">in the tracker window </span>to download the '
                         'current Standard meta from a public deck website.<button class="btn morebtn inapp" data-do="update_meta">Update meta</button></div>')
        return meta_body

    meta_top = ""
    meta_sec = section("meta", "Meta", "The current Standard meta, and how you do against it.",
                       settings_page.meta_old("meta") + meta_top + by_part("meta", meta_part))
    allstats = section("allstats", "All stats", "The rest of your numbers: hands, mulligans, play and draw, and when you play. "
                       "Shuffle checks are on the Luck page.",
                       by_part("allstats", lambda v, *_: _all_html(v["all"])))
    share = section("statcard", "Stat card", "A picture of your week, season or year to post.", statcard.body(data["statcard"]))
    app_stream = section("stream", "Stream overlay", "Your record, streak and rank on your stream.", settings_page.stream_body())
    app_settings = section("settings", "Settings", "The app's own buttons and switches.", settings_page.body())
    built = data["built"].strftime("%b %d, %I:%M %p").replace(" 0", " ")
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Arena Stat Tracker</title><style>{CSS}{cardstats.CSS}{statcard.CSS}{versions.CSS}{insights.CSS}{whatif.CSS}{export.CSS}{settings_page.CSS}</style><script>{settings_page.HEAD_JS}{settings_page.SAVED_JS}</script></head>
<body><script>{export.COPY_JS}</script><div class="wrap"><nav aria-label="Dashboard sections"><div class="brand">Arena Stat Tracker</div>{nav}</nav>
<main>{bar}{settings_page.ALERT}{overview}{hist}{best}{rank}{decks}{cards}{swap}{meta_sec}{ins}{luck}{allstats}{lab}{share}{exp}{app_stream}{app_settings}
<div class="foot">Private and free. Your games stay on this PC unless you turn on sharing. Updated {E(built)}.<br>{E(FAN_NOTICE)}</div></main></div><div id="appsay" class="inapp" role="status"></div><script>{JS}{cardstats.JS}{versions.JS}{export.JS}{settings_page.JS}</script></body></html>
"""


def write_dashboard(conn: sqlite3.Connection, path: Optional[str] = None) -> str:
    path = path or dashboard_path()
    data = build_data(conn, my_rank=forecast.read_rank())
    saved = replays.saved_games()
    found = highlights.find_all()
    for v in data["views"].values():
        for r in [r for p in v["parts"].values() for r in p["history"]] + [r for s in v["scopes"].values() for r in s["recent"]]:
            r["replays"] = saved.get(replays.safe_id(r["match_id"]), [])
            r["highlights"] = found.get(replays.safe_id(r["match_id"]), {})
    if saved:
        replays.write_page()
    whatif.write_cards(os.path.dirname(os.path.abspath(path)))
    text = render_html(data)
    stamp = hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]
    news = os.path.splitext(path)[0] + "-stamp.js"
    text = text.replace("<html ", f'<html data-stamp="{stamp}" ', 1).replace("__STAMP__", os.path.basename(news), 1)
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = f"{path}.{os.getpid()}.tmp"       # the app and its watcher can both be writing it
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(text)
    paths.replace_file(tmp, path)
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(f'window.pageStamp="{stamp}";')
    paths.replace_file(tmp, news)           # after the page: an open one loads the new page when it sees this
    return path


def skip_welcome(path: str) -> None:
    """Tell the page just written that this isn't a new user. (Not in its address: .NET turns the ? of a
    file address into %3F, so WebView2 finds no such file.)"""
    with open(path, encoding="utf-8") as fh:
        text = fh.read()
    tmp = f"{path}.{os.getpid()}.tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(text.replace("<html ", "<html data-known ", 1))
    paths.replace_file(tmp, path)


def main(argv: Optional[list[str]] = None) -> int:
    import argparse
    import sys
    ap = argparse.ArgumentParser(prog="arena-dashboard",
                                 description="Build your stats dashboard (an HTML page) and open it.")
    ap.add_argument("--update", action="store_true", help="read new games from your Arena logs first")
    ap.add_argument("--no-open", action="store_true", help="just write the page")
    ap.add_argument("--out", help=f"where to write it (default {dashboard_path()})")
    args = ap.parse_args(argv)
    if args.update:
        from ..recap.cli import _update
        _update()
    conn = db.connect()
    db.sync_files(conn)
    path = write_dashboard(conn, args.out)
    print(f"Dashboard: {path}")
    if not args.no_open:
        import webbrowser
        webbrowser.open("file:///" + os.path.abspath(path).replace("\\", "/").lstrip("/"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
