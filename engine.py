"""No-limit hold'em and pot-limit Omaha rules, one table per Room, plus per-hand stat tracking.

No networking in here. Callers hold a lock, call the public methods, and send
each player room.view(player_id), which only ever contains cards they may see.
"""
import itertools
import secrets
import time
from collections import Counter, deque

RNG = secrets.SystemRandom()
RANKS = '23456789TJQKA'
DECK = [r + s for r in RANKS for s in 'cdhs']
MAX_SEATS = 9
STREETS = ['Preflop', 'Flop', 'Turn', 'River']
GAMES = {'holdem': "no-limit hold'em", 'omaha': 'pot-limit Omaha'}
OFFLINE_AFTER = 35      # seconds without hearing from a player's browser
VOTE_SECONDS = 12       # to choose how many times to run an all-in
TIMES = {1: 'once', 2: 'twice', 3: 'three times'}
NEXT_HAND = 15          # between hands, unless the host starts the next one sooner
RUN_PAUSE = 4           # to see who won a run before the next one is dealt
COME_BACK = 15          # seconds to wait for the others after a restart
BOTS = {'solver': 'Solver', 'rock': 'Rock', 'caller': 'Caller', 'maniac': 'Maniac'}     # style -> name


class GameError(Exception):
    """A request the rules do not allow. The message is shown to the player."""


# ---------- hand ranking ----------

def rank5(cards):
    values = sorted((RANKS.index(c[0]) for c in cards), reverse=True)
    groups = sorted(((values.count(v), v) for v in set(values)), reverse=True)
    shape = [n for n, _ in groups]
    order = [v for _, v in groups]
    flush = len({c[1] for c in cards}) == 1
    straight = len(order) == 5 and order[0] - order[4] == 4
    if order == [12, 3, 2, 1, 0]:            # A-2-3-4-5
        straight, order = True, [3, 2, 1, 0, -1]
    if straight and flush:
        kind = 8
    elif shape[0] == 4:
        kind = 7
    elif shape == [3, 2]:
        kind = 6
    elif flush:
        kind = 5
    elif straight:
        kind = 4
    elif shape[0] == 3:
        kind = 3
    elif shape[:2] == [2, 2]:
        kind = 2
    elif shape[0] == 2:
        kind = 1
    else:
        kind = 0
    return (kind, *order)


def best_hand(cards):
    """(rank, five cards) for the best hand among 5 to 7 cards."""
    combo = max(itertools.combinations(cards, 5), key=rank5)
    return rank5(combo), list(combo)


def best_from(game, hole, board):
    """(rank, five cards) a player holds. Omaha uses exactly two hole cards and three from the board."""
    if game == 'holdem':
        return best_hand(hole + board)
    combo = max((two + three for two in itertools.combinations(hole, 2)
                 for three in itertools.combinations(board, 3)), key=rank5)
    return rank5(combo), list(combo)


ONE = ['two', 'three', 'four', 'five', 'six', 'seven', 'eight', 'nine', 'ten',
       'jack', 'queen', 'king', 'ace']
MANY = [n + ('es' if n == 'six' else 's') for n in ONE]


def describe(rank):
    kind, a = rank[0], rank[1]
    b = rank[2] if len(rank) > 2 else None
    return [
        lambda: f'{ONE[a].capitalize()} high',
        lambda: f'Pair of {MANY[a]}',
        lambda: f'Two pair, {MANY[a]} and {MANY[b]}',
        lambda: f'Three {MANY[a]}',
        lambda: f'Straight to the {ONE[a]}',
        lambda: f'{ONE[a].capitalize()}-high flush',
        lambda: f'Full house, {MANY[a]} over {MANY[b]}',
        lambda: f'Four {MANY[a]}',
        lambda: 'Royal flush' if a == 12 else f'Straight flush to the {ONE[a]}',
    ][kind]()


# ---------- table ----------

class Seat:
    def __init__(self, i, pid, name, stack):
        self.i, self.pid, self.name, self.stack = i, pid, name, stack
        self.sitout = self.away = self.leaving = self.topup = False
        self.timeouts = self.extra = 0      # extra: chips from the host, due next hand
        self.bot = None                     # a style from BOTS, for a seat the server plays
        self.seen, self.online = 0, True
        self.clear()

    def clear(self):
        self.in_hand = self.folded = self.shown = self.acted = self.checked = False
        self.cards, self.best = [], []
        self.bet = self.committed = self.acted_bet = self.won = 0
        self.last = self.summary = ''       # summary: how the runs went, when there were several
        self.c = Counter()

    @property
    def live(self):
        return self.in_hand and not self.folded


class Room:
    def __init__(self, code, name, host, sb, bb, buyin, limit, stats=None, on_hand=None,
                 game='holdem', omaha_stats=None):
        self.code, self.name, self.host = code, name, host
        self.sb, self.bb, self.buyin, self.limit = sb, bb, buyin, limit
        self.game, self.next_game = game, None
        self.next_blinds = None
        # player id -> Counter. The two games are played too differently to share numbers.
        self.stats = stats if stats is not None else {}                    # hold'em, lifetime
        self.omaha_stats = omaha_stats if omaha_stats is not None else {}
        self.table_stats, self.omaha_table_stats = {}, {}
        self.on_hand = on_hand
        self.clock = time.monotonic
        self.seats = {}
        self.ledger = {}
        self.log = deque(maxlen=120)
        self.history = deque(maxlen=100)      # finished hands, oldest first
        self.record = None                    # the hand being played
        self.running = False
        self.phase = 'waiting'        # waiting, betting, runout, done
        self.version = 1
        self.seq = self.hand_no = 0
        self.button = self.last_bb = None
        self.before = None, None      # button and last big blind before the current hand
        self.unsaved = True           # something changed that a restart must not lose
        self.resuming = False         # restarted, and waiting for players to come back
        self.paused = False
        self.frozen = {}              # seconds that were left on each clock when the host paused
        self.touched = self.clock()
        self.stacked_deck = None      # tests only
        self.reset_hand()

    def reset_hand(self):
        self.board, self.order, self.result = [], [], None
        self.vote = None              # seat -> times to run it (None until chosen), while that is open
        self.runs, self.boards = 1, []        # boards: finished runs before the one being dealt
        self.scores = []              # who won each run that is over
        self.fork = 0                 # the street everyone was all in on, where each run starts
        self.moves = []               # (seat, kind, amount) in order, for the bots
        self.street = self.current_bet = self.raises = self.limpers = 0
        self.min_raise = self.hand_bb = self.bb
        self.turn = self.deadline = self.next_at = None
        self.sb_seat = self.bb_seat = None
        self.opener = self.aggressor = self.cbettor = self.stealer = None

    def bump(self):
        self.version += 1

    def changed(self):
        self.unsaved = True
        self.bump()

    def say(self, text, who=''):
        self.log.append({'who': who, 'text': text})
        self.bump()

    def seat_of(self, pid):
        return next((s for s in self.seats.values() if s.pid == pid), None)

    def need_seat(self, pid):
        s = self.seat_of(pid)
        if not s:
            raise GameError('You are not at this table.')
        return s

    def need_host(self, pid):
        if pid != self.host:
            raise GameError('Only the host can do that.')

    # ---------- coming and going ----------

    def join(self, pid, name):
        s = self.seat_of(pid)
        if s:
            if s.leaving:
                s.leaving, s.timeouts = False, 0
        else:
            free = [i for i in range(MAX_SEATS) if i not in self.seats]
            if not free:
                raise GameError('This table is full.')
            entry = self.ledger.get(pid)
            if not entry:
                entry = self.ledger[pid] = {'name': name, 'bought': self.buyin, 'stack': self.buyin}
            # a returning player gets the chips they left with
            s = self.seats[free[0]] = Seat(free[0], pid, name, entry['stack'])
            self.say(f'{name} sat down.')
        s.name = self.ledger[pid]['name'] = name
        s.seen = self.clock()
        self.check_host()
        self.changed()

    def leave(self, pid):
        s = self.need_seat(pid)
        s.leaving = True
        if self.phase == 'waiting' or not s.in_hand:
            self.remove(s)
        elif self.turn == s.i:
            self.deadline = self.clock()
        self.check_host()
        self.changed()

    def check_host(self):
        """Pass the host role on if its holder left or has been gone for three minutes."""
        here = [s for s in self.seats.values() if not s.leaving and not s.bot]
        if any(s.pid == self.host and self.clock() - s.seen < 180 for s in here):
            return
        heir = next((s for s in here if s.online and s.pid != self.host), None)
        if heir:
            self.host = heir.pid
            self.changed()
            self.say(f'{heir.name} is now the host.')

    def remove(self, s):
        self.ledger[s.pid]['stack'] = s.stack
        del self.seats[s.i]
        self.say(f'{s.name} left with {s.stack:,}.')

    def kick(self, pid, target):
        self.need_host(pid)
        if target == pid:
            raise GameError('Use Leave table to leave.')
        self.leave(target)

    def add_bot(self, pid, style):
        self.need_host(pid)
        if not isinstance(style, str) or style not in BOTS:
            raise GameError('Choose one of the bots.')
        # One that left earlier comes back with its chips, which keeps the chip list short.
        seated = {s.pid for s in self.seats.values()}
        bot = next((p for p, e in self.ledger.items() if e.get('bot') == style and p not in seated), None)
        if bot:
            name = self.ledger[bot]['name']
        else:
            taken = {e['name'].casefold() for e in self.ledger.values()}
            name = next(n for k in itertools.count(1)
                        if (n := BOTS[style] + (f' {k}' if k > 1 else '')).casefold() not in taken)
            bot = secrets.token_hex(8)
        self.join(bot, name)
        self.ledger[bot]['bot'] = self.seat_of(bot).bot = style

    def set_running(self, pid, on):
        self.need_host(pid)
        if on and self.phase == 'waiting' and len(self.ready()) < 2:
            raise GameError('You need at least two players with chips.')
        self.running = on
        self.changed()
        self.say('The game is on.' if on else 'The host paused the game. This hand will finish first.')
        if on and self.phase == 'waiting' and not self.paused:
            self.start_hand()

    def pause(self, pid, on):
        """Stop or restart every clock at once, even in the middle of a hand."""
        self.need_host(pid)
        if on == self.paused:
            return
        now = self.clock()
        if on:
            self.frozen = {k: max(0, getattr(self, k) - now) for k in ('deadline', 'next_at')
                           if getattr(self, k) is not None}
        else:
            if self.turn is not None:
                s = self.seats[self.turn]
                self.deadline = now + (.8 if s.away or s.leaving else max(5, self.frozen['deadline']))
            if 'next_at' in self.frozen:
                self.next_at = now + self.frozen['next_at']
            self.frozen = {}
        self.paused = on
        self.changed()
        self.say('The host paused the game.' if on else 'The game continues.')

    def set_game(self, pid, game):
        self.need_host(pid)
        if not isinstance(game, str) or game not in GAMES:
            raise GameError("Choose hold'em or Omaha.")
        self.next_game = game if game != self.game else None
        self.changed()
        self.say(f'The next hand will be {GAMES[game]}.')

    def set_blinds(self, pid, sb, bb):
        self.need_host(pid)
        check_blinds(sb, bb)
        self.next_blinds = (sb, bb)
        self.changed()
        self.say(f'Blinds will be {sb:,}/{bb:,} from the next hand.')

    def sit(self, pid, out):
        s = self.need_seat(pid)
        s.sitout = out
        if not out:
            s.away, s.timeouts = False, 0
        self.changed()

    def request_topup(self, pid):
        s = self.need_seat(pid)
        if s.live and self.phase in ('betting', 'runout'):
            raise GameError('You can add chips once this hand is over for you.')
        if s.stack >= self.buyin:
            raise GameError(f'You already have {self.buyin:,} or more.')
        s.topup = True
        if self.phase == 'waiting':
            self.apply_topup(s)
        self.changed()

    def apply_topup(self, s):
        s.topup = False
        add = self.buyin - s.stack
        if add > 0:
            s.stack += add
            self.ledger[s.pid]['bought'] += add
            self.say(f'{s.name} bought {add:,} more chips.')

    def give(self, pid, target, amount):
        """The host adds any number of chips to anyone's stack, their own included."""
        self.need_host(pid)
        s = self.seat_of(target)
        if not s or s.leaving:
            raise GameError('That player is not at this table.')
        if type(amount) is not int or not 1 <= amount <= 10_000_000:
            raise GameError('Enter a whole number of chips from 1 to 10,000,000.')
        s.extra += amount
        self.changed()
        if s.in_hand:        # table stakes: chips never change during a hand
            self.say(f'The host is giving {s.name} {amount:,} chips after this hand.')
        else:
            self.apply_extra(s)

    def apply_extra(self, s):
        s.stack += s.extra
        self.ledger[s.pid]['bought'] += s.extra
        self.say(f'{s.name} got {s.extra:,} chips from the host.')
        s.extra = 0

    def ready(self, soon=False):
        """Who can be dealt in. With soon, counts chips that arrive before the next hand."""
        if any(s.bot for s in self.seats.values()) \
                and not any(s.online and not s.bot and not s.leaving for s in self.seats.values()):
            return []                # bots do not play on with nobody watching
        return [s for _, s in sorted(self.seats.items())
                if (s.stack > 0 or soon and (s.topup or s.extra or s.bot)) and not s.sitout and not s.leaving]

    def next_coming(self):
        """A hand is over and another will follow it."""
        return self.phase == 'done' and self.running and len(self.ready(soon=True)) >= 2

    def deal_next(self, pid, hand_no):
        """The host starts the next hand without waiting for the countdown."""
        self.need_host(pid)
        if self.paused:
            raise GameError('The game is paused.')
        if hand_no != self.hand_no or not self.next_coming():
            raise GameError('There is no next hand to start right now.')
        self.start_hand()

    # ---------- a hand ----------

    def settle(self):
        """Between hands: players who left go, and chips that were waiting arrive."""
        for s in list(self.seats.values()):
            if s.leaving:
                self.remove(s)
            else:
                if s.topup or s.bot and s.stack + s.extra == 0:      # a broke bot buys in again
                    self.apply_topup(s)
                if s.extra:
                    self.apply_extra(s)
            s.clear()

    def start_hand(self):
        self.settle()
        self.changed()
        self.resuming = False
        self.before = self.button, self.last_bb
        if self.next_game:
            self.game, self.next_game = self.next_game, None
            self.say(f'Now playing {GAMES[self.game]}.')
        if self.next_blinds:
            self.sb, self.bb = self.next_blinds
            self.next_blinds = None
        self.reset_hand()
        players = self.ready()
        if not self.running or len(players) < 2:
            self.phase = 'waiting'
            return

        def past(seat):      # players in turn order, starting left of this seat
            return sorted(players, key=lambda s: (s.i - seat - 1) % MAX_SEATS)

        heads_up = len(players) == 2
        if self.last_bb is not None:
            # The big blind always moves on by one player and the button follows it,
            # so nobody posts it twice running when people come and go.
            self.button = past(past(self.last_bb)[0].i)[-2 if heads_up else -3].i
        elif self.button is None:
            self.button = RNG.choice(players).i
        else:
            self.button = past(self.button)[0].i
        self.order = past(self.button)      # button last
        sb, bb = (self.order[1], self.order[0]) if heads_up else (self.order[0], self.order[1])
        self.sb_seat, self.bb_seat, self.last_bb = sb, bb, bb.i

        self.hand_no += 1
        self.phase = 'betting'
        self.deck = list(self.stacked_deck) if self.stacked_deck else RNG.sample(DECK, 52)
        for s in self.order:
            s.in_hand = True
            s.cards = [self.deck.pop() for _ in range(2 if self.game == 'holdem' else 4)]
        self.record = {
            'no': self.hand_no, 'game': self.game, 'sb': self.sb, 'bb': self.bb, 'acts': [],
            'players': [{'pid': s.pid, 'name': s.name, 'start': s.stack, 'button': s.i == self.button,
                         'cards': list(s.cards), **({'bot': True} if s.bot else {})} for s in self.order]}
        self.put(sb, min(self.sb, sb.stack))
        self.put(bb, min(self.bb, bb.stack))
        sb.last, bb.last = 'Small blind', 'Big blind'
        for s in (sb, bb):
            self.note(s, f'{s.last} {s.bet:,}')
        self.current_bet = self.min_raise = self.hand_bb = self.bb
        self.say(f'Hand {self.hand_no}. Blinds {self.sb:,}/{self.bb:,}.')
        self.advance(self.order.index(bb))

    def note(self, s, text):
        self.record['acts'].append([self.street, s.pid, text])

    def put(self, s, chips):
        s.stack -= chips
        s.bet += chips
        s.committed += chips

    def live(self):
        return [s for s in self.order if not s.folded]

    def able(self):
        return [s for s in self.live() if s.stack > 0]

    def needs_action(self, s):
        if s.folded or s.stack == 0:
            return False
        if len(self.able()) == 1:      # nobody left to bet against, only a call can be owed
            return s.bet < max(o.bet for o in self.live() if o is not s)
        return not s.acted or s.bet < self.current_bet

    def advance(self, after):
        """Move to the next player who owes a decision, starting past order[after]."""
        self.seq += 1
        self.turn = self.deadline = None
        self.bump()
        if len(self.live()) == 1:
            return self.finish(showdown=False)
        n = len(self.order)
        for k in range(1, n + 1):
            s = self.order[(after + k) % n]
            if self.needs_action(s):
                self.turn = s.i
                self.deadline = self.clock() + (.8 if s.away or s.leaving else self.limit)
                return
        self.end_street()

    def end_street(self):
        self.refund()
        for s in self.order:
            s.bet = s.acted_bet = 0
            s.acted = s.checked = False
        self.current_bet = self.raises = 0
        self.min_raise = self.hand_bb
        if self.street == 3:
            self.finish(showdown=True)
        elif len(self.able()) <= 1:
            self.phase, self.fork = 'runout', self.street
            for s in self.live():
                s.shown = True
            self.open_vote()
        else:
            self.deal_street()
            self.advance(-1)

    def deal_street(self):
        self.street += 1
        for _ in range(3 if self.street == 1 else 1):
            self.board.append(self.deck.pop())
        for s in self.live():
            s.last = 'All in' if s.stack == 0 else ''
            if self.street == 1:
                s.c['saw_flop'] = 1
        run = f'Run {len(self.boards) + 1}. ' if self.runs > 1 else ''
        self.say(f'{run}{STREETS[self.street]}: {" ".join(self.board)}')

    # ---------- running it more than once ----------

    def open_vote(self):
        """Two players all in against each other say how often to deal the rest. The lower number wins.

        Only the players still in the hand count, not everyone at the table. With more than two
        in the hand the board is dealt once."""
        live = self.live()
        if len(live) != 2:
            self.next_at = self.clock() + 1.2
            return
        bots = 1 if all(s.bot for s in live) else 3       # a bot goes along with the people
        self.vote = {s.i: bots if s.bot else None for s in live}
        self.next_at = self.clock() + VOTE_SECONDS
        self.count_votes()

    def choose_runs(self, pid, times, seq=None):
        s = self.need_seat(pid)
        if self.paused:
            raise GameError('The game is paused.')
        if self.vote is None or s.i not in self.vote or (seq is not None and seq != self.seq):
            raise GameError('There is nothing to choose right now.')
        if type(times) is not int or times not in TIMES:
            raise GameError('Choose once, twice or three times.')
        if self.vote[s.i] is not None:
            raise GameError('You already chose.')
        self.vote[s.i], s.timeouts = times, 0
        s.last = TIMES[times].capitalize()
        self.bump()
        self.count_votes()

    def count_votes(self):
        for s in self.live():
            if self.vote[s.i] is None and (s.leaving or s.away or not s.online):
                self.vote[s.i] = 1            # nobody there to ask
        if 1 in self.vote.values() or None not in self.vote.values():
            self.close_vote()

    def close_vote(self):
        self.runs, self.vote = min(n or 1 for n in self.vote.values()), None
        wait = 1.2
        if self.paused:
            self.frozen['next_at'] = wait
        self.next_at = self.clock() + wait
        if self.runs > 1:
            self.say(f'Running it {TIMES[self.runs]}.')
        self.bump()

    def next_run(self):
        """Put this board aside and deal the rest again from the same deck."""
        self.boards.append(self.board)
        self.board = self.board[:self.shared()]
        self.street = self.fork

    def shared(self):
        """How many board cards were out before the runs split."""
        return self.fork + 2 if self.fork else 0

    def refund(self):
        """Give back the part of a bet that nobody matched."""
        top = max(self.order, key=lambda s: s.committed)
        extra = top.committed - max(s.committed for s in self.order if s is not top)
        if extra > 0 and not top.folded:
            top.committed -= extra
            top.stack += extra
            top.bet = max(0, top.bet - extra)

    def pots(self):
        """[(amount, players who can win it)], main pot first."""
        pots, prev = [], 0
        for level in sorted({s.committed for s in self.live()}):
            amount = sum(min(s.committed, level) - min(s.committed, prev) for s in self.order)
            pots.append([amount, [s for s in self.live() if s.committed >= level]])
            prev = level
        pots[-1][0] += sum(max(0, s.committed - prev) for s in self.order)
        return pots

    # ---------- decisions ----------

    def legal(self, s):
        owed = self.current_bet - s.bet
        reopened = not s.acted or self.current_bet - s.acted_bet >= self.min_raise
        rivals = any(o is not s for o in self.able())
        all_in = s.bet + s.stack
        pot = sum(o.committed for o in self.order)
        least = min(self.current_bet + self.min_raise, all_in)
        most = all_in
        if self.game == 'omaha':       # pot limit: call, then raise by what the pot would be
            most = min(all_in, max(least, self.current_bet + pot + owed))
        return {
            'to_call': min(owed, s.stack),
            'can_raise': reopened and rivals and s.stack > owed,
            'min': least,
            'max': most,
            'all_in': all_in,
            'current': self.current_bet,
            'pot': pot,
        }

    def act(self, pid, kind, amount=None, seq=None):
        s = self.need_seat(pid)
        if self.paused:
            raise GameError('The game is paused.')
        if self.phase != 'betting' or self.turn != s.i or (seq is not None and seq != self.seq):
            raise GameError('It is not your turn.')
        s.timeouts, s.away = 0, False
        self.apply(s, kind, amount)

    def apply(self, s, kind, amount=None):
        rules = self.legal(s)
        if kind == 'fold':
            if rules['to_call'] == 0:
                raise GameError('You can check for free.')
        elif kind == 'check':
            if rules['to_call'] > 0:
                raise GameError('There is a bet to you. Call, raise or fold.')
        elif kind == 'call':
            if rules['to_call'] == 0:
                raise GameError('There is nothing to call.')
        elif kind == 'raise':
            if not rules['can_raise']:
                raise GameError('You cannot raise here.')
            if type(amount) is not int or not rules['min'] <= amount <= rules['max']:
                raise GameError(f"Enter an amount from {rules['min']:,} to {rules['max']:,}.")
        else:
            raise GameError('Unknown action.')

        self.track(s, kind, rules)
        self.moves.append((s.i, kind, amount if kind == 'raise' else 0))
        if kind == 'fold':
            s.folded, s.last = True, 'Fold'
        elif kind == 'check':
            s.last = 'Check'
        elif kind == 'call':
            self.put(s, rules['to_call'])
            s.last = f"Call {rules['to_call']:,}"
        else:
            opening = self.current_bet == 0
            size = amount - self.current_bet
            self.put(s, amount - s.bet)
            if size >= self.min_raise:       # a short all-in leaves the minimum unchanged
                self.min_raise = size
            self.current_bet = amount
            s.last = f'Bet {amount:,}' if opening else f'Raise to {amount:,}'
        if s.stack == 0 and not s.folded:
            s.last = 'All in'
        s.acted, s.checked, s.acted_bet = True, kind == 'check', self.current_bet
        text = s.last if s.last != 'All in' else f'All in, {s.bet:,}'
        self.note(s, text)
        self.say(text, s.name)
        self.advance(self.order.index(s))

    def track(self, s, kind, rules):
        """Count stat chances and choices, before the action changes the table."""
        c, bet = s.c, kind == 'raise'

        def chance(key, took):
            c[key + '_n'] += 1
            c[key] += bool(took)

        if self.street == 0:
            if kind in ('call', 'raise'):
                c['vpip'] = 1
            if bet:
                c['pfr'] = 1
            late = s in self.order[-2:] or s is self.sb_seat
            if self.raises == 0 and self.limpers == 0 and late and s is not self.bb_seat:
                if rules['can_raise']:
                    chance('steal', bet)
                if bet:
                    self.stealer = s
            elif self.raises == 1 and self.stealer and s in (self.sb_seat, self.bb_seat):
                chance('fold_steal', kind == 'fold')
            if self.raises == 1 and rules['can_raise']:
                chance('threebet', bet)
            if self.raises == 2 and s is self.opener:
                chance('fold_3bet', kind == 'fold')
            if kind == 'call' and self.raises == 0:
                self.limpers += 1
            if bet:
                self.opener = self.opener or s
                self.aggressor = s
        else:
            if bet:
                c['aggr'] += 1
            elif kind == 'call':
                c['calls'] += 1
            if self.street == 1:
                if s is self.aggressor and self.raises == 0 and not s.acted:
                    chance('cbet', bet)
                    if bet:
                        self.cbettor = s
                elif self.cbettor and s is not self.cbettor and self.raises == 1:
                    chance('fold_cbet', kind == 'fold')
            elif self.street == 2 and s is self.cbettor and self.raises == 0 and not s.acted:
                chance('cbet_turn', bet)
            if s.checked and self.raises >= 1 and rules['can_raise']:
                chance('checkraise', bet)
        if bet:
            self.raises += 1

    # ---------- the end of a hand ----------

    def score_run(self, showdown):
        """Who wins the board just dealt. Every run plays for an equal part of each pot."""
        run, live = len(self.scores), self.live()
        rows, ranks, best, took = [], {}, {}, Counter()
        if showdown:
            for s in live:
                ranks[s.i], best[s.i] = best_from(self.game, s.cards, self.board)
                s.shown = True
        for whole, eligible in self.pots():
            amount = whole // self.runs + (run < whole % self.runs)
            top = max((ranks[s.i] for s in eligible), default=None) if showdown else None
            winners = [s for s in eligible if not showdown or ranks[s.i] == top]
            share, odd = divmod(amount, len(winners))
            for k, s in enumerate(winners):      # odd chips go left of the button first
                took[s.i] += share + (k < odd)
            rows.append({'amount': amount, 'winners': [s.i for s in winners],
                         'hand': describe(top) if showdown else '',
                         **({'run': run + 1} if self.runs > 1 else {})})
        winners = [s for s in live if took[s.i]]
        for s in winners:
            hand = f' with {describe(ranks[s.i]).lower()}' if showdown else ''
            label = f'Run {run + 1}: ' if self.runs > 1 else ''
            self.say(f'{label}{s.name} wins {took[s.i]:,}{hand}.')
        self.scores.append({'rows': rows, 'ranks': ranks, 'best': best, 'took': took, 'view': {
            'wins': [[s.i, took[s.i], describe(ranks[s.i])] for s in winners],
            'cards': sorted({c for s in winners for c in best[s.i]})} if self.runs > 1 else None})

    def finish(self, showdown):
        self.refund()
        self.score_run(showdown)
        live, boards, last = self.live(), [*self.boards, self.board], self.scores[-1]
        ranks = last['ranks']
        rows = [row for score in self.scores for row in score['rows']]
        runs = [score['view'] for score in self.scores] if len(boards) > 1 else []
        for s in live:
            s.won = sum(score['took'][s.i] for score in self.scores)
            s.stack += s.won
            if runs:
                s.summary = f"Won {sum(score['took'][s.i] > 0 for score in self.scores)} of {len(boards)} runs"
            elif showdown:
                s.best = last['best'][s.i]
        self.result = {'pots': rows, 'total': sum(r['amount'] for r in rows), 'runs': runs}

        self.record.update(
            at=int(time.time()), board=list(boards[0]), total=self.result['total'],
            pots=[{**r, 'winners': [self.seats[i].name for i in r['winners']]} for r in rows])
        if runs:
            self.record.update(boards=[list(b) for b in boards], shared=self.shared())
        for s, p in zip(self.order, self.record['players']):
            p.update(net=s.won - s.committed, shown=s.shown, folded=s.folded,
                     hand=s.summary or (describe(ranks[s.i]) if s.i in ranks else ''))
        self.history.append(self.record)

        # Hands against bots count at this table only, never towards anyone's lifetime stats.
        lines, books = {}, self.books()
        if any(s.bot for s in self.order):
            books = books[1:]
        for s in self.order:
            c, net = s.c, s.won - s.committed
            c['hands'] = 1
            if s is self.bb_seat and s.won and not showdown and self.street == 0 and not s.acted:
                c['walks'] = 1
            if c['saw_flop'] and s.won:
                c['won_flop'] = 1
            if showdown and s.live:
                c['showdowns'] = 1
                c['won_showdown'] = int(s.won > 0)
            c['net'] = net
            c['net_bb100'] = round(net * 100 / self.hand_bb)      # hundredths of a big blind
            for book in books:
                total = book.setdefault(s.pid, Counter())
                for key, n in c.items():
                    total[key] += n
                total['best_pot'] = max(total['best_pot'], s.won)
            if len(books) == 2:
                lines[s.pid] = books[0][s.pid]
        for s in self.order:
            s.committed = s.bet = 0
        self.phase = 'done'
        self.turn = self.deadline = None
        self.next_at = self.clock() + NEXT_HAND
        self.changed()
        if self.on_hand:
            self.on_hand(lines)

    def books(self):
        """Lifetime and table stats for the game being played."""
        return (self.stats, self.table_stats) if self.game == 'holdem' \
            else (self.omaha_stats, self.omaha_table_stats)

    def show(self, pid):
        s = self.need_seat(pid)
        if self.phase != 'done' or not s.in_hand:
            raise GameError('You can show your cards when the hand is over.')
        if not s.shown:
            s.shown = True
            self.changed()
            next(p for p in self.record['players'] if p['pid'] == pid)['shown'] = True
            self.say(f'shows {" ".join(s.cards)}', s.name)

    def tick(self):
        now = self.clock()
        for s in self.seats.values():
            online = bool(s.bot) or now - s.seen < OFFLINE_AFTER
            if online != s.online:
                s.online = online
                self.bump()
        self.check_host()          # also while paused, so someone can always resume
        if self.paused:
            return
        if self.phase == 'betting' and now >= self.deadline:
            s = self.seats[self.turn]
            s.timeouts += not s.leaving
            if s.timeouts >= 2 and not s.away:
                s.away = s.sitout = True
                self.changed()
                self.say(f'{s.name} ran out of time twice and is sitting out.')
            self.apply(s, 'fold' if self.legal(s)['to_call'] else 'check')
        elif self.phase == 'runout' and self.vote is not None:
            self.count_votes()                # someone may have dropped out
            if self.vote is not None and now >= self.next_at:
                self.close_vote()
        elif self.phase == 'runout' and now >= self.next_at:
            if self.street == 3 and len(self.boards) + 1 == self.runs:
                self.finish(showdown=True)
            else:
                if self.street == 3:
                    self.next_run()
                self.deal_street()
                self.next_at = now + 1.4
                if self.street == 3 and len(self.boards) + 1 < self.runs:
                    self.score_run(showdown=True)
                    self.next_at = now + RUN_PAUSE
        elif self.phase == 'done' and now >= self.next_at:
            self.start_hand()
        elif self.phase == 'waiting' and self.running and len(self.ready()) >= 2:
            if not self.resuming or self.back_together(now):
                self.start_hand()

    # ---------- surviving a restart ----------

    def snapshot(self):
        """Everything needed to carry on later, as plain JSON data.

        A hand in progress is saved as already cancelled: bets go back to their owners, the
        blinds have not moved, and the cards are left out."""
        playing = self.phase in ('betting', 'runout')
        button, last_bb = self.before if playing else (self.button, self.last_bb)
        chips = sum(s.stack + s.committed for s in self.seats.values()) \
            + sum(e['stack'] for pid, e in self.ledger.items() if not self.seat_of(pid))
        if chips != sum(e['bought'] for e in self.ledger.values()):
            raise ValueError('the chips do not add up, so the last good copy is kept')
        return {
            'code': self.code, 'name': self.name, 'host': self.host, 'sb': self.sb, 'bb': self.bb,
            'buyin': self.buyin, 'limit': self.limit, 'next_blinds': self.next_blinds,
            'game': self.game, 'next_game': self.next_game, 'paused': self.paused,
            'running': self.running, 'hand_no': self.hand_no,
            'cancelled': self.hand_no if playing else None,
            'version': self.version, 'seq': self.seq, 'button': button, 'last_bb': last_bb,
            'seats': [{'i': s.i, 'pid': s.pid, 'name': s.name, 'stack': s.stack + s.committed,
                       'sitout': s.sitout, 'leaving': s.leaving, 'topup': s.topup, 'extra': s.extra,
                       'bot': s.bot}
                      for s in self.seats.values()],
            'ledger': self.ledger, 'table_stats': self.table_stats,
            'omaha_table_stats': self.omaha_table_stats,
            'log': list(self.log), 'history': list(self.history),
        }

    @classmethod
    def restore(cls, data, stats=None, on_hand=None, clock=time.monotonic, omaha_stats=None):
        """A table from snapshot() data, between hands, with everyone still to reconnect."""
        r = cls(*(data[k] for k in ('code', 'name', 'host', 'sb', 'bb', 'buyin', 'limit')), stats, on_hand,
                data['game'], omaha_stats)
        r.clock, r.touched = clock, clock()
        for key in ('next_blinds', 'next_game', 'paused', 'running', 'hand_no', 'button', 'last_bb', 'ledger'):
            setattr(r, key, data[key])
        # Browsers may hold numbers from after the last save, so jump well past them.
        r.version = max(int(time.time() * 1000), data['version'] + 1_000_000)
        r.seq = data['seq'] + 1_000_000
        for key in ('table_stats', 'omaha_table_stats'):
            setattr(r, key, {pid: Counter(c) for pid, c in data[key].items()})
        r.log.extend(data['log'])
        r.history.extend(data['history'])
        for d in data['seats']:
            s = r.seats[d['i']] = Seat(d['i'], d['pid'], d['name'], d['stack'])
            s.sitout, s.leaving, s.topup, s.extra = d['sitout'], d['leaving'], d['topup'], d['extra']
            s.bot = d.get('bot')
            s.seen, s.online = clock() - OFFLINE_AFTER, bool(s.bot)
        r.resuming = r.running
        r.say('The server restarted. '
              + (f"Hand {data['cancelled']} was cancelled and every bet was returned."
                 if data['cancelled'] else 'All chips are as they were.')
              + (' The game is still paused.' if r.paused
                 else ' The game carries on when players are back.' if r.running else ''))
        r.settle()
        r.unsaved = False
        return r

    def back_together(self, now):
        """After a restart, deal once everyone is back, or a moment after the second player is."""
        ready = self.ready()
        back = sum(s.online for s in ready)
        if back < 2:
            self.next_at = None
            return False
        if self.next_at is None:
            self.next_at = now + COME_BACK
        return back == len(ready) or now >= self.next_at

    # ---------- what one player may see ----------

    def past_hands(self, pid, after=0):
        """Finished hands numbered above `after`. Cards nobody showed stay hidden, except your own."""
        self.need_seat(pid)
        return [{**hand, 'players': [
            {**p, 'cards': p['cards'] if p['shown'] or p['pid'] == pid else ['?'] * len(p['cards'])}
            for p in hand['players']]} for hand in self.history if hand['no'] > after]

    def view(self, pid):
        me = self.need_seat(pid)
        now = self.clock()
        seats, (lifetime, here) = [], self.books()
        for i, s in sorted(self.seats.items()):
            visible = s.pid == pid or s.shown
            total = (here if s.bot else lifetime).get(s.pid) or {}
            seats.append({
                'i': i, 'pid': s.pid, 'name': s.name, 'stack': s.stack, 'bet': s.bet,
                'committed': s.committed,
                'in_hand': s.in_hand, 'folded': s.folded, 'last': s.last, 'won': s.won,
                'cards': list(s.cards) if visible else ['?'] * len(s.cards),
                'shown': s.shown, 'best': s.best, 'bot': s.bot,
                'hand': s.summary or (describe(rank5(s.best)) if s.best and s.shown else ''), 'online': s.online,
                'sitout': s.sitout, 'topup': s.topup, 'extra': s.extra, 'leaving': s.leaving,
                'hud': [total.get('hands', 0), total.get('walks', 0),
                        total.get('vpip', 0), total.get('pfr', 0)],
            })
        ledger = []
        for p, e in self.ledger.items():
            s = self.seat_of(p)
            chips = s.stack + s.committed if s else e['stack']
            ledger.append({'pid': p, 'name': e['name'], 'bought': e['bought'],
                           'chips': chips, 'here': bool(s)})
        mine = me.live and len(self.board) >= 3
        return {
            'version': self.version, 'code': self.code, 'name': self.name, 'host': self.host,
            'me': me.i, 'running': self.running, 'phase': self.phase, 'street': self.street,
            'board': list(self.board), 'runs': self.runs,
            'boards': [*self.boards, list(self.board)] if self.runs > 1 else [], 'shared': self.shared(),
            'won': [score['view'] for score in self.scores] if self.runs > 1 else [],
            'vote': self.vote and {
                'left': self.frozen.get('next_at', 0) if self.paused else max(0, self.next_at - now),
                'limit': VOTE_SECONDS, 'chosen': self.vote},
            'next': {'left': self.frozen.get('next_at', 0) if self.paused else max(0, self.next_at - now),
                     'limit': NEXT_HAND} if self.next_coming() else None,
            'sb': self.sb, 'bb': self.bb, 'buyin': self.buyin,
            'hand_no': self.hand_no, 'seq': self.seq, 'button': self.button, 'turn': self.turn,
            'limit': self.limit, 'can_give': True, 'bots': BOTS, 'resuming': self.resuming,
            'past': self.history[-1]['no'] if self.history else 0,
            'game': self.game, 'next_game': self.next_game, 'paused': self.paused,
            'left': self.frozen.get('deadline') if self.paused
            else max(0, self.deadline - now) if self.deadline is not None else None,
            'pot': self.result['total'] if self.result else sum(s.committed for s in self.order),
            'seats': seats, 'result': self.result, 'ledger': ledger, 'log': list(self.log),
            'hint': describe(best_from(self.game, me.cards, self.board)[0]) if mine else '',
            'legal': self.legal(me) if self.phase == 'betting' and self.turn == me.i else None,
        }


def check_blinds(sb, bb):
    if type(sb) is not int or type(bb) is not int or not 1 <= sb <= bb <= 1_000_000:
        raise GameError('Blinds must be whole numbers, with the big blind at least the small blind.')
