# River House

A private poker table for you and your friends, played in the browser. Play chips only.

![Six players at the table](preview/six-wide-bb.png)

- **No-limit hold'em and pot-limit Omaha**, up to nine players, on laptops and phones
- **Player stats:** VPIP, PFR, 3-bet, C-bet, fold to C-bet, steals, showdowns and more, for each table and for all time
- **Equity and pot odds** on every street, worked out in your own browser from the cards you can see
- **Past hands** you can look back at while you play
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

Accounts, stats and open tables are saved in `riverhouse.db`, next to `server.py`. That file is private and is left out of this repository. Back it up if you want to keep your stats.

## Tests

```
python test_engine.py
python test_server.py
```

## Files

| File | What it does |
|---|---|
| `engine.py` | The rules: dealing, betting, pots, hand ranking and stats |
| `server.py` | The web server, sign-in and saving |
| `static/` | The page itself |
