"""Finds the games worth showing off: comebacks, wins at 1 life, huge turns.

Reads the saved replays (``replays.py``), nothing else, so every game with a replay is covered,
old ones too. Each game gets a tag per thing that made it special, a score to sort by, and the
turns to put in a video. The limits below were set on 191 real games, where about one game in
six gets a tag.

Results are kept in ``<data dir>\\tracker\\replays\\highlights.json`` so a replay is read once.
"""

from __future__ import annotations

import json
import os
from typing import Optional
from urllib.parse import quote

from . import replays

RULES = 1               # raise when the rules or the saved fields change, so replays are looked at again
CLOSE_LIFE = 3          # won after falling to this much life or less
BEHIND = 12             # won after trailing by this much life
BIG_TURN = 20           # life the opponent lost in one turn
FAST_TURNS = 4          # won by damage on this many of your own turns or fewer
LONG_TURNS = 30         # turns in the game, both players' counted
BIG_POWER = 15
ARMY = 10
HIGH_LIFE = 40
SO_CLOSE = 2            # lost with the opponent this low
SPEEDS = (1300, 600, 300)       # the video speeds of replay_page.py, slowest first
CLIP_MS, EXTRA_MS = 58_000, 4_500       # a clip aims to stay under a minute, with its title and ending


def _frames(replay: dict) -> list[dict]:
    """Every step as a full board, without the opening hands."""
    cur: dict = {}
    out = []
    for f in replay["frames"]:
        cur = {**cur, **f}
        if cur.get("t"):
            out.append(cur)
    return out


def _creatures(cards: list) -> list:
    return [c for c in cards if len(c) > 4 and c[4] & replays.CREATURE]


def _tag(kind: str, points: float, title: str, text: str, start: int, end: int) -> dict:
    return {"kind": kind, "points": round(min(points, 90)), "title": title, "text": text, "from": start, "to": end}


def find(replay: dict) -> Optional[dict]:
    """{"score", "title", "tags", "from", "to", "speed"} for a game worth showing, else None."""
    fr = _frames(replay)
    if not fr or replay["result"] not in ("win", "loss"):
        return None
    won, last = replay["result"] == "win", fr[-1]
    end = last["t"]
    me_end, opp_end = last["l"]
    tags = []

    low = min(fr, key=lambda f: f["l"][0])
    if won and low["l"][0] <= CLOSE_LIFE:
        n = low["l"][0]
        title = f"Won at {n} life" if n == me_end else f"Fell to {n} life and won"
        tags.append(_tag("Close call", 40 + 15 * (CLOSE_LIFE - n), title,
                         f"You were down to {n} life and still won.", low["t"] - 1, end))

    worst = max(fr, key=lambda f: f["l"][1] - f["l"][0])
    gap = worst["l"][1] - worst["l"][0]
    # An opponent who gives up while still far ahead isn't a comeback.
    if won and gap >= BEHIND and (opp_end - me_end) * 2 <= gap:
        tags.append(_tag("Comeback", 40 + 2 * (gap - BEHIND), f"Came back from {gap} life behind",
                         f"You trailed {worst['l'][0]} life to {worst['l'][1]} on turn {worst['t']} and won.",
                         worst["t"] - 1, end))

    if won:
        lost: dict[int, int] = {}
        for a, b in zip(fr, fr[1:]):
            lost[b["t"]] = lost.get(b["t"], 0) + max(0, a["l"][1] - b["l"][1])
        turn = max(lost, key=lost.get, default=0)
        if turn and lost[turn] >= BIG_TURN:
            tags.append(_tag("Huge turn", 35 + lost[turn] - BIG_TURN, f"{lost[turn]} life gone in one turn",
                             f"The opponent lost {lost[turn]} life on turn {turn}.", turn - 1, turn))
        mine = len({f["t"] for f in fr if f["a"]})
        if opp_end <= 0 and 0 < mine <= FAST_TURNS:
            tags.append(_tag("Fast win", 45 + 15 * (FAST_TURNS - mine), f"Won in {mine} turns",
                             f"You finished it on your turn {mine}.", 1, end))
        powers = [(c[2] or 0, f["t"]) for f in fr for c in _creatures(f["mb"])]
        power, turn = max(powers, key=lambda p: p[0], default=(0, 0))
        if power >= BIG_POWER:
            tags.append(_tag("Giant creature", 30 + power - BIG_POWER, f"A creature with {power} power",
                             f"One of your creatures reached {power} power on turn {turn}.", turn - 1, turn))
        army = max(fr, key=lambda f: len(_creatures(f["mb"])))
        n = len(_creatures(army["mb"]))
        if n >= ARMY:
            tags.append(_tag("Army", 30 + 3 * (n - ARMY), f"An army of {n} creatures",
                             f"You had {n} creatures out on turn {army['t']}.", army["t"] - 1, army["t"]))
        high = max(fr, key=lambda f: f["l"][0])
        if high["l"][0] >= HIGH_LIFE:
            n = high["l"][0]
            tags.append(_tag("Sky-high life", 30 + (n - HIGH_LIFE) / 2, f"Climbed to {n} life",
                             f"You reached {n} life on turn {high['t']}.", high["t"] - 1, high["t"]))
    else:
        near = min(fr, key=lambda f: f["l"][1])
        n = near["l"][1]
        if 0 < n <= SO_CLOSE:
            tags.append(_tag("So close", 35 + 15 * (SO_CLOSE - n), f"Lost with the opponent at {n} life",
                             f"The opponent was down to {n} life, but you lost.", near["t"] - 1, end))

    if end >= LONG_TURNS:
        tags.append(_tag("Marathon", 30 + 2 * (end - LONG_TURNS), f"A {end}-turn game",
                         f"It went {end} turns, counting both players'.", end - 3, end))
    if not tags:
        return None
    tags.sort(key=lambda t: -t["points"])
    top = tags[0]
    start, stop = max(1, top["from"]), top["to"]
    if stop >= end - 1:
        stop = end                      # show how it ended when that is a turn away
    speed = _speed(fr, start, stop)
    while speed is None and start < stop:       # too long even at the fastest: keep the ending
        start += 1
        speed = _speed(fr, start, stop)
    return {"score": round(top["points"] + sum(t["points"] for t in tags[1:]) / 2), "title": top["title"],
            "tags": [{"kind": t["kind"], "text": t["text"]} for t in tags],
            "from": start, "to": stop, "speed": speed or SPEEDS[-1]}


def _speed(fr: list[dict], start: int, stop: int) -> Optional[int]:
    """The slowest video speed that keeps these turns under a minute."""
    steps = sum(start <= f["t"] <= stop for f in fr)
    return next((s for s in SPEEDS if steps * s + EXTRA_MS <= CLIP_MS), None)


def link(match_id: str, game_number: int, h: dict) -> str:
    """Opens the replay where the highlight starts."""
    return f"{replays.link(match_id, game_number)}&from={h['from']}"


def video_link(match_id: str, game_number: int, h: dict) -> str:
    """Opens the replay with Save video filled in for this clip."""
    return f"{link(match_id, game_number, h)}&to={h['to']}&speed={h['speed']}&title={quote(h['title'], safe='')}"


def find_all(folder: Optional[str] = None) -> dict[str, dict[int, dict]]:
    """{safe match id: {game number: highlight}} over every saved replay."""
    folder = folder or replays.replay_dir()
    cache_path = os.path.join(folder, "highlights.json")
    try:
        with open(cache_path, encoding="utf-8") as fh:
            cache = json.load(fh)
        old = cache["games"] if cache["v"] == [RULES, replays.VERSION] else {}
    except (OSError, ValueError, KeyError, TypeError):
        old = {}
    games: dict = {}
    out: dict[str, dict[int, dict]] = {}
    for match, numbers in replays.saved_games(folder).items():
        for n in numbers:
            rid = f"{match}-{n}"
            path = os.path.join(folder, rid + ".js")
            try:
                st = os.stat(path)
                stamp = [st.st_mtime_ns, st.st_size]
                got = old.get(rid)
                if not got or got["stamp"] != stamp:
                    got = {"stamp": stamp, "found": find(replays.load(path))}
            except (OSError, ValueError, KeyError, IndexError, TypeError):
                continue                # a damaged replay never stops the dashboard
            games[rid] = got
            if got["found"]:
                out.setdefault(match, {})[n] = got["found"]
    if games != old:
        try:
            replays._write(cache_path, json.dumps({"v": [RULES, replays.VERSION], "games": games}))
        except OSError:
            pass
    return out
