import random

from arena_stat_tracker.shuffle.collect import Draw, GameRecord, Hand, save_records
from arena_stat_tracker.tracker import cardstats, db
from arena_stat_tracker.tracker.cli import main as history_main
from arena_stat_tracker.tracker.dashboard import build_data, render_html

LAND, BEAR, BOLT, BOLT2, CAT = 1, 2, 3, 4, 5
NAMES = {LAND: ("Forest", True), BEAR: ("Bear", False), BOLT: ("Bolt <3", False), BOLT2: ("Bolt <3", False),
         CAT: ("Cat", False)}
DECK = [LAND] * 24 + [BEAR] * 32 + [BOLT] * 2 + [BOLT2] * 2


def info(grp):
    return NAMES.get(grp, ("", None))


def _game(i, result="win", hand=None, draws=(), deck=None, bottomed=(), gn=1, name="Bears", event="Ladder"):
    r = GameRecord(f"m{i}", gn, 1_000 * (i + 1), event, 1, True, result, result, list(deck or DECK), deck_name=name)
    r.hands = [Hand(list(hand or [LAND] * 3 + [BEAR] * 4), 3, 0)]
    r.bottomed = list(bottomed)
    r.draws = [Draw(g, 2, g == LAND, True) for g in draws]
    return r


def _row(decks, card, deck=0):
    return next(c for c in decks[deck]["cards"] if c["card"] == card)


def test_drawn_is_kept_hand_less_bottomed_plus_draws():
    r = _game(1, hand=[LAND] * 3 + [BEAR] * 2 + [BOLT, CAT], bottomed=[BOLT], draws=[BEAR, LAND])
    assert cardstats.cards_seen(r) == {LAND: 4, BEAR: 3, CAT: 1}
    r.library_log = [["remove", BOLT, 3]]       # fetched, not drawn
    assert BOLT not in cardstats.cards_seen(r)


def test_counts_games_by_card_name_without_lands():
    games = [_game(1, draws=[BOLT, BOLT2]), _game(2, "loss", draws=[BOLT2]), _game(3),
             _game(4, "unfinished", draws=[BOLT])]
    d = cardstats.card_stats(games, info)
    assert [c["card"] for c in d[0]["cards"]] == ["Bear", "Bolt <3"] and d[0]["games"] == 3
    bolt = _row(d, "Bolt <3")
    assert (bolt["drawn"], bolt["wins"], bolt["losses"], bolt["games"], bolt["copies"]) == (2, 1, 1, 3, 4)
    assert bolt["winrate"] is None and not bolt["enough"]       # far too few games
    assert "Too early" in cardstats.verdict(d[0])


def test_card_counts_only_in_games_it_was_in_the_deck():
    new = DECK[:-4] + [CAT] * 4
    games = [_game(1, draws=[BOLT]), _game(2, deck=new, draws=[CAT]), _game(3, "loss", deck=DECK, gn=2)]
    games[2].match_id, games[2].started_ms = "m2", games[1].started_ms      # sideboarded game 2
    d = cardstats.card_stats(games, info)
    assert _row(d, "Cat")["games"] == 1 and _row(d, "Bolt <3")["games"] == 2
    assert _row(d, "Cat")["copies"] == 4 and _row(d, "Bolt <3")["copies"] == 0      # latest list is game 1's


def test_long_games_alone_do_not_make_a_card_look_good():
    """Winners see more cards here, so a card that does nothing wins more when drawn."""
    rnd = random.Random(3)
    low = trials = 0
    plain = 0.0
    for _ in range(300):
        games = []
        for _ in range(80):
            won = rnd.random() < 0.5
            q = cardstats.chance_seen(60, 4, 16 if won else 10)
            games.append((won, rnd.random() < q, q))
        usual, p = cardstats.no_effect_p(games)
        drawn = [w for w, d, _ in games if d]
        plain += sum(drawn) / len(drawn) - usual
        low, trials = low + (p < 0.05), trials + 1
    assert abs(plain / trials) < 0.01           # measured against usual, no lean
    assert low / trials < 0.09                  # about 5% false alarms


def test_exact_and_normal_odds_agree(monkeypatch):
    rnd = random.Random(5)
    games = [(rnd.random() < 0.5, rnd.random() < 0.5, 0.5) for _ in range(200)]
    exact = cardstats.no_effect_p(games)[1]
    monkeypatch.setattr(cardstats, "EXACT_GAMES", 10)
    assert abs(exact - cardstats.no_effect_p(games)[1]) < 0.08
    assert cardstats.no_effect_p([(True, True, 1.0), (False, True, 1.0)]) == (0.5, None)    # always drawn
    assert cardstats.no_effect_p([(True, True, 0.5)] * 9)[1] is None                        # never lost


def test_a_real_effect_is_called_out():
    games = [_game(i, "win" if i % 2 else "loss", draws=[BOLT if i % 2 else BEAR] * 3) for i in range(60)]
    d = cardstats.card_stats(games, info)
    bolt = _row(d, "Bolt <3")
    assert bolt["clear"] and bolt["winrate"] == 1 and bolt["low"] < 0.95
    assert "Bolt <3 (above usual)" in cardstats.verdict(d[0])


def test_dashboard_section_per_deck():
    conn = db.connect(":memory:")
    db.sync_shuffle(conn, [_game(i, "win" if i % 3 else "loss", draws=[BOLT] if i % 2 else []) for i in range(50)]
                    + [_game(99, name='Cats "R" us')])
    page = render_html(build_data(conn, card_info=info))
    assert 'id="cards"' in page and "Bolt &lt;3" in page and "Bolt <3" not in page
    assert 'data-deck="Bears">' in page and 'data-deck="Cats &quot;R&quot; us" hidden>' in page
    assert "Likely range" in page and "Drawn in fewer than 20 games" in page
    assert "No finished games with a known deck yet" in render_html(build_data(db.connect(":memory:"), card_info=info))


def test_cli_cards_view(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("ARENA_STATS_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(cardstats, "card_info", lambda: info)
    save_records([_game(1, draws=[BOLT])], str(tmp_path / "shuffle" / "games.json"))
    assert history_main(["cards", "--deck", "Bears"]) == 0
    assert "Bolt <3" in capsys.readouterr().out
