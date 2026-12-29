"""Rank forecast: about how many more ranked matches to Mythic at your win rate.

Where you are (tier and step), the steps per tier and the season's end all come from Arena's
own log, read again each time the dashboard is built and kept in ``<data dir>\\tracker\\rank.json``.
How far a win or loss moves you is not in the log, so it is written down here. Checked against
124 real ranked matches in a row-by-row replay (Dec 2026, Silver 2 to Platinum 2, all but one best of
one); every step came out right:

* Best of one: a win is 2 steps up to Gold and 1 step in Platinum and Diamond. A loss is 1 step.
* Best of three: a win is 2 steps and a loss is 2 steps. (One win seen; the loss is from
  https://draftsim.com/mtg-arena-ranking-system/, March 2026.)
* Bronze losses cost nothing (same source), and you never drop out of a rank (Gold to Silver).
* After moving up a tier, your first 3 losses there can't drop you back out of it.

Every ranked Constructed queue moves the same rank. Free and local.
"""

from __future__ import annotations

import datetime as dt
import json
import math
import os
import re
import sqlite3
from functools import lru_cache
from typing import Iterable, Optional

from .. import paths
from . import db
from .history import match_rows

RANKS = ("Bronze", "Silver", "Gold", "Platinum", "Diamond")
STEPS = 6                   # per tier, when the log hasn't said
PROTECTED_LOSSES = 3        # after moving up a tier
MAX_MATCHES = 1000          # look no further than this
MIN_MATCHES = 10            # fewer ranked matches than this: no win rate to go by
SEASON_ENOUGH = 20          # fewer than this in the season: use the last LAST_N ranked matches
LAST_N = 50
PACE_DAYS = 14
TABLE_RATES = (0.50, 0.52, 0.55, 0.60, 0.65)

DEFAULT_TIERS = tuple((r, lvl, STEPS) for r in RANKS for lvl in (4, 3, 2, 1))


# ---------------- where you are: read from the log ----------------
def rank_path() -> str:
    return os.path.join(os.path.dirname(db.db_path()), "rank.json")


def _tiers(details: dict) -> list:
    """[rank, tier, steps] in climbing order. Arena leaves the name out for Bronze (its zero value)."""
    out = []
    for t in details.get("constructedRankInfo") or []:
        name = t.get("rankClass") or "Bronze"
        if name in RANKS and t.get("level") and t.get("steps"):
            out.append([name, t["level"], t["steps"]])
    return out if len(out) == len(DEFAULT_TIERS) else []


def scan_log(lines: Iterable[str]) -> Optional[dict]:
    """The last rank Arena reported in a log, and the matches finished after it (their result isn't
    in that rank yet). Only looks at the few lines that matter, so a big log takes well under a second."""
    rank, season, tiers, after, want = None, {}, [], [], ""
    for line in lines:
        if want:
            if line.startswith("{"):
                try:
                    d = json.loads(line)
                except ValueError:
                    d = {}
                if want == "rank" and (d.get("constructedClass") or d.get("constructedLevel")):
                    rank, after = d, []
                elif want == "season" and d.get("currentSeason"):
                    season, tiers = d["currentSeason"], _tiers(d)
            want = ""
        if line.startswith("<== RankGetCombinedRankInfo"):
            want = "rank"
        elif line.startswith("<== RankGetSeasonAndRankDetails"):
            want = "season"
        elif "MatchGameRoomStateType_MatchCompleted" in line:
            m = re.search(r'"matchId"\s*:\s*"([^"]+)"', line)
            if m and m.group(1) not in after:
                after.append(m.group(1))
    if rank is None:
        return None
    same = season.get("seasonOrdinal") == rank.get("constructedSeasonOrdinal")
    return {"rank": rank.get("constructedClass") or "Bronze", "tier": rank.get("constructedLevel") or 0,
            "step": rank.get("constructedStep") or 0, "season": rank.get("constructedSeasonOrdinal"),
            "season_start": season.get("seasonStartTime", "") if same else "",
            "season_end": season.get("seasonEndTime", "") if same else "",
            "tiers": tiers, "after": after}


def read_rank(logs: Optional[list[str]] = None) -> Optional[dict]:
    """Your rank from Arena's newest log that has one, else the one saved last time."""
    path = rank_path()
    saved = None
    try:
        with open(path, encoding="utf-8") as fh:
            saved = json.load(fh)
    except (OSError, ValueError):
        pass
    for log in logs or [paths.player_log(), paths.player_prev_log()]:
        try:
            with open(log, encoding="utf-8", errors="replace") as fh:
                found = scan_log(fh)
        except OSError:
            continue
        if not found:
            continue
        if saved and saved.get("season") == found["season"]:     # not every log repeats these
            for k in ("season_start", "season_end", "tiers"):
                found[k] = found[k] or saved.get(k)
        if found != saved:
            try:
                os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
                with open(path + ".tmp", "w", encoding="utf-8") as fh:
                    json.dump(found, fh)
                paths.replace_file(path + ".tmp", path)
            except OSError:
                pass
        return found
    return saved


# ---------------- the ladder ----------------
def move(state: tuple[int, int], won: bool, best_of: int, tiers: tuple = DEFAULT_TIERS) -> Optional[tuple[int, int]]:
    """(steps climbed from Bronze 4, losses still protected) after one match; None = Mythic."""
    pos, safe = state
    starts, total = _starts(tiers)
    i = _tier_at(pos, starts)
    rank = tiers[i][0]
    if won:
        new = pos + (2 if best_of > 1 or rank in ("Bronze", "Silver", "Gold") else 1)
        if new >= total:
            return None
        return new, (PROTECTED_LOSSES if _tier_at(new, starts) > i else safe)
    if rank == "Bronze":
        return pos, safe
    new = pos - (2 if best_of > 1 else 1)
    floor = starts[i] if safe else starts[next(k for k, t in enumerate(tiers) if t[0] == rank)]
    new = max(new, floor)
    return new, (0 if _tier_at(new, starts) < i else max(0, safe - 1))


@lru_cache(maxsize=8)
def _starts(tiers: tuple) -> tuple[tuple[int, ...], int]:
    out, n = [], 0
    for t in tiers:
        out.append(n)
        n += t[2]
    return tuple(out), n


def _tier_at(pos: int, starts: tuple[int, ...]) -> int:
    return max(i for i, s in enumerate(starts) if s <= pos)


def position(rank: str, tier: int, step: int, tiers: tuple = DEFAULT_TIERS) -> Optional[int]:
    starts, _ = _starts(tiers)
    for s, t in zip(starts, tiers):
        if (t[0], t[1]) == (rank, tier):
            return s + min(step, t[2] - 1)
    return None


@lru_cache(maxsize=256)
def reach_odds(pos: int, winrate: float, best_of: int = 1, tiers: tuple = DEFAULT_TIERS,
               limit: int = MAX_MATCHES) -> tuple[float, ...]:
    """Chance of having reached Mythic within 0, 1, 2... matches. Exact, no random simulation.
    Stops early once 9 in 10 climbs are done. Protection left from before isn't known: counts as none."""
    probs = {(pos, 0): 1.0}
    nxt: dict = {}
    done, out = 0.0, [0.0]
    while len(out) <= limit and done < 0.9:
        new: dict = {}
        for st, p in probs.items():
            if st not in nxt:
                nxt[st] = (move(st, True, best_of, tiers), move(st, False, best_of, tiers))
            w, l = nxt[st]
            if w is None:
                done += p * winrate
            else:
                new[w] = new.get(w, 0.0) + p * winrate
            new[l] = new.get(l, 0.0) + p * (1 - winrate)
        probs = new
        out.append(done)
    return tuple(out)


def matches_for(odds: tuple[float, ...], share: float) -> Optional[int]:
    """Matches until this share of climbs have made it; None = more than were looked at."""
    return next((n for n, p in enumerate(odds) if p >= share), None)


# ---------------- the forecast ----------------
def _utc(s: str) -> Optional[dt.datetime]:
    try:
        return dt.datetime.fromisoformat(s[:19]).replace(tzinfo=dt.timezone.utc) if s else None
    except ValueError:
        return None


def forecast(conn: sqlite3.Connection, info: Optional[dict], now: Optional[dt.datetime] = None) -> dict:
    """``state``: none (no rank seen), new_season, new_player, mythic, few (too few matches), ok."""
    now = now or dt.datetime.now(dt.timezone.utc)
    if not info:
        return {"state": "none"}
    end, start = _utc(info.get("season_end") or ""), _utc(info.get("season_start") or "")
    if end and now >= end:
        return {"state": "new_season"}
    if info["rank"] == "Mythic":
        return {"state": "mythic"}
    tiers = tuple(tuple(t) for t in info.get("tiers") or ()) or DEFAULT_TIERS
    pos = position(info["rank"], info["tier"], info["step"], tiers)
    if pos is None:             # Spark, the new player rank below Bronze
        return {"state": "new_player"}
    rows = [r for r in match_rows(conn, ranked_only=True) if r["result"] in ("win", "loss")]
    by_id = {r["match_id"]: r for r in rows}
    state: Optional[tuple[int, int]] = (pos, 0)
    for mid in info.get("after") or []:         # finished since Arena last reported the rank
        r = by_id.get(mid)
        if r and state:
            state = move(state, r["result"] == "win", r["best_of"], tiers)
    if state is None:
        return {"state": "mythic"}
    pos = state[0]
    starts, total = _starts(tiers)
    i = _tier_at(pos, starts)

    since_ms = start.timestamp() * 1000 if start else 0
    season = [r for r in rows if start and (r["started_ms"] or 0) >= since_ms]
    recent, basis = (season, "this season") if len(season) >= SEASON_ENOUGH else (rows[:LAST_N], "recent")
    best_of = 3 if sum(r["best_of"] > 1 for r in recent) * 2 > len(recent) else 1
    same = [r for r in recent if (r["best_of"] > 1) == (best_of > 1)]
    wins = sum(r["result"] == "win" for r in same)
    out = {"state": "ok", "rank": tiers[i][0], "tier": tiers[i][1], "step": pos - starts[i], "tier_steps": tiers[i][2],
           "steps_left": total - pos, "best_of": best_of, "basis": basis, "wins": wins, "losses": len(same) - wins,
           "season_end": end, "pace": 0.0, "matches_left": None}
    if end and rows:
        # Your pace: ranked matches a day lately, counted from your first one if that's more recent.
        begin = max(now.timestamp() - PACE_DAYS * 86400, since_ms / 1000, (rows[-1]["started_ms"] or 0) / 1000 if not start else 0)
        days = max((now.timestamp() - begin) / 86400, 1.0)
        n = sum((r["started_ms"] or 0) / 1000 >= begin for r in rows)
        out["pace"] = n / days
        if out["pace"] >= 0.5:
            out["matches_left"] = int(out["pace"] * (end - now).total_seconds() / 86400)

    def row(rate: float) -> dict:
        odds = reach_odds(pos, rate, best_of, tiers)
        left = out["matches_left"]
        return {"winrate": rate, "median": matches_for(odds, 0.5), "low": matches_for(odds, 0.1),
                "high": matches_for(odds, 0.9),
                "by_end": None if left is None else odds[min(left, len(odds) - 1)]}
    out["table"] = [row(x) for x in TABLE_RATES]
    if len(same) < MIN_MATCHES:
        out["state"] = "few"
    else:
        out["mine"] = row(round(wins / len(same), 3))
    return out


# ---------------- words ----------------
def about(n: Optional[int]) -> str:
    """A forecast isn't exact, so neither is the number: 7, 45, 230, "over 1,000"."""
    if n is None:
        return f"over {MAX_MATCHES:,}"
    return str(n if n < 20 else 5 * round(n / 5) if n < 100 else 10 * round(n / 10))


def chance(p: float) -> str:
    return "under 1%" if p < 0.01 else "about 90% or more" if p >= 0.9 else f"{100 * p:.0f}%"


def _dates(f: dict) -> str:
    d = f["season_end"].astimezone()
    return f"{d:%b} {d.day}"


def short_line(f: dict) -> str:
    """For the Overview's Rank tile."""
    if f["state"] != "ok":
        return ""
    n = about(f["mine"]["median"])
    return f"{'About ' + n if f['mine']['median'] else n.capitalize()} more matches to Mythic"


def lines(f: dict) -> list[str]:
    """The forecast in plain sentences, the main one first."""
    st = f["state"]
    if st != "ok" and st != "few":
        return [{"none": "No forecast yet. Open Arena once with the tracker running, so it can read your rank.",
                 "new_season": "The last season is over. Open Arena to get your new starting rank.",
                 "new_player": "The forecast starts once you reach Bronze.",
                 "mythic": "You're in Mythic. No more climbing until the next season."}[st]]
    where = (f"You're at {f['rank']} {f['tier']}, step {f['step']} of {f['tier_steps']}: "
             f"{f['steps_left']} steps below Mythic.")
    if st == "few":
        return [f"Play at least {MIN_MATCHES} ranked matches to get a forecast for your own win rate.", where]
    m, kind = f["mine"], f"Bo{f['best_of']}"
    n = f["wins"] + f["losses"]
    basis = f"{f['wins']}-{f['losses']} in ranked {kind} this season" if f["basis"] == "this season" \
        else f"{f['wins']}-{f['losses']} in your last {n} ranked {kind} matches"
    if m["median"] is None:
        out = [f"More than {MAX_MATCHES:,} matches to Mythic at your {100 * m['winrate']:.0f}% win rate ({basis})."]
    else:
        out = [f"About {about(m['median'])} more {kind} matches to Mythic at your {100 * m['winrate']:.0f}% win rate ({basis}).",
               f"With luck it could take {about(m['low'])}, or {about(m['high'])} without."]
    out.append(where)
    if m["by_end"] is not None:
        out.append(f"The season ends {_dates(f)}, and ranks drop back then. At your pace of {f['pace']:.0f} ranked matches a day, that leaves about "
                   f"{f['matches_left']} more. Chance of Mythic by then: {chance(m['by_end'])}.")
    elif f["season_end"]:
        out.append(f"The season ends {_dates(f)}, and ranks drop back then.")
    return out


def render(f: dict) -> str:
    out = ["", *lines(f)]
    if f.get("table"):
        out.append("")
        out += [f"  {100 * r['winrate']:.0f}% wins: {about(r['median'])} matches" for r in f["table"]]
    return "\n".join(out)
