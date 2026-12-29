"""Back up my stats: one .zip with your games, decks, replays and settings, and putting it back.

Restoring only adds. A game that's in both places keeps its fuller copy, and settings you already have on this
PC stay as they are, so restoring twice, or an old backup, takes nothing away. Arena's own logs aren't in the
file (they're large, and everything read from them is).
"""

from __future__ import annotations

import base64
import gzip
import json
import os
import re
import sqlite3
import tempfile
import time
import zipfile
from datetime import date
from typing import Optional

from .. import __version__, paths
from . import db, forecast, replays, share, stats, stream

FORMAT = 1
ABOUT = "backup.json"
SHUFFLE, ACCURACY, GAMES_DB = "shuffle/games.json", "accuracy/games.json", "tracker/games.db"
APP, STYLES, SHARING, RANK = "tracker/app.json", "tracker/deck_styles.json", "tracker/sharing.json", "tracker/rank.json"
REPLAYS = "tracker/replays/"
MAX_BYTES = 2 * 1024 ** 3       # unpacked; far more than thousands of games take


class BackupError(Exception):
    """Said to the user as it is."""


def file_name(day: Optional[date] = None) -> str:
    return f"arena-stats-backup-{day or date.today():%Y-%m-%d}.zip"


def _disk(name: str) -> str:
    return os.path.join(paths.data_dir(), *name.split("/"))


def make(path: str) -> int:
    """Write the backup to ``path``. Returns how many games it holds."""
    part = path + ".part"
    try:
        with tempfile.TemporaryDirectory() as tmp, zipfile.ZipFile(part, "w", zipfile.ZIP_DEFLATED) as z:
            copy = os.path.join(tmp, "games.db")
            live, out = db.connect(), sqlite3.connect(copy)
            try:
                db.sync_files(live)
                live.backup(out)            # a whole copy, even if the watcher saves a game meanwhile
                games = db.count_games(out)
            finally:
                live.close()
                out.close()
            z.writestr(ABOUT, json.dumps({"app": "Arena Stat Tracker", "format": FORMAT, "version": __version__,
                                          "made_ms": int(time.time() * 1000), "games": games}, indent=1))
            z.write(copy, GAMES_DB)
            for name in (SHUFFLE, ACCURACY, APP, STYLES, SHARING, RANK):
                if os.path.exists(_disk(name)):
                    z.write(_disk(name), name)
            for match, numbers in replays.saved_games().items():
                for n in numbers:
                    name = f"{match}-{n}.js"
                    z.write(os.path.join(replays.replay_dir(), name), REPLAYS + name, zipfile.ZIP_STORED)   # already packed
        os.replace(part, path)
    finally:
        if os.path.exists(part):
            os.remove(part)
    return games


def _json(z: zipfile.ZipFile, name: str, kind: type):
    """A file from the backup, or an empty one if it isn't there or isn't what it should be."""
    try:
        found = json.loads(z.read(name))
    except (KeyError, ValueError):
        return kind()
    return found if isinstance(found, kind) else kind()


def _open(path: str) -> zipfile.ZipFile:
    wrong = BackupError("That file isn't a backup made by Arena Stat Tracker")
    try:
        z = zipfile.ZipFile(path)
    except (OSError, zipfile.BadZipFile):
        raise wrong from None
    try:
        about = _json(z, ABOUT, dict)
        if about.get("app") != "Arena Stat Tracker" or not isinstance(about.get("format"), int):
            raise wrong
        if about["format"] > FORMAT:
            raise BackupError("That backup was made by a newer version of the app. Update the app first")
        if sum(i.file_size for i in z.infolist()) > MAX_BYTES:
            raise wrong
        if z.testzip():
            raise BackupError("That backup file is damaged")
    except BaseException as exc:
        z.close()
        if isinstance(exc, (zipfile.BadZipFile, EOFError, OSError)):
            raise BackupError("That backup file is damaged") from None
        raise
    return z


def restore(path: str) -> int:
    """Add what's in the backup to this PC's stats. Returns how many games were new here.
    Nothing may be saving games meanwhile (the app stops its watcher first)."""
    with _open(path) as z:
        # Read all of it before anything changes here.
        shuffle, accuracy = _json(z, SHUFFLE, list), _json(z, ACCURACY, list)
        with tempfile.TemporaryDirectory() as tmp:
            conn = db.connect()
            try:
                before = db.count_games(conn)
                if GAMES_DB in z.namelist():
                    z.extract(GAMES_DB, tmp)
                    _add_rows(conn, os.path.join(tmp, *GAMES_DB.split("/")))
                _add_history(shuffle, accuracy)
                db.sync_files(conn)
                added = db.count_games(conn) - before
            finally:
                conn.close()
        _add_replays(z)
        _add_settings(z)
    return added


def _add_rows(conn: sqlite3.Connection, other: str) -> None:
    """Games and decks this PC's database doesn't have."""
    try:
        old = db.connect(other)         # brings a database from an older version up to date
    except sqlite3.DatabaseError:
        raise BackupError("That backup file is damaged") from None
    try:
        with conn:
            for table in ("games", "decks"):
                mine = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
                cols = [r[1] for r in old.execute(f"PRAGMA table_info({table})") if r[1] in mine]
                conn.executemany(f"INSERT OR IGNORE INTO {table} ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})",
                                 [tuple(r) for r in old.execute(f"SELECT {','.join(cols)} FROM {table}")])
    except sqlite3.DatabaseError:
        raise BackupError("That backup file is damaged") from None
    finally:
        old.close()


def _add_history(shuffle: list, accuracy: list) -> None:
    from ..accuracy import collect as acc
    from ..shuffle import collect as shuf
    try:
        old = [shuf.GameRecord.from_dict(d) for d in shuffle]
        graded = [acc.AccuracyGame.from_dict(d) for d in accuracy]
    except (TypeError, KeyError, ValueError, AttributeError):
        raise BackupError("That backup file is damaged") from None
    if old:
        path = shuf.records_path()
        have = shuf.load_records(path) if os.path.exists(path) else []
        shuf.save_records(shuf.merge_records(have, old), path)
    if graded:
        best = {(g.match_id, g.game_number): g for g in graded}
        for g in acc.load_games():
            other = best.get((g.match_id, g.game_number))
            if other is None or acc._fullness(g) >= acc._fullness(other):
                best[(g.match_id, g.game_number)] = g
        acc.save_games(sorted(best.values(), key=lambda g: (g.started_ms or 0, g.match_id, g.game_number)))


def _add_replays(z: zipfile.ZipFile) -> None:
    folder = replays.replay_dir()
    for name in z.namelist():
        file = name[len(REPLAYS):]
        if not name.startswith(REPLAYS) or not replays.FILE_RE.match(file) or os.path.exists(os.path.join(folder, file)):
            continue
        # The replay page runs these files as scripts: write a new one from the game in it, never the file itself.
        try:
            text = z.read(name).decode("utf-8")
            game = json.loads(gzip.decompress(base64.b64decode(re.search(r'"([^"]*)"', text)[1])))
        except (ValueError, TypeError, OSError, EOFError):
            continue
        replays._write(os.path.join(folder, file), replays.dump(game))


def _add_settings(z: zipfile.ZipFile) -> None:
    app = _json(z, APP, dict)
    now = stream._app_settings()
    new = {k: app[k] for k in ("keep_tracking", "stream") if k in app and k not in now}
    if new:
        stream.save_app(**new)
    mine = stats.style_overrides()
    styles = {str(k): str(v) for k, v in _json(z, STYLES, dict).items() if str(k).lower() not in mine}
    if styles:
        stats.save_style_overrides(styles)
    # The study's random id comes back, so games aren't sent twice and can still be deleted.
    # Sharing itself stays off until it's turned on again here.
    sharing = _json(z, SHARING, dict)
    if sharing.get("sharer") and not share.load().get("sharer"):
        share.save({**sharing, "enabled": False})
    rank = _json(z, RANK, dict)
    if rank and not os.path.exists(forecast.rank_path()):
        with open(forecast.rank_path(), "w", encoding="utf-8") as fh:
            json.dump(rank, fh)


# ---------------- the two buttons ----------------
def ask_where(window, save: bool) -> str:
    """Windows' own window for picking the file. '' if it was cancelled."""
    import webview
    kinds = ("Arena Stat Tracker backup (*.zip)",)
    folder = os.path.join(os.path.expanduser("~"), "Documents")
    folder = folder if os.path.isdir(folder) else ""
    if save:
        got = window.create_file_dialog(webview.FileDialog.SAVE, directory=folder, save_filename=file_name(), file_types=kinds)
    else:
        got = window.create_file_dialog(webview.FileDialog.OPEN, directory=folder, file_types=kinds)
    got = got if isinstance(got, str) else (got[0] if got else "")
    return got + ".zip" if got and save and not got.lower().endswith(".zip") else got


def count(n: int, what: str = "game") -> str:
    return f"{n:,} {what}{'' if n == 1 else 's'}"
