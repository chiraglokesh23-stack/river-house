"""Tests for the "Your game" analysis. Run: python test_analysis.py"""
import json
import random
import tempfile
import time
import unittest
from collections import Counter
from pathlib import Path

import analysis
import server as app
from engine import Room


def play(game, players, hands, seed, buyin=400, bots=0):
    """A table where everyone acts at random, and the finished hands. The deal is random too."""
    rng = random.Random(seed)
    r, kept = Room('TEST', 'Test', 'p0', 5, 10, buyin, 30, game=game), []
    r.now = 0
    r.clock = lambda: r.now
    r.on_hand = lambda lines: kept.append(json.loads(json.dumps(r.record)))
    for k in range(players):
        r.join(f'p{k}', f'P{k}')
    for _ in range(bots):
        r.add_bot('p0', 'rock')
    r.set_running('p0', True)
    while len(kept) < hands:
        if r.phase == 'betting':
            s = r.seats[r.turn]
            rules, dice = r.legal(s), rng.random()
            if rules['can_raise'] and dice < .3:
                r.apply(s, 'raise', rng.choice((rules['min'], rules['max'], (rules['min'] + rules['max']) // 2)))
            elif rules['to_call'] == 0:
                r.apply(s, 'check')
            else:
                r.apply(s, 'fold' if dice > .75 else 'call')
        else:
            for s in r.seats.values():
                s.seen = r.now
                if s.stack == 0 and r.phase == 'done':
                    r.request_topup(s.pid)
            r.now += 2
            r.tick()
    return r, kept


class Replay(unittest.TestCase):
    def test_counts_match_the_engine(self):
        for game in ('holdem', 'omaha'):
            for players in (2, 3, 6, 9):
                room, hands = play(game, players, 250, f'{game}{players}')
                total = {f'p{k}': Counter() for k in range(players)}
                for hand in hands:
                    seen = analysis.replay(hand)
                    for pid, c in seen['count'].items():
                        total[pid] += c
                    self.assertEqual(sum(seen['paid'].values()), hand['total'])
                engine = room.table_stats if game == 'holdem' else room.omaha_table_stats
                for pid, c in engine.items():
                    for key in ('hands', 'walks', 'vpip', 'pfr', 'threebet', 'threebet_n', 'fold_3bet', 'fold_3bet_n',
                                'steal', 'steal_n', 'fold_steal', 'fold_steal_n', 'cbet', 'cbet_n', 'fold_cbet',
                                'fold_cbet_n', 'cbet_turn', 'cbet_turn_n', 'checkraise', 'checkraise_n', 'aggr', 'calls',
                                'saw_flop', 'won_flop', 'showdowns', 'won_showdown'):
                        self.assertEqual(total[pid][key], c[key], (game, players, pid, key))

    def test_all_in_chances(self):
        aces, kings = ['As', 'Ah'], ['Kd', 'Kc']
        self.assertAlmostEqual(analysis.equities('holdem', [aces, kings], [], 1)[0], .82, delta=.07)
        # Kings need one of two cards on the river, out of 44.
        self.assertAlmostEqual(analysis.equities('holdem', [aces, kings], ['2s', '7d', '9h', '3c'], 1)[1], 2 / 44)

    def test_expected_results_add_up(self):
        """Luck moves chips between players, so it adds up to nothing over a table."""
        seen = 0
        for hand in play('holdem', 4, 150, 'luck')[1]:
            r = analysis.replay(hand)
            if r['all_in'] is None:
                continue
            seen += 1
            fair = [analysis.expected(hand, p['pid'], r) for p in hand['players']]
            net = sum(f[0] if f else p['net'] for f, p in zip(fair, hand['players']))
            self.assertAlmostEqual(net, 0, places=5)
        self.assertGreater(seen, 10)

    def test_places(self):
        def names(n):
            hand = {'players': [{'pid': k} for k in range(n)]}
            return [analysis.place(hand, k) for k in range(n)]
        self.assertEqual(names(2), ['Big blind', 'Button'])
        self.assertEqual(names(3), ['Small blind', 'Big blind', 'Button'])
        self.assertEqual(names(6), ['Small blind', 'Big blind', 'Under the gun', 'Middle', 'Cutoff', 'Button'])
        self.assertEqual(names(9), ['Small blind', 'Big blind', 'Under the gun', 'Early', 'Early', 'Middle', 'Middle', 'Cutoff', 'Button'])


class Report(unittest.TestCase):
    def test_the_parts_agree(self):
        for game in ('holdem', 'omaha'):
            hands = play(game, 5, 200, 'report' + game)[1]
            rows = [(k, 'TEST', hand, None) for k, hand in enumerate(hands)]
            r, fresh = analysis.analyse(rows, 'p1', game)
            net = sum(p['net'] for x in hands for p in x['players'] if p['pid'] == 'p1')
            self.assertEqual((r['hands'], r['chips']), (200, net))
            for part in ('places', 'ends', 'others', 'tables'):
                self.assertAlmostEqual(sum(x['net'] for x in r[part]), net / 10, delta=1, msg=part)
            self.assertAlmostEqual(sum(x['net'] for x in r['cards'].values()), net / 10, delta=9)
            self.assertEqual(sum(x['hands'] for x in r['ends']), 200)
            self.assertAlmostEqual(r['line'][-1][3] + r['line'][-1][4], r['line'][-1][1], delta=.2)
            self.assertLessEqual(len(r['line']), analysis.POINTS + 1)
            self.assertEqual(len(fresh), r['luck']['n'])
            again, more = analysis.analyse([(k, c, x, fresh.get(k)) for k, c, x, _ in rows], 'p1', game)
            self.assertEqual((again, more), (r, {}))

    def test_nobody_elses_hidden_cards(self):
        hands = play('holdem', 4, 120, 'secret')[1]
        r, _ = analysis.analyse([(k, 'TEST', x, None) for k, x in enumerate(hands)], 'p1', 'holdem')
        folded = 0
        for item in r['review']:
            for p in item['hand']['players']:
                if p['pid'] != 'p1' and not p['shown']:
                    folded += 1
                    self.assertEqual(p['cards'], ['?', '?'])
        self.assertGreater(folded, 0)

    def test_rate_for_each_seat(self):
        s = analysis.seat('Button', [1, -1] * 50 + [5], 0, 'holdem')
        self.assertEqual((s['rate'], s['typical'], s['early']), (5.0, [20, 45], False))
        self.assertAlmostEqual(s['margin'], 21.6, delta=.5)
        s = analysis.seat('Big blind', [-1, -1, 0, 0], 2, 'holdem')       # half one-on-one, half at a bigger table
        self.assertEqual((s['rate'], s['typical'], s['margin'], s['early']), (-50.0, [-38, -10], None, True))
        self.assertIsNone(analysis.seat('Big blind', [1], 0, 'omaha')['typical'])

    def test_no_hands(self):
        r, _ = analysis.analyse([], 'p1', 'holdem')
        self.assertEqual((r['hands'], r['review'], r['focus'], r['margin']), (0, [], [], None))
        json.dumps(r)

    def test_a_loose_player_is_told_so(self):
        count = Counter(vpip=80, pfr=20, played=100, hands=100)
        found = {h['key']: h for h in analysis.habits(count, Counter({6: 100}), 'holdem')}
        self.assertEqual((found['vpip']['verdict'], found['vpip']['sure']), ('high', True))
        self.assertEqual((found['vpip']['low'], found['vpip']['high']), (21, 30))
        self.assertEqual(found['cbet']['verdict'], 'early')
        self.assertEqual(found['pfr']['verdict'], 'ok')

    def test_one_mistake_is_mentioned_once(self):
        count = Counter(vpip=25, pfr=2, played=100, limp=20, limp_n=22, steal=1, steal_n=40, saw_flop=30, showdowns=20,
                        won_showdown=6, won_flop=9)
        checks = analysis.habits(count, Counter({6: 100}), 'holdem')
        self.assertEqual(len([h for h in checks if h['weight'] > 0]), 6)
        self.assertEqual(sorted(analysis.focus(checks)), ['limp', 'wtsd', 'wwsf'])
        self.assertEqual(analysis.focus([{'key': 'cbet', 'verdict': 'low', 'weight': .05}]), [])


class Storage(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        for book in (app.ROOMS, app.STATS, app.OMAHA, app.KEPT, app.SAVE_LATER):
            book.clear()
        app.STATS_DUE.clear()
        app.open_db(Path(self.dir.name) / 'test.db')
        self.a, self.b = (app.signin({'name': n, 'pin': '1234'})['id'] for n in ('Asha', 'Ben'))
        self.code = app.create_room(self.a, 'Asha', {'sb': 5, 'bb': 10, 'buyin': 1000, 'limit': 60})['code']
        app.join_room(self.code, self.b, 'Ben')
        self.room = app.ROOMS[self.code]
        app.room_do(self.code, self.a, {'type': 'run', 'on': True})

    def tearDown(self):
        app.DB.close()
        app.ROOMS.clear()
        app.KEPT.clear()
        self.dir.cleanup()

    def fold(self):
        app.room_do(self.code, self.room.seats[self.room.turn].pid, {'type': 'act', 'kind': 'fold'})

    def test_hands_outlive_their_table(self):
        self.fold()
        self.room.next_at = 0
        app.tick_all()
        self.fold()
        app.forget_room(self.code)
        r = app.analyse(self.a, '', '', 0)
        self.assertEqual((r['hands'], r['game'], r['stored']['holdem']), (2, 'holdem', [2, 0]))
        self.assertEqual(app.analyse(self.a, '', 'bots', 0)['hands'], 0)
        self.assertEqual(app.analyse(self.a, '', '', 1)['hands'], 1)
        self.assertEqual(app.analyse(self.b, '', '', 0)['net'], -r['net'])

    def test_table_sizes_are_kept_apart(self):
        self.fold()                                       # one-on-one
        c = app.signin({'name': 'Cat', 'pin': '1234'})['id']
        app.join_room(self.code, c, 'Cat')
        self.room.next_at = 0
        app.tick_all()
        while self.room.phase == 'betting':               # three players
            self.fold()
        r = {size: app.analyse(self.a, '', '', 0, size) for size in ('', 'two', 'few', 'many', 'nonsense')}
        self.assertEqual({size: x['hands'] for size, x in r.items()}, {'': 2, 'two': 1, 'few': 1, 'many': 0, 'nonsense': 2})
        self.assertEqual([r[size]['mixed'] for size in ('', 'two', 'few', 'many')], [True, False, False, False])
        vpip = {size: next((h['low'], h['high']) for h in r[size]['habits'] if h['key'] == 'vpip') for size in ('two', 'few')}
        self.assertEqual(vpip, {'two': (50, 80), 'few': (35, 50)})
        self.assertEqual(app.analyse(self.a, '', '', 1, 'two')['hands'], 1)       # the last one at that size

    def test_cards_shown_late_are_stored(self):
        self.fold()
        winner = next(s.pid for s in self.room.seats.values() if not s.folded)
        app.room_do(self.code, winner, {'type': 'show'})
        data = json.loads(app.DB.execute('SELECT data FROM hands').fetchone()[0])
        self.assertTrue(next(p for p in data['players'] if p['pid'] == winner)['shown'])

    def test_old_tables_hand_over_their_past_hands(self):
        self.fold()
        app.DB.execute('DELETE FROM hands')
        app.DB.execute('DELETE FROM hand_players')
        app.DB.execute('UPDATE tables SET saved = ?', (time.time() - 2 * app.KEEP_TABLES,))
        app.DB.commit()
        app.ROOMS.clear()
        app.KEPT.clear()
        app.restore_rooms()
        self.assertEqual((app.ROOMS, app.analyse(self.a, '', '', 0)['hands']), ({}, 1))


if __name__ == '__main__':
    unittest.main()
