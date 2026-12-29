"""The computer players. A bot sees what a person in its seat would see and nothing more.

Hold'em is played by NoRegrets (see noregrets/README.md) when it has been set up: a separate
program that is asked for one decision at a time. Omaha, and any spot NoRegrets has no answer
for, is played by the simpler bot in this file, which weighs its winning chances against the price.
"""
import itertools
import json
import os
import random
import subprocess
import sys
import threading
import time
from pathlib import Path

from engine import DECK, RANKS, rank5

HOME = Path(__file__).resolve().parent / 'noregrets'
SOLVE_MS = 0                # solving turns and rivers afresh lost to players unlike itself, so it is off
ANSWER_SECONDS = 8          # NoRegrets is restarted if it takes longer than this
MOST_SEATS = 6              # the largest table NoRegrets knows

# bias: how much more often than the solver to fold, call and raise. The rest is for the simple bot:
# care is the extra winning chance it wants before calling, push how often it bets good hands.
STYLES = {
    'solver': {'bias': (1, 1, 1), 'care': .02, 'push': .75, 'bluff': .10},
    'rock': {'bias': (2.5, 1, .6), 'care': .09, 'push': .60, 'bluff': .02},
    'caller': {'bias': (.35, 2.5, .4), 'care': -.07, 'push': .30, 'bluff': .02},
    'maniac': {'bias': (.5, .8, 3), 'care': -.03, 'push': .95, 'bluff': .30},
}


# ---------- what a bot can see ----------

def look(room):
    """Everything the bot to act may use, copied while the caller holds the lock."""
    me = room.seats[room.turn]
    start = {p['pid']: p['start'] for p in room.record['players']}
    return {
        'game': room.game, 'style': me.bot, 'street': room.street, 'board': list(room.board),
        'hole': list(me.cards), 'me': me.i, 'sb': room.sb, 'bb': room.bb, 'rules': room.legal(me),
        'seats': [(s.i, start[s.pid]) for s in room.order],         # small blind first, button last
        'moves': list(room.moves),
        'rivals': [s.i for s in room.live() if s is not me],
    }


def choose(spot):
    """('fold' | 'check' | 'call' | 'raise', amount) after about as long as a person would take."""
    began = time.monotonic()
    move = NOREGRETS.ask(spot) if spot['game'] == 'holdem' else None
    if move is None:
        move = simple(spot)
    pause = random.uniform(.6, 1.1) if move[0] in ('fold', 'check') else random.uniform(.9, 1.8)
    time.sleep(max(0, pause - (time.monotonic() - began)))
    return move


def tidy(kind, amount, rules):
    """The nearest thing to this move that the rules allow."""
    if kind == 'raise':
        if rules['can_raise']:
            return 'raise', max(rules['min'], min(rules['max'], int(amount)))
        kind = 'call'
    if kind in ('fold', 'check', 'call') and rules['to_call'] == 0:
        return 'check', None
    return ('call' if kind == 'check' else kind), None


# ---------- NoRegrets ----------

def six_seats(spot):
    """The seats to describe to NoRegrets, or None if too many are involved.

    A bigger table is played as a six-handed one by leaving out players who folded without
    putting chips in, then players who have yet to act before the flop."""
    seats, acted = [i for i, _ in spot['seats']], {}
    for i, kind, _ in spot['moves']:
        acted.setdefault(i, kind)
    blinds = seats[-2:] if len(seats) == 2 else seats[:2]
    spare = [i for i in seats if i not in blinds and acted.get(i) == 'fold']
    if spot['street'] == 0:
        spare += [i for i in seats if i not in blinds and i not in acted and i != spot['me']]
    extra = len(seats) - MOST_SEATS
    if extra > len(spare):
        return None
    out = set(spare[:max(0, extra)])
    return [i for i in seats if i not in out]


class NoRegrets:
    """The separate program, started on first use and again if it ever stops answering."""
    def __init__(self):
        self.lock = threading.Lock()
        self.process = None
        self.asked = 0
        self.rest_until = 0

    @property
    def ready(self):
        return all((HOME / f).is_file() for f in ('bot', 'ring.bin', 'duel.bin'))

    def open(self):
        threads = str(max(1, (os.cpu_count() or 2) // 2))
        self.process = subprocess.Popen(
            [HOME / 'bot', 'serve', '--ring', HOME / 'ring.bin', '--duel', HOME / 'duel.bin'],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, bufsize=1,
            env={**os.environ, 'RAYON_NUM_THREADS': threads})
        if self.line() != 'ready':
            raise OSError('it did not start')

    def line(self):
        """The next line it writes. It is stopped if that takes too long, which ends the wait."""
        timer = threading.Timer(ANSWER_SECONDS, self.process.kill)
        timer.start()
        try:
            return self.process.stdout.readline().strip()
        finally:
            timer.cancel()

    def close(self):
        if self.process:
            self.process.kill()
            self.process.wait()
            process, self.process = self.process, None
            for pipe in (process.stdin, process.stdout):
                try:
                    pipe.close()
                except OSError:
                    pass             # closing sends what was left to write, which nobody reads now

    def ask(self, spot):
        seats = six_seats(spot)
        if seats is None or not self.ready:
            return None
        at, start = {i: k for k, i in enumerate(seats)}, dict(spot['seats'])
        with self.lock:
            if time.monotonic() < self.rest_until:
                return None
            self.asked += 1
            question = {
                'id': self.asked, 'stacks': [start[i] for i in seats], 'sb': spot['sb'], 'bb': spot['bb'],
                'hero': at[spot['me']], 'hole': spot['hole'], 'board': spot['board'],
                'acts': [(at[i], 'call' if kind == 'check' else kind, amount)
                         for i, kind, amount in spot['moves'] if i in at],
                'bias': STYLES[spot['style']]['bias'], 'ms': SOLVE_MS}
            try:
                if not self.process:
                    self.open()
                self.process.stdin.write(json.dumps(question) + '\n')
                answer = json.loads(self.line())
            except (OSError, ValueError) as error:
                print(f'NoRegrets stopped ({error}). The simple bot plays for a minute.', file=sys.stderr)
                self.close()
                self.rest_until = time.monotonic() + 60
                return None
        if answer['error'] or not answer['known'] or answer['id'] != question['id']:
            return None
        return answer['kind'], spot['rules']['all_in'] if answer['all_in'] else answer['to']


NOREGRETS = NoRegrets()


def start():
    """One line for the server to print about the bots."""
    return "Hold'em bots play with NoRegrets." if NOREGRETS.ready else \
        "Hold'em bots play a simple game. To make them strong, see noregrets/README.md."


# ---------- the simple bot ----------

def best_rank(game, hole, board):
    if game == 'holdem':
        return max(map(rank5, itertools.combinations(hole + board, 5)))
    return max(rank5(two + three) for two in itertools.combinations(hole, 2)
               for three in itertools.combinations(board, 3))


def promise(hole):
    """A rough score for starting cards: high, paired, suited and close together is better."""
    ranks, score = [RANKS.index(c[0]) for c in hole], 0
    for (a, x), (b, y) in itertools.combinations(zip(ranks, hole), 2):
        score += a + b + (14 if a == b else 0) + (4 if x[1] == y[1] else 0) + max(0, 4 - abs(a - b))
    return score


def chances(spot, seconds=.35):
    """Share of the pot this hand wins on average, when players who raised hold better than random cards."""
    game, hole, board, size = spot['game'], spot['hole'], spot['board'], len(spot['hole'])
    raised = {i for i, kind, _ in spot['moves'] if kind == 'raise'}
    deck = [c for c in DECK if c not in hole and c not in board]
    won, deals, until = 0, 0, time.monotonic() + seconds
    while deals < 400 and (deals < 20 or time.monotonic() < until):
        cards = random.sample(deck, 5 - len(board) + 2 * size * len(spot['rivals']))
        full = board + [cards.pop() for _ in range(5 - len(board))]
        mine, share = best_rank(game, hole, full), 1
        for i in spot['rivals']:
            hands = [[cards.pop() for _ in range(size)] for _ in range(2)]
            if i in raised:          # the better of two hands, judged by what can be seen now
                theirs = max(hands, key=(lambda h: best_rank(game, h, board)) if board else promise)
            else:
                theirs = hands[0]
            rank = best_rank(game, theirs, full)
            if rank > mine:
                share = 0
                break
            if rank == mine:
                share += 1
        won += 1 / share if share else 0
        deals += 1
    return won / deals


def simple(spot):
    style, rules = STYLES[spot['style']], spot['rules']
    win, price = chances(spot), rules['to_call'] / (rules['pot'] + rules['to_call'])
    edge = win * (len(spot['rivals']) + 1)        # 1 is an average hand against this many players
    size = random.choice((.5, .66, .75, 1)) * (rules['pot'] + rules['to_call'])
    to = rules['current'] + int(size)
    if to > rules['all_in'] * .7:                 # no point in keeping a few chips back
        to = rules['all_in']
    raises = sum(kind == 'raise' for _, kind, _ in spot['moves'])
    wants = 1.3 + .25 * raises if rules['to_call'] else 1.2
    if edge > wants and random.random() < style['push']:
        return 'raise', to
    if rules['to_call'] == 0:
        return ('raise', to) if spot['street'] and random.random() < style['bluff'] else ('check', None)
    if win > price + style['care']:
        return 'call', None
    if raises < 2 and to < rules['all_in'] and random.random() < style['bluff'] / 2:
        return 'raise', to
    return 'fold', None
