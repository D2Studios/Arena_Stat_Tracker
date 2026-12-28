from arena_stat_tracker.tracker import dashboard, highlights, replays


def _game(lives, result="win", creatures=()):
    """lives: [(turn, my life, opponent's life)]; I play the odd turns. Turns left out change nothing."""
    frames = [{"t": 0, "a": 0, "l": [20, 20], "mb": [], "ob": []}]
    for t, me, opp in lives:
        frames += [{"t": n, "a": n % 2} for n in range(frames[-1]["t"] + 1, t)]
        frames.append({"t": t, "a": t % 2, "l": [me, opp]})
    if creatures:
        frames[-1]["mb"] = [[i, 9, p, p, replays.CREATURE] for i, p in enumerate(creatures)]
    return {"v": replays.VERSION, "result": result, "reason": "Game", "frames": frames}


def _kinds(replay):
    h = highlights.find(replay)
    return {t["kind"] for t in h["tags"]} if h else set()


def test_ordinary_game_is_no_highlight():
    assert highlights.find(_game([(5, 20, 14), (9, 15, 6), (11, 15, 0)])) is None
    assert highlights.find(_game([(5, 1, 14)], "unfinished")) is None


def test_close_comeback():
    h = highlights.find(_game([(6, 8, 20), (8, 1, 20), (9, 1, 12), (11, 1, 0)]))
    assert [t["kind"] for t in h["tags"]] == ["Close call", "Comeback"] and h["title"] == "Won at 1 life"
    assert (h["from"], h["to"], h["speed"]) == (7, 11, 1300)


def test_giving_up_while_far_ahead_is_no_comeback():
    assert _kinds(_game([(6, 9, 20), (10, 9, 38)])) == set()


def test_huge_turn_adds_up_and_fast_win():
    g = _game([(3, 20, 18), (5, 20, 10), (5, 20, -4)])
    assert _kinds(g) == {"Huge turn", "Fast win"}
    assert "Fast win" not in _kinds(_game([(3, 20, 12)]))       # they conceded


def test_boards_and_life():
    base = [(9, 20, 10), (11, 45, 4)]
    assert _kinds(_game(base, creatures=[16])) == {"Giant creature", "Sky-high life"}
    assert _kinds(_game(base, creatures=[1] * 10)) == {"Army", "Sky-high life"}


def test_losses():
    assert _kinds(_game([(9, 4, 1), (10, 0, 1)], "loss")) == {"So close"}
    assert _kinds(_game([(9, 1, 20), (10, 0, 20)], "loss")) == set()
    assert _kinds(_game([(31, 4, 9), (32, 0, 9)], "loss")) == {"Marathon"}


def test_long_clip_keeps_the_ending():
    g = _game([(8, 1, 20)] + [(9, 1, 20 - i % 2) for i in range(400)] + [(10, 1, 0)])
    h = highlights.find(g)
    assert h["to"] == 10 and h["from"] == 10


def test_found_once_and_damaged_replays_skipped(tmp_path, monkeypatch):
    (tmp_path / "m-1-1.js").write_text(replays.dump(_game([(8, 1, 10), (9, 1, 0)])), encoding="utf-8")
    (tmp_path / "m-2-1.js").write_text("nonsense", encoding="utf-8")
    first = highlights.find_all(str(tmp_path))
    assert list(first) == ["m-1"] and first["m-1"][1]["title"] == "Won at 1 life"
    real = replays.load
    monkeypatch.setattr(replays, "load", lambda p: real(p) if "m-2" in p else (_ for _ in ()).throw(AssertionError("read again")))
    assert highlights.find_all(str(tmp_path)) == first


def test_dashboard_cards():
    row = {"started_ms": 0, "deck_name": "A & B", "my_archetype": "", "opp_deck": "", "best_of": 3, "match_id": "m-1"}
    h = highlights.find(_game([(8, 1, 10), (9, 1, 0)]))
    assert dashboard._highlights([row]) == ""
    page = dashboard._highlights([{**row, "highlights": {2: h}}])
    assert 'href="replay.html#m-1-2&amp;from=7"' in page and "game 2. A &amp; B<" in page
    assert 'href="replay.html#m-1-2&amp;from=7&amp;to=9&amp;speed=1300&amp;title=Won%20at%201%20life"' in page
