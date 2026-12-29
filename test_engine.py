"""Run with: python test_engine.py"""
import itertools
import json
import random
import unittest
from collections import Counter
from fractions import Fraction

from engine import DECK, GameError, Room, best_from, best_hand, describe, rank5


def table(stacks, sb=5, bb=10, button=None, deck=None, game='holdem'):
    """A running table. Player ids are p0, p1, ... in seat order; button is a seat."""
    r = Room('TEST', 'Test', 'p0', sb, bb, 1000, 30, game=game)
    r.now = 0
    r.clock = lambda: r.now
    for i, chips in enumerate(stacks):
        r.join(f'p{i}', f'P{i}')
        r.seats[i].stack = chips
    if button is not None:
        r.button = (button - 1) % 9
    r.stacked_deck = deck
    r.set_running('p0', True)
    return r


def deck_for(order_cards, board):
    """Deck that deals these hole cards (left of the button first) and this board."""
    used = [c for hand in order_cards for c in hand.split()] + board.split()
    assert len(set(used)) == len(used)
    return [c for c in DECK if c not in used] + used[::-1]


def true_best(game, hole, board):
    """A slow second opinion: every five cards the rules allow, taken from the whole pile."""
    allowed = (2,) if game == 'omaha' else (0, 1, 2)
    return max(rank5(five) for five in itertools.combinations(hole + board, 5)
               if sum(c in hole for c in five) in allowed)


def run_out(r):
    while r.phase == 'runout':
        r.now += 2
        r.tick()


class Ranking(unittest.TestCase):
    def test_every_five_card_hand(self):
        got = Counter(rank5(h)[0] for h in itertools.combinations(DECK, 5))
        self.assertEqual([got[k] for k in range(9)],
                         [1302540, 1098240, 123552, 54912, 10200, 5108, 3744, 624, 40])

    def test_order(self):
        def b(s): return best_hand(s.split())[0]
        self.assertGreater(b('2c 3d 4h 5s 6c Kd Kh'), b('Ac 2d 3h 4s 5c Kd Kh'))
        self.assertGreater(b('Kc Kd 2h 2s Ac'), b('Kh Ks 2c 2d Qc'))
        self.assertEqual(b('Ac Kc Qd Jd Th 2c 3d'), b('As Ks Qd Jd Th 2c 3d'))
        self.assertGreater(b('3c 3d 3h 2s 2c'), b('2c 2d 2h As Ac'))


class Betting(unittest.TestCase):
    def test_heads_up_button_is_small_blind_and_acts_first(self):
        r = table([1000, 1000], button=0)
        self.assertEqual((r.sb_seat.i, r.bb_seat.i, r.turn), (0, 1, 0))
        r.act('p0', 'call')
        self.assertEqual(r.turn, 1)            # big blind still has the option
        r.act('p1', 'check')
        self.assertEqual((r.street, r.turn), (1, 1))

    def test_minimum_raise(self):
        r = table([1000] * 3, button=0)
        self.assertEqual(r.legal(r.seats[0])['min'], 20)
        with self.assertRaises(GameError):
            r.act('p0', 'raise', 19)
        r.act('p0', 'raise', 35)
        self.assertEqual(r.legal(r.seats[1])['min'], 60)

    def test_short_all_in_does_not_reopen_betting(self):
        r = table([1000, 1000, 140], button=0)
        r.act('p0', 'raise', 100)
        r.act('p1', 'call')
        r.act('p2', 'raise', 140)
        self.assertFalse(r.legal(r.seats[0])['can_raise'])
        r.act('p0', 'call')
        r.act('p1', 'call')
        self.assertEqual(r.street, 1)

    def test_full_all_in_reopens_betting(self):
        r = table([1000, 1000, 190], button=0)
        r.act('p0', 'raise', 100)
        r.act('p1', 'call')
        r.act('p2', 'raise', 190)
        self.assertTrue(r.legal(r.seats[0])['can_raise'])

    def test_bad_requests(self):
        r = table([1000] * 3, button=0)
        for args in (('p1', 'call'), ('p0', 'check'), ('p0', 'raise', 5000), ('p0', 'raise', '50'),
                     ('p0', 'raise', 50.5), ('p0', 'raise', True), ('p0', 'dance'), ('nobody', 'fold')):
            with self.assertRaises(GameError):
                r.act(*args)
        with self.assertRaises(GameError):
            r.act('p0', 'call', seq=r.seq - 1)
        self.assertEqual(r.turn, 0)

    def test_time_runs_out(self):
        r = table([1000] * 3, button=0)
        r.now = 31
        r.tick()
        self.assertTrue(r.seats[0].folded)
        self.assertEqual(r.turn, 1)


class Payouts(unittest.TestCase):
    def test_side_pots(self):
        # order is seat 1, seat 2, seat 0. Shortest stack has the best hand.
        d = deck_for(['Ac Ad', 'Kc Kd', 'Qc Qd'], '2h 7s 9c Jd 3h')
        r = table([1000, 100, 400], button=0, deck=d)
        r.act('p0', 'raise', 1000)
        r.act('p1', 'call')
        r.act('p2', 'call')
        run_out(r)
        self.assertEqual([r.seats[i].stack for i in range(3)], [600, 300, 600])

    def test_split_pot_odd_chip(self):
        d = deck_for(['Ac Kd', '2c 7d', 'Ad Kc'], 'Ah Ks 9c 9d 3h')
        r = table([1000] * 3, sb=5, bb=11, button=0, deck=d)
        r.act('p0', 'call')
        r.act('p1', 'call')
        r.act('p2', 'check')
        for _ in range(3):
            for p in ('p1', 'p2', 'p0'):
                r.act(p, 'check')
        self.assertEqual([r.seats[i].stack for i in range(3)], [1005, 1006, 989])

    def test_big_blind_too_short_to_post(self):
        r = table([1000, 1000, 4], button=0)
        r.act('p0', 'fold')
        self.assertEqual(sum(s.stack + s.committed for s in r.seats.values()), 2004)
        while r.phase == 'betting':
            r.act(r.seats[r.turn].pid, 'call' if r.legal(r.seats[r.turn])['to_call'] else 'check')
        run_out(r)
        self.assertEqual(sum(s.stack for s in r.seats.values()), 2004)


class Stats(unittest.TestCase):
    def play(self, r, *moves):
        for pid, kind, *amount in moves:
            r.act(pid, kind, *amount)
        run_out(r)
        self.assertEqual(r.phase, 'done')
        return r.stats

    def test_cbet_and_fold(self):
        s = self.play(table([1000] * 3, button=0),
                      ('p0', 'raise', 30), ('p1', 'fold'), ('p2', 'call'),
                      ('p2', 'check'), ('p0', 'raise', 40), ('p2', 'fold'))
        a, b, c = s['p0'], s['p1'], s['p2']
        self.assertEqual((a['vpip'], a['pfr'], a['steal'], a['steal_n']), (1, 1, 1, 1))
        self.assertEqual((a['cbet'], a['cbet_n'], a['won_flop'], a['net']), (1, 1, 1, 35))
        self.assertEqual((b['vpip'], b['fold_steal'], b['threebet_n'], b['net']), (0, 1, 1, -5))
        self.assertEqual((c['vpip'], c['pfr'], c['fold_cbet'], c['fold_cbet_n']), (1, 0, 1, 1))
        self.assertEqual((c['fold_steal'], c['fold_steal_n'], c['checkraise_n']), (0, 1, 1))
        self.assertEqual(c['showdowns'], 0)

    def test_donk_bet_removes_cbet_chance(self):
        s = self.play(table([1000] * 3, button=0),
                      ('p0', 'raise', 30), ('p1', 'fold'), ('p2', 'call'),
                      ('p2', 'raise', 40), ('p0', 'fold'))
        self.assertEqual((s['p0']['cbet_n'], s['p0']['fold_cbet_n']), (0, 0))

    def test_threebet_and_fold(self):
        s = self.play(table([1000] * 3, button=0),
                      ('p0', 'raise', 30), ('p1', 'raise', 90), ('p2', 'fold'), ('p0', 'fold'))
        self.assertEqual((s['p1']['threebet'], s['p1']['threebet_n']), (1, 1))
        self.assertEqual((s['p0']['fold_3bet'], s['p0']['fold_3bet_n']), (1, 1))
        self.assertEqual(s['p2']['threebet_n'], 0)

    def test_walk(self):
        s = self.play(table([1000] * 3, button=0), ('p0', 'fold'), ('p1', 'fold'))
        self.assertEqual((s['p2']['walks'], s['p2']['vpip'], s['p2']['net']), (1, 0, 5))

    def test_checkraise_barrel_and_showdown(self):
        d = deck_for(['2c 7d', 'Ac Ad', 'Kc Kd'], '2h 7s 9c Jd 3h')
        s = self.play(table([1000] * 3, button=0, deck=d),
                      ('p0', 'raise', 30), ('p1', 'fold'), ('p2', 'call'),
                      ('p2', 'check'), ('p0', 'raise', 40), ('p2', 'raise', 120), ('p0', 'call'),
                      ('p2', 'check'), ('p0', 'raise', 100), ('p2', 'call'),
                      ('p2', 'check'), ('p0', 'check'))
        a, c = s['p0'], s['p2']
        self.assertEqual((c['checkraise'], c['checkraise_n'], c['fold_cbet'], c['fold_cbet_n']), (1, 2, 0, 1))
        self.assertEqual((a['cbet_turn'], a['cbet_turn_n'], a['aggr'], a['calls']), (1, 1, 2, 1))
        self.assertEqual((a['showdowns'], a['won_showdown'], c['won_showdown'], c['net']), (1, 0, 1, 255))


class RandomPlay(unittest.TestCase):
    def test_thousands_of_hands(self):
        rng = random.Random(7)
        for trial in range(250):
            n = rng.randint(2, 9)
            r = table([rng.randint(1, 600) for _ in range(n)])
            for step in range(700):
                hidden = {s.pid: s.cards for s in r.seats.values() if s.cards and not s.shown}
                chips = sum(s.stack + s.committed for s in r.seats.values())
                gone = sum(e['stack'] for p, e in r.ledger.items() if not r.seat_of(p))
                viewer = rng.choice(list(r.seats.values())).pid
                text = {s['pid']: s['cards'] for s in r.view(viewer)['seats']}
                for pid in hidden:
                    if pid != viewer:
                        self.assertEqual(text[pid], ['?', '?'])
                before = chips + gone - sum(e['bought'] for e in r.ledger.values())

                if rng.random() < .01:
                    broke = [s for s in r.seats.values() if s.stack == 0 and not s.live]
                    if broke:
                        r.request_topup(rng.choice(broke).pid)
                elif rng.random() < .004 and len(r.seats) > 2:
                    r.leave(rng.choice(list(r.seats.values())).pid)
                elif r.phase == 'betting' and rng.random() < .97:
                    s = r.seats[r.turn]
                    rules = r.legal(s)
                    self.assertGreater(s.stack, 0)
                    options = ['call'] * 3 + ['fold'] if rules['to_call'] else ['check'] * 2
                    if rules['can_raise']:
                        options.append('raise')
                    kind = rng.choice(options)
                    hi = rules['max'] if rng.random() < .3 else min(rules['max'], rules['min'] * 2)
                    r.act(s.pid, kind, rng.randint(rules['min'], hi) if kind == 'raise' else None)
                else:
                    r.now += 31
                    for s in r.seats.values():
                        s.seen = r.now
                        s.sitout = s.away = False
                    r.tick()

                chips = sum(s.stack + s.committed for s in r.seats.values())
                gone = sum(e['stack'] for p, e in r.ledger.items() if not r.seat_of(p))
                after = chips + gone - sum(e['bought'] for e in r.ledger.values())
                self.assertEqual(before, after)
                self.assertTrue(all(s.stack >= 0 for s in r.seats.values()))
                if len(r.seats) < 2:
                    break
            for c in r.stats.values():
                self.assertLessEqual(c['pfr'], c['vpip'])
                self.assertLessEqual(c['vpip'], c['hands'] - c['walks'])
                self.assertLessEqual(c['won_showdown'], c['showdowns'])
                self.assertLessEqual(c['showdowns'], c['saw_flop'])
                for k in ('cbet', 'fold_cbet', 'threebet', 'fold_3bet', 'steal', 'fold_steal',
                          'cbet_turn', 'checkraise'):
                    self.assertLessEqual(c[k], c[k + '_n'])
            self.assertEqual(sum(c['net'] for c in r.stats.values()), 0)


class ComingAndGoing(unittest.TestCase):
    def fold_out(self, r):
        while r.phase == 'betting':
            s = r.seats[r.turn]
            r.act(s.pid, 'fold' if r.legal(s)['to_call'] else 'check')
        r.now = r.next_at
        for s in r.seats.values():
            s.seen = r.now
        r.tick()

    def test_big_blind_moves_on_when_three_become_two(self):
        r = table([1000] * 3, button=0)
        self.assertEqual(r.bb_seat.i, 2)
        r.leave('p0')
        self.fold_out(r)
        self.assertEqual((r.button, r.sb_seat.i, r.bb_seat.i, r.turn), (2, 2, 1, 2))

    def test_new_player_does_not_repeat_the_blinds(self):
        r = table([1000] * 5, button=8)       # seat 0 small blind, seat 1 big blind
        r.leave('p2')
        self.fold_out(r)
        self.assertEqual((r.button, r.sb_seat.i, r.bb_seat.i), (0, 1, 3))
        r.join('new', 'New')                  # takes seat 2
        self.fold_out(r)
        self.assertEqual((r.sb_seat.i, r.bb_seat.i), (3, 4))
        self.fold_out(r)
        self.assertEqual((r.button, r.sb_seat.i, r.bb_seat.i), (3, 4, 0))

    def test_host_role_never_stays_with_someone_gone(self):
        r = table([1000] * 2, button=0)
        r.leave('p1')
        r.leave('p0')
        r.join('p5', 'P5')
        self.assertEqual(r.host, 'p5')

    def test_host_who_disconnects_is_replaced(self):
        r = table([1000] * 3, button=0)
        r.set_running('p0', False)
        r.now = 200
        r.seats[1].seen = 200
        r.tick()
        self.assertEqual(r.host, 'p1')

    def test_resume_during_an_all_in(self):
        r = table([500, 500], button=0)
        r.act('p0', 'raise', 500)
        r.act('p1', 'call')
        r.set_running('p0', False)
        r.set_running('p0', True)
        self.assertTrue(r.running)

    def test_leaving_cancels_a_topup(self):
        r = table([1000, 1000, 500], button=0)
        r.act('p0', 'fold')
        r.act('p1', 'call')
        r.act('p2', 'check')
        r.act('p1', 'check')
        r.act('p2', 'raise', 10)
        r.act('p1', 'fold')
        r.request_topup('p2')
        r.leave('p2')
        r.now = r.next_at
        r.tick()
        self.assertEqual((r.ledger['p2']['stack'], r.ledger['p2']['bought']), (510, 1000))

    def test_leaver_keeps_chips_and_cards_stay_hidden(self):
        r = table([1000] * 3, button=0)
        r.act('p0', 'raise', 30)
        cards = r.seats[0].cards
        r.leave('p0')
        r.act('p1', 'call')
        r.act('p2', 'fold')
        self.assertNotIn(cards[0], json.dumps(r.view('p1')))
        while r.phase == 'betting':
            if r.turn == 0:
                r.now = r.deadline
                r.tick()
            else:
                r.act('p1', 'raise', 10)
        r.now = r.next_at
        r.tick()
        self.assertEqual((r.seat_of('p0'), r.ledger['p0']['stack']), (None, 970))
        r.join('p0', 'P0')
        self.assertEqual(r.seat_of('p0').stack, 970)

    def test_no_steal_chance_without_chips_to_raise(self):
        r = table([8, 1000, 1000], button=0)
        r.act('p0', 'call')
        self.assertEqual(r.seats[0].c['steal_n'], 0)

    def test_several_short_all_ins_can_reopen_together(self):
        for last, reopened in ((189, False), (190, True)):      # a full raise is 90
            r = table([1000, 140, last], button=0)
            r.act('p0', 'raise', 100)
            r.act('p1', 'raise', 140)
            r.join('x', 'X')                  # not in this hand
            r.act('p2', 'raise', last)
            # no opponent has chips left, so only the reopening rule is checked
            s = r.seats[0]
            self.assertEqual(r.current_bet - s.acted_bet >= r.min_raise, reopened)


def restart(r):
    """What a server restart does to a table: only the saved JSON survives."""
    new = type(r).restore(json.loads(json.dumps(r.snapshot())), r.stats, r.on_hand, r.clock, r.omaha_stats)
    new.now = r.now
    new.clock = lambda: new.now
    return new


class Omaha(unittest.TestCase):
    def test_exactly_two_from_the_hand(self):
        for hole, board, expected in (
                ('Ah Kh Qh Jh', '2h 3h 7c 8d 9s', 'Ace high'),                  # only two board hearts
                ('Ah Kh 4c 5d', '2h 3h 7h 8d 9s', 'Ace-high flush'),
                ('Ah Kc Qd Js', '2h 5h 7h 9h Th', 'Ace high'),                  # one heart is no flush, four cards no straight
                ('Ac Kd Qh 2s', '9c 9d 9h 9s 3c', 'Three nines'),               # board quads
                ('Ac Ad Kh 2s', '9c 9d 9h 9s 3c', 'Full house, nines over aces'),
                ('2c 2d Kh Ks', '5c 6d 7h 8s 9c', 'Pair of kings'),             # board straight
                ('Tc Jd Kh Ks', '5c 6d 7h 8s 9c', 'Straight to the jack'),
                ('Ac Ad Ah As', '2c 7d 9h Js 4c', 'Pair of aces')):
            rank, five = best_from('omaha', hole.split(), board.split())
            self.assertEqual(describe(rank), expected, hole)
            self.assertEqual(sum(c in hole.split() for c in five), 2)

    def test_against_brute_force(self):
        rng = random.Random(3)
        for _ in range(1500):
            for game, size in (('omaha', 4), ('holdem', 2)):
                cards = rng.sample(DECK, size + rng.choice([3, 4, 5]))
                hole, board = cards[:size], cards[size:]
                self.assertEqual(best_from(game, hole, board)[0], true_best(game, hole, board))

    def test_pot_limit(self):
        r = table([5000] * 3, button=0, game='omaha')
        rules = r.legal(r.seats[0])
        self.assertEqual((rules['min'], rules['max'], rules['all_in']), (20, 35, 5000))      # 10 + 15 + 10
        with self.assertRaises(GameError):
            r.act('p0', 'raise', 36)
        r.act('p0', 'raise', 35)
        self.assertEqual(r.legal(r.seats[1])['max'], 35 + 50 + 30)
        r.act('p1', 'raise', 115)
        self.assertEqual(r.legal(r.seats[2])['max'], 115 + 160 + 105)
        r.act('p2', 'fold')
        r.act('p0', 'call')                                          # 240 in the middle
        self.assertEqual((r.legal(r.seats[1])['min'], r.legal(r.seats[1])['max']), (10, 240))
        r.act('p1', 'raise', 100)
        self.assertEqual((r.legal(r.seats[0])['min'], r.legal(r.seats[0])['max']), (200, 100 + 340 + 100))

    def test_pot_limit_edges(self):
        r = table([5000, 5000, 25], button=0, game='omaha')
        r.act('p0', 'call')
        r.act('p1', 'call')
        rules = r.legal(r.seats[2])
        self.assertEqual((rules['min'], rules['max'], rules['all_in']), (20, 25, 25))        # the stack is the cap
        r = table([5000, 5000, 2], button=0, sb=1, bb=10, game='omaha')
        r.act('p0', 'fold')
        self.assertLessEqual(r.legal(r.seats[1])['min'], r.legal(r.seats[1])['max'])
        r = table([5000] * 2, button=0)
        self.assertEqual(r.legal(r.seats[0])['max'], r.legal(r.seats[0])['all_in'])          # hold'em is no-limit

    def test_nine_players_to_showdown(self):
        r = table([1000] * 9, game='omaha')
        self.assertEqual({len(s.cards) for s in r.seats.values()}, {4})
        self.assertEqual(len({c for s in r.seats.values() for c in s.cards}), 36)
        self.assertEqual([s['cards'] for s in r.view('p3')['seats']].count(['?'] * 4), 8)
        while r.phase == 'betting':
            s = r.seats[r.turn]
            r.act(s.pid, 'call' if r.legal(s)['to_call'] else 'check')
        top = max(true_best('omaha', s.cards, r.board) for s in r.seats.values())
        for s in r.seats.values():
            self.assertEqual(s.won > 0, true_best('omaha', s.cards, r.board) == top)
        self.assertEqual(sum(s.stack for s in r.seats.values()), 9000)

    def test_switching_games_keeps_stats_apart(self):
        r = table([1000] * 3, button=0)
        for args in (('p1', 'omaha'), ('p0', 'chess'), ('p0', None), ('p0', [])):
            with self.assertRaises(GameError):
                r.set_game(*args)
        r.set_game('p0', 'omaha')
        self.assertEqual((r.view('p0')['game'], r.view('p0')['next_game']), ('holdem', 'omaha'))
        r.set_game('p0', 'holdem')
        self.assertIsNone(r.next_game)
        r.set_game('p0', 'omaha')

        def finish_and_deal():
            r.act(r.seats[r.turn].pid, 'raise', 30)
            while r.phase == 'betting':
                r.act(r.seats[r.turn].pid, 'fold')
            r.now = r.next_at
            for s in r.seats.values():
                s.seen = r.now
            r.tick()
        first = json.dumps(r.stats)
        finish_and_deal()
        self.assertEqual((first, {c['hands'] for c in r.stats.values()}, r.omaha_stats), ('{}', {1}, {}))
        self.assertEqual((r.game, r.next_game, len(r.seats[0].cards)), ('omaha', None, 4))
        self.assertEqual(r.view('p0')['seats'][0]['hud'], [0, 0, 0, 0])
        held = json.dumps(r.stats)
        finish_and_deal()
        self.assertEqual(json.dumps(r.stats), held)
        self.assertEqual({c['hands'] for c in r.omaha_stats.values()}, {1})
        self.assertEqual({c['hands'] for c in r.omaha_table_stats.values()}, {1})
        hands = r.past_hands('p0')
        self.assertEqual([h['game'] for h in hands], ['holdem', 'omaha'])
        self.assertEqual({len(p['cards']) for p in hands[1]['players']}, {4})
        r = restart(r)
        self.assertEqual((r.game, {c['hands'] for c in r.omaha_table_stats.values()}), ('omaha', {1}))


class NextHand(unittest.TestCase):
    def over(self, stacks=(1000, 1000, 1000)):
        r = table(list(stacks), button=0)
        while r.phase == 'betting':
            r.act(r.seats[r.turn].pid, 'fold')
        return r

    def wait(self, r, seconds):
        r.now += seconds
        for s in r.seats.values():
            s.seen = r.now
        r.tick()

    def test_starts_by_itself_after_fifteen_seconds(self):
        r = self.over()
        self.assertEqual(r.view('p1')['next'], {'left': 15, 'limit': 15})
        self.wait(r, 14)
        self.assertEqual((r.phase, r.view('p1')['next']['left']), ('done', 1))
        self.wait(r, 1)
        self.assertEqual((r.phase, r.hand_no, r.view('p1')['next']), ('betting', 2, None))

    def test_host_starts_it_at_once(self):
        r = self.over()
        with self.assertRaisesRegex(GameError, 'Only the host'):
            r.deal_next('p1', 1)
        r.deal_next('p0', 1)
        self.assertEqual((r.phase, r.hand_no), ('betting', 2))
        with self.assertRaises(GameError):          # a second tap, in the middle of the hand
            r.deal_next('p0', 1)
        while r.phase == 'betting':
            r.act(r.seats[r.turn].pid, 'fold')
        with self.assertRaises(GameError):          # a late one, after it
            r.deal_next('p0', 1)

    def test_pause_stops_the_countdown(self):
        r = self.over()
        self.wait(r, 5)
        r.pause('p0', True)
        self.wait(r, 100)
        self.assertEqual((r.phase, r.view('p0')['next']['left']), ('done', 10))
        with self.assertRaisesRegex(GameError, 'paused'):
            r.deal_next('p0', 1)
        r.pause('p0', False)
        self.assertEqual(r.view('p0')['next']['left'], 10)

    def test_no_countdown_without_a_next_hand(self):
        r = self.over()
        r.set_running('p0', False)
        self.assertIsNone(r.view('p0')['next'])
        with self.assertRaises(GameError):
            r.deal_next('p0', 1)
        r = self.over((1000, 1000))
        r.seats[1].stack = 0
        self.assertIsNone(r.view('p0')['next'])
        r.request_topup('p1')                       # the new chips arrive in time
        self.assertIsNotNone(r.view('p0')['next'])
        r.deal_next('p0', 1)
        self.assertEqual((r.phase, r.hand_no), ('betting', 2))


class Pause(unittest.TestCase):
    def wait(self, r, seconds):
        for _ in range(int(seconds)):
            r.now += 1
            for s in r.seats.values():
                s.seen = r.now
            r.tick()

    def test_clocks_stop_in_the_middle_of_a_hand(self):
        r = table([1000] * 3, button=0)
        self.wait(r, 10)
        with self.assertRaises(GameError):
            r.pause('p1', True)
        r.pause('p0', True)
        r.pause('p0', True)                                   # twice changes nothing
        self.wait(r, 500)
        self.assertEqual((r.turn, r.view('p1')['left'], r.view('p1')['paused']), (0, 20, True))
        with self.assertRaisesRegex(GameError, 'The game is paused.'):
            r.act('p0', 'call')
        r.pause('p0', False)
        self.assertEqual(r.view('p1')['left'], 20)
        r.act('p0', 'call')
        self.wait(r, 28)
        r.pause('p0', True)
        r.pause('p0', False)
        self.assertEqual(r.view('p1')['left'], 5)              # never resumes into a timeout
        self.assertEqual(r.seats[1].timeouts, 0)

    def test_run_out_and_next_deal_wait_too(self):
        r = table([500] * 2, button=0)
        r.act('p0', 'raise', 500)
        r.act('p1', 'call')
        r.pause('p0', True)
        self.wait(r, 60)
        self.assertEqual((r.phase, r.board), ('runout', []))
        r.pause('p0', False)
        r.choose_runs('p0', 1)
        r.pause('p0', True)
        self.wait(r, 60)
        self.assertEqual((r.phase, r.board), ('runout', []))
        r.pause('p0', False)
        self.wait(r, 8)
        self.assertEqual((r.phase, len(r.board)), ('done', 5))
        r = table([500] * 2, button=0)
        r.act('p0', 'fold')
        r.pause('p0', True)
        r.show('p1')
        self.wait(r, 60)
        self.assertEqual((r.phase, r.hand_no), ('done', 1))
        r.pause('p0', False)
        self.wait(r, 15)
        self.assertEqual((r.phase, r.hand_no), ('betting', 2))

    def test_table_talk_goes_on_while_paused(self):
        r = table([1000] * 4, button=3)
        r.pause('p0', True)
        turn = r.turn
        r.give('p0', 'p1', 100)
        r.sit('p3', True)
        r.kick('p0', f'p{turn}') if turn else r.leave('p0')
        r.join('new', 'New')
        r.set_running(r.host, True)
        self.wait(r, 100)
        self.assertEqual((r.phase, r.turn, r.hand_no), ('betting', turn, 1))
        r.pause(r.host, False)
        self.wait(r, 1)
        self.assertNotEqual(r.turn, turn)                     # the one who left folds straight away
        r.snapshot()

    def test_a_vanished_host_does_not_leave_it_paused(self):
        r = table([1000] * 3, button=0)
        r.pause('p0', True)
        for _ in range(200):
            r.now += 1
            r.seats[1].seen = r.now
            r.tick()
        self.assertEqual(r.host, 'p1')
        r.pause('p1', False)
        self.assertFalse(r.paused)

    def test_starting_and_restarting_while_paused(self):
        r = table([1000] * 2, button=0)
        r.act('p0', 'fold')
        r.set_running('p0', False)
        self.wait(r, 15)
        self.assertEqual(r.phase, 'waiting')
        r.pause('p0', True)
        r.set_running('p0', True)
        self.wait(r, 30)
        self.assertEqual(r.phase, 'waiting')
        r = restart(r)
        self.wait(r, 30)
        self.assertEqual((r.phase, r.paused), ('waiting', True))
        r.pause('p0', False)
        self.wait(r, 1)
        self.assertEqual(r.phase, 'betting')
        r.pause('p0', True)
        r = restart(r)                                        # the hand is cancelled, the pause is not
        self.wait(r, 30)
        self.assertEqual((r.phase, r.paused, r.view('p0')['left']), ('waiting', True, None))


class Restart(unittest.TestCase):
    def back(self, r, *pids):
        for pid in pids:
            r.seat_of(pid).seen = r.now
        r.tick()

    def test_a_cut_off_hand_is_cancelled(self):
        r = table([1000] * 3, button=0)
        r.act('p0', 'raise', 300)
        r.act('p1', 'call')
        cards = [c for s in r.seats.values() for c in s.cards]
        r.join('p3', 'P3')
        r.give('p0', 'p1', 50)
        r.leave('p2')
        saved = json.dumps(r.snapshot())
        for card in cards:
            self.assertNotIn(f'"{card}"', saved)
        new = restart(r)
        self.assertEqual(new.phase, 'waiting')
        self.assertEqual({s.pid: s.stack for s in new.seats.values()}, {'p0': 1000, 'p1': 1050, 'p3': 1000})
        self.assertEqual({p: (e['bought'], e['stack']) for p, e in new.ledger.items()}['p2'], (1000, 1000))
        self.assertEqual((new.stats, new.table_stats, new.past_hands('p0')), ({}, {}, []))
        self.assertTrue(any('Hand 1 was cancelled' in e['text'] for e in new.log))
        self.assertGreater(new.version, r.version + 1000)
        self.assertGreater(new.seq, r.seq + 1000)
        self.assertFalse(any(s['cards'] for s in new.view('p0')['seats']))

    def test_blinds_do_not_move_for_a_cancelled_hand(self):
        r = table([1000] * 4, button=0)
        while r.phase == 'betting':
            r.act(r.seats[r.turn].pid, 'fold')
        for s in r.seats.values():
            s.seen = r.next_at
        r.now = r.next_at
        r.tick()
        due = r.button, r.sb_seat.i, r.bb_seat.i
        r = restart(r)
        self.back(r, 'p0', 'p1', 'p2', 'p3')
        self.assertEqual((r.button, r.sb_seat.i, r.bb_seat.i, r.hand_no), (*due, 3))

    def test_waits_for_players_to_come_back(self):
        r = restart(table([1000] * 4, button=0))
        self.back(r, 'p0')
        r.now += 100
        self.back(r, 'p0')
        self.assertEqual((r.phase, r.view('p0')['resuming']), ('waiting', True))     # one player is not a game
        self.back(r, 'p0', 'p1')
        r.now += 14
        self.back(r, 'p0', 'p1')
        self.assertEqual(r.phase, 'waiting')
        r.now += 1
        self.back(r, 'p0', 'p1')
        self.assertEqual((r.phase, len(r.order), r.view('p0')['resuming']), ('betting', 4, False))

        r = restart(r)
        self.back(r, 'p0', 'p1', 'p2', 'p3')                  # everyone is here, so nobody waits
        self.assertEqual(r.phase, 'betting')

    def test_a_paused_table_stays_paused(self):
        r = table([1000] * 2, button=0)
        r.set_blinds('p0', 10, 20)
        r.set_running('p0', False)
        r = restart(restart(r))
        self.back(r, 'p0', 'p1')
        r.now += 30
        self.back(r, 'p0', 'p1')
        self.assertEqual((r.phase, r.running), ('waiting', False))
        r.set_running('p0', True)
        self.assertEqual((r.phase, r.sb, r.bb), ('betting', 10, 20))

    def test_absent_players_time_out_as_usual(self):
        r = restart(table([1000] * 3, button=0))
        self.back(r, 'p0', 'p1')
        for _ in range(60):
            r.now += 5
            self.back(r, 'p0', 'p1')
            if r.phase == 'betting' and r.turn != 2:
                s = r.seats[r.turn]
                r.act(s.pid, 'call' if r.legal(s)['to_call'] else 'check')
        self.assertTrue(r.seats[2].sitout)
        self.assertEqual(sum(s.stack + s.committed for s in r.seats.values()), 3000)

    def test_a_finished_hand_survives(self):
        r = table([1000] * 3, button=0)
        r.act('p0', 'raise', 30)
        r.act('p1', 'fold')
        r.act('p2', 'fold')
        r.show('p0')
        new = restart(r)
        self.assertEqual({s.pid: s.stack for s in new.seats.values()}, {'p0': 1015, 'p1': 995, 'p2': 990})
        self.assertEqual(new.past_hands('p1'), json.loads(json.dumps(r.past_hands('p1'))))
        self.assertNotIn('?', new.past_hands('p1')[0]['players'][-1]['cards'])
        self.assertEqual(new.table_stats, r.table_stats)
        self.assertIsInstance(new.table_stats['p0'], Counter)
        self.assertFalse(any('cancelled' in e['text'] for e in new.log))

    def test_wrong_totals_are_never_saved(self):
        r = table([1000] * 2, button=0)
        r.seats[0].stack += 1
        with self.assertRaises(ValueError):
            r.snapshot()


class HostChips(unittest.TestCase):
    def test_kicked_or_broke_or_sitting_out(self):
        d = deck_for(['Ac Ad', 'Kc Kd', '2c 7h'], '2h 7s 9c Jd 3h')
        r = table([1000] * 3, button=0, deck=d)
        r.act('p0', 'fold')
        r.act('p1', 'raise', 1000)
        r.act('p2', 'call')
        r.give('p0', 'p2', 400)               # all in: cannot help in this hand
        run_out(r)
        self.assertEqual((r.seats[2].stack, r.seats[2].extra), (0, 400))
        r.sit('p2', True)
        r.now = r.next_at
        r.tick()
        self.assertEqual((r.seats[2].stack, r.seats[2].in_hand, r.phase), (400, False, 'betting'))
        r.give('p0', 'p2', 25)                # not in this hand, so at once
        self.assertEqual((r.seats[2].stack, r.ledger['p2']['bought']), (425, 1425))

        r.give('p0', 'p1', 70)
        r.kick('p0', 'p1')
        with self.assertRaises(GameError):
            r.give('p0', 'p1', 70)
        while r.phase == 'betting':
            r.now = r.deadline
            r.tick()
        r.now = r.next_at
        r.tick()
        self.assertIsNone(r.seat_of('p1'))
        self.assertEqual(r.ledger['p1']['bought'], 1000)
        r.snapshot()                          # raises if a chip went missing

    def test_only_the_host_and_only_sensible_amounts(self):
        r = table([1000] * 3, button=0)
        for args in (('p1', 'p1', 50), ('p0', 'nobody', 50), ('p0', 'p1', 0), ('p0', 'p1', -5), ('p0', 'p1', 10**8),
                     ('p0', 'p1', '50'), ('p0', 'p1', 1.5), ('p0', 'p1', True), ('p0', 'p1', None)):
            with self.assertRaises(GameError):
                r.give(*args)
        self.assertEqual([e['bought'] for e in r.ledger.values()], [1000] * 3)

    def test_chips_wait_for_the_hand_to_end(self):
        r = table([1000] * 3, button=0)
        r.give('p0', 'p2', 300)
        r.give('p0', 'p2', 45)
        self.assertEqual((r.seats[2].stack, r.seats[2].extra, r.ledger['p2']['bought']), (990, 345, 1000))
        r.act('p0', 'fold')
        r.act('p1', 'fold')
        r.now = r.next_at
        r.set_running('p0', False)
        r.tick()
        self.assertEqual((r.seats[2].stack, r.seats[2].extra, r.ledger['p2']['bought']), (1350, 0, 1345))
        r.give('p0', 'p0', 7)          # between hands it is immediate, and hosts can fund themselves
        self.assertEqual((r.seats[0].stack, r.ledger['p0']['bought']), (1007, 1007))

    def test_leaving_cancels_waiting_chips(self):
        r = table([1000] * 3, button=0)
        r.give('p0', 'p2', 300)
        r.leave('p2')
        r.act('p0', 'fold')
        r.act('p1', 'fold')
        r.now = r.next_at
        r.tick()
        self.assertEqual((r.ledger['p2']['stack'], r.ledger['p2']['bought']), (1005, 1000))


class PastHands(unittest.TestCase):
    def test_what_each_player_can_look_back_at(self):
        d = deck_for(['2c 7d', 'Ac Ad', 'Kc Kd'], '2h 7s 9c Jd 3h')
        r = table([1000] * 3, button=0, deck=d)
        self.assertEqual(r.past_hands('p0'), [])
        r.act('p0', 'raise', 30)
        r.act('p1', 'fold')
        r.act('p2', 'call')
        self.assertEqual(r.past_hands('p0'), [])       # nothing from a hand still being played
        for _ in range(3):
            r.act('p2', 'check')
            r.act('p0', 'check')
        names = {s['pid']: s['hand'] for s in r.view('p1')['seats']}
        self.assertEqual(names, {'p0': 'Pair of kings', 'p1': '', 'p2': 'Pair of aces'})
        hand, = r.past_hands('p0')
        cards = {p['pid']: p['cards'] for p in hand['players']}
        self.assertEqual(cards['p1'], ['?', '?'])      # folded and never shown
        self.assertNotIn('?', cards['p0'] + cards['p2'])
        self.assertEqual({p['pid']: p['net'] for p in hand['players']}, {'p0': -30, 'p1': -5, 'p2': 35})
        self.assertEqual(hand['board'], '2h 7s 9c Jd 3h'.split())
        self.assertEqual((hand['total'], hand['pots'][0]['winners'], hand['pots'][0]['hand']),
                         (65, ['P2'], 'Pair of aces'))
        self.assertEqual(hand['acts'][:5], [[0, 'p1', 'Small blind 5'], [0, 'p2', 'Big blind 10'],
                                            [0, 'p0', 'Raise to 30'], [0, 'p1', 'Fold'], [0, 'p2', 'Call 20']])
        self.assertEqual([a[0] for a in hand['acts'][5:]], [1, 1, 2, 2, 3, 3])
        mine = {p['pid']: p['cards'] for p in r.past_hands('p1')[0]['players']}
        self.assertNotIn('?', mine['p1'])              # your own cards are always yours to see
        r.show('p1')
        self.assertNotIn('?', {p['pid']: p['cards'] for p in r.past_hands('p0')[0]['players']}['p1'])

    def test_later_hands_do_not_change_earlier_ones(self):
        r = table([1000] * 3, button=0)
        for _ in range(105):
            while r.phase == 'betting':
                s = r.seats[r.turn]
                r.act(s.pid, 'fold' if r.legal(s)['to_call'] else 'check')
            first = repr(r.past_hands('p0', r.hand_no - 1))
            r.now = r.next_at
            for s in r.seats.values():
                s.seen = r.now
            r.tick()
            self.assertEqual(repr(r.past_hands('p0', r.hand_no - 2)[:1]), first)
        self.assertEqual([h['no'] for h in r.past_hands('p0')], list(range(6, 106)))


class Runs(unittest.TestCase):
    """Dealing the rest of the board more than once after an all-in."""

    def all_in(self, stacks=(1000, 1000), deck=None, game='holdem'):
        r = table(list(stacks), button=0, deck=deck, game=game)
        while r.phase == 'betting':
            rules = r.legal(r.seats[r.turn])
            if rules['can_raise']:
                r.act(f'p{r.turn}', 'raise', rules['max'])
            else:
                r.act(f'p{r.turn}', 'call' if rules['to_call'] else 'check')
        return r

    def test_twice_splits_the_pot_between_two_boards(self):
        # heads up the big blind is dealt first: p1 has kings, p0 has aces
        deck = deck_for(['Kc Kd', 'Ac Ad'], '2c 3d 7h 9s Js Kh 4d 8h Tc 5s')
        r = self.all_in(deck=deck)
        self.assertEqual((r.phase, r.vote), ('runout', {0: None, 1: None}))
        self.assertTrue(all(s.shown for s in r.seats.values()))
        r.choose_runs('p0', 2, r.seq)
        self.assertIsNotNone(r.vote)
        self.assertEqual(r.view('p1')['vote']['chosen'], {1: None, 0: 2})
        r.choose_runs('p1', 3, r.seq)                 # the lower number counts
        self.assertEqual((r.vote, r.runs), (None, 2))
        run_out(r)
        self.assertEqual(r.view('p0')['boards'], ['2c 3d 7h 9s Js'.split(), 'Kh 4d 8h Tc 5s'.split()])
        self.assertEqual([s.stack for s in r.seats.values()], [1000, 1000])
        self.assertEqual([w[0][:2] for w in (x['wins'] for x in r.result['runs'])], [[0, 1000], [1, 1000]])
        self.assertIn('Kh', r.result['runs'][1]['cards'])
        self.assertEqual(r.view('p0')['seats'][0]['hand'], 'Won 1 of 2 runs')
        hand = r.past_hands('p0')[0]
        self.assertEqual((hand['board'], len(hand['boards']), hand['shared']), ('2c 3d 7h 9s Js'.split(), 2, 0))
        self.assertEqual([(p['run'], p['winners']) for p in hand['pots']], [(1, ['P0']), (2, ['P1'])])

    def test_each_run_shows_its_winner_before_the_next_is_dealt(self):
        deck = deck_for(['Kc Kd', 'Ac Ad'], '2c 3d 7h 9s Js Kh 4d 8h Tc 5s')
        r = self.all_in(deck=deck)
        for p in ('p0', 'p1'):
            r.choose_runs(p, 2)
        self.assertEqual(r.view('p0')['won'], [])
        while len(r.board) < 5:
            self.assertEqual(r.view('p0')['won'], [])
            r.now = r.next_at
            r.tick()
        won = r.view('p1')['won']
        self.assertEqual([x['wins'] for x in won], [[[0, 1000, 'Pair of aces']]])
        self.assertEqual((r.phase, r.view('p0')['result'], r.next_at - r.now), ('runout', None, 4))
        self.assertEqual([s.stack for s in r.seats.values()], [0, 0])          # paid when every run is over
        self.assertIn('Run 1: P0 wins 1,000', r.log[-1]['text'])
        r.snapshot()
        r.now += 3
        r.tick()
        self.assertEqual(len(r.boards), 0)
        run_out(r)
        self.assertEqual(r.view('p0')['won'], r.result['runs'])
        self.assertEqual((r.result['runs'][0], len(r.result['runs'])), (won[0], 2))
        self.assertEqual(sum('Run 1: P0 wins' in e['text'] for e in r.log), 1)

    def test_runs_share_the_cards_already_out(self):
        r = table([1000, 1000], button=0)
        r.act('p0', 'call')
        r.act('p1', 'check')
        flop = list(r.board)
        r.act('p1', 'raise', 990)
        r.act('p0', 'call')
        for p in ('p0', 'p1'):
            r.choose_runs(p, 3)
        run_out(r)
        boards = r.view('p0')['boards']
        self.assertEqual((len(boards), r.shared()), (3, 3))
        self.assertTrue(all(b[:3] == flop and len(b) == 5 for b in boards))
        self.assertEqual(len({c for b in boards for c in b[3:]}), 6)          # never the same card twice
        self.assertEqual(sum(x['amount'] for x in r.result['pots']), 2000)

    def test_one_no_settles_it(self):
        r = self.all_in()
        r.choose_runs('p1', 1)
        self.assertEqual((r.vote, r.runs), (None, 1))
        run_out(r)
        self.assertEqual((len(r.board), r.view('p0')['boards'], r.result['runs']), (5, [], []))

    def test_silence_or_leaving_means_once(self):
        r = self.all_in()
        r.choose_runs('p0', 2)
        r.now = r.next_at
        r.tick()
        self.assertEqual((r.vote, r.runs), (None, 1))
        r = self.all_in()
        r.leave('p1')
        r.tick()
        self.assertEqual((r.vote, r.runs), (None, 1))

    def test_who_may_choose(self):
        r = table([1000] * 3, button=0)
        with self.assertRaises(GameError):
            r.choose_runs('p0', 2)                    # nobody is all in
        r.act('p0', 'fold')
        r.act('p1', 'raise', 1000)
        r.act('p2', 'call')
        for pid, times in (('p0', 2), ('p1', 4), ('p1', 0), ('p1', True), ('p1', '2'), ('p1', None)):
            with self.assertRaises(GameError):
                r.choose_runs(pid, times)
        r.pause('p0', True)
        with self.assertRaises(GameError):
            r.choose_runs('p1', 2)
        r.pause('p0', False)
        r.choose_runs('p1', 2)
        with self.assertRaises(GameError):
            r.choose_runs('p1', 1)                    # no second thoughts

    def test_only_with_two_players_in_the_hand(self):
        r = self.all_in([1000] * 3)
        self.assertEqual((r.phase, r.vote, r.runs), ('runout', None, 1))
        with self.assertRaises(GameError):
            r.choose_runs('p0', 2)
        run_out(r)
        self.assertEqual((r.phase, len(r.board)), ('done', 5))

    def test_folded_and_idle_players_do_not_count(self):
        r = table([1000] * 9, button=0, game='omaha')           # the most cards ever out of one deck
        while r.phase == 'betting':
            s = r.seats[r.turn]
            rules = r.legal(s)
            if s.i > 1:
                r.act(s.pid, 'fold')
            elif rules['can_raise']:
                r.act(s.pid, 'raise', rules['max'])
            else:
                r.act(s.pid, 'call' if rules['to_call'] else 'check')
        self.assertEqual(r.vote, {0: None, 1: None})
        for p in ('p0', 'p1'):
            r.choose_runs(p, 3)
        run_out(r)
        self.assertEqual((r.phase, len(r.view('p8')['boards'])), ('done', 3))
        self.assertEqual(sum(s.stack for s in r.seats.values()), 9000)


class Checked(Room):
    """Checks every finished hand against a slow, independent calculation."""
    test = None

    def finish(self, showdown):
        self.refund()
        put = {s.i: s.committed for s in self.order}
        super().finish(showdown)
        t = self.test
        t.assertEqual(sum(s.won for s in self.order), sum(put.values()))
        for s in self.order:
            for key, n in s.c.items():
                if key.endswith('_n'):
                    t.assertLessEqual(n, 3 if key == 'checkraise_n' else 1, key)
        if not showdown:
            return
        due, winners = Counter(), []
        for chip in range(1, max(put.values()) + 1):
            live = [s for s in self.live() if put[s.i] >= chip]
            if live:
                fresh = [s.i for s in live] != getattr(self, 'same', None)
                self.same = [s.i for s in live]
                if fresh:
                    winners = []
                    for board in [*self.boards, self.board]:
                        held = {s.i: true_best(self.game, s.cards, board) for s in live}
                        winners.append([i for i, rank in held.items() if rank == max(held.values())])
            for won in winners:
                for w in won:
                    due[w] += Fraction(sum(n >= chip for n in put.values()), len(won) * len(winners))
        self.same = None
        for s in self.order:
            t.assertLess(abs(s.won - due[s.i]), len(self.result['pots']) + 1e-9)


class Chaos(unittest.TestCase):
    def test_everything_at_any_time(self):
        rng = random.Random(11)
        hands = omaha = several = 0
        Checked.test = self
        for trial in range(120):
            r = Checked('CHAOS', 'Chaos', 'p0', 5, 10, rng.choice([40, 200]), 30, game=rng.choice(['holdem', 'omaha']))
            r.now = 0
            r.clock = lambda: r.now
            people = [f'p{i}' for i in range(11)]
            for p in people[:rng.randint(2, 9)]:
                r.join(p, p.upper())
            r.set_running('p0', True)

            def total():
                return sum(s.stack + s.committed for s in r.seats.values()) + \
                    sum(e['stack'] for p, e in r.ledger.items() if not r.seat_of(p)) - \
                    sum(e['bought'] for e in r.ledger.values())

            for step in range(400):
                p, q = rng.choice(people), rng.choice(people)
                if rng.random() < .01:       # before noting the blinds: a cancelled hand posts them again
                    r = restart(r)
                old_bb, old_hand = r.last_bb, r.hand_no
                try:
                    if r.vote and rng.random() < .7:
                        r.choose_runs(p, rng.choice([1, 2, 2, 3, 3, 3]))
                        several += r.runs > 1
                    roll = rng.random()
                    if roll < .03: r.join(p, p.upper())
                    elif roll < .05: r.leave(p)
                    elif roll < .055: r.kick(r.host, q)
                    elif roll < .07: r.sit(p, True)
                    elif roll < .11: r.sit(p, False)
                    elif roll < .16: r.request_topup(p)
                    elif roll < .163: r.give(r.host, rng.choice(people), rng.randint(1, 400))
                    elif roll < .166: r.set_game(r.host, rng.choice(['holdem', 'omaha']))
                    elif roll < .169: r.pause(r.host, True)
                    elif roll < .171: r.set_running(r.host, False)
                    elif roll < .18: r.set_running(r.host, True)
                    elif roll < .19: r.pause(r.host, False)
                    elif roll < .195: r.set_blinds(r.host, *rng.choice([(5, 10), (1, 1), (7, 15), (50, 100)]))
                    elif roll < .22: r.show(p)
                    elif roll < .85 and r.phase == 'betting':
                        s = r.seats[r.turn]
                        rules = r.legal(s)
                        kind = rng.choice(['check', 'call', 'call', 'raise', 'fold'])
                        r.act(s.pid, kind, rng.choice([rules['min'], rules['min'], rules['max']]))
                    else:
                        r.now += rng.choice([.5, 2, 8, 31, 31, 200])
                        for s in r.seats.values():
                            if rng.random() < .8:
                                s.seen = r.now
                        r.tick()
                        here = [s for s in r.seats.values() if not s.leaving and s.online]
                        if here:
                            self.assertIn(r.host, [s.pid for s in r.seats.values() if not s.leaving])
                except GameError:
                    pass
                self.assertEqual(total(), 0)
                self.assertTrue(all(s.stack >= 0 for s in r.seats.values()))
                if r.phase == 'betting':
                    self.assertTrue(r.needs_action(r.seats[r.turn]))
                    self.assertIsNotNone(r.deadline)
                if r.hand_no != old_hand:
                    hands += 1
                    self.assertNotEqual(r.last_bb, old_bb)
                self.check_secrets(r)

            # left alone, every hand must come to an end
            r.pause(r.host, False)
            r.running = False
            for _ in range(80):
                r.now += 31
                r.tick()
            self.assertEqual(r.phase, 'waiting')
            for book in (r.stats, r.omaha_stats):
                self.assertEqual(sum(c['net'] for c in book.values()), 0)
                omaha += sum(c['hands'] for c in book.values()) if book is r.omaha_stats else 0
        self.assertGreater(hands, 1500)
        self.assertGreater(several, 15)
        self.assertGreater(omaha, 2000)

    def check_secrets(self, r):
        log = [e['text'] for e in r.log]
        starts = [i for i, text in enumerate(log) if text.startswith('Hand ')]
        recent = ' '.join(log[starts[-1]:]).split() if starts else []
        for s in r.seats.values():
            seen = r.view(s.pid)
            del seen['log']
            text = json.dumps(seen)
            for o in r.seats.values():
                if o is not s and not o.shown:
                    for card in o.cards:
                        self.assertNotIn(f'"{card}"', text)
                        self.assertNotIn(card, recent)


if __name__ == '__main__':
    unittest.main()
