#!/bin/bash
# Double-click this on a Mac to play with friends online. Windows has start-online.bat.
cd "$(dirname "$0")" || exit 1
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"

for python in python3 python3.14 python3.13 python3.12 python3.11 python3.10 none; do
  "$python" -c 'import sys, hashlib; hashlib.scrypt; sys.exit(sys.version_info < (3, 10))' 2>/dev/null && break
done
if [ "$python" = none ]; then
  echo "River House needs Python 3.10 or newer. Run this once, then try again:  brew install python@3.12"
  exit 1
fi
if ! command -v cloudflared >/dev/null; then
  echo "To play online you need one free tool. Run this once, then try again:  brew install cloudflared"
  exit 1
fi

# Use the game that is already open, if there is one
if curl -s http://localhost:3000/ | grep -q 'River House'; then
  echo "River House is already running, so the link will open that game."
else
  "$python" server.py &
  game=$!
  trap 'kill $game 2>/dev/null' EXIT
  trap 'exit 1' INT TERM HUP
  sleep 2
  if ! kill -0 $game 2>/dev/null; then exit 1; fi
fi

echo
echo "In a few seconds a link ending in trycloudflare.com appears below. Send it to your friends."
echo "Anyone with the link can open the site, so share it only with people you want to play with."
echo "Keep this window open while you play. The link is different each time you start."
echo
cloudflared tunnel --url http://localhost:3000
