"""Insights: what stands out in your own matches, and what doesn't.

Each check splits your matches (or games) in two, for example one matchup against the rest of that
deck's matches, and works out how often luck alone gives a gap at least that big. Many checks run at
once, so "stands out" allows for all of them (Benjamini-Hochberg at 5%). A few that come close are
listed apart, and every check is shown, so nobody has to take the page's word for it.
"""

from __future__ import annotations

import html
from typing import Callable, Iterable, Optional

from .stats import OFF_P, SESSION_GAP_MS, STYLES, _deck_label, deck_style, known_deck, luck_pct
from .versions import gap_p

MIN_MATCHES = 10        # each side of a check needs this many
NEAR_P = 0.20           # not proof, but worth keeping an eye on
MAX_NEAR = 3
STYLE_WORDS = {"midrange": "midrange and other"}     # the style known decks get when their name gives no other
LATE = 6                # this match of a session and later ones count as late

E = html.escape


def _wl(rows: Iterable, won: Callable = lambda r: r["result"]) -> tuple[int, int]:
    res = [won(r) for r in rows]
    return sum(x == "win" for x in res), sum(x == "loss" for x in res)


def _pct(x: tuple[int, int]) -> str:
    return f"{100 * x[0] / sum(x):.0f}%"


def _check(out: list, name: str, a: tuple[int, int], rest: str, b: tuple[int, int], say: str, tip: str = "", unit: str = "matches") -> None:
    if sum(a) < MIN_MATCHES or sum(b) < MIN_MATCHES:
        return
    p = gap_p(*a, *b)
    out.append({"name": name, "a": a, "rest": rest, "b": b, "p": 1.0 if p is None else p, "unit": unit, "tip": tip,
                "text": f"{say} {_pct(a)} of the time ({a[0]}-{a[1]}), compared with {_pct(b)} {rest} ({b[0]}-{b[1]})."})


def sessions(rows: list[dict]) -> list[list[dict]]:
    """Matches oldest first, split where there's a break of 2 hours or more."""
    out: list[list[dict]] = []
    for r in sorted((r for r in rows if r["started_ms"]), key=lambda r: r["started_ms"]):
        if out and r["started_ms"] - out[-1][-1]["started_ms"] <= SESSION_GAP_MS:
            out[-1].append(r)
        else:
            out.append([r])
    return out


def checks(rows: list[dict], recs: Iterable, overrides: Optional[dict] = None) -> list[dict]:
    """Every check with enough matches on both sides, least likely by luck first."""
    rows = [r for r in rows if r["result"] in ("win", "loss")]
    out: list[dict] = []
    decks: dict[str, list[dict]] = {}
    for r in rows:
        decks.setdefault(_deck_label(r), []).append(r)
    for deck, rs in decks.items():
        opps: dict[str, list[dict]] = {}
        for r in rs:
            if known_deck(r["opp_deck"]):       # two off-meta decks are usually two different decks
                opps.setdefault(r["opp_deck"], []).append(r)
        for opp, met in opps.items():
            _check(out, f"{deck} vs {opp}", _wl(met), "in that deck's other matches", _wl(r for r in rs if r["opp_deck"] != opp),
                   f"With {deck} you beat {opp}", "Replays of those matches are the quickest way to see why.")
        if len(decks) > 1:
            _check(out, f"Playing {deck}", _wl(rs), "with your other decks", _wl(r for r in rows if _deck_label(r) != deck),
                   f"With {deck} you win")
        _check(out, f"{deck} on the play", _wl(r for r in rs if r["on_play_g1"] == 1), "on the draw",
               _wl(r for r in rs if r["on_play_g1"] == 0), f"Going first with {deck} you win",
               "Going first helps most decks, so some gap here is normal.")
    style = {r["match_id"]: deck_style(r["opp_deck"] or "", overrides) for r in rows}
    for s in STYLES:
        kind = STYLE_WORDS.get(s, s)
        _check(out, f"Against {kind} decks", _wl(r for r in rows if style[r["match_id"]] == s), "against other known decks",
               _wl(r for r in rows if style[r["match_id"]] not in ("", s)), f"Against {kind} decks you win")
    runs = sessions(rows)
    after, other, late, early = [], [], [], []
    for run in runs:
        for i, r in enumerate(run):
            (after if i >= 2 and run[i - 1]["result"] == run[i - 2]["result"] == "loss" else other).append(r)
            (late if i + 1 >= LATE else early).append(r)
    _check(out, "Right after 2 losses in a row", _wl(after), "otherwise", _wl(other),
           "Right after losing 2 or more in a row you win", "If that's lower, a break after two losses is an easy thing to try.")
    _check(out, "Late in a session", _wl(late), f"in the first {LATE - 1}", _wl(early),
           f"From the {LATE}th match of a session on you win")
    games = [g for g in recs if g.result in ("win", "loss") and g.kept and g.kept.lands >= 0 and len(g.kept.cards) == 7 and not g.mulligans]
    won = lambda g: g.result  # noqa: E731
    normal = _wl((g for g in games if g.kept.lands in (3, 4)), won)
    _check(out, "Keeping 2 lands or fewer", _wl((g for g in games if g.kept.lands <= 2), won), "with 3 or 4 lands", normal,
           "When you keep 7 cards with 2 lands or fewer you win", "This doesn't say what a mulligan would have done.", "games")
    _check(out, "Keeping 5 lands or more", _wl((g for g in games if g.kept.lands >= 5), won), "with 3 or 4 lands", normal,
           "When you keep 7 cards with 5 lands or more you win", "This doesn't say what a mulligan would have done.", "games")
    out.sort(key=lambda c: (c["p"], c["name"]))
    # Benjamini-Hochberg: everything up to the last check under its own line stands out.
    last = max((i for i, c in enumerate(out, 1) if c["p"] <= OFF_P * i / len(out)), default=0)
    for i, c in enumerate(out, 1):
        c["clear"] = i <= last
    return out


def insights(rows: list[dict], recs: Iterable, cards: Iterable[dict] = (), overrides: Optional[dict] = None) -> dict:
    """``cards``: cardstats.card_stats() of the same games; its own test decides what stands out."""
    found = checks(rows, recs, overrides)
    standing = [f"{c['card']} in {d['deck']}: you win {100 * c['winrate']:.0f}% of the games where you draw it, against "
                f"{100 * c['usual']:.0f}% usual ({c['drawn']} games)." for d in cards for c in d["cards"] if c["clear"]]
    return {"matches": sum(r["result"] in ("win", "loss") for r in rows), "checks": found, "cards": standing,
            "clear": [c for c in found if c["clear"]],
            "near": [c for c in found if not c["clear"] and c["p"] < NEAR_P][:MAX_NEAR]}


def headline(d: dict) -> str:
    n = len(d["clear"]) + len(d["cards"])
    if not d["checks"] and not n:
        return (f"Too early to say anything. A check needs at least {MIN_MATCHES} matches on each side, and you have "
                f"{d['matches']} in all.")
    if n:
        return f"{n} thing{'' if n == 1 else 's'} stand{'s' if n == 1 else ''} out from luck in your {d['matches']} matches."
    return (f"Nothing stands out from luck yet in your {d['matches']} matches. That's a normal result: real habits and "
            "matchups often take hundreds of matches to show.")


def _line(c: dict) -> str:
    return f"{c['text']} Luck alone gives a gap this big {luck_pct(c['p'])} of the time."


def body(d: dict, table: Callable[[list, list], str]) -> str:
    """The Insights section for one game type. ``table`` is the dashboard's table maker."""
    def items(cs: list[dict]) -> str:
        return "".join(f'<li>{E(_line(c))}{" <span class=muted>" + E(c["tip"]) + "</span>" if c["tip"] else ""}</li>' for c in cs)
    out = f'<div class="card ins"><h2>What stands out</h2><div>{E(headline(d))}</div>'
    if d["clear"] or d["cards"]:
        out += f'<ul>{items(d["clear"])}{"".join(f"<li>{E(x)}</li>" for x in d["cards"])}</ul>'
    out += "</div>"
    if d["near"]:
        out += ('<div class="card ins"><h2>Could be luck, but keep an eye on</h2>'
                f'<ul>{items(d["near"])}</ul><div class="muted">Not enough to act on. With {len(d["checks"])} checks, luck alone puts '
                f'about {len(d["checks"]) * NEAR_P:.0f} under {100 * NEAR_P:.0f}%.</div></div>')
    if d["checks"]:
        out += '<div class="card"><h2>Everything checked</h2>' + table(
            ["Check", "W-L", "Win%", "Compared with", "W-L", "Win%", "Chance by luck"],
            [[E(c["name"]) + (' <span class="muted">(games)</span>' if c["unit"] == "games" else ""), f"{c['a'][0]}-{c['a'][1]}", _pct(c["a"]), E(c["rest"]), f"{c['b'][0]}-{c['b'][1]}", _pct(c["b"]),
              f'<span class="{"tag" if c["clear"] else ""}">{luck_pct(c["p"])}</span>'] for c in d["checks"]])
        out += (f'<div class="muted">Only checks with at least {MIN_MATCHES} matches on each side are here. A tag means it stands out '
                'even after allowing for how many were checked. These are patterns, not causes.</div></div>')
    return out


CSS = ".ins ul{margin:0;padding-left:20px;display:flex;flex-direction:column;gap:10px}\n"


def render(d: dict, table: Callable[[list, list], str]) -> str:
    out = [headline(d)] + ["* " + _line(c) for c in d["clear"]] + ["* " + x for x in d["cards"]]
    if d["near"]:
        out += ["", "Could be luck, but keep an eye on:"] + ["* " + _line(c) for c in d["near"]]
    if d["checks"]:
        out += ["", table(["Check", "W-L", "Win%", "Compared with", "W-L", "Win%", "Luck"],
                          [[c["name"], f"{c['a'][0]}-{c['a'][1]}", _pct(c["a"]), c["rest"], f"{c['b'][0]}-{c['b'][1]}",
                            _pct(c["b"]), luck_pct(c["p"])] for c in d["checks"]])]
    return "\n".join(out)
