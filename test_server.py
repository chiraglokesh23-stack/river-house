"""Run with: python test_server.py   Starts its own server with a throwaway database."""
import http.client
import io
import json
import os
import random
import re
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from collections import Counter
from pathlib import Path

import server as app

HERE = Path(__file__).resolve().parent
TABLE = {'name': 'Friday', 'sb': 5, 'bb': 10, 'buyin': 1000, 'limit': 60}


def free_port():
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


class RealServer:
    """A real server in its own process, and ways to talk to it."""

    @classmethod
    def setUpClass(cls):
        cls.dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.start()

    @classmethod
    def tearDownClass(cls):
        cls.stop()
        cls.dir.cleanup()

    @classmethod
    def start(cls):
        cls.port = free_port()
        env = {**os.environ, 'RIVERHOUSE_DB': str(Path(cls.dir.name) / 'test.db')}
        env.pop('PORT', None)
        cls.errors = open(Path(cls.dir.name) / 'errors.txt', 'a+')
        cls.process = subprocess.Popen([sys.executable, '-B', str(HERE / 'server.py'), '--port', str(cls.port)],
                                       env=env, stdout=subprocess.PIPE, stderr=cls.errors, text=True)
        assert 'River House is open' in cls.process.stdout.readline()

    @classmethod
    def stop(cls):
        cls.process.kill()
        cls.process.wait()
        cls.process.stdout.close()
        cls.errors.seek(0)
        text = cls.errors.read()
        cls.errors.close()
        assert not text, text

    def raw(self, method, path, body=None, headers=None):
        c = http.client.HTTPConnection('127.0.0.1', self.port, timeout=30)
        try:
            c.request(method, path, body, headers or {})
            r = c.getresponse()
            return r.status, r.read().decode(), r.headers
        finally:
            c.close()

    def call(self, token, method, path, body=None):
        headers = {'X-Token': token} if token else {}
        status, text, h = self.raw(method, path, None if body is None else json.dumps(body), headers)
        self.assertEqual(int(h['Content-Length']), len(text.encode()))
        self.assertEqual(h['Cache-Control'], 'no-store')
        data = json.loads(text)
        if status != 200:
            self.assertEqual(list(data), ['error'])
        return status, data

    def ok(self, *args):
        status, data = self.call(*args)
        self.assertEqual(status, 200, data)
        return data

    def signin(self, name, pin='4821'):
        return self.ok(None, 'POST', '/api/signin', {'name': name, 'pin': pin})

    def two_at_a_table(self, a, b, **settings):
        a, b = self.signin(a), self.signin(b)
        code = self.ok(a['token'], 'POST', '/api/rooms', {**TABLE, **settings})['code']
        self.ok(b['token'], 'POST', f'/api/rooms/{code.lower()}/join', {})
        return a, b, f'/api/rooms/{code}'

    def states(self, players, room):
        """Every player's view, after checking that it hides the other hands."""
        for _ in range(20):
            views, texts = {}, {}
            for p in players:
                status, texts[p['id']], _ = self.raw('GET', room + '/state', None, {'X-Token': p['token']})
                self.assertEqual(status, 200)
                views[p['id']] = json.loads(texts[p['id']])
            if len({v['version'] for v in views.values()}) == 1:
                break                                         # the same moment for everyone
        else:
            self.fail('The table never held still.')
        for viewer, view in views.items():
            # a card shown openly in an earlier hand may be dealt again, so skip those log lines
            starts = [i for i, line in enumerate(view['log']) if re.match(r'Hand \d+\. Blinds', line['text'])]
            texts[viewer] = json.dumps({**view, 'log': view['log'][starts[-1] if starts else 0:]})
            for other, theirs in views.items():
                shown = next(s for s in theirs['seats'] if s['pid'] == other)
                if other == viewer or shown['shown'] or not shown['cards']:
                    continue
                self.assertEqual(next(s for s in view['seats'] if s['pid'] == other)['cards'], ['?', '?'])
                for card in shown['cards']:
                    self.assertIsNone(re.search(rf'\b{card}\b', texts[viewer]))
        return views


class Live(RealServer, unittest.TestCase):
    def test_host_chips_and_past_hands(self):
        a, b, room = self.two_at_a_table('Give A', 'Give B')
        give = {'type': 'give', 'target': b['id'], 'amount': 2500}
        self.assertEqual(self.call(b['token'], 'POST', room + '/do', give)[0], 400)
        for change in ({'target': 5}, {'target': 'x'}, {'amount': '5'}, {'amount': 0}, {'amount': None}):
            self.assertEqual(self.call(a['token'], 'POST', room + '/do', {**give, **change})[0], 400)
        self.ok(a['token'], 'POST', room + '/do', give)
        seat = next(s for s in self.states([a, b], room)[b['id']]['seats'] if s['pid'] == b['id'])
        self.assertEqual((seat['stack'], seat['extra']), (3500, 0))

        self.assertEqual(self.ok(a['token'], 'GET', room + '/hands'), {'hands': []})
        self.ok(a['token'], 'POST', room + '/do', {'type': 'run', 'on': True})
        views = self.states([a, b], room)
        cards = {pid: next(s for s in v['seats'] if s['pid'] == pid)['cards'] for pid, v in views.items()}
        first = a if views[a['id']]['legal'] else b
        other = b if first is a else a
        self.ok(first['token'], 'POST', room + '/do', {'type': 'act', 'kind': 'fold'})
        hands = self.ok(first['token'], 'GET', room + '/hands?after=0')['hands']
        seen = {p['pid']: p['cards'] for p in hands[0]['players']}
        self.assertEqual((seen[first['id']], seen[other['id']]), (cards[first['id']], ['?', '?']))
        self.assertEqual(self.ok(first['token'], 'GET', room + '/hands?after=1'), {'hands': []})
        self.assertEqual(self.call(self.signin('Give C')['token'], 'GET', room + '/hands')[0], 403)
        self.assertEqual(self.call(None, 'GET', room + '/hands')[0], 401)

    def test_sign_in(self):
        a = self.signin('  Zoë   K ')
        self.assertEqual((a['name'], a['created']), ('Zoë K', True))
        again = self.signin('ZOË k')
        self.assertEqual((again['id'], again['created']), (a['id'], False))
        self.assertEqual(self.ok(again['token'], 'GET', '/api/me'), {'id': a['id'], 'name': 'Zoë K', 'games': ['holdem', 'omaha']})
        for token in (None, 'nonsense', a['id']):
            self.assertEqual(self.call(token, 'GET', '/api/me')[0], 401)
        for name, pin in (('', '1234'), ('x' * 17, '1234'), ('a\u202eb', '1234'), ('ok', '123'),
                          ('ok', 1234), (None, '1234'), (['a'], '1234'), ('ok', 'x' * 33)):
            self.assertEqual(self.call(None, 'POST', '/api/signin', {'name': name, 'pin': pin})[0], 400)

    def test_wrong_pin_locks_the_name(self):
        self.signin('Lock')
        for _ in range(5):
            self.assertEqual(self.call(None, 'POST', '/api/signin', {'name': 'lock', 'pin': '0000'})[0], 401)
        self.assertEqual(self.call(None, 'POST', '/api/signin', {'name': 'Lock', 'pin': '4821'})[0], 429)
        self.signin('Unlocked')

    def test_malformed_requests(self):
        a = self.signin('Mal')
        head = {'X-Token': a['token']}
        deep = '[' * 8000
        for body in ('', '{', '[]', '3', 'null', '"x"', deep, '{"a":' + '9' * 5000 + '}', b'\xff\xfe'):
            for path in ('/api/signin', '/api/rooms'):
                self.assertEqual(self.raw('POST', path, body, head)[0], 400, body[:20])
        self.assertEqual(self.raw('POST', '/api/rooms', '{"name":"' + 'x' * 9000 + '"}', head)[0], 400)
        self.assertEqual(self.raw('POST', '/api/rooms', '{}', {**head, 'Content-Length': '-5'})[0], 400)
        for change in ({'sb': 0}, {'sb': True}, {'sb': 20}, {'bb': '10'}, {'bb': None}, {'buyin': 99},
                       {'buyin': 1000.5}, {'buyin': 10**9}, {'limit': 20}, {'limit': True},
                       {'game': 'chess'}, {'game': None}, {'game': []}, {'name': 'x' * 31}, {'name': 7}, {'name': 'a\nb\x00'}):
            self.assertEqual(self.call(a['token'], 'POST', '/api/rooms', {**TABLE, **change})[0], 400, change)

    def test_table_requests(self):
        a, b, room = self.two_at_a_table('Req A', 'Req B')
        out = self.signin('Req C')
        self.assertEqual(self.call(out['token'], 'GET', room + '/state')[0], 403)
        self.assertEqual(self.call(out['token'], 'POST', room + '/do', {'type': 'run', 'on': True})[0], 403)
        self.assertEqual(self.call(None, 'GET', room + '/state')[0], 401)
        self.assertEqual(self.call(a['token'], 'GET', '/api/rooms/IIIII/state')[0], 404)
        self.assertEqual(self.call(a['token'], 'GET', '/api/nothing')[0], 404)
        for body in ({}, {'type': []}, {'type': 'run'}, {'type': 'run', 'on': 1}, {'type': 'sit', 'out': 'no'},
                     {'type': 'act'}, {'type': 'act', 'kind': 'call'}, {'type': 'act', 'kind': {}, 'seq': 1},
                     {'type': 'act', 'kind': 'call', 'seq': True}, {'type': 'kick', 'target': []},
                     {'type': 'kick', 'target': 'x'}, {'type': 'game'}, {'type': 'game', 'game': 'x'},
                     {'type': 'game', 'game': {}}, {'type': 'pause'}, {'type': 'pause', 'on': 1}, {'type': 'blinds', 'sb': [], 'bb': {}},
                     {'type': 'chat', 'text': 'x' * 141}, {'type': 'chat', 'text': ' \n '}, {'type': 'show'}):
            self.assertEqual(self.call(a['token'], 'POST', room + '/do', body)[0], 400, body)
        self.assertEqual(self.call(b['token'], 'POST', room + '/do', {'type': 'run', 'on': True})[0], 400)
        before = self.ok(a['token'], 'GET', room + '/state')
        self.assertFalse(any('chat' in line for line in before['log']))
        self.ok(b['token'], 'POST', room + '/do', {'type': 'chat', 'text': '<b>hi</b> \U0001F600'})
        after = self.ok(a['token'], 'GET', room + '/state')
        self.assertEqual(after['log'][-1], {'who': 'Req B', 'text': '<b>hi</b> \U0001F600', 'chat': True})
        self.assertGreater(after['version'], before['version'])
        codes = [self.call(b['token'], 'POST', room + '/do', {'type': 'chat', 'text': 'spam'})[0] for _ in range(9)]
        self.assertEqual(codes[-1], 429)
        self.ok(a['token'], 'POST', room + '/do', {'type': 'kick', 'target': b['id']})
        self.assertEqual(self.call(b['token'], 'GET', room + '/state')[0], 403)

    def test_omaha_and_pause(self):
        a, b, room = self.two_at_a_table('Oma A', 'Oma B', game='omaha')
        self.assertEqual(self.call(b['token'], 'POST', room + '/do', {'type': 'pause', 'on': True})[0], 400)
        self.ok(a['token'], 'POST', room + '/do', {'type': 'run', 'on': True})
        self.ok(a['token'], 'POST', room + '/do', {'type': 'pause', 'on': True})
        for p in (a, b):
            view = self.ok(p['token'], 'GET', room + '/state')
            self.assertEqual((view['game'], view['next_game'], view['paused']), ('omaha', None, True))
            for seat in view['seats']:
                self.assertEqual((len(seat['cards']), '?' in seat['cards']), (4, seat['pid'] != p['id']))
        actor = a if self.ok(a['token'], 'GET', room + '/state')['legal'] else b
        status, data = self.call(actor['token'], 'POST', room + '/do', {'type': 'act', 'kind': 'fold'})
        self.assertEqual((status, data['error']), (400, 'The game is paused.'))
        self.ok(b['token'], 'POST', room + '/do', {'type': 'chat', 'text': 'back in five'})
        self.ok(a['token'], 'POST', room + '/do', {'type': 'game', 'game': 'holdem'})
        self.assertEqual(self.ok(b['token'], 'GET', room + '/state')['next_game'], 'holdem')
        self.ok(a['token'], 'POST', room + '/do', {'type': 'pause', 'on': False})
        self.ok(actor['token'], 'POST', room + '/do', {'type': 'act', 'kind': 'fold'})
        self.assertEqual(self.ok(b['token'], 'GET', room + '/hands')['hands'][0]['game'], 'omaha')
        for _ in range(2):                                    # and the same after a restart
            books = self.ok(b['token'], 'GET', f"/api/players/{a['id']}?room={room[-5:]}")
            self.assertEqual((books['life'], books['table']), ({}, {}))
            self.assertEqual((books['omaha']['life']['hands'], books['omaha']['table']['hands']), (1, 1))
            type(self).stop()
            type(self).start()

    def test_long_poll(self):
        a, b, room = self.two_at_a_table('Poll A', 'Poll B')
        self.ok(a['token'], 'POST', room + '/do', {'type': 'run', 'on': True})
        view = self.ok(a['token'], 'GET', room + '/state')
        version = view['version']
        actor = a if view['legal'] else b
        got = []

        def wait():
            began = time.monotonic()
            got.append((self.ok(a['token'], 'GET', f'{room}/state?v={version}'), time.monotonic() - began))
        t = threading.Thread(target=wait)
        t.start()
        time.sleep(1)
        self.assertEqual(got, [])
        self.ok(actor['token'], 'POST', room + '/do', {'type': 'act', 'kind': 'call', 'seq': view['seq']})
        t.join(3)
        self.assertGreater(got[0][0]['version'], version)
        self.assertLess(got[0][1], 1.6)

        version = got[0][0]['version']
        began = time.monotonic()
        self.assertEqual(self.ok(a['token'], 'GET', f'{room}/state?v={version}'), {'same': True})
        self.assertAlmostEqual(time.monotonic() - began, 20, delta=1.5)

    def test_play_hands_and_keep_stats(self):
        a, b, room = self.two_at_a_table('Hand A', 'Hand B')
        players = (a, b)
        by_id = {p['id']: p for p in players}

        def act(kind, amount=None):
            views = self.states(players, room)
            view = views[a['id']]
            pid = next(s['pid'] for s in view['seats'] if s['i'] == view['turn'])
            self.ok(by_id[pid]['token'], 'POST', room + '/do',
                    {'type': 'act', 'kind': kind, 'amount': amount, 'seq': view['seq']})
            return by_id[pid], view['seq']

        self.ok(a['token'], 'POST', room + '/do', {'type': 'run', 'on': True})
        opener, seq = act('raise', 30)
        stale = self.call(opener['token'], 'POST', room + '/do', {'type': 'act', 'kind': 'call', 'seq': seq})
        self.assertEqual(stale[0], 400)
        folder, _ = act('fold')
        self.assertNotEqual(opener['id'], folder['id'])
        views = self.states(players, room)                    # winner's cards still hidden here
        self.assertEqual(views[a['id']]['phase'], 'done')
        self.ok(opener['token'], 'POST', room + '/do', {'type': 'show'})
        seat = next(s for s in self.states(players, room)[folder['id']]['seats'] if s['pid'] == opener['id'])
        self.assertNotIn('?', seat['cards'])

        host = views[a['id']]['host']
        for p in sorted(players, key=lambda p: p['id'] == host):        # only the host may
            status = self.call(p['token'], 'POST', room + '/do', {'type': 'next', 'hand': 1})[0]
            self.assertEqual(status, 200 if p['id'] == host else 400)
        views = self.states(players, room)
        self.assertEqual(views[a['id']]['hand_no'], 2)
        act('raise', 30)
        act('call')
        act('check')
        cbettor, _ = act('raise', 40)
        act('call')
        for _ in range(4):
            act('check')
        view = self.states(players, room)[a['id']]
        self.assertEqual(view['phase'], 'done')
        self.assertTrue(all(s['shown'] and '?' not in s['cards'] for s in view['seats']))
        self.assertEqual(sum(s['stack'] for s in view['seats']), 2000)

        def stats(viewer, target):
            return self.ok(viewer['token'], 'GET', f"/api/players/{target['id']}?room={room[-5:]}")
        before = {p['id']: stats(a, p) for p in players}
        for p in players:
            life = before[p['id']]['life']
            self.assertEqual((life['hands'], life['showdowns']), (2, 1))
            self.assertEqual(before[p['id']]['table'], life)
        self.assertEqual(before[cbettor['id']]['life']['cbet'], 1)
        self.assertEqual(sum(s['life']['net'] for s in before.values()), 0)

        type(self).stop()
        type(self).start()
        reopened = self.ok(a['token'], 'GET', room + '/state')
        self.assertGreater(reopened['version'], view['version'])
        self.assertEqual([(s['pid'], s['stack']) for s in reopened['seats']],
                         [(s['pid'], s['stack']) for s in view['seats']])
        self.assertEqual([h['no'] for h in self.ok(b['token'], 'GET', room + '/hands')['hands']], [1, 2])
        for p in players:
            after = stats(b, p)
            self.assertEqual((after['life'], after['table']), (before[p['id']]['life'], before[p['id']]['table']))
            self.assertEqual(self.signin(p['name'])['id'], p['id'])
        self.assertEqual(self.call(a['token'], 'GET', '/api/players/ffff')[0], 404)

    def test_pages(self):
        for path in ('/server.py', '/riverhouse.db', '/static/app.js', '/../server.py', '/%2e%2e/server.py', '/t/a/b'):
            self.assertEqual(self.raw('GET', path)[0], 404, path)
        for path in ('/', '/t/ABCDE', '/style.css', '/app.js', '/odds.js', '/profile.css', '/profile.js', '/history.css',
                     '/history.js'):
            status, text, h = self.raw('GET', path)
            name = path[1:] if '.' in path else 'index.html'
            exists = (HERE / 'static' / name).exists()
            self.assertEqual(status, 200 if exists else 404, path)
            self.assertEqual(int(h['Content-Length']), len(text.encode()))
            self.assertEqual(h['X-Content-Type-Options'], 'nosniff')
            self.assertIn("frame-ancestors 'none'", h['Content-Security-Policy'])


class Crash(RealServer, unittest.TestCase):
    """The server is killed at random moments while bots play."""
    SECONDS = 45

    def bots(self, table, stop):
        """Play every seat at one table badly but legally, through any number of crashes."""
        rng, room, players = random.Random(table['seed']), table['room'], table['players']

        def quiet(p, method, path, body=None):
            try:
                status, text, _ = self.raw(method, room + path, None if body is None else json.dumps(body),
                                           {'X-Token': p['token']})
            except (OSError, http.client.HTTPException):
                return None                                   # the server is down right now
            if status >= 500:
                table['trouble'].append(text)
            return json.loads(text) if status == 200 else None

        while not stop.is_set():
            for p in players:
                view = quiet(p, 'GET', '/state')
                if view is None:
                    if not table['down'].is_set():
                        quiet(p, 'POST', '/join', {})
                    continue
                table['seen'] = max(table['seen'], view['past'])
                host = next(q for q in players if q['id'] == view['host'])
                roll, other = rng.random(), rng.choice(players)
                if roll < .02:
                    quiet(host, 'POST', '/do', {'type': 'give', 'target': other['id'], 'amount': rng.randint(1, 500)})
                elif roll < .03:
                    quiet(p, 'POST', '/do', {'type': 'leave'})
                elif roll < .035:
                    quiet(host, 'POST', '/do', {'type': 'kick', 'target': other['id']})
                elif roll < .045:
                    quiet(host, 'POST', '/do', {'type': 'blinds', 'sb': 5, 'bb': rng.choice([10, 20])})
                elif roll < .06:
                    quiet(p, 'POST', '/do', {'type': 'topup'})
                elif roll < .08:
                    quiet(host, 'POST', '/do', {'type': 'game', 'game': rng.choice(['holdem', 'omaha'])})
                elif roll < .085:
                    quiet(host, 'POST', '/do', {'type': 'pause', 'on': True})
                elif view['paused']:
                    quiet(host, 'POST', '/do', {'type': 'pause', 'on': False})
                elif not view['running']:
                    quiet(host, 'POST', '/do', {'type': 'run', 'on': True})
                rules = view['legal']
                if rules:
                    kinds = ['call', 'call', 'fold'] if rules['to_call'] else ['check']
                    kind = rng.choice(kinds + ['raise'] * rules['can_raise'])
                    amount = rng.choice([rules['min'], rules['min'], rules['max']])
                    quiet(p, 'POST', '/do', {'type': 'act', 'kind': kind, 'amount': amount, 'seq': view['seq']})
            time.sleep(.02)

    def check(self, table):
        """Chips, bought chips, table stats, lifetime stats and past hands must all tell one story."""
        room, players = table['room'], table['players']
        for p in players:
            self.ok(p['token'], 'POST', room + '/join', {})
        view = self.ok(players[0]['token'], 'GET', room + '/state')
        hands = self.ok(players[0]['token'], 'GET', room + '/hands')['hands']
        self.assertGreaterEqual(view['past'], table['seen'])            # nothing a player saw end is lost
        self.assertEqual([h['no'] for h in hands], sorted({h['no'] for h in hands}))
        for p in players:
            books = self.ok(p['token'], 'GET', f"/api/players/{p['id']}?room={room[-5:]}")
            entry = next(e for e in view['ledger'] if e['pid'] == p['id'])
            nets = [q['net'] for h in hands for q in h['players'] if q['pid'] == p['id']]
            self.assertEqual(books['life'], books['table'])
            self.assertEqual(books['omaha']['life'], books['omaha']['table'])
            for game, book in (('holdem', books['life']), ('omaha', books['omaha']['life'])):
                part = [q['net'] for h in hands for q in h['players'] if q['pid'] == p['id'] and h['game'] == game]
                self.assertEqual((book.get('net', 0), book.get('hands', 0)), (sum(part), len(part)))
            self.assertEqual(entry['chips'] - entry['bought'], sum(nets))
        return len(hands), any('was cancelled' in line['text'] for line in view['log'])

    def test_kills_at_random_moments(self):
        rng, tables = random.Random(5), []
        for k in range(4):
            players = [self.signin(f'Crash {k}{x}') for x in 'abc']
            code = self.ok(players[0]['token'], 'POST', '/api/rooms', {**TABLE, 'buyin': 300})['code']
            for p in players[1:]:
                self.ok(p['token'], 'POST', f'/api/rooms/{code}/join', {})
            tables.append({'seed': k, 'room': f'/api/rooms/{code}', 'players': players, 'seen': 0,
                           'trouble': [], 'down': threading.Event()})
        end, kills, cancelled = time.monotonic() + self.SECONDS, 0, 0
        while time.monotonic() < end:
            stop = threading.Event()
            threads = [threading.Thread(target=self.bots, args=(t, stop)) for t in tables]
            for t in threads:
                t.start()
            time.sleep(rng.uniform(.5, 5))
            for t in tables:
                t['down'].set()
            self.process.kill()                               # no warning and no goodbye
            stop.set()
            for t in threads:
                t.join()
            type(self).stop()
            type(self).start()
            kills += 1
            for t in tables:
                t['down'].clear()
                self.assertEqual(t['trouble'], [])
                cancelled += self.check(t)[1]
        hands = sum(self.check(t)[0] for t in tables)
        print(f'{kills} crashes, {hands} finished hands', file=sys.stderr)
        self.assertGreater(kills, 3)
        self.assertGreater(hands, 6)
        self.assertGreater(cancelled, 0)


class Upkeep(unittest.TestCase):
    """Things that take hours or a fault to happen, checked in this process."""

    def setUp(self):
        app.open_db(':memory:')
        app.ROOMS.clear()
        app.STATS.clear()
        app.OMAHA.clear()
        self.p = app.signin({'name': 'Host', 'pin': '1234'})

        app.STATS_DUE.clear()
        app.SAVE_LATER.clear()

    def tearDown(self):
        app.DB.close()

    def saved(self):
        return [code for code, in app.DB.execute('SELECT code FROM tables ORDER BY code')]

    def hushed(self, work):
        """Run something that should log an error, and return what it logged."""
        normal, sys.stderr = sys.stderr, io.StringIO()
        try:
            work()
            return sys.stderr.getvalue()
        finally:
            sys.stderr = normal

    def room(self):
        return app.ROOMS[app.create_room(self.p['id'], 'Host', TABLE)['code']]

    def test_idle_tables_close(self):
        old, new = self.room(), self.room()
        old.touched -= app.ROOM_IDLE + 1
        app.tick_all()
        self.assertEqual(list(app.ROOMS.values()), [new])
        self.assertEqual(self.saved(), [new.code])

    def test_which_tables_reopen(self):
        a, old, broken = self.room(), self.room(), self.room()
        app.DB.execute('UPDATE tables SET saved = saved - ? WHERE code = ?', (app.KEEP_TABLES + 5, old.code))
        app.DB.execute("UPDATE tables SET data = '{' WHERE code = ?", (broken.code,))
        app.ROOMS.clear()
        app.STATS.clear()
        self.assertIn(broken.code, self.hushed(app.restore_rooms))
        self.assertEqual(list(app.ROOMS), [a.code])
        self.assertNotIn(old.code, self.saved())
        self.assertIsInstance(app.STATS[self.p['id']], Counter)
        self.assertEqual(app.ROOMS[a.code].host, self.p['id'])

    def test_a_failed_save_is_tried_again(self):
        room = self.room()
        app.DB.execute('ALTER TABLE tables RENAME TO hidden')

        def sit_out(out):
            app.room_do(room.code, self.p['id'], {'type': 'sit', 'out': out})
        self.assertIn('Could not save', self.hushed(lambda: sit_out(True)))
        self.assertEqual(self.hushed(app.tick_all), '')               # not on every tick
        app.SAVE_LATER[room.code] = 0
        self.assertEqual(self.hushed(app.tick_all), '')               # and logged only once
        app.DB.execute('ALTER TABLE hidden RENAME TO tables')
        app.SAVE_LATER[room.code] = 0
        app.tick_all()
        self.assertFalse(room.unsaved)
        self.assertTrue(json.loads(app.DB.execute('SELECT data FROM tables').fetchone()[0])['seats'][0]['sitout'])

    def test_talking_and_betting_do_not_write(self):
        room = self.room()
        q = app.signin({'name': 'Guest', 'pin': '1234'})
        app.join_room(room.code, q['id'], 'Guest')
        app.room_do(room.code, self.p['id'], {'type': 'run', 'on': True})
        writes, real = [], app.save_room
        app.save_room = lambda *args: writes.append(args)
        try:
            app.room_do(room.code, q['id'], {'type': 'chat', 'text': 'hello'})
            app.room_do(room.code, room.seats[room.turn].pid, {'type': 'act', 'kind': 'call'})
            app.tick_all()
        finally:
            app.save_room = real
        self.assertEqual(writes, [])

    def test_a_database_from_the_previous_version_opens(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            path = Path(folder) / 'old.db'
            old = sqlite3.connect(path)
            old.executescript("""
                CREATE TABLE players(id TEXT PRIMARY KEY, name TEXT NOT NULL, name_key TEXT NOT NULL UNIQUE,
                    salt BLOB NOT NULL, pin BLOB NOT NULL, stats TEXT NOT NULL DEFAULT '{}');
                CREATE TABLE sessions(token TEXT PRIMARY KEY, player TEXT NOT NULL REFERENCES players(id));
                INSERT INTO players VALUES('ab12', 'Old', 'old', x'00', x'00', '{"hands": 7}');""")
            old.close()
            app.DB.close()
            app.open_db(path)
            app.restore_rooms()
            app.load_stats('ab12')
            self.assertEqual((app.STATS['ab12'], app.OMAHA['ab12'], app.ROOMS), ({'hands': 7}, {}, {}))
            app.DB.close()
            app.open_db(path)                                 # opening it again changes nothing
            app.DB.close()

    def test_table_limit(self):
        for _ in range(app.MAX_ROOMS):
            self.room()
        with self.assertRaises(app.ApiError) as e:
            self.room()
        self.assertEqual(e.exception.status, 429)

    def test_one_broken_table_does_not_stop_others(self):
        bad, good = self.room(), self.room()
        ticks = []
        bad.tick, good.tick = (lambda: 1 / 0), (lambda: ticks.append(1))
        quiet, sys.stderr = sys.stderr, open(os.devnull, 'w')
        try:
            app.tick_all()
        finally:
            sys.stderr.close()
            sys.stderr = quiet
        self.assertEqual(ticks, [1])

    def test_database_error_does_not_stop_a_hand(self):
        room = self.room()
        q = app.signin({'name': 'Guest', 'pin': '1234'})
        app.join_room(room.code, q['id'], 'Guest')
        room.set_running(self.p['id'], True)
        app.DB.execute('DROP TABLE players')
        quiet, sys.stderr = sys.stderr, open(os.devnull, 'w')
        try:
            room.act(room.seats[room.turn].pid, 'fold')
        finally:
            sys.stderr.close()
            sys.stderr = quiet
        self.assertEqual(room.phase, 'done')
        self.assertEqual(app.STATS[q['id']]['hands'], 1)


if __name__ == '__main__':
    unittest.main()
