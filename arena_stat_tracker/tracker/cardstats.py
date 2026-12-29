"""Card win rates: how often you win the games where you draw each card in your deck.

Counted from your own saved games only, one game at a time (a best-of-three is two or three
games). A card is "drawn" when it was in the hand you kept or came off the top as a draw.
Cards fetched, exiled or milled from the library aren't draws. A game counts for a card only
if the card was in the deck you played that game.

A plain "win rate when drawn" misleads in two ways, so each card gets two guards:

* Long games show you more cards, whoever wins them. ``usual`` is the win rate to expect if the
  card made no difference: each game is weighted by the chance of seeing the card among as many
  cards as you saw in it.
* Few games say little. ``low``/``high`` is the 95% range, ``p`` is how often a card that makes
  no difference would land at least this far from ``usual``, and below MIN_DRAWN games drawn
  no percentage is shown at all.
"""

from __future__ import annotations

import html
import math
from collections import Counter
from typing import Callable, Iterable, Optional

from .stats import OFF_P, UNNAMED, deck_family, luck_pct

MIN_DRAWN = 20          # fewer games drawn than this: no percentage, only the count
EXACT_GAMES = 300       # more games than this use the normal curve instead of exact odds
Z95 = 1.96

E = html.escape


def cards_seen(rec) -> Counter:
    """Card id -> copies drawn: the kept hand, less what a mulligan put back, plus every draw."""
    if not rec.kept:
        return Counter()
    seen = Counter(rec.kept.cards)
    seen.subtract(Counter(rec.bottomed))
    seen.update(d.grp_id for d in rec.draws)
    return Counter({g: n for g, n in seen.items() if g and n > 0})


def chance_seen(deck_size: int, copies: int, seen: int) -> float:
    """Chance that ``seen`` random cards of the deck hold at least one of the copies."""
    seen = min(seen, deck_size)
    return 1 - math.comb(deck_size - copies, seen) / math.comb(deck_size, seen)


def wilson(wins: int, n: int) -> tuple[float, float]:
    """95% range for a win rate."""
    if not n:
        return 0.0, 1.0
    p, z2 = wins / n, Z95 * Z95
    mid = (p + z2 / (2 * n)) / (1 + z2 / n)
    half = Z95 * math.sqrt(p * (1 - p) / n + z2 / (4 * n * n)) / (1 + z2 / n)
    return max(0.0, mid - half), min(1.0, mid + half)


def _count_odds(chances: list[float]) -> list[float]:
    """Odds of 0, 1, 2 ... of these independent events happening."""
    odds = [1.0]
    for q in chances:
        nxt = [0.0] * (len(odds) + 1)
        for k, x in enumerate(odds):
            nxt[k] += x * (1 - q)
            nxt[k + 1] += x * q
        odds = nxt
    return odds


def no_effect_p(games: list[tuple[bool, bool, float]]) -> tuple[Optional[float], Optional[float]]:
    """(usual win rate, chance by luck) from (won, drawn, chance of drawing it) per game.

    If the card made no difference, whether you drew it would depend only on its chance, not on
    the result. The gap is wins minus usual over the games drawn, and p is how often random
    draws give a gap at least this big, either way.
    """
    total = sum(q for _, _, q in games)
    if not total:
        return None, None
    usual = sum(q for won, _, q in games if won) / total
    gap = abs(sum(won - usual for won, drawn, _ in games if drawn))
    var = sum(q * (1 - q) * (won - usual) ** 2 for won, _, q in games)
    if var < 1e-12:                 # always drawn, or every game went the same way
        return usual, None
    if len(games) > EXACT_GAMES:
        return usual, math.erfc(gap / math.sqrt(2 * var))
    wins = _count_odds([q for won, _, q in games if won])
    losses = _count_odds([q for won, _, q in games if not won])
    p = sum(a * b for i, a in enumerate(wins) for j, b in enumerate(losses)
            if abs(i * (1 - usual) - j * usual) >= gap - 1e-9)
    return usual, min(1.0, p)


def card_stats(recs: Iterable, info: Callable[[int], tuple[str, Optional[bool]]]) -> list[dict]:
    """One entry per deck (most games first) with a row per nonland card.

    ``recs`` are the saved games (arena_stat_tracker.shuffle.collect.GameRecord). ``info`` gives a card id's
    name and whether it's a land; printings with the same name count as one card.
    """
    recs = [r for r in recs if r.result in ("win", "loss") and r.kept and r.deck]
    land: dict[int, bool] = {d.grp_id: d.is_land for r in recs for d in r.draws if d.is_land is not None}
    known: dict[int, tuple[str, bool]] = {}

    def card(grp: int) -> tuple[str, bool]:
        if grp not in known:
            name, is_land = info(grp)
            known[grp] = (name or f"Card #{grp}", bool(land.get(grp) if is_land is None else is_land))
        return known[grp]

    decks: dict[str, list] = {}
    for r in recs:
        decks.setdefault(deck_family(r.deck_name) or UNNAMED, []).append(r)
    out = []
    for deck, games in decks.items():
        games.sort(key=lambda r: (r.started_ms or 0, r.match_id, r.game_number))
        by_card: dict[str, list[tuple[bool, bool, float]]] = {}
        latest: Counter = Counter()
        for r in games:
            copies: Counter = Counter()
            for g in r.deck:
                name, is_land = card(g)
                if not is_land:
                    copies[name] += 1
            seen = cards_seen(r)
            drawn = {card(g)[0] for g in seen}
            size = len(r.deck)
            for name, n in copies.items():
                by_card.setdefault(name, []).append(
                    (r.result == "win", name in drawn, chance_seen(size, n, sum(seen.values()))))
            if r.game_number == 1:          # later games of a match can be sideboarded
                latest = copies
        rows = []
        for name, played in by_card.items():
            n = sum(d for _, d, _ in played)
            wins = sum(w for w, d, _ in played if d)
            row = {"card": name, "copies": latest[name], "games": len(played), "drawn": n, "wins": wins,
                   "losses": n - wins, "enough": n >= MIN_DRAWN, "winrate": None, "low": None, "high": None,
                   "usual": None, "p": None}
            if row["enough"]:
                row["winrate"] = wins / n
                row["low"], row["high"] = wilson(wins, n)
                row["usual"], row["p"] = no_effect_p(played)
            rows.append(row)
        # By games drawn, not by win rate: the top of a win rate list is mostly luck.
        rows.sort(key=lambda c: (-c["drawn"], c["card"]))
        tested = [c for c in rows if c["p"] is not None]
        for c in rows:
            # Counted against every card tested at once, so luck rarely puts any card here.
            c["clear"] = c["p"] is not None and c["p"] * len(tested) < OFF_P
        wins = sum(r.result == "win" for r in games)
        out.append({"deck": deck, "games": len(games), "wins": wins, "losses": len(games) - wins,
                    "tested": len(tested), "cards": rows, "last": games[-1].started_ms or 0})
    out.sort(key=lambda d: (-d["games"], d["deck"]))
    return out


def card_info() -> Callable[[int], tuple[str, Optional[bool]]]:
    """Names and land types from Arena's own card files (no web). Unknown cards give ("", None)."""
    try:
        from ..cards import CardDB
        cards = CardDB.auto(use_scryfall=False)
    except Exception:
        return lambda grp: ("", None)

    def info(grp: int) -> tuple[str, Optional[bool]]:
        try:
            c = cards.get(grp)
        except Exception:           # Arena is updating its card file
            return "", None
        return (c.name, c.is_land if c.types else None) if c else ("", None)
    return info


# ---------------- words ----------------
def _pct(x: Optional[float]) -> str:
    return "-" if x is None else f"{100 * x:.0f}%"


def verdict(d: dict) -> str:
    """What this deck's numbers do and don't say, in a sentence or two."""
    if not d["tested"]:
        most = max((c["drawn"] for c in d["cards"]), default=0)
        return (f"Too early to say anything about single cards. Your most-drawn card was in {most} "
                f"game{'' if most == 1 else 's'}; percentages start at {MIN_DRAWN}.")
    clear = [c for c in d["cards"] if c["clear"]]
    if clear:
        names = ", ".join(f"{c['card']} ({'above' if c['winrate'] > c['usual'] else 'below'} usual)" for c in clear)
        return (f"Stands out even after allowing for the {d['tested']} cards checked: {names}. "
                "That can still be the matchups or the situations you draw it in.")
    few = sum(c["p"] is not None and c["p"] < OFF_P for c in d["cards"])
    have = (f"{few} of {d['tested']} cards is under 5%" if few == 1 else f"{few} of {d['tested']} cards are under 5%")
    return (f"No card stands out from luck yet. {have}, and luck alone would put about "
            f"{d['tested'] * OFF_P:.1f} there.")


HELP = ("Drawn = in the hand you kept, or drawn during the game. Usual = the win rate to expect in those games if the "
        "card made no difference; it allows for long games showing you more cards. Likely range = where the true win "
        "rate probably is (95%). Chance by luck = how often a card that makes no difference would land this far from "
        "usual. Don't cut a card on one low number: wait until it is named at the top as standing out.")


# ---------------- dashboard ----------------
CSS = """
.cardpick{background:#151c28;color:#e6ebf2;border:1px solid #2d3a50;border-radius:8px;padding:10px 14px;font:inherit;max-width:100%}
.cardpick:focus-visible{outline:2px solid #7fb0ff}
.rng{position:relative;width:180px;height:16px;background:#1d2636;border-radius:4px}
.rng i{position:absolute;top:5px;height:6px;border-radius:3px;background:#5b7fb8}
.rng b{position:absolute;top:3px;width:10px;height:10px;margin-left:-5px;border-radius:50%;background:#fff}
.rng u{position:absolute;top:0;width:2px;height:16px;margin-left:-1px;background:#f0b35a}
.key i,.key b,.key u{display:inline-block;vertical-align:middle;margin:0 5px 0 12px}
.key i{width:22px;height:6px;border-radius:3px;background:#5b7fb8}.key b{width:10px;height:10px;border-radius:50%;background:#fff}
.key u{width:2px;height:16px;background:#f0b35a}.key i:first-child{margin-left:0}
.onedeck{scroll-margin-top:110px}
.cards tbody th{white-space:normal;min-width:150px}
"""

# Each game type has its own list; the picked deck is kept by name through the page's reloads.
JS = """
const cardDeck=(d)=>{document.querySelectorAll('.cardpick').forEach(s=>{
if([...s.options].some(o=>o.value===d))s.value=d;
(s.closest('.scope')||s.closest('.gt')).querySelectorAll('.carddeck').forEach(c=>c.hidden=c.dataset.deck!==s.value);});};
document.querySelectorAll('.cardpick').forEach(s=>s.addEventListener('change',()=>{cardDeck(s.value);
sessionStorage.setItem('cardDeck',s.value)}));
document.querySelectorAll('.deckgo').forEach(b=>b.addEventListener('click',()=>{const d=b.dataset.deck;cardDeck(d);
sessionStorage.setItem('cardDeck',d);b.closest('.gt').querySelector('.onedeck').scrollIntoView();}));
cardDeck(sessionStorage.getItem('cardDeck'));
"""


def _range_bar(c: dict) -> str:
    at = lambda x: f"{100 * x:.1f}%"
    text = f"{_pct(c['low'])} to {_pct(c['high'])}, usual {_pct(c['usual'])}"
    return (f'<div class="rng" role="img" aria-label="{text}" title="{text}">'
            f'<i style="left:{at(c["low"])};width:{at(c["high"] - c["low"])}"></i>'
            f'<u style="left:{at(c["usual"])}"></u><b style="left:{at(c["winrate"])}"></b></div>')


def _name(c: dict) -> str:
    note = f'<span class="muted">x{c["copies"]}</span>' if c["copies"] else '<span class="tag">not in latest list</span>'
    return f"{E(c['card'])} {note}"


def _luck_cell(c: dict) -> str:
    if c["p"] is None:
        return "-"
    return f'<span class="{"tag" if c["p"] < OFF_P else ""}">{luck_pct(c["p"])}</span>'


def cards_html(decks: list[dict], table: Callable[[list, list], str]) -> str:
    """The Card win rates section for one game type. ``table`` is the dashboard's table maker."""
    if not decks:
        return '<div class="card muted">No finished games with a known deck yet.</div>'
    options = "".join(f'<option value="{E(d["deck"])}">{E(d["deck"])} ({d["games"]} game{"" if d["games"] == 1 else "s"})</option>'
                      for d in decks)
    out = [f'<div><select class="cardpick" aria-label="Deck">{options}</select></div>']
    for i, d in enumerate(decks):
        enough = [c for c in d["cards"] if c["enough"]]
        few = [c for c in d["cards"] if not c["enough"]]
        body = (f'<div class="card"><h2>{E(d["deck"])}: {d["wins"]}-{d["losses"]} in {d["games"]} '
                f'game{"" if d["games"] == 1 else "s"}</h2><div>{E(verdict(d))}</div>')
        if enough:
            body += '<div class="cards">' + table(
                ["Card", "Games drawn", "W-L", "Win% drawn", "Likely range (0 to 100%)", "Usual", "Chance by luck"],
                [[_name(c), str(c["drawn"]), f"{c['wins']}-{c['losses']}", f"<b>{_pct(c['winrate'])}</b>", _range_bar(c),
                  _pct(c["usual"]), _luck_cell(c)] for c in enough]) + "</div>"
            body += ('<div class="muted key"><i></i>likely range<b></b>your win rate when drawn<u></u>usual</div>'
                     f'<div class="muted">{HELP}</div>')
        body += "</div>"
        if few:
            body += (f'<div class="card"><h2>Drawn in fewer than {MIN_DRAWN} games</h2>'
                     '<div class="muted">Too few for a percentage to mean anything.</div><div class="cards">'
                     + table(["Card", "Games drawn", "W-L"],
                             [[_name(c), str(c["drawn"]), f"{c['wins']}-{c['losses']}"] for c in few]) + "</div></div>")
        out.append(f'<div class="carddeck" data-deck="{E(d["deck"])}"{" hidden" if i else ""}>{body}</div>')
    return "".join(out)


# ---------------- text ----------------
def render_cards(decks: list[dict], table: Callable[[list, list], str]) -> str:
    out = []
    for d in decks:
        out.append(f"{d['deck']}: {d['wins']}-{d['losses']} in {d['games']} game(s)\n{verdict(d)}")
        out.append(table(["Card", "Drawn", "W-L", "Win%", "Likely range", "Usual", "Luck"],
                         [[c["card"], c["drawn"], f"{c['wins']}-{c['losses']}",
                           *([_pct(c["winrate"]), f"{_pct(c['low'])} - {_pct(c['high'])}", _pct(c["usual"]), luck_pct(c["p"])]
                             if c["enough"] else ["too few", "", "", ""])] for c in d["cards"]]) + "\n")
    return "\n".join(out)
