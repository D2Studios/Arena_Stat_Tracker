import datetime as dt
import json

import pytest

from arena_stat_tracker.shuffle.collect import rank_label
from arena_stat_tracker.tracker import db, forecast as fc
from arena_stat_tracker.tracker.dashboard import build_data, render_html
from tests.test_tracker import _rec

UTC = dt.timezone.utc
NOW = dt.datetime(2026, 12, 20, 12, tzinfo=UTC)
SEASON = {"seasonOrdinal": 96, "seasonStartTime": "2026-11-30T20:05:00", "seasonEndTime": "2026-12-31T20:00:00"}


def _rank(**kw):
    return ["<== RankGetCombinedRankInfo(ab-1)\n", json.dumps({"constructedSeasonOrdinal": 96, **kw}) + "\n"]


def _over(mid):
    return ['{ "x": { "stateType": "MatchGameRoomStateType_MatchCompleted", "finalMatchResult": { "matchId": "%s" } } }\n' % mid]


def _details():
    tiers = [{"rankClass": "Spark", "level": 1, "steps": 5}]
    tiers += [{**({} if r == "Bronze" else {"rankClass": r}), "level": lvl, "steps": 6} for r in fc.RANKS for lvl in (4, 3, 2, 1)]
    return ["<== RankGetSeasonAndRankDetails(cd-2)\n",
            json.dumps({"currentSeason": SEASON, "constructedRankInfo": tiers + [{"rankClass": "Mythic", "level": 1, "steps": 1}]}) + "\n"]


def _at(rank, tier, step=0):
    return fc.position(rank, tier, step)


def _db(wins, losses, event="Ladder", best_of=1):
    conn = db.connect(":memory:")
    recs = []
    for i in range(wins + losses):
        ms = int((NOW - dt.timedelta(hours=6 * (i + 1))).timestamp() * 1000)
        r = _rec(f"m{i}", result="win" if i < wins else "loss", ms=ms, event=event, rank="Platinum 2")
        r.best_of = best_of
        recs.append(r)
    db.sync_shuffle(conn, recs)
    return conn


INFO = {"rank": "Platinum", "tier": 2, "step": 2, "season": 96, "season_start": SEASON["seasonStartTime"],
        "season_end": SEASON["seasonEndTime"], "tiers": [], "after": []}


def test_scan_log_takes_the_last_rank_and_what_came_after():
    log = _rank(constructedClass="Gold", constructedLevel=1, constructedStep=4) + _details() + _over("a") \
        + _rank(constructedClass="Platinum", constructedLevel=4) + _over("b") + _over("b")
    got = fc.scan_log(log)
    assert (got["rank"], got["tier"], got["step"], got["after"]) == ("Platinum", 4, 0, ["b"])
    assert got["season_end"] == "2026-12-31T20:00:00"
    assert tuple(map(tuple, got["tiers"])) == fc.DEFAULT_TIERS
    assert fc.scan_log(["nothing\n"]) is None


def test_bronze_has_no_name_in_the_log():
    assert fc.scan_log(_rank(constructedLevel=4))["rank"] == "Bronze"
    assert rank_label({"constructedLevel": 3}) == "Bronze 3"
    assert rank_label({}) == ""


def test_read_rank_is_kept_when_the_log_is_gone(tmp_path, monkeypatch):
    monkeypatch.setattr(fc, "rank_path", lambda: str(tmp_path / "t" / "rank.json"))
    log = tmp_path / "Player.log"
    log.write_text("".join(_details() + _rank(constructedClass="Gold", constructedLevel=2)))
    first = fc.read_rank([str(log)])
    assert first["rank"] == "Gold"
    assert fc.read_rank([str(tmp_path / "none.log")]) == first
    log.write_text("".join(_rank(constructedClass="Gold", constructedLevel=1)))   # without the season details
    again = fc.read_rank([str(log)])
    assert again["tier"] == 1 and again["season_end"] and again["tiers"]


def test_steps_seen_in_real_matches():
    m = fc.move
    assert m((_at("Gold", 2, 4), 0), True, 1) == (_at("Gold", 1), 3)
    assert m((_at("Gold", 3, 5), 0), True, 1) == (_at("Gold", 2, 1), 3)              # the extra step carries over
    assert m((_at("Silver", 1, 5), 0), True, 1) == (_at("Gold", 4, 1), 3)
    assert m((_at("Platinum", 4, 5), 0), True, 1) == (_at("Platinum", 3), 3)
    assert m((_at("Platinum", 3, 3), 0), True, 3) == (_at("Platinum", 3, 5), 0)      # Bo3
    assert m((_at("Platinum", 3, 3), 0), False, 3) == (_at("Platinum", 3, 1), 0)
    assert m((_at("Gold", 4), 0), False, 1) == (_at("Gold", 4), 0)                   # never out of a rank
    assert m((_at("Bronze", 2, 3), 0), False, 1) == (_at("Bronze", 2, 3), 0)
    assert m((_at("Diamond", 1, 5), 0), True, 1) is None
    s = (_at("Silver", 1), 3)                                                        # just moved up
    for _ in range(3):
        s = m(s, False, 1)
        assert s[0] == _at("Silver", 1)
    assert m(s, False, 1) == (_at("Silver", 2, 5), 0)


def test_odds():
    sure = fc.reach_odds(_at("Diamond", 1), 1.0)
    assert fc.matches_for(sure, 0.5) == 6
    assert fc.matches_for(fc.reach_odds(_at("Diamond", 1), 1.0, 3), 0.5) == 3
    one = fc.reach_odds(_at("Diamond", 1, 5), 0.6)
    assert one[:2] == (0.0, pytest.approx(0.6))
    mid = [fc.matches_for(fc.reach_odds(_at("Platinum", 2, 2), p), 0.5) for p in (0.5, 0.55, 0.65)]
    assert mid == sorted(mid, reverse=True)
    assert fc.matches_for(fc.reach_odds(0, 0.3), 0.5) is None


def test_forecast_uses_this_season_and_pace():
    f = fc.forecast(_db(24, 16), INFO, NOW)
    assert (f["state"], f["wins"], f["losses"], f["steps_left"], f["best_of"]) == ("ok", 24, 16, 34, 1)
    assert f["pace"] == pytest.approx(40 / 14) and f["matches_left"] == 32
    text = " ".join(fc.lines(f))
    assert "60% win rate (24-16 in ranked Bo1 this season)" in text and "The season ends Dec 31" in text
    assert fc.short_line(f).startswith("About ")


def test_matches_after_the_last_rank_count():
    f = fc.forecast(_db(24, 16), {**INFO, "after": ["m0", "m1", "m39", "unknown"]}, NOW)
    assert f["steps_left"] == 34 - 2 + 1


def test_bo3_players_get_a_bo3_forecast():
    f = fc.forecast(_db(24, 16, "Traditional_Ladder", 3), INFO, NOW)
    assert f["best_of"] == 3 and "Bo3 matches" in fc.lines(f)[0]


@pytest.mark.parametrize("info,state", [
    (None, "none"), ({**INFO, "rank": "Mythic"}, "mythic"), ({**INFO, "rank": "Spark"}, "new_player"),
    ({**INFO, "season_end": "2026-12-19T20:00:00"}, "new_season"), (INFO, "few")])
def test_other_states_have_words_and_a_page(info, state):
    conn = _db(3, 2)
    f = fc.forecast(conn, info, NOW)
    assert f["state"] == state and fc.lines(f) and fc.render(f) and fc.short_line(f) == ""
    assert "Forecast to Mythic" in render_html({**build_data(conn), "forecast": f})


def test_dashboard_shows_the_forecast():
    conn = _db(24, 16)
    page = render_html({**build_data(conn), "forecast": fc.forecast(conn, INFO, NOW)})
    assert "Yours: 60%" in page and "more matches to Mythic</div>" in page
