import gzip
import json

from arena_stat_tracker.cards import Card
from arena_stat_tracker.tracker import replays
from synthetic_log import build

NAMES = {1001: ("Bear", ["Creature"]), 2001: ("Forest", ["Land"]), 3001: ("Mountain", ["Land"]), 3002: ("Shock", ["Instant"])}


class Cards:
    def get(self, grp):
        return Card(grp, NAMES[grp][0], "{1}", NAMES[grp][1], [], "FDN") if grp in NAMES else None

    def name(self, grp):
        return NAMES.get(grp, ("",))[0]


def _log(folder, name="Player_a.log", lines=None):
    p = folder / name
    p.write_text("".join(lines or build()), encoding="utf-8")
    return str(p)


def _board(replay, upto=None):
    cur = {}
    for f in replay["frames"][:upto]:
        cur.update(f)
    return cur


def test_replay_of_a_game(tmp_path):
    out = tmp_path / "replays"
    assert replays.update([_log(tmp_path)], Cards(), str(out)) == 1
    assert replays.saved_games(str(out)) == {"match-0001": [1]}
    r = replays.load(str(out / "match-0001-1.js"))
    assert (r["result"], r["opp"], r["play"]) == ("win", "Villain", 0)
    first = _board(r, 1)
    assert [c[1] for c in first["mh"]] == [2001, 1001]
    assert first["oh"] == [0, 0, 0]             # the opponent's hand stays hidden
    end = _board(r)
    assert [c[1] for c in end["mb"]] == [2001, 1001] and [c[1] for c in end["ob"]] == [3001]
    assert [c[1] for c in end["og"]] == [3002] and end["l"] == [18, 0]
    assert next(c for c in end["mb"] if c[1] == 1001)[4] & replays.TAPPED
    text = [t for f in r["frames"] for _, t in f.get("e", [])]
    assert "Opponent plays Mountain" in text and "You cast Bear" in text
    assert text.count("You lose 2 life") == 1   # Arena's re-sent state isn't shown twice
    assert r["cards"]["1001"][:2] == ["Bear", "fdn"]


def test_logs_are_read_once(tmp_path, monkeypatch):
    out = str(tmp_path / "replays")
    log = _log(tmp_path)
    replays.update([log], Cards(), out)
    monkeypatch.setattr(replays, "iter_log_events", lambda p: (_ for _ in ()).throw(AssertionError("read again")))
    assert replays.update([log], Cards(), out) == 0
    packed = tmp_path / "Player_a.log.gz"       # the same session, packed
    with open(log, "rb") as src, gzip.open(packed, "wb") as dst:
        dst.write(src.read())
    assert replays.update([str(packed)], Cards(), out) == 0


def test_fuller_copy_of_a_split_game_wins(tmp_path):
    out = tmp_path / "replays"
    replays.update([_log(tmp_path)], Cards(), str(out))
    before = (out / "match-0001-1.js").read_text()
    lines = build()
    cut = [i for i, l in enumerate(lines) if '"gameStateId": 2' in l or '"gameStateId": 3' in l]
    short = [l for i, l in enumerate(lines) if i not in cut]
    assert replays.update([_log(tmp_path, "Player_b.log", short)], Cards(), str(out)) == 0
    assert (out / "match-0001-1.js").read_text() == before


def test_unfinished_game_is_not_saved(tmp_path):
    lines = build()
    end = next(i for i, l in enumerate(lines) if "GameStage_GameOver" in l)
    assert replays.update([_log(tmp_path, lines=lines[:end - 1])], Cards(), str(tmp_path / "r")) == 0


def test_life_of_zero_is_left_out_by_arena(tmp_path):
    lines = [l.replace('"lifeTotal": 0', '"startingLifeTotal": 20') for l in build()]
    replays.update([_log(tmp_path, lines=lines)], Cards(), str(tmp_path / "r"))
    assert _board(replays.load(str(tmp_path / "r" / "match-0001-1.js")))["l"] == [18, 0]


def test_attachments_and_counters(tmp_path):
    keep = [{"id": 90, "affectorId": 111, "affectedIds": [112], "type": ["AnnotationType_Attachment"]},
            {"id": 91, "affectorId": 4002, "affectedIds": [112], "type": ["AnnotationType_Counter"],
             "details": [{"key": "count", "valueInt32": [2]}, {"key": "counter_type", "valueInt32": [1]}]}]
    lines = build()
    at = next(i for i, l in enumerate(lines) if '"gameStateId": 3' in l)
    for i, extra in ((at, {"persistentAnnotations": keep}), (at + 2, {"diffDeletedPersistentAnnotationIds": [90]})):
        msg = json.loads(lines[i])
        msg["greToClientEvent"]["greToClientMessages"][0]["gameStateMessage"].update(extra)
        lines[i] = json.dumps(msg) + "\n"
    replays.update([_log(tmp_path, lines=lines)], Cards(), str(tmp_path / "r"))
    r = replays.load(str(tmp_path / "r" / "match-0001-1.js"))
    steps = [_board(r, n + 1)["mb"] for n in range(len(r["frames"]))]
    on = next(b for b in steps if b)
    assert [c[5] for c in on if len(c) > 5 and c[0] == 111] == [112]
    assert next(c for c in on if c[0] == 112)[6] == {"+1/+1": 2}
    assert all(len(c) < 6 for c in steps[-1] if c[0] == 111)    # no longer attached


def test_face_down_and_surveil_lines():
    from arena_stat_tracker.logreader.state import GameEvent
    assert replays.describe(GameEvent(3, "", 2, "cast", 5, "#5"), 1) == "Opponent casts a face-down card"
    assert replays.describe(GameEvent(3, "", 1, "surveil", 9, "Bear"), 1) == "Bear is put into the graveyard (surveil)"


def test_damage_explains_life_loss():
    from arena_stat_tracker.logreader.state import GameEvent
    evs = [GameEvent(3, "", 1, "damage", 5, "Bear", 2, "P2"), GameEvent(3, "", 2, "life", amount=-2),
           GameEvent(3, "", 1, "life", amount=1)]
    assert replays._lines(evs, 1) == [[1, "Bear deals 2 damage to opponent"], [1, "You gain 1 life"]]


def test_dashboard_links_to_replays(tmp_path, monkeypatch):
    from arena_stat_tracker.tracker import dashboard
    row = {"started_ms": 0, "queue": "", "deck_name": "x", "my_archetype": "", "opp_deck": "", "on_play_g1": 1,
           "game_wins": 1, "game_losses": 0, "best_of": 1, "result": "win", "rank": "", "match_id": "m-1"}
    assert "Replay" not in dashboard._match_table([row])
    page = dashboard._match_table([{**row, "replays": [1]}, {**row, "match_id": "m-2", "replays": [1, 2]}])
    assert 'href="replay.html#m-1-1">Watch' in page and 'href="replay.html#m-2-2">Game 2' in page


def test_page_has_no_private_name():
    from arena_stat_tracker.tracker.replay_page import render
    page = render()
    assert page.startswith("<!doctype html>") and "%s" not in page and "arena_stat_tracker" not in page
    json.dumps(page)


def test_video_hides_the_opponent_unless_asked():
    from arena_stat_tracker.tracker.replay_page import render
    page = render()
    assert '<input type="checkbox" id="vopp">' in page      # off to start with
    assert "$('vopp').checked&&R.opp?" in page and ":'Opponent'" in page


def test_video_is_encoded_with_a_recording_to_fall_back_on():
    from arena_stat_tracker.tracker.replay_page import render
    page = render()
    assert "blob=await encodeVideo(" in page and page.count("blob=await recordVideo(") == 2
