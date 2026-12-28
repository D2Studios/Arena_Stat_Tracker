"""Stream overlay: what it counts, the rank it shows and the files OBS reads."""
import datetime as dt
import json

import pytest

from arena_stat_tracker.logreader.parser import LogParser
from arena_stat_tracker.logreader.report import tracker_snapshot
from arena_stat_tracker.shuffle.collect import GameRecord, ShuffleTracker, rank_label
from arena_stat_tracker.tracker import db, stream

NOW = dt.datetime(2026, 12, 28, 20, 0)
SETTINGS = {**stream.DEFAULTS, "on": True}


def _ms(t):
    return int(t.timestamp() * 1000)


def _rec(mid, hours_ago, result="win", event="Ladder", gn=1, match_result=None, best_of=1, rank="Gold 2"):
    return GameRecord(mid, gn, _ms(NOW - dt.timedelta(hours=hours_ago)), event, best_of, True, result,
                      match_result or result, [1] * 60, deck_lands=24, rank=rank if "Ladder" in event else "")


def _build(recs, snap=None, now=NOW, **settings):
    conn = db.connect(":memory:")
    db.sync_shuffle(conn, recs)
    return stream.build(conn, {**SETTINGS, **settings}, snap, _ms(now))


GAMES = [_rec("old", 24 * 40), _rec("month", 24 * 5, "loss"), _rec("morning", 9),
         _rec("s1", 3, "loss"), _rec("s2", 2, event="Play"), _rec("s3", 1)]


def test_record_and_streak_per_scope():
    d = _build(GAMES)
    assert (d["wins"], d["losses"], d["pct"], d["streak"], d["label"]) == (2, 1, 67, "W2", "This session")
    d = _build(GAMES, scope="today")
    assert (d["wins"], d["losses"]) == (3, 1)
    d = _build(GAMES, scope="month")
    assert (d["wins"], d["losses"]) == (3, 2)
    d = _build(GAMES, ranked_only=True)
    assert (d["wins"], d["losses"], d["streak"]) == (1, 1, "W1")


def test_new_session_and_reset_start_from_zero():
    d = _build(GAMES, now=NOW + dt.timedelta(hours=2))
    assert (d["wins"], d["losses"], d["pct"], d["streak"]) == (0, 0, None, "")
    d = _build(GAMES, since_ms=_ms(NOW - dt.timedelta(hours=1.5)))
    assert (d["wins"], d["losses"]) == (1, 0)


def test_best_of_three_counts_when_it_is_over():
    bo3 = [_rec("b", 0.5, "win", "Traditional_Ladder", 1, "unfinished", 3)]
    assert _build(bo3, {"match_id": "b", "in_game": False})["wins"] == 0
    assert _build(bo3, {"match_id": "other"})["wins"] == 1      # abandoned: judged by its games
    done = [_rec("b", 0.5, r, "Traditional_Ladder", n, "win", 3) for n, r in enumerate(["win", "loss", "win"], 1)]
    d = _build(done, {"match_id": "b", "in_game": False})
    assert (d["wins"], d["losses"]) == (1, 0)


def test_rank_from_arena_else_from_this_months_matches():
    live = {"my_rank": {"rank": "Platinum 4", "step": 1, "steps": 6}}
    d = _build(GAMES, live)
    assert (d["rank"], d["step"], d["steps"]) == ("Platinum 4", 1, 6)
    assert _build(GAMES)["rank"] == "Gold 2"
    assert _build(GAMES, now=dt.datetime(2027, 1, 1, 12))["rank"] == ""     # the season reset


def _rank_events(**info):
    lines = ["<== RankGetSeasonAndRankDetail(a)",
             json.dumps({"constructedRankInfo": [{"level": 4, "steps": 6}, {"rankClass": "Gold", "level": 1, "steps": 4}]}),
             "<== RankGetCombinedRankInfo(b)", json.dumps(info)]
    return LogParser().parse_lines(lines)


@pytest.mark.parametrize("info,want", [
    ({"constructedClass": "Gold", "constructedLevel": 1, "constructedStep": 3}, {"rank": "Gold 1", "step": 3, "steps": 4}),
    ({"constructedClass": "Diamond", "constructedLevel": 2}, {"rank": "Diamond 2", "step": 0, "steps": 6}),
    ({"constructedLevel": 4, "constructedStep": 2}, {"rank": "Bronze 4", "step": 2, "steps": 6}),
    ({"constructedClass": "Mythic", "constructedLevel": 1, "constructedPercentile": 91.4}, {"rank": "Mythic 91%"}),
    ({"constructedClass": "Mythic", "constructedLeaderboardPlace": 812}, {"rank": "Mythic #812"}),
])
def test_rank_progress_reaches_the_snapshot(info, want):
    t, heard = ShuffleTracker(), []
    t.on(lambda what, tr: heard.append((what, tracker_snapshot(tr, None)["my_rank"])))
    for ev in _rank_events(**info):
        t.feed(ev)
    assert heard == [("state", want)]
    assert rank_label({}) == ""


def test_updater_writes_only_when_something_changed(tmp_path, monkeypatch):
    monkeypatch.setenv("ARENA_STATS_DATA_DIR", str(tmp_path))
    conn = db.connect()
    db.sync_shuffle(conn, GAMES[:-1])
    up = stream.Updater()
    now = _ms(NOW)
    assert not up.tick(now) and not (tmp_path / "tracker" / "stream-overlay.html").exists()    # off by default
    (tmp_path / "tracker" / "app.json").write_text('{"deck_guess": true}')
    stream.save_settings(on=True)
    assert json.loads((tmp_path / "tracker" / "app.json").read_text())["deck_guess"] is True
    assert up.tick(now) and not up.tick(now)
    js = (tmp_path / "tracker" / "stream-overlay.js").read_text()
    assert js.startswith("overlay({") and '"wins": 1' in js
    assert '"wins": 1' in (tmp_path / "tracker" / "stream-overlay.html").read_text()
    db.sync_shuffle(conn, GAMES)
    assert up.tick(now) and '"wins": 2' in (tmp_path / "tracker" / "stream-overlay.js").read_text()
    stream.save_settings(on=False)      # OBS keeps the page open: it has to hear that it's off
    assert up.tick(now) and '"on": false' in (tmp_path / "tracker" / "stream-overlay.js").read_text()


def test_overlay_never_has_opponent_information():
    snap = {"match_id": "x", "opponent": {"name": "Zed"}, "opponent_guess": {"archetypes": [{"name": "Mono-Red"}]}}
    page = stream.render_page(_build(GAMES, snap))
    assert "Zed" not in page and "Mono-Red" not in page
