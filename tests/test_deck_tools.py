"""Comparing deck versions, Insights, What-if and Export."""
import csv
import io
import itertools
import json
import math
import random
import shutil
import sqlite3
import subprocess

import pytest

from arena_stat_tracker.cards import Card, CardDB
from arena_stat_tracker.shuffle.collect import GameRecord, Hand, save_records
from arena_stat_tracker.tracker import db, export, insights, versions, whatif
from arena_stat_tracker.tracker.cli import main as history_main
from arena_stat_tracker.tracker.dashboard import build_data, render_html

LAND, BEAR, CAT, DUAL = 1, 2, 3, 4
NAMES = {LAND: ("Forest", True), BEAR: ("Bear", False), CAT: ("Cat <3", False), DUAL: ("Dual", True)}
V1 = [LAND] * 24 + [BEAR] * 36
V2 = [LAND] * 24 + [BEAR] * 32 + [CAT] * 4


def info(grp):
    return NAMES.get(grp, ("", None))


def _rec(i, result, deck, name="Bears", lands=3, opponent="Secret#123"):
    r = GameRecord(f"m{i}", 1, 1_700_000_000_000 + i * 600_000, "Ladder", 1, i % 2 == 0, result, result, list(deck), deck_name=name)
    r.hands = [Hand([LAND] * lands + [BEAR] * (7 - lands), lands, 0)]
    r.opponent, r.rank = opponent, "Gold 4"
    return r


def _conn(recs, opp=lambda i: ""):
    conn = db.connect(":memory:")
    db.sync_shuffle(conn, recs)
    for i, r in enumerate(recs):
        conn.execute("UPDATE games SET opp_deck = ?, opp_deck_settled = 1 WHERE match_id = ?", (opp(i) or None, r.match_id))
    return conn


# ---------------- versions ----------------
def test_gap_p_is_fishers_exact_test():
    assert versions.gap_p(3, 1, 1, 3) == pytest.approx(34 / 70)       # the textbook tea-tasting table
    assert versions.gap_p(10, 0, 0, 10) == pytest.approx(2 / math.comb(20, 10))
    assert versions.gap_p(5, 5, 5, 5) == 1.0
    assert versions.gap_p(0, 0, 3, 1) is None and versions.gap_p(4, 0, 3, 0) is None


def test_versions_side_by_side():
    recs = [_rec(i, "win" if i % 3 else "loss", V1) for i in range(12)] + [_rec(i, "loss", V2) for i in range(12, 20)]
    d, = versions.deck_versions(_conn(recs, lambda i: "Mono-Red" if i % 2 else ""), lambda g: info(g)[0])
    a, b = d["versions"]
    assert (a["all"], b["all"]) == ([8, 4], [0, 8]) and versions.default_pair(d["versions"]) == (0, 1)
    c = versions.compare(a, b)
    assert c["changes"] == "+4 Cat <3, -4 Bear"
    assert "may really differ" in c["verdict"] and c["rows"][0]["off"]
    red = next(r for r in c["rows"] if r["name"] == "vs Mono-Red")
    assert red["old"] == [4, 2] and red["new"] == [0, 4] and red["luck"] == ""      # 4 matches is too few
    assert "Cat <3" not in versions.compare_html(d, "k")
    assert "Too early" in versions.verdict({**a, "all": [1, 0]}, b)


def test_only_the_most_played_versions_and_the_latest_are_kept():
    recs, n = [], 0
    for v in range(20):
        for _ in range(1 + (v < 11)):
            recs.append(_rec(n, "win", V1[:-v] + [CAT] * v if v else V1))
            n += 1
    d, = versions.deck_versions(_conn(recs))
    assert [v["v"] for v in d["versions"]] == list(range(1, 12)) + [20]


# ---------------- insights ----------------
def _ins(recs, opp=lambda i: ""):
    from arena_stat_tracker.tracker.history import match_rows
    return insights.insights(match_rows(_conn(recs, opp)), recs)


def test_a_huge_gap_stands_out_and_noise_does_not():
    recs = [_rec(i, "loss" if i % 4 == 0 else "win", V1) for i in range(160)]
    d = _ins(recs, lambda i: "Azorius Control" if i % 4 == 0 else "Mono-Red Aggro")
    assert "Bears vs Azorius Control" in [c["name"] for c in d["clear"]]
    assert "0% of the time (0-40), compared with 100%" in next(c for c in d["clear"] if "vs Azorius" in c["name"])["text"]
    false_alarms = 0
    for seed in range(40):
        rnd = random.Random(seed)
        d = _ins([_rec(i, rnd.choice(["win", "loss"]), V1, rnd.choice(["Bears", "Cats"]), rnd.choice([2, 3, 4, 5])) for i in range(120)],
                 lambda i: ["Azorius Control", "Mono-Red Aggro", "Golgari Midrange"][i % 3])
        false_alarms += bool(d["clear"])
        assert len(d["checks"]) > 8 and len(d["near"]) <= insights.MAX_NEAR
    assert false_alarms <= 6


def test_too_few_matches_and_off_meta_decks():
    d = _ins([_rec(i, "win", V1) for i in range(5)])
    assert not d["checks"] and "Too early" in insights.headline(d)
    d = _ins([_rec(i, "win" if i % 2 else "loss", V1) for i in range(60)], lambda i: "Off-meta deck" if i % 3 else "Mono-Red Aggro")
    assert not any("Off-meta" in c["name"] for c in d["checks"])


def test_after_two_losses_stays_within_a_session():
    recs = [_rec(i, "loss" if i % 5 < 2 else "win", V1) for i in range(60)]
    c = next(c for c in _ins(recs)["checks"] if c["name"].startswith("Right after"))
    assert c["a"] == (12, 0)            # the match after each pair of losses
    for i, r in enumerate(recs):
        r.started_ms = 1_700_000_000_000 + i * 3 * 3_600_000        # a break after every match
    assert not any(c["name"].startswith(("Right after", "Late")) for c in _ins(recs)["checks"])


# ---------------- what-if ----------------
def test_land_colors():
    def land(text, *subtypes, name="X"):
        return whatif.land_colors(Card(1, name, types=["Land"], subtypes=list(subtypes)), text)
    assert land("", "Forest", name="Forest") == "G" and land("({T}: Add {W} or {U}.)", "Plains", "Island") == "WU"
    assert land("{T}: Add {C}. / {T}, Pay 1 life: Add {B} or {R}.") == "BR"
    assert land("{T}: Add one mana of any color.") == "WUBRG"
    assert land("{T}, Sacrifice this land: Search your library for a basic land card, put it onto the battlefield tapped") == "WUBRG"
    assert land("{T}: Add {C}. / {4}{G}: This land becomes a 3/3 creature") == ""


node = pytest.mark.skipif(not shutil.which("node"), reason="needs Node.js")


def _js(code):
    p = subprocess.run(["node", "-e", whatif.MATH + "\nconsole.log(JSON.stringify(" + code + "))"], capture_output=True, text=True)
    assert p.returncode == 0, p.stderr
    return json.loads(p.stdout)


def _pays(pips, lands, need):
    """By brute force: can these lands (color masks) pay each pip with a land of its own?"""
    return len(lands) >= need and any(all(p & l for p, l in zip(pips, order))
                                      for order in itertools.permutations(lands, len(pips)))


@node
def test_casting_odds_match_every_possible_draw():
    # 12 cards: 3 white, 2 blue, 2 white-blue, 1 colorless land, 4 spells; every draw of 5.
    lands = [[1, 3], [2, 2], [3, 2], [0, 1]]
    deck = [m for m, n in lands for _ in range(n)] + [None] * 4
    for pips, need in (([1], 1), ([1, 1], 2), ([1, 2], 2), ([1, 1, 2], 4), ([3, 2, 2], 3), ([], 3)):
        draws = list(itertools.combinations(deck, 5))
        want = sum(_pays(pips, [c for c in d if c is not None], need) for d in draws) / len(draws)
        assert _js(f"WI.castable(12,{json.dumps(lands)},{pips},{need},5)") == pytest.approx(want)


@node
def test_deck_numbers():
    assert _js("['{2}{W}{U/B}','{X}{R}','{2/W}{G/P}',''].map(WI.cost)") == [
        {"mv": 4, "pips": [1, 6]}, {"mv": 1, "pips": [8]}, {"mv": 3, "pips": []}, {"mv": 0, "pips": []}]
    n = _js("WI.numbers([[24,'Forest','','G'],[32,'Bear','{1}{G}'],[4,'Big','{6}{W}']])")
    c = math.comb
    assert n["open"] == pytest.approx(sum(c(24, k) * c(36, 7 - k) for k in (2, 3, 4)) / c(60, 7))
    assert (n["N"], n["L"], n["curve"]) == (60, 24, [0, 32, 0, 0, 0, 4]) and n["avgOpen"] == pytest.approx(2.8)
    assert n["cards"]["Bear"]["color"] == pytest.approx(1) and n["cards"]["Big"]["cast"] == 0
    two = [sum(c(24, k) * c(35, s - k) for k in range(2, s + 1)) / c(59, s) for s in (7, 8)]    # turn 2, holding the Bear
    assert n["cards"]["Bear"]["cast"] == pytest.approx(sum(two) / 2)
    assert _js("WI.see(60,4,0)") == pytest.approx(1 - c(56, 7) / c(60, 7))


def _arena_file(path):
    """A tiny copy of Arena's card file."""
    conn = sqlite3.connect(path)
    conn.executescript("""CREATE TABLE Cards (GrpId INTEGER PRIMARY KEY, TitleId INTEGER, ExpansionCode TEXT, OldSchoolManaText TEXT,
            Types TEXT, Subtypes TEXT, IsToken INTEGER, Power TEXT, Toughness TEXT, AbilityIds TEXT);
        CREATE TABLE Enums (Type TEXT, Value INTEGER, LocId INTEGER);
        CREATE TABLE Localizations_enUS (LocId INTEGER, Formatted INTEGER, Loc TEXT);
        CREATE TABLE Abilities (Id INTEGER PRIMARY KEY, TextId INTEGER);
        INSERT INTO Localizations_enUS VALUES (1,0,'Land'),(2,0,'Creature'),(3,0,'Forest'),(4,1,'<nobr>Bear</nobr>'),(4,0,'Bear'),
            (5,0,'Cat <3'),(6,0,'Dual'),(7,0,'{oT}: Add {oG} or {oW}.'),(8,0,'Bear Token');
        INSERT INTO Enums VALUES ('CardType',1,1),('CardType',2,2),('SubType',1,3);
        INSERT INTO Cards VALUES (1,3,'','','1','1',0,'','',''),(2,4,'','o1oG','2','',0,'2','2',''),(3,5,'','oW','2','',0,'1','1',''),
            (4,6,'','','1','',0,'','','70:7'),(5,8,'','','2','',1,'2','2',''),(6,4,'','o1oG','2','',0,'2','2','');""")
    conn.commit()
    conn.close()
    return CardDB(str(path), use_scryfall=False)


def test_whatif_reads_the_latest_list_and_every_card(tmp_path):
    from arena_stat_tracker.tracker.history import match_rows
    cards = _arena_file(tmp_path / "Raw_CardDatabase_x.mtga")
    conn = _conn([_rec(0, "win", V1), _rec(1, "loss", V2[:-1] + [DUAL]), _rec(2, "win", [99] * 10 + V1, "Odd")])
    d = whatif.deck_data(conn, match_rows(conn), cards)
    assert [x["deck"] for x in d["decks"]] == ["Odd", "Bears"] and d["decks"][0]["unknown"] == 10
    assert d["decks"][1]["cards"] == [[32, "Bear", "{1}{G}"], [3, "Cat <3", "{W}"], [1, "Dual", "", "WG"], [24, "Forest", "", "G"]]
    assert "Cat <3" not in whatif.body(d)
    assert whatif.write_cards(str(tmp_path), cards)
    text = (tmp_path / whatif.CARDS_FILE).read_text(encoding="utf-8")
    assert json.loads(text.split("window.ARENA_CARDS=")[1].rstrip(";\n")) == [
        ["Bear", "{1}{G}"], ["Cat <3", "{W}"], ["Dual", "", "WG"], ["Forest", "", "G"]]
    assert whatif.deck_data(conn, match_rows(conn), CardDB(None, use_scryfall=False))["missing"]


# ---------------- export ----------------
def test_csv_and_summary(tmp_path):
    recs = [_rec(i, "win" if i % 2 else "loss", V1, "=Bears") for i in range(30)]
    conn = _conn(recs, lambda i: "Mono-Red Aggro")
    data = build_data(conn, card_info=info)
    t = data["export"]
    rows = list(csv.DictReader(io.StringIO(export.to_csv(t["matches"]))))
    assert len(rows) == 30 and "Secret" not in str(rows) and export.OPPONENT not in rows[0]
    assert rows[0]["My deck"] == "'=Bears" and rows[0]["Result"] == "loss" and rows[0]["Deck version"] == "1"
    assert rows[0]["Damage done"] == "" and rows[0]["Game 1"] == "play"
    named = list(csv.DictReader(io.StringIO(export.to_csv(t["games"], names=True))))
    assert named[0]["Opponent name"] == "Secret#123" and named[0]["Lands in kept hand"] == "3"
    text = data["summary"]
    assert "Record: 15-15 (50%) over 30 matches" in text and "Mono-Red Aggro 15-15" in text and "36 Bear, 24 Forest" in text
    assert "Secret" not in text


def test_pages_and_commands(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("ARENA_STATS_DATA_DIR", str(tmp_path))
    recs = [_rec(i, "win" if i % 2 else "loss", V1 if i < 15 else V2) for i in range(30)]
    page = render_html(build_data(_conn(recs, lambda i: "Mono-Red Aggro"), card_info=info))
    for sid in ("insights", "whatif", "export"):
        assert f'<section id="{sid}"' in page and f'data-s="{sid}"' in page
    assert "compare two versions" in page and "http-equiv" not in page and "Cat <3" not in page
    assert render_html(build_data(_conn([]), card_info=info))       # a new install, no games yet
    save_records(recs, str(tmp_path / "shuffle" / "games.json"))
    for view, want in (("versions", "v1 won"), ("insights", "luck"), ("export", "arena-matches.csv")):
        assert history_main([view, "--out", str(tmp_path / "out")]) == 0
        assert want in capsys.readouterr().out
    assert len((tmp_path / "out" / "arena-games.csv").read_text(encoding="utf-8-sig").splitlines()) == 31
