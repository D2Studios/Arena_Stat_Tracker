"""Back up my stats, and restoring it: nothing is lost, and nothing here is overwritten."""
import json
import os
import shutil
import zipfile

import pytest

from arena_stat_tracker.tracker import app, appwindow, backup, db, replays, share, stats, stream
from synthetic_log import build


def _pc(monkeypatch, folder, log=""):
    monkeypatch.setenv("ARENA_STATS_DATA_DIR", str(folder / "data"))
    monkeypatch.setenv("ARENA_STATS_ARENA_LOG_DIR", str(folder / "arena"))
    (folder / "arena").mkdir(parents=True, exist_ok=True)
    if log:
        (folder / "arena" / "Player.log").write_text(log, encoding="utf-8")
        app.build_dashboard(update=True)


def _games():
    conn = db.connect()
    try:
        return [tuple(r) for r in conn.execute("SELECT match_id, game_number, result, opponent, deck_name, turns FROM games ORDER BY 1, 2")]
    finally:
        conn.close()


def test_everything_comes_back_on_a_new_pc(tmp_path, monkeypatch):
    _pc(monkeypatch, tmp_path / "old", "".join(build()))
    stats.save_style_overrides({"Some Deck": "combo"})
    stream.save_settings(on=True, layout="card")
    share.save({"enabled": True, "sharer": "ab" * 8, "key": "cd" * 32, "sent": ["x"]})
    games, seen = _games(), replays.saved_games()
    assert games and seen
    zip_path = str(tmp_path / "b.zip")
    assert backup.make(zip_path) == len(games)
    assert os.listdir(tmp_path) and not os.path.exists(zip_path + ".part")

    _pc(monkeypatch, tmp_path / "new")
    app.build_dashboard()
    assert _games() == []
    assert backup.restore(zip_path) == len(games)
    app.build_dashboard()
    assert _games() == games and replays.saved_games() == seen
    match, numbers = next(iter(seen.items()))
    name = f"{match}-{numbers[0]}.js"
    old = replays.load(str(tmp_path / "old" / "data" / "tracker" / "replays" / name))
    assert replays.load(os.path.join(replays.replay_dir(), name)) == old
    assert stats.style_overrides() == {"some deck": "combo"} and stream.load_settings()["layout"] == "card"
    assert share.load()["sharer"] == "ab" * 8 and share.load()["sent"] == ["x"] and share.load()["enabled"] is False
    assert backup.restore(zip_path) == 0 and _games() == games


def test_restoring_adds_and_never_overwrites(tmp_path, monkeypatch):
    log = "".join(build())
    _pc(monkeypatch, tmp_path / "old", log)
    old = _games()
    stats.save_style_overrides({"A": "combo", "B": "aggro"})
    zip_path = str(tmp_path / "b.zip")
    backup.make(zip_path)

    match = old[0][0]
    _pc(monkeypatch, tmp_path / "new", log.replace(match, "another-match"))
    mine = _games()
    assert mine and mine != old
    stats.save_style_overrides({"A": "control"})
    assert backup.restore(zip_path) == len([g for g in old if g[0] == match])
    assert {g[0] for g in _games()} == {g[0] for g in old} | {g[0] for g in mine}
    assert stats.style_overrides() == {"a": "control", "b": "aggro"}


def test_wrong_files_change_nothing(tmp_path, monkeypatch):
    _pc(monkeypatch, tmp_path / "pc", "".join(build()))
    games = _games()
    good = str(tmp_path / "good.zip")
    backup.make(good)
    bad = {}
    for name, about in {"other.zip": None, "newer.zip": {"app": "Arena Stat Tracker", "format": 99}}.items():
        bad[name] = str(tmp_path / name)
        with zipfile.ZipFile(bad[name], "w") as z:
            z.writestr("backup.json" if about else "x.txt", json.dumps(about))
    bad["text.zip"] = str(tmp_path / "text.zip")
    (tmp_path / "text.zip").write_text("hello")
    bad["cut.zip"] = str(tmp_path / "cut.zip")
    with open(good, "rb") as a, open(bad["cut.zip"], "wb") as b:
        b.write(a.read()[:2000])
    for path in bad.values():
        with pytest.raises(backup.BackupError):
            backup.restore(path)
    assert _games() == games


def test_replay_scripts_in_a_backup_are_rewritten(tmp_path, monkeypatch):
    """The replay page runs replay files, so only the game in them is taken over."""
    _pc(monkeypatch, tmp_path / "pc", "".join(build()))
    good, evil = str(tmp_path / "good.zip"), str(tmp_path / "evil.zip")
    backup.make(good)
    with zipfile.ZipFile(good) as a, zipfile.ZipFile(evil, "w") as b:
        for n in a.namelist():
            raw = a.read(n)
            b.writestr(n, raw + b"alert(1)" if n.startswith(backup.REPLAYS) else raw)
        b.writestr(backup.REPLAYS + "../../../oops-1.js", 'REPLAY("")')
    shutil.rmtree(replays.replay_dir())
    backup.restore(evil)
    files = [f for f in os.listdir(replays.replay_dir()) if f.endswith(".js")]
    assert files
    for f in files:
        with open(os.path.join(replays.replay_dir(), f), encoding="utf-8") as fh:
            assert "alert" not in fh.read()
    assert not list(tmp_path.rglob("oops*"))


def test_the_buttons(tmp_path, monkeypatch):
    _pc(monkeypatch, tmp_path / "pc", "".join(build()))
    api, target = appwindow.Api(), str(tmp_path / "mine.zip")
    answers = ["", target, "", target, str(tmp_path / "missing.zip")]
    monkeypatch.setattr(backup, "ask_where", lambda window, save: answers.pop(0))
    assert api.make_backup() == {"ok": True, "text": ""}                   # cancelled
    assert api.make_backup()["text"].startswith("Backed up") and os.path.exists(target)
    assert api.restore_backup() == {"ok": False, "text": ""}               # cancelled: the page stays as it is
    assert api.restore_backup() == {"ok": True, "text": "Restored. Every game in it was already here."}
    assert api.restore_backup() == {"ok": False, "text": "That file isn't a backup made by Arena Stat Tracker."}
