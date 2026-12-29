# River House

A private poker table for you and your friends, played in the browser. Play chips only.

![Six players at the table](preview/six-wide-bb.png)

| Your stats | Adding bots |
|---|---|
| ![The stats page](preview/stats.png) | ![A table with five bots](preview/bots.png) |

- **No-limit hold'em and pot-limit Omaha**, up to nine players, on laptops and phones
- **Player stats:** VPIP, PFR, 3-bet, C-bet, fold to C-bet, steals, showdowns and more, for each table and for all time
- **Your stats:** a private page that finds the habits costing you chips and says what to do about them, with your results over time, all-in luck, seats, starting hands, opponents, and big hands to go back over
- **Bots:** the host can add as many as fit, in four styles, for hold'em and Omaha. See `noregrets/README.md` to make the hold'em ones strong
- **Equity and pot odds** on every street, worked out in your own browser from the cards you can see
- **Run it twice or three times** when two players are all in against each other, if both agree
- **Past hands** you can look back at while you play
- **Next hand:** starts by itself after 15 seconds, shown by a green line filling up round the table, or at once when the host presses the button
- **Host controls:** pause at any moment, give chips to anyone, change the blinds or the game
- **Tables survive a restart:** a hand in progress is cancelled and its bets are returned

## Start it

You need [Python](https://www.python.org/downloads/) 3.10 or newer and nothing else.

```
python server.py
```

Then open http://localhost:3000. Add `--lan` to let other devices on your network connect, or `--port 4000` to use another port.

## Play with friends online

Install the free tool cloudflared once:

```
winget install Cloudflare.cloudflared      # Windows
brew install cloudflared                   # Mac
```

Then double-click `start-online.bat` on Windows or `start-online.command` on a Mac. A link ending in trycloudflare.com appears after a few seconds. Send it to your friends. The link is different each time you start.

Anyone with the link can open the site, so share it only with people you want to play with.

## Your data

Accounts, stats, finished hands and open tables are saved in `riverhouse.db`, next to `server.py`. That file is private and is left out of this repository. Back it up if you want to keep your stats.

## Tests

```
python test_engine.py
python test_server.py
python test_bots.py
python test_analysis.py
```

## Files

| File | What it does |
|---|---|
| `engine.py` | The rules: dealing, betting, pots, hand ranking and stats |
| `server.py` | The web server, sign-in and saving |
| `bots.py` | The computer players |
| `analysis.py` | Works out how someone plays, for the Your stats page |
| `noregrets/` | Setup for the strong hold'em bot |
| `static/` | The page itself |
