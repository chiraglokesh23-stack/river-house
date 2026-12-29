"""River House: a private poker table for friends. Run with: python server.py

    python server.py          this computer only (use start-online.bat to invite friends)
    python server.py --lan    also reachable by devices on the same network

Python 3.10+ and nothing else. All dealing and rule checks happen here, in engine.py.
"""
import argparse
import hashlib
import hmac
import json
import os
import re
import secrets
import socket
import sqlite3
import sys
import threading
import time
import traceback
import unicodedata
from collections import Counter, deque
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import analysis
import bots
from engine import GAMES, MAX_SEATS, GameError, Room, check_blinds

HERE = Path(__file__).resolve().parent
STATIC = {
    '/icon.svg': ('icon.svg', 'image/svg+xml'),
    '/style.css': ('style.css', 'text/css; charset=utf-8'),
    '/app.js': ('app.js', 'text/javascript; charset=utf-8'),
    '/odds.js': ('odds.js', 'text/javascript; charset=utf-8'),
    '/profile.css': ('profile.css', 'text/css; charset=utf-8'),
    '/profile.js': ('profile.js', 'text/javascript; charset=utf-8'),
    '/history.css': ('history.css', 'text/css; charset=utf-8'),
    '/history.js': ('history.js', 'text/javascript; charset=utf-8'),
    '/analysis.css': ('analysis.css', 'text/css; charset=utf-8'),
    '/analysis.js': ('analysis.js', 'text/javascript; charset=utf-8'),
}
INDEX = ('index.html', 'text/html; charset=utf-8')
CSP = ("default-src 'self'; style-src 'self' https://fonts.googleapis.com; "
       "font-src https://fonts.gstatic.com; frame-ancestors 'none'; base-uri 'none'")

CODE_LETTERS = 'ABCDEFGHJKMNPQRSTUVWXYZ'      # no I, L or O
MAX_BODY = 8 * 1024
MAX_ROOMS = 200
ROOM_IDLE = 2 * 60 * 60
KEEP_TABLES = 24 * 60 * 60                    # a table saved longer ago is not reopened
SAVE_RETRY = 5
POLL_SECONDS = 20
MAX_WRONG_PINS = 5
PIN_LOCK_SECONDS = 5 * 60
SESSIONS_PER_PLAYER = 10
MOST_HANDS = 3000                             # the newest hands the analysis looks at

# LOCK guards ROOMS, STATS, OMAHA, CHATS, the save lists and everything inside a Room. DB_LOCK guards DB and
# may be taken while holding LOCK, never the other way round.
LOCK = threading.Condition()
ROOMS = {}
STATS = {}                                    # player id -> lifetime Counter for hold'em
OMAHA = {}                                    # the same for Omaha
CHATS = {}                                    # player id -> times of recent chat lines
DB = None
DB_LOCK = threading.Lock()
STATS_DUE = set()                             # player ids whose stats still have to be saved
KEPT = {}                                     # table code -> number of the last hand stored for good
SAVE_LATER = {}                               # table code -> when to try a failed save again
WRONG = {}                                    # name key -> [attempts, locked until]
WRONG_LOCK = threading.Lock()
HASHING = threading.BoundedSemaphore(4)       # each PIN hash uses 16 MB


class ApiError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


# ---------- storage ----------

def open_db(path):
    global DB
    DB = sqlite3.connect(path, timeout=1, check_same_thread=False)
    DB.executescript('''
        PRAGMA journal_mode = WAL;
        CREATE TABLE IF NOT EXISTS players(
            id TEXT PRIMARY KEY, name TEXT NOT NULL, name_key TEXT NOT NULL UNIQUE,
            salt BLOB NOT NULL, pin BLOB NOT NULL, stats TEXT NOT NULL DEFAULT '{}');
        CREATE TABLE IF NOT EXISTS sessions(
            token TEXT PRIMARY KEY, player TEXT NOT NULL REFERENCES players(id));
        CREATE INDEX IF NOT EXISTS sessions_player ON sessions(player);
        CREATE TABLE IF NOT EXISTS tables(
            code TEXT PRIMARY KEY, saved REAL NOT NULL, data TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS hands(
            id INTEGER PRIMARY KEY, code TEXT NOT NULL, no INTEGER NOT NULL, game TEXT NOT NULL,
            bots INTEGER NOT NULL, data TEXT NOT NULL, UNIQUE(code, no));
        CREATE TABLE IF NOT EXISTS hand_players(
            player TEXT NOT NULL, hand INTEGER NOT NULL, fair TEXT, PRIMARY KEY(player, hand)) WITHOUT ROWID;
    ''')
    if 'omaha' not in [column[1] for column in DB.execute('PRAGMA table_info(players)')]:
        DB.execute("ALTER TABLE players ADD COLUMN omaha TEXT NOT NULL DEFAULT '{}'")


def db_row(sql, *args):
    with DB_LOCK:
        return DB.execute(sql, args).fetchone()


def stored_stats(pid):
    """(hold'em, Omaha) counters. The stats column has always been hold'em."""
    row = db_row('SELECT stats, omaha FROM players WHERE id = ?', pid)
    return tuple(Counter(json.loads(text)) for text in row or ('{}', '{}'))


def load_stats(pid):
    if pid not in STATS:
        STATS[pid], OMAHA[pid] = stored_stats(pid)


def keep_hands(code, hands, bots=()):
    """Store finished hands for good, for the analysis. Call it inside a transaction.

    The newest one is stored again each time, as someone may still show their cards."""
    for hand in hands:
        if hand['no'] < KEPT.get(code, 0):
            continue
        players = [{**p, 'bot': True} if p['pid'] in bots else p for p in hand['players']]
        DB.execute('''INSERT INTO hands(code, no, game, bots, data) VALUES(?, ?, ?, ?, ?)
                      ON CONFLICT(code, no) DO UPDATE SET data = excluded.data''',
                   (code, hand['no'], hand['game'], any(p.get('bot') for p in players),
                    to_json({**hand, 'players': players})))
        DB.executemany('''INSERT OR IGNORE INTO hand_players(player, hand)
                          SELECT ?, id FROM hands WHERE code = ? AND no = ?''',
                       [(p['pid'], code, hand['no']) for p in players if not p.get('bot')])


def save_room(room, players=()):
    """Save a table, together with the stats of the players whose hand just ended.

    One transaction, so a crash can never keep one without the other. A failure is
    logged and tried again later. It must not stop the game."""
    STATS_DUE.update(players)
    try:
        data = to_json(room.snapshot())
        rows = [(json.dumps(STATS[pid]), json.dumps(OMAHA[pid]), pid) for pid in STATS_DUE]
        with DB_LOCK, DB:
            DB.executemany('UPDATE players SET stats = ?, omaha = ? WHERE id = ?', rows)
            DB.execute('INSERT OR REPLACE INTO tables VALUES(?, ?, ?)', (room.code, time.time(), data))
            keep_hands(room.code, room.history)
        if room.history:
            KEPT[room.code] = room.history[-1]['no']
        room.unsaved = False
        STATS_DUE.clear()
        SAVE_LATER.pop(room.code, None)
    except Exception as error:
        if room.code not in SAVE_LATER:
            print(f'Could not save table {room.code}, will keep trying: {error}', file=sys.stderr)
        SAVE_LATER[room.code] = room.clock() + SAVE_RETRY


def save_changes(room):
    if room.unsaved and room.clock() >= SAVE_LATER.get(room.code, 0):
        save_room(room)


def forget_room(code):
    ROOMS.pop(code, None)
    SAVE_LATER.pop(code, None)
    KEPT.pop(code, None)
    try:
        with DB_LOCK, DB:
            DB.execute('DELETE FROM tables WHERE code = ?', (code,))
    except Exception as error:
        print(f'Could not delete the saved table {code}: {error}', file=sys.stderr)


def restore_rooms():
    """Reopen the tables that were open when the server last stopped."""
    with DB_LOCK:
        for code, data in DB.execute('SELECT code, data FROM tables').fetchall():
            try:                              # hands from before they were stored for good
                data = json.loads(data)
                with DB:
                    keep_hands(code, data['history'], {pid for pid, e in data['ledger'].items() if e.get('bot')})
            except Exception as error:
                print(f'Could not store the past hands of {code}: {error!r}', file=sys.stderr)
    with DB_LOCK, DB:
        DB.execute('DELETE FROM tables WHERE saved < ?', (time.time() - KEEP_TABLES,))
        saved = DB.execute('SELECT code, data FROM tables').fetchall()
    for code, data in saved:
        try:
            data = json.loads(data)
            for seat in data['seats']:
                if not seat.get('bot'):
                    load_stats(seat['pid'])
            open_room(Room.restore(data, STATS, omaha_stats=OMAHA))
        except Exception as error:
            print(f'Could not reopen table {code}: {error!r}', file=sys.stderr)


def open_room(room):
    room.on_hand = lambda lines: save_room(room, lines)
    ROOMS[room.code] = room


# ---------- signing in ----------

def token_hash(token):
    return hashlib.sha256(token.encode('utf-8', 'surrogatepass')).hexdigest()


def pin_hash(pin, salt):
    with HASHING:
        return hashlib.scrypt(pin.encode('utf-8', 'surrogatepass'), salt=salt, n=2**14, r=8, p=1)


def count_attempt(key):
    """Counted before the PIN is checked, so parallel guesses cannot slip past the limit."""
    now = time.monotonic()
    with WRONG_LOCK:
        if len(WRONG) > 5000:
            for old in [k for k, (_, until) in WRONG.items() if until < now]:
                del WRONG[old]
        entry = WRONG.setdefault(key, [0, 0])
        if entry[1] and entry[1] <= now:
            entry[:] = [0, 0]
        if entry[1] or entry[0] >= MAX_WRONG_PINS:
            raise ApiError(429, 'Too many wrong PINs for that name. Try again in 5 minutes.')
        entry[0] += 1


def signin(body):
    name, pin = body.get('name'), body.get('pin')
    if not isinstance(name, str) or not isinstance(pin, str):
        raise ApiError(400, 'Enter a name and a PIN.')
    name = ' '.join(unicodedata.normalize('NFKC', name).split())
    if not 1 <= len(name) <= 16 or not name.isprintable():
        raise ApiError(400, 'Names are 1 to 16 ordinary characters.')
    if not 4 <= len(pin) <= 32:
        raise ApiError(400, 'PINs are 4 to 32 characters.')

    key = name.casefold()
    find = 'SELECT id, name, salt, pin FROM players WHERE name_key = ?'
    row, created = db_row(find, key), False
    if not row:
        salt = secrets.token_bytes(16)
        row = (secrets.token_hex(8), name, salt, pin_hash(pin, salt))
        with DB_LOCK, DB:
            created = DB.execute(
                'INSERT OR IGNORE INTO players(id, name, name_key, salt, pin) VALUES(?, ?, ?, ?, ?)',
                (row[0], name, key, row[2], row[3])).rowcount == 1
        if not created:                       # someone took the name a moment ago
            row = db_row(find, key)
    if not created:
        count_attempt(key)
        right = hmac.compare_digest(pin_hash(pin, row[2]), row[3])
        with WRONG_LOCK:
            entry = WRONG.get(key)
            if right:
                WRONG.pop(key, None)
            elif entry and entry[0] >= MAX_WRONG_PINS:
                entry[1] = time.monotonic() + PIN_LOCK_SECONDS
        if not right:
            raise ApiError(401, 'That name is taken and the PIN does not match.')

    token = secrets.token_urlsafe(32)
    with DB_LOCK, DB:
        DB.execute('INSERT INTO sessions VALUES(?, ?)', (token_hash(token), row[0]))
        DB.execute('''DELETE FROM sessions WHERE player = ? AND rowid NOT IN
                      (SELECT rowid FROM sessions WHERE player = ? ORDER BY rowid DESC LIMIT ?)''',
                   (row[0], row[0], SESSIONS_PER_PLAYER))
    return {'token': token, 'id': row[0], 'name': row[1], 'created': created}


# ---------- tables ----------

def whole(value):
    return type(value) is int                 # True and False are not amounts


def find_room(code):
    room = ROOMS.get(code.upper())
    if not room:
        raise ApiError(404, 'There is no table with that code. It may have closed.')
    return room


def find_seat(room, pid):
    seat = room.seat_of(pid)
    if not seat:
        raise ApiError(403, 'You are not at this table.')
    return seat


def mark_seen(room, seat):
    seat.seen = room.touched = room.clock()


def sit_down(room, pid, name):
    load_stats(pid)
    room.join(pid, name)
    mark_seen(room, find_seat(room, pid))


def create_room(pid, player, body):
    name = body.get('name')
    if name is None:
        name = ''
    if not isinstance(name, str):
        raise ApiError(400, 'Table names are up to 30 characters.')
    name = ' '.join(name.split()) or f"{player}'s table"
    if len(name) > 30 or not name.isprintable():
        raise ApiError(400, 'Table names are up to 30 ordinary characters.')
    game = body.get('game', 'holdem')
    if not isinstance(game, str) or game not in GAMES:
        raise ApiError(400, "Choose hold'em or Omaha.")
    sb, bb, buyin, limit = (body.get(k) for k in ('sb', 'bb', 'buyin', 'limit'))
    check_blinds(sb, bb)
    if not whole(buyin) or not 10 * bb <= buyin <= 10_000_000:
        raise ApiError(400, f'Starting chips must be from {10 * bb:,} (10 big blinds) to 10,000,000.')
    if not whole(limit) or limit not in (15, 30, 60):
        raise ApiError(400, 'The time to act must be 15, 30 or 60 seconds.')
    with LOCK:
        if len(ROOMS) >= MAX_ROOMS:
            for code in [c for c, r in ROOMS.items() if not r.seats]:
                forget_room(code)
        if len(ROOMS) >= MAX_ROOMS:
            raise ApiError(429, 'Too many tables are open right now. Try again later.')
        code = None
        while code is None or code in ROOMS:
            code = ''.join(secrets.choice(CODE_LETTERS) for _ in range(5))
        room = Room(code, name, pid, sb, bb, buyin, limit, STATS, game=game, omaha_stats=OMAHA)
        sit_down(room, pid, player)
        open_room(room)
        save_changes(room)
    return {'code': code}


def join_room(code, pid, player):
    with LOCK:
        room = find_room(code)
        sit_down(room, pid, player)
        save_changes(room)
        LOCK.notify_all()
        return {'code': room.code}


def room_state(code, pid, version):
    """JSON text for this player, waiting for news if they are up to date."""
    with LOCK:
        room = find_room(code)
        mark_seen(room, find_seat(room, pid))
        if room.version == version:
            LOCK.wait_for(lambda: room.version != version or ROOMS.get(room.code) is not room,
                          POLL_SECONDS)
            room = find_room(code)
            mark_seen(room, find_seat(room, pid))
        # encoded under the lock because the view shares lists with the live table
        return to_json({'same': True} if room.version == version else room.view(pid))


def past_hands(code, pid, after):
    with LOCK:
        room = find_room(code)
        find_seat(room, pid)
        return to_json({'hands': room.past_hands(pid, after)})


def chat(room, seat, text):
    if not isinstance(text, str):
        raise ApiError(400, 'Write a message first.')
    text = ''.join(' ' if unicodedata.category(c) in ('Cc', 'Cs', 'Zl', 'Zp') else c for c in text).strip()
    if not 1 <= len(text) <= 140:
        raise ApiError(400, 'Messages are 1 to 140 characters.')
    now = time.monotonic()
    recent = CHATS.setdefault(seat.pid, deque(maxlen=8))
    if len(recent) == 8 and now - recent[0] < 10:
        raise ApiError(429, 'You are sending messages too fast. Wait a few seconds.')
    recent.append(now)
    room.log.append({'who': seat.name, 'text': text, 'chat': True})   # game events have no "chat"
    room.bump()


def room_do(code, pid, body):
    kind = body.get('type')

    def field(name, ok, message):
        value = body.get(name)
        if not ok(value):
            raise ApiError(400, message)
        return value

    def switch(name):
        return field(name, lambda v: isinstance(v, bool), f'"{name}" must be true or false.')

    with LOCK:
        room = find_room(code)
        seat = find_seat(room, pid)
        mark_seen(room, seat)
        try:
            if kind == 'act':
                move = field('kind', lambda v: isinstance(v, str), 'Choose an action.')
                seq = field('seq', lambda v: v is None or whole(v), 'That action is out of date.')
                room.act(pid, move, body.get('amount'), seq)
            elif kind == 'runs':
                room.choose_runs(pid, body.get('times'), body.get('seq'))
            elif kind == 'leave':
                room.leave(pid)
            elif kind == 'kick':
                room.kick(pid, field('target', lambda v: isinstance(v, str), 'Choose a player.'))
            elif kind == 'bot':
                room.add_bot(pid, body.get('style'))
            elif kind == 'run':
                room.set_running(pid, switch('on'))
            elif kind == 'next':
                room.deal_next(pid, body.get('hand'))
            elif kind == 'blinds':
                room.set_blinds(pid, body.get('sb'), body.get('bb'))
            elif kind == 'game':
                room.set_game(pid, body.get('game'))
            elif kind == 'pause':
                room.pause(pid, switch('on'))
            elif kind == 'sit':
                room.sit(pid, switch('out'))
            elif kind == 'topup':
                room.request_topup(pid)
            elif kind == 'give':
                room.give(pid, field('target', lambda v: isinstance(v, str), 'Choose a player.'),
                          body.get('amount'))
            elif kind == 'show':
                room.show(pid)
            elif kind == 'chat':
                chat(room, seat, body.get('text'))
            else:
                raise ApiError(400, 'Unknown request.')
        finally:
            save_changes(room)      # before anyone can see the change
            LOCK.notify_all()
    return {'ok': True}


def player_stats(target, viewer, code):
    row = db_row('SELECT name FROM players WHERE id = ?', target)
    with LOCK:
        room = ROOMS.get(code.upper())
        if not row and room and viewer in room.ledger and room.ledger.get(target, {}).get('bot'):
            row = (room.ledger[target]['name'],)
        if not row:
            raise ApiError(404, 'There is no such player.')
        life, omaha = (STATS[target], OMAHA[target]) if target in STATS else stored_stats(target)
        life, omaha = dict(life), {'life': dict(omaha), 'table': None}
        room, table = ROOMS.get(code.upper()), None
        if room and viewer in room.ledger and target in room.ledger:
            table = dict(room.table_stats.get(target, {}))
            omaha['table'] = dict(room.omaha_table_stats.get(target, {}))
    return {'id': target, 'name': row[0], 'life': life, 'table': table, 'omaha': omaha}


TABLE_SIZES = {'two': (2, 2), 'few': (3, 5), 'many': (6, MAX_SEATS)}


def analyse(pid, game, who, last, size=''):
    """How this player plays, from their own stored hands. Nobody can ask about anyone else."""
    with DB_LOCK:
        counts = DB.execute('''SELECT game, bots, COUNT(*) FROM hand_players JOIN hands ON hands.id = hand
                               WHERE player = ? GROUP BY game, bots''', (pid,)).fetchall()
    stored = {g: [0, 0] for g in GAMES}       # hands without bots, hands with
    for g, with_bots, n in counts:
        stored[g][with_bots] = n
    if game not in GAMES:
        game = max(GAMES, key=lambda g: sum(stored[g]))
    wanted = {'people': (0, 0), 'bots': (1, 1)}.get(who, (0, 1))
    with DB_LOCK:
        rows = DB.execute('''SELECT id, code, data, fair FROM hand_players JOIN hands ON hands.id = hand
                             WHERE player = ? AND game = ? AND bots BETWEEN ? AND ?
                             AND json_array_length(data, '$.players') BETWEEN ? AND ? ORDER BY id DESC LIMIT ?''',
                          (pid, game, *wanted, *TABLE_SIZES.get(size, (0, MAX_SEATS)), min(last or MOST_HANDS, MOST_HANDS))).fetchall()
    rows = [(key, code, json.loads(data), fair and json.loads(fair)) for key, code, data, fair in reversed(rows)]
    report, fresh = analysis.analyse(rows, pid, game)
    dealt = [len(row[2]['players']) for row in rows]
    mixed = sum(any(low <= n <= high for n in dealt) for low, high in TABLE_SIZES.values()) > 1
    if fresh:
        try:
            with DB_LOCK, DB:                 # all-ins take a moment to work out, so only once each
                DB.executemany('UPDATE hand_players SET fair = ? WHERE player = ? AND hand = ?',
                               [(json.dumps(fair), pid, key) for key, fair in fresh.items()])
        except sqlite3.Error as error:
            print(f'Could not store the all-in results: {error}', file=sys.stderr)
    return {**report, 'stored': stored, 'most': MOST_HANDS, 'mixed': mixed}


def play_bots():
    """Hand every bot whose turn it is to a worker, which answers after a natural pause."""
    busy, workers = {}, ThreadPoolExecutor(4, 'bot')

    def answer(room, spot, seq):
        try:
            kind, amount = bots.choose(spot)
            with LOCK:
                if ROOMS.get(room.code) is not room or room.seq != seq or room.phase != 'betting' or room.paused:
                    return
                seat = room.seats[room.turn]
                rules = room.legal(seat)
                kind, amount = bots.tidy(kind, amount, rules)
                room.act(seat.pid, kind, amount, seq)
                save_changes(room)
                LOCK.notify_all()
        except Exception:
            traceback.print_exc()             # the clock folds or checks for it instead
        finally:
            busy.pop(room.code, None)

    while True:
        time.sleep(.1)
        with LOCK:
            for room in list(ROOMS.values()):
                if room.phase == 'betting' and room.turn is not None and not room.paused \
                        and room.seats[room.turn].bot and room.code not in busy:
                    busy[room.code] = True
                    workers.submit(answer, room, bots.look(room), room.seq)


FAILED = set()                                # tables whose ticker error was already logged


def tick_all():
    with LOCK:
        changed = False
        for code, room in list(ROOMS.items()):
            before = room.version
            try:
                if room.clock() - room.touched > ROOM_IDLE:
                    forget_room(code)
                    changed = True
                    continue
                room.tick()
            except Exception:
                if code not in FAILED:
                    FAILED.add(code)
                    print(f'Table {code} hit an error:', file=sys.stderr)
                    traceback.print_exc()
            save_changes(room)
            changed = changed or room.version != before
        if changed:
            LOCK.notify_all()


def ticker():
    while True:
        time.sleep(.2)
        try:
            tick_all()
        except Exception:
            traceback.print_exc()


# ---------- HTTP ----------

def to_json(data):
    return json.dumps(data, separators=(',', ':'))


class Handler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'
    server_version, sys_version = 'RiverHouse', ''
    timeout = 60
    disable_nagle_algorithm = True

    def log_message(self, *args):
        pass

    def reply(self, status, content, kind='application/json; charset=utf-8', cache='no-store'):
        self.send_response(status)
        self.send_header('Content-Type', kind)
        self.send_header('Content-Length', str(len(content)))
        self.send_header('Cache-Control', cache)
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('Content-Security-Policy', CSP)
        if self.close_connection:
            self.send_header('Connection', 'close')
        self.end_headers()
        if self.command != 'HEAD':
            self.wfile.write(content)

    def read_body(self):
        length = self.headers.get('Content-Length', '')
        if self.headers.get('Transfer-Encoding') or not re.fullmatch(r'[0-9]{1,12}', length):
            self.close_connection = True
            raise ApiError(400, 'The request needs a Content-Length.')
        length = int(length)
        if length > MAX_BODY:
            self.close_connection = True
            if length <= 1024 * 1024:         # read it anyway, so the client gets the answer
                self.rfile.read(length)
            raise ApiError(400, 'That request is too large.')
        raw = self.rfile.read(length)
        try:
            body = json.loads(raw)
        except (ValueError, RecursionError):
            raise ApiError(400, 'The request is not valid JSON.') from None
        if not isinstance(body, dict):
            raise ApiError(400, 'The request must be a JSON object.')
        return body

    def player(self):
        token = self.headers.get('X-Token') or ''
        row = token and db_row('''SELECT players.id, players.name FROM sessions
            JOIN players ON players.id = sessions.player WHERE sessions.token = ?''', token_hash(token))
        if not row:
            raise ApiError(401, 'Sign in to continue.')
        return row

    def api(self, method, path, query):
        body = self.read_body() if method == 'POST' else None
        if (method, path) == ('POST', '/api/signin'):
            return signin(body)
        pid, name = self.player()
        if (method, path) == ('GET', '/api/me'):
            return {'id': pid, 'name': name, 'games': list(GAMES)}
        if (method, path) == ('POST', '/api/rooms'):
            return create_room(pid, name, body)
        if (method, path) == ('GET', '/api/analysis'):
            last = query.get('last', [''])[0]
            return analyse(pid, query.get('game', [''])[0], query.get('who', [''])[0],
                           int(last) if re.fullmatch(r'[1-9][0-9]{0,5}', last) else 0, query.get('size', [''])[0])
        room = re.fullmatch(r'/api/rooms/([A-Za-z]{1,10})/(join|state|do|hands)', path)
        if room and method == ('GET' if room[2] in ('state', 'hands') else 'POST'):
            if room[2] == 'join':
                return join_room(room[1], pid, name)
            if room[2] == 'do':
                return room_do(room[1], pid, body)
            if room[2] == 'hands':
                after = query.get('after', [''])[0]
                return past_hands(room[1], pid, int(after) if re.fullmatch(r'[0-9]{1,15}', after) else 0)
            version = query.get('v', [''])[0]
            return room_state(room[1], pid, int(version) if re.fullmatch(r'[0-9]{1,15}', version) else -1)
        target = re.fullmatch(r'/api/players/([0-9a-f]{1,32})', path)
        if target and method == 'GET':
            return player_stats(target[1], pid, query.get('room', [''])[0])
        raise ApiError(404, 'There is nothing at that address.')

    def static(self, path):
        entry = INDEX if path == '/' or re.fullmatch(r'/t/[A-Za-z]{1,10}/?', path) else STATIC.get(path)
        try:
            content = (HERE / 'static' / entry[0]).read_bytes() if entry else None
        except OSError:
            content = None
        if content is None:
            self.reply(404, b'Not found', 'text/plain; charset=utf-8')
        else:
            self.reply(200, content, entry[1], 'no-cache')

    def handle_request(self, method):
        url = urlsplit(self.path)
        if method == 'GET' and not url.path.startswith('/api/'):
            return self.static(url.path)
        try:
            status, data = 200, self.api(method, url.path, parse_qs(url.query))
        except ApiError as error:
            status, data = error.status, {'error': str(error)}
        except GameError as error:
            status, data = 400, {'error': str(error)}
        except (ConnectionError, TimeoutError):
            raise
        except Exception:
            traceback.print_exc()
            status, data = 500, {'error': 'Something went wrong on the server. Try again.'}
        self.reply(status, (data if isinstance(data, str) else to_json(data)).encode())

    def do_GET(self):
        self.handle_request('GET')

    do_HEAD = do_GET

    def do_POST(self):
        self.handle_request('POST')


class Server(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 64
    allow_reuse_address = os.name != 'nt'     # on Windows this would let two servers share a port

    def handle_error(self, request, client_address):
        if not isinstance(sys.exc_info()[1], (ConnectionError, TimeoutError)):
            traceback.print_exc()


def lan_address():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(('192.0.2.1', 9))       # picks a network card, sends nothing
            return s.getsockname()[0]
        except OSError:
            return None


def main():
    if sys.version_info < (3, 10) or not hasattr(hashlib, 'scrypt'):    # sign-in needs scrypt
        sys.exit(f'River House needs Python 3.10 or newer, and this is {sys.version.split()[0]}. '
                 'Get a newer one from https://www.python.org/downloads/ (or on a Mac: brew install python@3.12, '
                 'then run python3.12 server.py).')
    options = argparse.ArgumentParser(description='River House poker server')
    options.add_argument('--lan', action='store_true', help='let devices on your network connect')
    options.add_argument('--port', type=int, help='port to use (3000 if not given)')
    args = options.parse_args()
    hosted = os.environ.get('PORT')
    port = args.port if args.port is not None else int(hosted or 3000)
    everywhere = args.lan or (hosted and args.port is None)

    open_db(os.environ.get('RIVERHOUSE_DB') or HERE / 'riverhouse.db')
    try:
        server = Server(('0.0.0.0' if everywhere else '127.0.0.1', port), Handler)
    except OSError:
        sys.exit(f'Port {port} is already in use. River House may already be running.')
    restore_rooms()                           # after taking the port, before answering anyone
    threading.Thread(target=ticker, daemon=True).start()
    threading.Thread(target=play_bots, daemon=True).start()
    print(f'River House is open at http://localhost:{server.server_port}', flush=True)
    if args.lan and lan_address():
        print(f'On your network: http://{lan_address()}:{server.server_port}', flush=True)
    print('Press Ctrl+C to stop. Open tables and player stats are saved, and tables reopen next time.', flush=True)
    print(bots.start(), flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print('Closed.')


if __name__ == '__main__':
    main()
