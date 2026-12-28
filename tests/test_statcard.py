"""The shareable stat card: periods, best deck, luck lines, and nothing about opponents on it."""
import datetime as dt
import json
import re

from arena_stat_tracker.accuracy.collect import AccuracyGame
from arena_stat_tracker.shuffle.collect import Draw
from arena_stat_tracker.tracker import dashboard, db, statcard
from tests.test_tracker import _day_ms, _rec

TODAY = dt.date(2026, 12, 28)       # a Monday


def _page_data(page):
    return json.loads(re.search(r'id="carddata">(.*?)</script>', page, re.S).group(1))


def test_periods_are_weeks_seasons_and_years():
    p = {x["key"]: x for x in statcard.periods(dt.date(2027, 1, 1))}      # a Friday
    assert (p["week"]["start"], p["week"]["dates"]) == (dt.date(2026, 12, 28), "Dec 28, 2026 - Jan 1, 2027")
    assert (p["lastweek"]["start"], p["lastweek"]["end"]) == (dt.date(2026, 12, 21), dt.date(2026, 12, 27))
    assert p["season"]["start"] == dt.date(2027, 1, 1) and p["lastseason"]["dates"] == "December 2026 season"
    assert (p["lastseason"]["start"], p["lastseason"]["end"]) == (dt.date(2026, 12, 1), dt.date(2026, 12, 31))
    assert (p["lastyear"]["start"], p["lastyear"]["end"]) == (dt.date(2026, 1, 1), dt.date(2026, 12, 31))


def _rows(deck, results):
    return [{"deck_name": deck, "my_archetype": "", "result": {"W": "win", "L": "loss"}[x]} for x in results]


def test_best_deck_prefers_a_big_sample_and_needs_five_matches():
    big, lucky = _rows("Steady", "W" * 60 + "L" * 40), _rows("Lucky", "WWWWL")
    assert statcard.best_deck(big + lucky)["name"] == "Steady"
    assert statcard.best_deck(big + _rows("One win", "W"))["label"] == "Best deck"
    few = statcard.best_deck(_rows("A", "WL") + _rows("B", "W"))
    assert (few["name"], few["label"]) == ("A", "Most played deck")
    assert statcard.best_deck(_rows("A", "WL"))["label"] == "My deck"


def test_streak_chance_is_exact():
    assert statcard.streak_p(1, 1) == 0.5
    assert statcard.streak_p(2, 3) == 3 / 8         # LLL, LLW, WLL
    assert statcard.streak_p(3, 2) == 0
    assert statcard.longest_streak("WLLLWLL", "L") == 3


def test_oddest_game_counts_only_first_fair_draws():
    r = _rec("m")
    r.draws = [Draw(1, i, True, True, 53 - i, 21 - i, i + 1) for i in range(8)] + [Draw(1, 9, True, False, 40, 5, 9)]
    calm = _rec("n")
    calm.draws = [Draw(1, i, i % 2 == 0, True, 53 - i, 21, i + 1) for i in range(6)]
    odd = statcard._oddest_game([calm, r])
    assert odd["big"] == "8 lands in my first 8 draws of a game" and "this many in about 1 in" in odd["sub"]
    assert 0 < odd["p"] < 0.01
    assert statcard._oddest_game([_rec("x")]) is None


def test_card_leaves_out_opponents_and_ids(tmp_path, monkeypatch):
    monkeypatch.setenv("ARENA_STATS_DATA_DIR", str(tmp_path))
    conn = db.connect(":memory:")
    recs = [_rec(f"secret-id-{i}", 1, "win" if i % 3 else "loss", _day_ms(21 + i % 6, 10 + i // 6), deck_name="</script>Bears",
                 opponent="NosyNeighbor#123", rank="Gold 2") for i in range(12)]
    db.sync_shuffle(conn, recs)
    db.sync_accuracy(conn, [AccuracyGame(r.match_id, 1, r.started_ms, "Ladder", "NosyNeighbor#123", r.result, r.result, True,
                                         my_deck_name="</script>Bears", guess={"answer": "Mono-Red Aggro", "settled": True})
                            for r in recs])
    data = dashboard.build_data(conn, TODAY)
    c = data["statcard"]["types"][0]["cards"]
    assert set(c) == {"lastweek", "season", "year"}         # nothing played yet this week, last season or last year
    assert (c["lastweek"]["wins"], c["lastweek"]["losses"], len(c["lastweek"]["results"])) == (8, 4, 12)
    assert c["lastweek"]["rank"] == "Gold 2" and c["lastweek"]["deck"]["name"] == "</script>Bears"
    got = _page_data(dashboard.render_html(data))
    assert got["types"][0]["cards"]["year"]["deck"]["name"] == "</script>Bears"
    text = json.dumps(got)
    for private in ("NosyNeighbor", "Mono-Red Aggro", "secret-id", str(recs[0].started_ms)):
        assert private not in text


def test_partial_damage_is_left_off():
    row = {"deck_name": "A", "my_archetype": "", "result": "win", "started_ms": 1, "ranked": 0, "rank": "", "on_play_g1": 1,
           "damage_done": 20, "damage_taken": 3, "games": 1, "damage_games": 1}
    assert statcard.card([row], [])["damage"] == 20
    assert statcard.card([row, {**row, "damage_done": None, "damage_games": 0}], [])["damage"] is None


def test_no_matches_yet():
    page = dashboard.render_html(dashboard.build_data(db.connect(":memory:"), TODAY))
    assert "No finished matches this year" in page and 'id="carddata"' not in page
