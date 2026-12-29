"""Two versions of a deck side by side: overall, on the play and draw, and by matchup.

A version is game 1's exact main deck, as on the Decks page. Every gap comes with how often luck
alone gives one at least that big (Fisher's exact test), because two versions of the same deck
nearly always look different after a few dozen matches.
"""

from __future__ import annotations

import html
import json
import math
import sqlite3
from collections import Counter
from functools import lru_cache
from typing import Callable, Optional

from .history import match_rows
from .stats import OFF_P, _deck_label, _diff, _g1_hashes, _version_cards, deck_stats, luck_pct

MAX_VERSIONS = 12       # per deck on the page: the most played, and always the latest
MIN_SIDE = 5            # fewer matches than this with either version: no chance is worked out
MAX_OPPONENTS = 15

E = html.escape


@lru_cache(maxsize=20000)
def gap_p(w1: int, l1: int, w2: int, l2: int) -> Optional[float]:
    """How often luck gives two win rates at least this far apart if both are really the same
    (Fisher's exact test, two-sided). None when there is nothing to compare."""
    a, b, wins = w1 + l1, w2 + l2, w1 + w2
    if not a or not b or not wins or wins == a + b:
        return None
    low, high = max(0, wins - b), min(a, wins)
    odds = [math.comb(a, k) * math.comb(b, wins - k) for k in range(low, high + 1)]
    seen = odds[w1 - low]
    return min(1.0, sum(x for x in odds if x <= seen) / sum(odds))


def _wl(rows: list[dict]) -> list[int]:
    return [sum(r["result"] == "win" for r in rows), sum(r["result"] == "loss" for r in rows)]


def _luck(a: list[int], b: list[int]) -> Optional[float]:
    return gap_p(*a, *b) if sum(a) >= MIN_SIDE and sum(b) >= MIN_SIDE else None


def _pct(x: list[int]) -> str:
    return f"{100 * x[0] / sum(x):.0f}%" if sum(x) else "-"


def verdict(old: dict, new: dict) -> str:
    """What the overall gap between two versions says, in a sentence or two."""
    a, b = old["all"], new["all"]
    text = f"v{old['v']} won {_pct(a)} of {sum(a)} and v{new['v']} won {_pct(b)} of {sum(b)}. "
    if min(sum(a), sum(b)) < MIN_SIDE:
        return text + f"Too early to compare: each version needs at least {MIN_SIDE} matches."
    p = _luck(a, b)
    if p is None or p >= 0.995:
        return text + "That gap is no bigger than luck usually gives."
    if p < OFF_P:
        return text + (f"Luck alone gives a gap this big {luck_pct(p)} of the time, so the versions may really differ. "
                       "They may also have met different opponents, so check the matchups below.")
    return text + f"Luck alone gives a gap this big {luck_pct(p)} of the time, so this doesn't show that either one is better."


def compare(old: dict, new: dict) -> dict:
    """One pair of versions (from ``deck_versions``): rows of {name, old, new, luck, off}."""
    def row(name: str, a: list[int], b: list[int]) -> dict:
        p = _luck(a, b)
        return {"name": name, "old": a, "new": b, "luck": luck_pct(p) if p is not None else "", "off": p is not None and p < OFF_P}
    opps = set(old["opp"]) | set(new["opp"])
    none = [0, 0]
    # Opponents both versions met come first, then the most met.
    met = sorted(opps, key=lambda o: (-min(sum(old["opp"].get(o, none)), sum(new["opp"].get(o, none))),
                                      -sum(old["opp"].get(o, none)) - sum(new["opp"].get(o, none)), o))
    return {"verdict": verdict(old, new), "changes": _diff(Counter(old["cards"]), Counter(new["cards"])) if old["cards"] and new["cards"] else "",
            "rows": [row("Overall", old["all"], new["all"]), row("On the play", old["play"], new["play"]),
                     row("On the draw", old["draw"], new["draw"])]
            + [row("vs " + o, old["opp"].get(o, none), new["opp"].get(o, none)) for o in met[:MAX_OPPONENTS]]}


def deck_versions(conn: sqlite3.Connection, name_of: Optional[Callable[[int], str]] = None,
                  game_type: Optional[str] = None, ranked_only: bool = False) -> list[dict]:
    """Decks with two or more versions, most played first, with each version's records."""
    g1 = _g1_hashes(conn)
    groups: dict[tuple[str, str], list[dict]] = {}
    for r in match_rows(conn, ranked_only=ranked_only, game_type=game_type):
        if r["result"] in ("win", "loss"):
            groups.setdefault((_deck_label(r), g1.get(r["match_id"]) or r["deck_hash"] or "?"), []).append(r)
    out = []
    for d in deck_stats(conn, ranked_only=ranked_only, name_of=name_of, game_type=game_type):
        known = [v for v in d["versions"] if v["deck_hash"] != "?"]
        if len(known) < 2:
            continue
        keep = sorted(known[:-1], key=lambda v: (-v["matches"], -v["version"]))[:MAX_VERSIONS - 1] + [known[-1]]
        versions = []
        for v in sorted(keep, key=lambda v: v["version"]):
            rows = groups[(d["deck"], v["deck_hash"])]
            opp: dict[str, list[dict]] = {}
            for r in rows:
                if r["opp_deck"]:
                    opp.setdefault(r["opp_deck"], []).append(r)
            versions.append({"v": v["version"], "first": v["first"], "last": v["last"], "all": _wl(rows),
                             "play": _wl([r for r in rows if r["on_play_g1"] == 1]),
                             "draw": _wl([r for r in rows if r["on_play_g1"] == 0]),
                             "opp": {o: _wl(rs) for o, rs in opp.items()},
                             "cards": dict(_version_cards(conn, v["deck_hash"], name_of))})
        out.append({"deck": d["deck"], "versions": versions})
    return out


def default_pair(versions: list[dict]) -> tuple[int, int]:
    """The latest version against the most played of the others (as indexes, older first)."""
    last = len(versions) - 1
    return max(range(last), key=lambda i: (sum(versions[i]["all"]), i)), last


# ---------------- dashboard ----------------
CSS = """
.vpick{display:flex;flex-wrap:wrap;gap:10px 18px;align-items:center}
.vpick label{display:flex;gap:8px;align-items:center;color:#aab4c3}
.vpick select{background:#0d121b;color:#e6ebf2;border:1px solid #2d3a50;border-radius:8px;padding:9px 10px;font:inherit;max-width:100%}
.vpick select:focus-visible{outline:2px solid #7fb0ff}
"""

# Plain string, not an f-string. Names only reach textContent, never HTML.
JS = r"""
document.querySelectorAll('.vcmp').forEach(box=>{
const D=JSON.parse(box.querySelector('script').textContent),[a,b]=box.querySelectorAll('select'),key='vcmp:'+box.dataset.key;
const cell=(t,c)=>{const e=document.createElement(t);if(c!==undefined)e.textContent=c;return e};
const rec=x=>x[0]+x[1]?x[0]+'-'+x[1]+' ('+Math.round(100*x[0]/(x[0]+x[1]))+'%)':'not met';
const draw=()=>{const i=Math.min(a.value,b.value),j=Math.max(a.value,b.value),p=D.pairs[i+'-'+j];
  box.querySelector('.vbody').hidden=!p;box.querySelector('.vsame').hidden=!!p;if(!p)return;
  box.querySelector('.verd').textContent=p.verdict;box.querySelector('.vchg').textContent=p.changes?'Changes: '+p.changes:'';
  box.querySelector('.vold').textContent='v'+D.v[i];box.querySelector('.vnew').textContent='v'+D.v[j];
  box.querySelector('tbody').replaceChildren(...p.rows.map(r=>{const tr=cell('tr'),h=cell('th',r.name),l=cell('td'),s=cell('span',r.luck||'too few matches');h.scope='row';
    s.className=r.off?'tag':r.luck?'':'muted';l.append(s);tr.append(h,cell('td',rec(r.old)),cell('td',rec(r.new)),l);return tr}))};
try{const k=JSON.parse(sessionStorage.getItem(key));if(k&&k.n===D.v.length){a.value=k.a;b.value=k.b}}catch(e){}
[a,b].forEach(s=>s.addEventListener('change',()=>{sessionStorage.setItem(key,JSON.stringify({a:a.value,b:b.value,n:D.v.length}));draw()}));
draw();});
"""

HELP = ("Chance by luck = how often two equally good versions end up at least this far apart. It takes a lot of matches to "
        "tell versions apart: even a true 10-point gap needs about 400 with each to show up reliably. The versions were "
        "also played at different times, against different decks and ranks.")


def compare_html(deck: dict, key: str) -> str:
    """The side-by-side card for one deck. ``key`` keeps the picked versions through reloads."""
    vs = deck["versions"]
    pairs = {f"{i}-{j}": compare(vs[i], vs[j]) for j in range(len(vs)) for i in range(j)}
    js = json.dumps({"v": [v["v"] for v in vs], "pairs": pairs}, separators=(",", ":")).replace("<", "\\u003c")
    a, b = default_pair(vs)

    def pick(label: str, chosen: int) -> str:
        opts = "".join(f'<option value="{i}"{" selected" if i == chosen else ""}>v{v["v"]} ({sum(v["all"])} '
                       f'match{"" if sum(v["all"]) == 1 else "es"})</option>' for i, v in enumerate(vs))
        return f"<label>{label} <select>{opts}</select></label>"
    return (f'<div class="card vcmp" data-key="{E(key)}"><h2>{E(deck["deck"])}: compare two versions</h2>'
            f'<div class="vpick">{pick("Compare", a)}{pick("with", b)}</div><div class="vsame muted" hidden>Pick two different versions.</div>'
            '<div class="vbody"><div class="verd"></div><div class="vchg sub"></div><div class="scroll"><table><thead><tr><th scope="col"></th>'
            '<th scope="col" class="vold"></th><th scope="col" class="vnew"></th><th scope="col">Chance by luck</th></tr></thead><tbody></tbody></table></div>'
            f'<div class="muted">{HELP}</div></div><script type="application/json">{js}</script></div>')


# ---------------- text ----------------
def render(decks: list[dict], table: Callable[[list, list], str]) -> str:
    """The latest version against the most played other one, per deck."""
    if not decks:
        return "No deck has two versions with finished matches yet."
    rec = lambda x: f"{x[0]}-{x[1]} ({_pct(x)})" if sum(x) else "not met"  # noqa: E731
    out = []
    for d in decks:
        i, j = default_pair(d["versions"])
        a, b = d["versions"][i], d["versions"][j]
        c = compare(a, b)
        out.append(f"{d['deck']}\n{c['verdict']}" + (f"\nChanges: {c['changes']}" if c["changes"] else ""))
        out.append(table(["", f"v{a['v']}", f"v{b['v']}", "Luck"],
                         [[r["name"], rec(r["old"]), rec(r["new"]), r["luck"] or "too few"] for r in c["rows"]]) + "\n")
    return "\n".join(out)
