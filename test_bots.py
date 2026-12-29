"""Tests for the computer players. Run: python test_bots.py"""
import random
import time
import unittest

import bots
from engine import BOTS, GameError, Room
from test_engine import deck_for, table
from test_server import RealServer


def with_bots(styles, game='holdem', host_plays=True):
    r = Room('TEST', 'Test', 'p0', 5, 10, 1000, 30, game=game)
    r.now = 0
    r.clock = lambda: r.now
    r.join('p0', 'P0')
    for style in styles:
        r.add_bot('p0', style)
    r.sit('p0', not host_plays)
    r.set_running('p0', True)
    return r


class Seats(unittest.TestCase):
    def test_many_bots_with_their_own_names(self):
        r = with_bots(['solver', 'solver', 'rock', 'maniac', 'solver'])
        self.assertEqual([s.name for s in r.seats.values()], ['P0', 'Solver', 'Solver 2', 'Rock', 'Maniac', 'Solver 3'])
        self.assertEqual([s.bot for s in r.seats.values()], [None, 'solver', 'solver', 'rock', 'maniac', 'solver'])

    def test_only_the_host_adds_bots_and_only_nine_fit(self):
        r = with_bots(['rock'] * 7)
        r.join('p1', 'P1')
        for pid, style in (('p1', 'rock'), ('p0', 'nobody'), ('p0', None), ('p0', ['rock']), ('p0', 'rock')):
            with self.assertRaises(GameError):
                r.add_bot(pid, style)

    def test_a_bot_never_becomes_host(self):
        r = with_bots(['rock', 'caller'])
        r.join('p1', 'P1')
        r.leave('p0')
        self.assertEqual(r.host, 'p1')

    def test_bots_stop_when_nobody_is_watching(self):
        r = with_bots(['rock', 'caller'])
        for _ in range(4000):
            r.now += 1
            r.tick()
        self.assertNotEqual(r.phase, 'betting')
        self.assertLess(r.hand_no, 5)

    def test_bots_survive_a_restart(self):
        r = with_bots(['rock', 'maniac'])
        again = Room.restore(r.snapshot(), clock=r.clock) if 'clock' in Room.restore.__code__.co_varnames \
            else Room.restore(r.snapshot())
        self.assertEqual([s.bot for s in again.seats.values()], [None, 'rock', 'maniac'])

    def test_hands_with_bots_stay_out_of_lifetime_stats(self):
        r, seen = with_bots(['rock', 'maniac']), []
        r.on_hand = seen.append
        while r.phase == 'betting':
            s = r.seats[r.turn]
            r.act(s.pid, 'fold' if r.legal(s)['to_call'] else 'check')
        self.assertFalse(any(seen))
        self.assertFalse(any(x.get('hands') for x in r.stats.values()))


class Choices(unittest.TestCase):
    def test_a_bot_sees_only_its_own_cards(self):
        r = with_bots(['solver'] * 4)
        spot = bots.look(r)
        hidden = {c for s in r.seats.values() if s.i != r.turn for c in s.cards}
        self.assertEqual(spot['hole'], r.seats[r.turn].cards)
        self.assertFalse([c for c in hidden if c in repr({k: v for k, v in spot.items() if k != 'hole'})])

    def test_moves_are_made_legal(self):
        rules = {'to_call': 20, 'can_raise': True, 'min': 40, 'max': 500}
        self.assertEqual(bots.tidy('raise', 9999, rules), ('raise', 500))
        self.assertEqual(bots.tidy('raise', 1, rules), ('raise', 40))
        self.assertEqual(bots.tidy('raise', 100, {**rules, 'can_raise': False}), ('call', None))
        self.assertEqual(bots.tidy('fold', None, {**rules, 'to_call': 0}), ('check', None))

    def test_big_tables_shrink_to_six_seats(self):
        spot = {'seats': [(i, 1000) for i in range(9)], 'street': 0, 'me': 4,
                'moves': [(2, 'fold', 0), (3, 'raise', 30)]}
        self.assertEqual(bots.six_seats(spot), [0, 1, 3, 4, 7, 8])
        everyone = [(i, 'call', 0) for i in (2, 3, 4, 5, 6, 7, 8, 0, 1)]
        self.assertIsNone(bots.six_seats({**spot, 'street': 1, 'moves': everyone}))

    def test_simple_bot_plays_strong_and_weak_hands(self):
        for game, best, worst in (('holdem', 'As Ad', '7c 2d'), ('omaha', 'As Ad Ks Kd', '7c 2d 2h 2s')):
            for hole, wanted in ((best, {'raise', 'call'}), (worst, {'fold'})):
                other = 'Qc Jh' if game == 'holdem' else 'Qc Jh 9c 5h'
                r = table([1000, 1000], button=0, game=game, deck=deck_for([hole, other], '3c 8d Tc 6h 4s'))
                r.act(r.seats[r.turn].pid, 'raise', r.legal(r.seats[r.turn])['max'])
                r.seats[r.turn].bot = 'solver'
                spot = bots.look(r)
                self.assertEqual(' '.join(spot['hole']), hole)
                self.assertIn(bots.simple({**spot, 'style': 'rock'})[0], wanted, (game, hole))

    @unittest.skipUnless(bots.NOREGRETS.ready, 'NoRegrets is not set up')
    def test_noregrets_dying_is_survived(self):
        brain, spot = bots.NoRegrets(), {**bots.look(with_bots(['solver'])), 'style': 'solver'}
        try:
            brain.open()
            brain.process.kill()
            brain.process.wait()
            self.assertIsNone(brain.ask(spot))           # the simple bot steps in
            self.assertIsNone(brain.process)
            brain.rest_until = 0
            brain.ask(spot)
            self.assertIsNotNone(brain.process)          # and it is started again
        finally:
            brain.close()

    def test_whole_hands_in_both_games(self):
        random.seed(3)
        for game in ('holdem', 'omaha'):
            r = with_bots(list(BOTS), game, host_plays=False)
            chips = 0
            while r.hand_no < 6:
                r.seats[0].seen = r.now
                if r.phase == 'betting':
                    s, spot = r.seats[r.turn], bots.look(r)
                    r.act(s.pid, *bots.tidy(*bots.simple(spot), spot['rules']), r.seq)
                else:
                    r.now += 1
                    r.tick()
                chips = max(chips, sum(s.stack for s in r.seats.values()))
            self.assertEqual(chips % 1000, 0)


class Online(RealServer, unittest.TestCase):
    def test_playing_against_bots(self):
        a = self.signin('Bot Host')
        code = self.ok(a['token'], 'POST', '/api/rooms',
                       {'name': 'Bots', 'sb': 5, 'bb': 10, 'buyin': 1000, 'limit': 30})['code']
        room = '/api/rooms/' + code
        self.ok(a['token'], 'POST', room + '/join', {})
        for style in ('solver', 'maniac'):
            self.ok(a['token'], 'POST', room + '/do', {'type': 'bot', 'style': style})
        self.ok(a['token'], 'POST', room + '/do', {'type': 'run', 'on': True})
        until = time.monotonic() + 60      # does not count time the computer slept
        while time.monotonic() < until:
            s = self.ok(a['token'], 'GET', room + '/state')
            if s['phase'] == 'done':
                break
            if s.get('legal'):
                kind = 'fold' if s['legal']['to_call'] else 'check'
                self.ok(a['token'], 'POST', room + '/do', {'type': 'act', 'kind': kind, 'seq': s['seq']})
            time.sleep(.1)
        self.assertEqual(s['phase'], 'done')
        bot = next(x['pid'] for x in s['seats'] if x['bot'])
        stats = self.ok(a['token'], 'GET', f'/api/players/{bot}?room={code}')
        self.assertEqual((stats['table'].get('hands'), stats['life']), (1, {}))
        self.assertEqual(self.call(self.signin('Stranger')['token'], 'GET', f'/api/players/{bot}?room={code}')[0], 404)


if __name__ == '__main__':
    unittest.main()
