# Game database and match history (`arena-history`)

Phases 1-2 of the personal stat tracker: one SQLite file that holds every game you played, so
later tools (deck and rank tracker, dashboard) read from one place.

- File: `<data dir>\tracker\games.db` (`ARENA_STATS_DATA_DIR`, default `%LOCALAPPDATA%\ArenaStatTracker`).
- Filled from the two histories the other tools already keep: `shuffle\games.json` (hands,
  draws, play/draw, rank, deck name, opponent) and `accuracy\games.json` (deck guesser's call,
  closest meta deck). Each history only writes its own columns, so syncing one never wipes the
  other. The full record from each is kept as JSON in the row too.
- The watcher (`arena-log watch`, or the Arena Stat Tracker app) adds each game as it ends.
- Free and local: no Claude, no web, no account.

## Use

```
arena-history                 # last 25 matches (syncs the saved histories first)
arena-history --update       # read new games from Arena's logs and archived logs first
arena-history --all --deck "Jeskai" --since 2026-12-01 --ranked
arena-history --json          # for scripts
arena-history decks           # record per deck, play/draw split, each deck version and what changed
arena-history rank            # rank by day (start, end, record), your peak and a forecast to Mythic
arena-history types           # record per game type (Standard Bo1, Standard Bo3, Quick Draft Bo1...)
arena-history decks --type "standard bo3"   # any view for one game type (bo1, historic, draft...)
arena-history matchups --deck "Jeskai"   # your decks against each opponent deck
arena-history cards --deck "Jeskai"   # how often you win when you draw each card
arena-history versions --deck "Jeskai"   # the latest version of a deck against its most played other one
arena-history insights        # what stands out in your matches, and what could be luck
arena-history export --out D:\stats   # matches and games as CSV files (--names adds opponents' names)
arena-history repeats         # the same opponent deck in back-to-back matches, against chance
```

An opponent whose deck matches no meta list is an "Off-meta deck". If they showed a Jace planeswalker
in any game of the match it's named "Off meta - Jace" instead, in saved games too.

`repeats` (also on the dashboard's Match history page, where a repeat is tagged "2 in a row")
looks at every saved match in order, whatever the queue or the break between them. An unclear or
off-meta opponent ends a run, since we can't say it was the same deck. "Chance" puts the same
opponents in a random order; if the meta shifts a lot over your history, some extra repeats are
expected from that alone.

**Chance by luck**: stats that test something (shuffle checks, land luck, repeats, win streaks) show
how often luck alone gives a result at least that far off. Win rates show it from 10 matches,
measured against 50/50 matches. Anything under 5% is unusual. Many stats are checked at once, so about
1 in 20 will fall under 5% by luck: one low number isn't proof.

All views count matches (a Bo3 counts once) and use game 1 for play/draw. A deck version is
game 1's exact main deck, so sideboarding doesn't make new versions; changes between versions
use card names from the deck history, else Arena's card database. Arena keeps a day's last
rank only going into a match, so a day's end rank is the next day's starting rank (same
month only, since ranks reset each season), else the rank before its last match (marked `*`).
Opponent decks are the deck guesser's settled call; others show as "Unclear".
Arena copies ("Jeskai Artifacts (3)") count with the original deck, each list as a version;
Arena's default names ("Imported Deck (13)") stay separate.

## Rank forecast

The Rank page (and `arena-history rank`) says about how many more ranked matches you need to reach
Mythic at your win rate, and at a few others, with the chance of making it before the season ends.

- Your tier, step, the steps per tier and the season dates come from Arena's log, so the forecast starts
  from the exact step you're on. The last reading is kept in `tracker\rank.json`.
- Win rate: this season's ranked matches, or your last 50 ranked ones until the season has 20. It uses Bo1
  or Bo3, whichever you play more. With fewer than 10 matches only the table of win rates shows.
- Steps: a Bo1 win is +2 up to Gold and +1 in Platinum and Diamond, a loss is -1. Bo3 is +2 and -2.
  Bronze losses are free, you can't drop out of a rank, and after moving up a tier your first 3 losses
  can't drop you back. These rules aren't in the log; if Arena changes them, edit `arena_stat_tracker/tracker/forecast.py`.
- The odds are worked out exactly from those rules, not simulated. They assume each match is a separate
  coin flip at the same win rate.

## Replays

Match history on the dashboard has a **Watch** link for each game that has a replay. It opens a page
(`tracker\replay.html`) that steps through the game: both battlefields, your hand, life, graveyards,
exile and the stack, with a play-by-play. Back/Next (or the arrow keys), Play (or space), a slider and
a turn picker move through it.

- Made from Arena's log after each match, and by `arena-history --update` for every log still
  around: Arena's two and the copies in `<data dir>\logs`. A game whose log is gone can't be replayed.
- One small compressed file per game in `tracker\replays`. Delete a file to drop that replay; delete
  `replays\index.json` as well to have the logs read again.
- **Save video** turns the turns you pick into a video file (wide, or tall for Shorts and TikTok). The browser
  makes it on your PC, faster than the video plays where the browser has a video encoder (WebCodecs, as in
  Chrome and Edge); elsewhere it records in real time with the tab in front. The opponent is called "Opponent" unless
  you tick the box, and you can change your own name. Chrome and Edge make an MP4; browsers that can't, a WebM.
- The opponent's hand shows as card backs, except cards Arena revealed. Spell targets aren't shown yet.
- Card pictures load from Scryfall when you open a replay (only card names and sets are sent). Offline,
  cards are plain tiles with their names.
- Code: `arena_stat_tracker/tracker/replays.py` (recording), `arena_stat_tracker/tracker/replay_page.py` (the page).

## Card win rates

The dashboard's **Card win rates** page (and `arena-history cards`) shows, per deck, how often you won the
games where you drew each card. It uses your own saved games only, so it works for games saved earlier too.

- Counted per game, not per match. Drawn = in the hand you kept (less cards a mulligan put back) or drawn
  during the game; cards fetched, exiled or milled don't count. Lands are left out.
- A game counts for a card only if the card was in the deck that game. Cards no longer in the deck stay, tagged.
- **Usual** is the win rate to expect in those games if the card made no difference. Plain "drawn against not
  drawn" is unfair: whoever wins the longer games sees more cards, so every card looks good (or bad).
- **Likely range** is the 95% range. **Chance by luck** is how often a card that makes no difference would land
  at least that far from usual.
- Under 20 games drawn there is no percentage. The list is sorted by games drawn, not win rate, because the
  top of a win rate list is mostly luck. A card is named as standing out only if it passes a check that allows
  for every card in the deck being tested at once.
- Card names come from Arena's own card files. Code: `arena_stat_tracker/tracker/cardstats.py`.

## Comparing deck versions

On the **My decks** page, a deck with two or more versions gets a side-by-side card: pick any two and see the cards
that changed and both records, overall, on the play and draw, and against each opponent deck.

- **Chance by luck** is Fisher's exact test: how often two equally good versions end up at least that far apart.
  It needs 5 matches with each version. Even a true 10-point gap takes about 400 matches with each to show reliably.
- The page keeps a deck's 12 most played versions and always the latest. Code: `arena_stat_tracker/tracker/versions.py`.

## Insights

The **Insights** page splits your matches in two in several ways and says what stands out: each matchup against the rest of
that deck's matches, each deck against your others, play against draw, the opponent's deck style, matches right
after two losses in a row, the 6th match of a session and later, and 7-card hands kept with few or many lands.

- A check needs 10 matches (or games) on each side. "Stands out" allows for every check made at once
  (Benjamini-Hochberg at 5%); cards come from the Card win rates page's own test.
- Up to three checks under 20% are listed as "could be luck", and every check is in a table. With few
  matches, "nothing stands out" is the usual and correct answer. Code: `arena_stat_tracker/tracker/insights.py`.

## What-if

The **What-if** page takes a deck's latest list, lets you change copies or add any card Arena knows, and shows old and new odds:
lands on time, too few or too many lands, drawing the changed cards, casting each spell on the turn it costs, and the curve.

- Exact math in the browser, half on the play and half on the draw. It doesn't predict a win rate.
- Only lands count as mana. A land that enters tapped or has a condition counts as ready, and one that fetches a basic
  counts as every color. Best-of-one hand picking, mulligans and cost reductions aren't included. Legality isn't checked.
- Names, costs and land colors come from Arena's card file; `tracker\whatif-cards.js` holds them for the page and is
  rewritten when Arena updates. Changes are kept in the browser until the deck itself changes. Code: `arena_stat_tracker/tracker/whatif.py`.

## Export

The **Export** page saves all matches or games as a CSV file for Excel or Google Sheets, and has a text summary (records,
matchups, deck lists, insights) to paste into an AI chatbot. The tracker sends nothing itself. Opponents' names are only in the
CSV if you tick the box, and never in the summary. Code: `arena_stat_tracker/tracker/export.py`.

## Highlights

The dashboard's **Highlights** page finds your wildest games by itself, best first, and the Overview shows up
to three from the current session. **Watch** opens the replay where the moment starts. **Save video** opens it
with the clip filled in: the turns, a speed that keeps it under a minute, and an opening title you can change.

| Tag | When |
| --- | --- |
| Close call | Won after falling to 3 life or less |
| Comeback | Won after trailing by 12 life or more (not if the opponent gave up while still far ahead) |
| Huge turn | The opponent lost 20 or more life in one turn of a game you won |
| Fast win | Won by damage in 4 of your own turns or fewer |
| Giant creature, Army, Sky-high life | A creature with 15 power, 10 creatures, or 40 life in a game you won |
| So close | Lost with the opponent at 1 or 2 life |
| Marathon | 30 turns or more, counting both players' |

The limits are at the top of `arena_stat_tracker/tracker/highlights.py`; on 191 real games about one in six got a tag.
Only games with a replay count.

## Stream overlay

The app's **Stream overlay** page puts your record, streak and rank on your stream. Off until you turn it on.

1. Press **Turn on**, then **Copy path**.
2. In OBS add a **Browser** source, tick **Local file**, paste the path and type in the size the window shows.

- **Record** counts this session (the default; a break of 2 hours starts a new one), today or this month, all
  matches or ranked only. The streak covers the same matches. **Reset record** starts again from 0-0.
- The record changes when a match ends, so a best of 3 counts once it's over. Rank and its progress dots
  change when Arena reports them, a few seconds later.
- The app has to be open. It shows only your own results: no opponent, no deck guess, no advice.
- Files: `tracker\stream-overlay.html` (the page) and `stream-overlay.js` (the numbers). Code: `arena_stat_tracker/tracker/stream.py`.

## Stat card

The dashboard's **Stat card** page draws one picture of your week, season (calendar month) or year to post: record, a
square per match, best deck, oddest luck, highest rank, best win streak and damage dealt. Wide (1920x1080) or tall
(1080x1920); save it as a PNG or copy it. The browser makes it on your PC and nothing is uploaded.

- It never shows opponents' names or decks. Your name is on it only if you type it, and the deck's name can be left off.
- Best deck: the best record among decks with 5 or more matches, by the low end of the win rate's 95% range, so 60-40
  beats 4-1. With no deck at 5 matches it shows the most played one.
- Oddest luck: the least likely of your longest win and loss streaks (against a 50/50 player), how often you went first, short-on-lands and
  flood counts, and the single game with the strangest first draws. You can pick another or leave it off. The least likely of
  several usually looks odd by chance, so the card always gives the chance too.
- Damage shows only when at least 90% of the period's games have it saved.
- Code: `arena_stat_tracker/tracker/statcard.py`.

## Game types

Every match counts under one game type: its format plus best of 1 or 3 (`arena_stat_tracker/gametypes.py`). The
format comes from Arena's event id (`Traditional_Ladder` = Standard Bo3, `Timeless_Ladder` = Timeless
Bo1, `QuickDraft_...` = Quick Draft Bo1) and best of 1 or 3 from the match rules in the log, else the
id. Types are worked out when stats are read, so games saved earlier are split too. An event the
tracker doesn't know keeps its own name. Once you have played more than one type, the dashboard shows
a button per type; Rank stays one ladder. Opponent decks are only named in Standard, because the deck
lists are Standard's; in other formats a deck you label yourself (`arena-accuracy --label`) still shows.

## Total damage

The Overview (and the end of `arena-history`) shows total damage done and taken, for the picked
filter and game type. Done = damage your cards dealt to the opponent; taken = damage dealt to you from
any source, your own cards included. Damage to creatures and planeswalkers, paying life and "loses
life" effects aren't damage, so they don't count. Games saved before this was added are filled in from
their logs by `arena-history --update`; a game whose log is gone has no damage, and the tile
says how many games the total covers. Damage is never part of the shared games.

## Tables

- `games`: one row per game (match id + game number): date, queue, best of, opponent name,
  result, match result, play/draw, mulligans, lands in the opening 7 and in the kept hand,
  turns, damage done and taken, rank going in, deck hash and name, closest meta deck, opponent deck (guesser), raw JSON.
- `decks`: one row per exact main deck (`deck_hash` = sorted card ids), so a changed list is a
  new deck version under the same name; first and last time played.
- `matches` (view): games grouped by match, with game wins/losses and game 1 play/draw.


## Dashboard (`arena-dashboard`)

```
arena-dashboard               # build <data dir>\tracker\dashboard.html and open it in your browser
arena-dashboard --update      # read new games from your Arena logs first
arena-dashboard --no-open     # just write the page
```

One self-contained HTML page (no server, no web requests): Overview (record, rank, play vs
draw, land luck, your decks, rank by day, recent matches, top deck's matchups; filter All time /
This week / Ranked only, and by game type), Match history, Decks (versions and every matchup), Card win rates, Rank, Luck,
Meta (MTGGoldfish meta share next to how often you faced each deck and your record).
All stats has the rest: hands, mulligans, play and draw, and your record by hour and by day.

- Closing the window leaves the app running behind an icon by the clock, so games are still saved. Right-click the icon (or use Settings) to
  quit. Settings can turn that off, and has a **Start with Windows** switch in the installed app.
- The app shows these pages in its own window, with a **Settings** page for its buttons and switches: Read past games, Update meta, deck
  styles, sharing and the data folder. The stream overlay has its own page with an on/off switch, under Share. On a PC without Microsoft's WebView2 (part of Windows 11 and nearly every
  Windows 10), a small window has the buttons and the pages open in the browser. A source install needs `pip install -e .[app]` for the one window.
- The menu is grouped (Games, Decks, Analysis, Share) and stays in place, and so do the time and game type buttons.
  Buttons that can't change a page are greyed out there. Deck versions, their comparison and the forecast are always all time.
- Match history shows 25 matches at a time, with a box to find a deck, an opponent's deck or a date. Other long tables have a "Show all" button.
- Overview shows a short welcome the first time the page is opened, once per browser. The setup steps stay until the first match. Empty pages say what will fill them.
- **Back up my stats** in Settings saves your games, decks, replays and settings to one .zip file. **Restore a backup** adds what's in it to the
  stats on this PC: nothing here is removed, and a game in both places is kept once. The Microsoft Store version's data folder is deleted when
  you uninstall it, so back up first. Arena's own logs aren't in the backup.
- **Deck styles** in the app's Settings corrects a wrong style guess for an opponent deck (saved in `tracker\deck_styles.json`).
Once the page exists, the watcher rebuilds it after each game. An open page reloads itself only when that
happened (it looks at `dashboard-stamp.js` every 20 seconds).


## Sharing for the shuffle study (optional, off by default)

`arena_stat_tracker/tracker/share.py`, the app's **Sharing...** button. Settings in
`<data dir>\tracker\sharing.json`. When on, the watcher sends finished games from
`shuffle\games.json` after each game (in the background; a failure retries after the next
game). Each game drops `opponent`, `deck_name`, `deck_id`, `source_log`, `notes` and the streak
fields; `match_id` becomes an HMAC code with a random key that stays on the PC. Games are batched
(under 30,000 characters per submission) under a random sharer id. "Turn off and delete" sends a
`delete` request for that id and forgets it only once the request went through. The inbox
address is `INBOX` in share.py (no credentials; the inbox only accepts new entries and the study
screens what arrives): a Google Form whose answers go to a Sheet.
`ARENA_STATS_SHARE_URL` points it at a JSON endpoint for testing.
