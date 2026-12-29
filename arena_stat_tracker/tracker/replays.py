"""Replays of finished games, saved from the Arena log and watched in the browser.

Arena's log holds every board update of a game. For each finished game this keeps the steps that
changed something you could see: both battlefields, your hand, life, graveyards, exile and the
stack, with a line of text for what happened. The opponent's hand stays face down except for
cards Arena revealed.

Files, all in ``<data dir>\\tracker``:

* ``replays\\<match id>-<game>.js``: one game, compressed;
* ``replays\\index.json``: which logs have been read, so they aren't read again;
* ``replay.html``: the viewer (``replay_page.py``), opened from the dashboard's Match history.

Past games work too, as long as their log is still around (Arena's own two, or the copies the
watcher keeps in ``<data dir>\\logs``). Nothing here goes online. The viewer asks Scryfall for card
pictures when you open a replay.
"""

from __future__ import annotations

import base64
import gzip
import json
import os
import re
from typing import Any, Iterable, Optional

from .. import paths
from ..cards import CardDB
from ..logreader.archive import session_stamp
from ..logreader.parser import iter_log_events
from ..logreader.state import Game, GameEvent, GameObject, Match, Tracker

VERSION = 2            # raise when the saved format changes, so logs are read again
FILE_RE = re.compile(r"^(?P<match>[\w-]+)-(?P<game>\d+)\.js$")
TAPPED, SICK, ATTACKING, BLOCKING, TOKEN, CREATURE, LAND = 1, 2, 4, 8, 16, 32, 64
FACE_DOWN = {3, 5}     # Arena's stand-ins for a face-down permanent and a face-down spell
IN_ZONE = {"GameObjectType_Card", "GameObjectType_Token"}   # other types are halves or helpers


# ---------------- files ----------------
def replay_dir() -> str:
    return os.path.join(paths.data_dir(), "tracker", "replays")


def page_path() -> str:
    return os.path.join(paths.data_dir(), "tracker", "replay.html")


def safe_id(match_id: str) -> str:
    return re.sub(r"[^\w-]", "_", match_id, flags=re.A)


def link(match_id: str, game_number: int) -> str:
    """From the dashboard, which sits beside replay.html."""
    return f"replay.html#{safe_id(match_id)}-{game_number}"


def saved_games(folder: Optional[str] = None) -> dict[str, list[int]]:
    """{match id: [game numbers with a replay]}"""
    out: dict[str, list[int]] = {}
    try:
        names = os.listdir(folder or replay_dir())
    except OSError:
        return out
    for n in names:
        m = FILE_RE.match(n)
        if m:
            out.setdefault(m["match"], []).append(int(m["game"]))
    return {k: sorted(v) for k, v in out.items()}


def _write(path: str, text: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.{os.getpid()}.tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(text)
    paths.replace_file(tmp, path)


def write_page() -> str:
    from .replay_page import render
    _write(page_path(), render())
    return page_path()


def dump(replay: dict) -> str:
    """A script the viewer can load from disk (browsers don't let a local page read data files)."""
    raw = json.dumps(replay, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return f'REPLAY("{base64.b64encode(gzip.compress(raw, 9, mtime=0)).decode()}")\n'


def load(path: str) -> dict:
    with open(path, encoding="utf-8") as fh:
        text = fh.read()
    return json.loads(gzip.decompress(base64.b64decode(text[text.index('"') + 1:text.rindex('"')])))


# ---------------- what happened, in words ----------------
_VERBS = {"land": "play", "cast": "cast", "discard": "discard", "mill": "mill", "sacrifice": "sacrifice"}


def _who(seat: int, me: int) -> str:
    return "You" if seat == me else "Opponent"


def describe(ev: GameEvent, me: int) -> str:
    """One line for the play-by-play; "" for events the board already makes obvious."""
    who, mine = _who(ev.seat, me), ev.seat == me
    name = "a face-down card" if ev.grp_id in FACE_DOWN else ev.name or "a card"
    if ev.kind in _VERBS:
        return f"{who} {_VERBS[ev.kind]}{'' if mine else 's'} {name}"
    if ev.kind == "draw":
        return f"{who} draw{'' if mine else 's'} {name}"
    if ev.kind == "token":
        return f"{who} create{'' if mine else 's'} {ev.name or 'a'} token"
    if ev.kind == "life":
        up = ev.amount > 0
        verb = ("gain" if up else "lose") + ("" if mine else "s")
        return f"{who} {verb} {abs(ev.amount)} life"
    if ev.kind == "damage":
        target = {f"P{me}": "you"}.get(ev.detail) or ("opponent" if re.fullmatch(r"P\d", ev.detail) else ev.detail)
        return f"{ev.name or 'Something'} deals {ev.amount} damage to {target or 'a creature'}"
    if ev.kind in ("turn", "resolve"):
        return ""
    if ev.kind == "dies":
        return f"{name} goes to the graveyard" if ev.detail else f"{name} is destroyed"
    if ev.kind == "surveil":
        return f"{name} is put into the graveyard (surveil)"
    if ev.kind == "countered":
        return f"{name} is countered"
    if ev.kind == "exile":
        return f"{name} is exiled"
    src, _, dst = ev.detail.partition("->")
    if dst:
        return f"{name} goes from {src.lower()} to {dst.lower()}" if src != dst else ""
    return f"{name} moves"


def _lines(events: list[GameEvent], me: int) -> list[list]:
    """[[1 me / 0 opponent, text]]. A life loss that the damage lines already explain is left out."""
    hit: dict[str, int] = {}
    for e in events:
        if e.kind == "damage":
            hit[e.detail] = hit.get(e.detail, 0) + e.amount
    out = []
    for e in events:
        if e.kind == "life" and e.amount < 0 and hit.get(f"P{e.seat}", 0) >= -e.amount:
            continue
        text = describe(e, me)
        if text:
            out.append([int(e.seat == me), text])
    return out


# ---------------- recording ----------------
class _Recording:
    def __init__(self, game: Game) -> None:
        self.game = game
        self.frames: list[dict] = []
        self.last: dict[str, Any] = {}
        self.grps: set[int] = set()
        self.seen_events = 0

    def _card(self, o: GameObject) -> list:
        """[id, card, power, toughness, flags, attached to, counters], without empty ends."""
        flags = (TAPPED * o.tapped | SICK * o.has_summoning_sickness
                 | ATTACKING * (o.attack_state in ("Declared", "Attacking"))
                 | BLOCKING * (o.block_state in ("Declared", "Blocking"))
                 | TOKEN * o.is_token | CREATURE * ("Creature" in o.card_types) | LAND * ("Land" in o.card_types))
        if o.grp_id:
            self.grps.add(o.grp_id)
        row = [o.instance_id, o.grp_id, o.power, o.toughness, flags, o.attached_to or 0,
               {k: v for k, v in sorted(o.counters.items()) if v}]
        while row and not row[-1]:
            row.pop()
        return row

    def _zone(self, seat: int, kind: str) -> list:
        return [self._card(o) for o in self.game.objects_in(seat, kind) if o.obj_type in IN_ZONE]

    def _hidden_hand(self, seat: int) -> list:
        z = self.game.zone_of(seat, "Hand")
        known = (self.game.objects.get(i) for i in (z.object_ids if z else []))
        out = [o.grp_id if o else 0 for o in known]
        self.grps.update(g for g in out if g)
        return out

    def _stack(self) -> list:
        g, out = self.game, []
        for z in g.zones.values():
            for o in (g.objects.get(i) for i in (z.object_ids if z.zone_type == "Stack" else [])):
                if o is None:
                    continue
                ability = o.obj_type == "GameObjectType_Ability"
                grp = o.source_grp_id if ability else o.grp_id
                if grp:
                    self.grps.add(grp)
                out.append([o.instance_id, grp, int(ability), int(o.controller == g.my_seat)])
        return out

    def _snapshot(self) -> dict[str, Any]:
        g = self.game
        me, opp = g.my_seat, g.opponent_seat

        def life(seat: int) -> int:
            return g.players[seat].life if seat in g.players else 20
        bf = [o for o in g.battlefield() if o.obj_type in IN_ZONE]
        return {"t": g.turn, "a": int(g.active_player == me), "p": g.phase, "l": [life(me), life(opp)],
                "mb": [self._card(o) for o in bf if o.controller == me],
                "ob": [self._card(o) for o in bf if o.controller != me],
                "mh": self._zone(me, "Hand"), "oh": self._hidden_hand(opp),
                "mg": self._zone(me, "Graveyard"), "og": self._zone(opp, "Graveyard"),
                "mx": self._zone(me, "Exile"), "ox": self._zone(opp, "Exile"), "st": self._stack(),
                "n": [g.zone_size(me, "Library"), g.zone_size(opp, "Library")]}

    def step(self) -> None:
        """Keep this state if there is something to see. A frame holds only the parts that changed
        since the frame before; tapping for mana and empty phases are folded into the next one."""
        snap = self._snapshot()
        lines = _lines(self.game.events[self.seen_events:], self.game.my_seat)
        changed = {k: v for k, v in snap.items() if self.last.get(k) != v}
        if not lines and not self._visible(changed):
            return
        self.seen_events = len(self.game.events)
        if lines:
            changed["e"] = lines
        self.frames.append(changed)
        self.last = snap

    def _visible(self, changed: dict) -> bool:
        if not self.frames or set(changed) - {"a", "p", "mb", "ob"}:
            return True

        def untapped(cards: list) -> list:
            return [[*c[:4], (c[4] if len(c) > 4 else 0) & ~(TAPPED | SICK), *c[5:]] for c in cards]
        return any(untapped(changed[k]) != untapped(self.last[k]) for k in ("mb", "ob") if k in changed)


class Recorder:
    """Listens to a ``Tracker`` and records each game it plays through."""

    def __init__(self, tracker: Tracker) -> None:
        self.games: dict[int, tuple[Match, _Recording]] = {}
        tracker.on(self)

    def __call__(self, what: str, tracker: Tracker) -> None:
        if what != "state":
            return
        m, g = tracker.current_match, tracker.current_game
        if m is None or g is None:
            return
        self.games.setdefault(id(g), (m, _Recording(g)))[1].step()

    def finished(self, cards: Optional[CardDB] = None) -> Iterable[tuple[str, dict]]:
        """(replay id, replay) for each game that ended."""
        for m, rec in self.games.values():
            g = rec.game
            if not rec.frames or not (g.over or g.outcome != "unfinished"):
                continue
            opp, me = g.players.get(g.opponent_seat), g.players.get(g.my_seat)
            faces = {}
            for grp in sorted(rec.grps):
                c = cards.get(grp) if cards else None
                if c:
                    faces[grp] = [c.name, c.set_code.lower(), int(c.is_token), c.mana_cost]
            yield f"{safe_id(m.match_id)}-{g.game_number}", {
                "v": VERSION, "game": g.game_number, "best_of": m.best_of, "ms": m.started_ms,
                "result": g.outcome, "reason": g.result_reason,
                "me": me.name if me else "", "opp": opp.name if opp else "",
                "play": None if g.starting_player is None else int(g.starting_player == g.my_seat),
                "cards": faces, "frames": rec.frames}


# ---------------- reading logs ----------------
def _log_key(path: str) -> tuple[str, int]:
    """(session, size unpacked): the same for Player.log, its archived copy and the packed copy."""
    base = os.path.basename(path)
    m = re.match(r"^Player_(.+)\.log(\.gz)?$", base)
    if path.endswith(".gz"):
        with open(path, "rb") as fh:       # gzip ends with the unpacked size
            fh.seek(-4, os.SEEK_END)
            size = int.from_bytes(fh.read(4), "little")
    else:
        size = os.path.getsize(path)
    return (m[1] if m else session_stamp(path) or base), size


def _load_index(path: str) -> dict:
    try:
        with open(path, encoding="utf-8") as fh:
            idx = json.load(fh)
        if idx.get("v") == VERSION:
            return idx
    except (OSError, ValueError, AttributeError):
        pass
    return {"v": VERSION, "logs": {}, "steps": {}}


def update(logs: Optional[Iterable[str]] = None, cards: Optional[CardDB] = None,
           folder: Optional[str] = None) -> int:
    """Save replays from these logs (default: Arena's and every archived one). Logs already read
    in full are skipped. Returns how many replays were written."""
    if logs is None:
        from ..shuffle.collect import default_logs
        logs = default_logs()
    folder = folder or replay_dir()
    index_path = os.path.join(folder, "index.json")
    idx = _load_index(index_path)
    written = 0
    for path in logs:
        try:
            key, size = _log_key(path)
            if idx["logs"].get(key, -1) >= size:
                continue
            tracker = Tracker(cards or CardDB.auto(use_scryfall=False))
            cards = tracker.cards
            rec = Recorder(tracker)
            for ev in iter_log_events(path):
                tracker.feed(ev)
        except (OSError, EOFError):
            continue                    # unreadable or half-copied: try again next time
        for rid, replay in rec.finished(cards):
            out = os.path.join(folder, rid + ".js")
            # A game split over two logs is kept from the log that has more of it.
            if os.path.exists(out) and idx["steps"].get(rid, 0) >= len(replay["frames"]):
                continue
            _write(out, dump(replay))
            idx["steps"][rid] = len(replay["frames"])
            written += 1
        idx["logs"][key] = size
        _write(index_path, json.dumps(idx))
    return written
