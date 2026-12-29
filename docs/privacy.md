# Arena Stat Tracker privacy note

Arena Stat Tracker is free and runs on your own PC. It has no account, no ads and no analytics.

## What stays on your PC

Everything the tracker reads and works out stays in its data folder on your PC (the
**Data folder** button opens it): your Arena log, your games, decks, ranks, opponents' names
and decks, replays of your games, and your stats dashboard. Nothing in that folder is uploaded unless you turn on
sharing (below).

The **Stat card** is a picture made on your PC. It is only shared if you post it yourself, and it never shows opponents'
names or decks. **Save video** works the same way: the opponent's name is left out unless you tick the box, though their
cards are part of the replay. The **Stream overlay** is off until you turn it on, and shows only your own record, streak and rank.

The **Export** page saves files and copies text on your PC, and sends nothing. Opponents' names are left out of the files
unless you tick the box, and the summary for a chatbot has no player names. If you paste it into a chatbot, that company's privacy
terms apply to it.

**Back up my stats** saves one file where you choose. It holds your games (with opponents' names), decks, replays, settings and, if
you ever turned on sharing, your random id for the study. The app doesn't send it anywhere, so keep it as private as the data folder.
Sharing stays off after a restore until you turn it on again.

## What the app connects to

| When | Where | What is sent |
|---|---|---|
| Once a day, to check for updates (not in the Microsoft Store version, which the Store updates) | GitHub (`api.github.com`, `github.com`) | A normal web request for the latest release. No data about you or your games. |
| When you press **Update meta** | MTGGoldfish (`www.mtggoldfish.com`) | Normal requests for its public Standard metagame and deck pages. No data about you or your games. |
| When you watch a replay or save it as a video | Scryfall (`api.scryfall.com`, `cards.scryfall.io`) | The names and sets of the cards in that game, to get their pictures. Nothing about you, your opponent or the result. The app's window or your browser keeps the pictures for next time. |
| Only if you turn on sharing (and if you then ask for a deletion) | The shuffle study's Google Form (`docs.google.com`) | Your shared games or the deletion request, as described below. |

Everything else works offline. Your stats page and replays are files on your PC, shown in the app's window (or in your web
browser). **Privacy note** opens this page on GitHub.

The app's window uses Microsoft Edge WebView2, which is part of Windows. Microsoft collects some diagnostic data about how
WebView2 itself runs, such as crash reports, as [Microsoft describes](https://learn.microsoft.com/microsoft-edge/webview2/concepts/data-privacy).
Windows Settings > Privacy & security > Diagnostics & feedback controls the optional part. The tracker adds nothing to it, and it
turns off WebView2's check of page addresses (SmartScreen), since the window only opens the tracker's own files.

Like any website, GitHub, MTGGoldfish, Scryfall and Google can see your IP address when the app
contacts them.

## Sharing for the shuffle study (off unless you turn it on)

**Settings** in the app has a card for this. Nothing is sent until you press
**Share my games**.

**Sent for each finished game, including the ones already saved on your PC when you turn it on:** your
deck's cards, opening hands and mulligans, the cards you drew or that moved in your library and when, play or draw, the result, the queue, your rank, the number of turns and when
the game started.

**Never sent:** your Arena name or account id, opponents' names, deck names, Arena's match
ids, your log file, or anything else on your PC. Match ids are replaced with codes made from
a secret key that never leaves your PC.

Your games are grouped under a random id made for this install. It isn't linked to your name,
your Arena account or your email.

**Where it goes:** a Google Form owned by the study. Responses are kept in a Google Sheet that
only the study can see. Combined results, never single players' games, may be published.

**Turning it off:** press **Turn off** in the same place to stop sending.
**Turn off and delete** also sends a delete request for your random id. The study then drops
every game sent under that id from its data.

**Show me an example** saves an exact copy of what would be sent, so you can check it before
you turn sharing on.

## Uninstalling

Uninstall from Windows Settings > Apps.

- **Microsoft Store version:** Windows deletes the app's data folder, stats included. To keep
  them, press **Back up my stats** in Settings first. After installing again, press **Restore a backup**.
- **Regular installer:** your data folder is kept in case you reinstall. Delete it yourself if
  you want your local stats gone too.

The first time the Store version starts on a PC that has the regular version, it copies that
version's data folder, settings included. After that the two keep separate stats.

## Questions

Open an issue on the [Arena_Stat_Tracker GitHub page](https://github.com/D2Studios/Arena_Stat_Tracker/issues).
