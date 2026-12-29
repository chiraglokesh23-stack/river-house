"""Works out how someone plays from their finished hands, for the "Your game" page.

A finished hand is the record engine.py keeps. Nothing here changes a table. replay() goes through
a record again and counts the same chances and choices as Room.track(), which test_analysis.py checks.
"""
import random
import re
from collections import Counter, defaultdict

from bots import best_rank
from engine import DECK, RANKS

BOARD = [0, 3, 4, 5]                          # board cards on each street
STREET = ['before the flop', 'on the flop', 'on the turn', 'on the river']
PLACES = ['Small blind', 'Big blind', 'Under the gun', 'Early', 'Middle', 'Cutoff', 'Button']
DEALS = 400                                   # random boards to estimate an all-in
POINTS = 160                                  # on the graph


# ---------- one hand ----------

def replay(hand):
    """The hand again, action by action: counts for every player, every decision, and who paid what."""
    order = [p['pid'] for p in hand['players']]
    sb, bb = (order[1], order[0]) if len(order) == 2 else (order[0], order[1])
    stack = {p['pid']: p['start'] for p in hand['players']}
    paid, bet, reached = dict.fromkeys(order, 0), dict.fromkeys(order, 0), dict.fromkeys(order, 0)
    count = {pid: Counter() for pid in order}
    folded, moves = set(), []
    street, current, least, raises, limpers = 0, 0, hand['bb'], 0, 0
    acted, checked, stealer, opener, aggressor, cbettor = {}, set(), None, None, None, None

    def put(pid, chips):
        stack[pid] -= chips
        bet[pid] += chips
        paid[pid] += chips

    def refund():
        """Chips nobody matched go back."""
        top = max(order, key=paid.get)
        extra = paid[top] - max(paid[pid] for pid in order if pid != top)
        if extra > 0 and top not in folded:
            paid[top] -= extra
            stack[top] += extra

    for when, pid, text in hand['acts']:
        amount = int(re.sub(r'\D', '', text) or 0)
        if text.startswith(('Small blind', 'Big blind')):
            put(pid, amount)
            current = hand['bb']
            continue
        if when != street:
            refund()
            street, current, least, raises = when, 0, hand['bb'], 0
            bet, acted, checked = dict.fromkeys(order, 0), {}, set()
        kind = text.split()[0].lower()
        if kind == 'all':
            kind = 'raise' if amount > current else 'call'
        elif kind == 'bet':
            kind = 'raise'
        c, owed, raising = count[pid], current - bet[pid], kind == 'raise'
        reopened = pid not in acted or current - acted[pid] >= least
        rivals = any(o != pid and o not in folded and stack[o] > 0 for o in order)
        can_raise = reopened and rivals and stack[pid] > owed

        def chance(key, took):
            c[key + '_n'] += 1
            c[key] += bool(took)

        if street == 0:
            if kind in ('call', 'raise'):
                c['vpip'] = 1
                if raises == 0 and pid != bb and 'limp_n' not in c:
                    chance('limp', kind == 'call')
            if raising:
                c['pfr'] = 1
            if raises == 0 and limpers == 0 and (pid in order[-2:] or pid == sb) and pid != bb:
                if can_raise:
                    chance('steal', raising)
                if raising:
                    stealer = pid
            elif raises == 1 and stealer and pid in (sb, bb):
                chance('fold_steal', kind == 'fold')
            if raises == 1 and can_raise:
                chance('threebet', raising)
            if raises == 2 and pid == opener:
                chance('fold_3bet', kind == 'fold')
            limpers += kind == 'call' and raises == 0
            if raising:
                opener, aggressor = opener or pid, pid
        else:
            c['aggr'] += raising
            c['calls'] += kind == 'call'
            if street == 1:
                if pid == aggressor and raises == 0 and pid not in acted:
                    chance('cbet', raising)
                    if raising:
                        cbettor = pid
                elif cbettor and pid != cbettor and raises == 1:
                    chance('fold_cbet', kind == 'fold')
            elif street == 2 and pid == cbettor and raises == 0 and pid not in acted:
                chance('cbet_turn', raising)
            if pid in checked and raises >= 1 and can_raise:
                chance('checkraise', raising)

        to_call = min(owed, stack[pid])
        cost = to_call if kind == 'call' else amount - bet[pid] if raising else 0
        moves.append({'pid': pid, 'street': street, 'kind': 'bet' if raising and raises == 0 and street else kind,
                      'pot': sum(paid.values()), 'to_call': to_call, 'cost': cost})
        put(pid, cost)
        if kind == 'fold':
            folded.add(pid)
        if raising:
            least = max(least, amount - current)
            current = amount
            raises += 1
        acted[pid] = current
        checked.discard(pid)
        if kind == 'check':
            checked.add(pid)
        reached[pid] = street
    refund()

    showdown = any(p['hand'] for p in hand['pots'])
    walk = not showdown and not hand['board'] and bb not in acted
    for p in hand['players']:
        c, pid = count[p['pid']], p['pid']
        won = p['net'] + paid[pid]
        c['hands'] = 1
        c['walks'] = int(walk and pid == bb and won > 0)
        c['saw_flop'] = int(len(hand['board']) >= 3 and (pid not in folded or reached[pid] > 0))
        c['won_flop'] = int(c['saw_flop'] and won > 0)
        c['showdowns'] = int(showdown and pid not in folded)
        c['won_showdown'] = int(c['showdowns'] and won > 0)
    last = max((m['street'] for m in moves), default=0)
    return {'count': count, 'moves': moves, 'paid': paid, 'folded': folded, 'showdown': showdown, 'reached': reached,
            'last': last, 'all_in': last if showdown and last < 3 else None}


def equities(game, hands, board, seed):
    """Each player's average share of the pot when these cards run out from this board."""
    rng, share = random.Random(seed), [0] * len(hands)
    rest = sorted(set(DECK) - set(board) - {c for h in hands for c in h})
    need = 5 - len(board)
    runs = [[c] for c in rest] if need == 1 else [rng.sample(rest, need) for _ in range(DEALS)]
    for run in runs:
        ranks = [best_rank(game, h, board + run) for h in hands]
        top = max(ranks)
        for k, r in enumerate(ranks):
            share[k] += (r == top) / ranks.count(top)
    return [s / len(runs) for s in share]


def expected(hand, pid, seen=None):
    """(net chips on average, chance to win the main pot) for an all-in with cards to come, or None."""
    seen = seen or replay(hand)
    if seen['all_in'] is None or pid in seen['folded']:
        return None
    live = [p for p in hand['players'] if p['pid'] not in seen['folded']]
    board, paid = hand['board'][:BOARD[seen['all_in']]], seen['paid']
    levels, before, total, chance = sorted({paid[p['pid']] for p in live}), 0, 0, None
    for level in levels:
        pot = sum(min(x, level) - min(x, before) for x in paid.values())
        if level == levels[-1]:
            pot += sum(max(0, x - level) for x in paid.values())
        inside = [p for p in live if paid[p['pid']] >= level]
        if paid[pid] >= level:
            share = equities(hand['game'], [p['cards'] for p in inside], board, f"{hand['no']}{level}")
            mine = share[[p['pid'] for p in inside].index(pid)]
            total += mine * pot
            chance = mine if chance is None else chance
        before = level
    return total - paid[pid], chance


def place(hand, pid):
    order = [p['pid'] for p in hand['players']]
    k, n = order.index(pid), len(order)
    if n == 2:
        return ('Big blind', 'Button')[k]
    if k < 2:
        return PLACES[k]
    if k == n - 1:
        return 'Button'
    if k == n - 2:
        return 'Cutoff'
    if k == 2:
        return 'Under the gun'
    return 'Early' if k - 2 < (n - 3) // 2 else 'Middle'


def shape(cards, game):
    """A name for starting cards: AKs, AKo, 77. For Omaha, the kind of hand."""
    ranks = sorted((RANKS.index(c[0]) for c in cards), reverse=True)
    if game == 'holdem':
        a, b = (RANKS[r] for r in ranks)
        return a + b + ('' if a == b else 's' if cards[0][1] == cards[1][1] else 'o')
    suits = sorted(Counter(c[1] for c in cards).values(), reverse=True)
    if ranks.count(12) == 2:
        return 'Pair of aces'
    if len(set(ranks)) == 4 and ranks[0] - ranks[3] <= 4:
        return 'Four in a row, or close'
    if max(Counter(ranks).values()) > 1:
        return 'Other pairs'
    return 'Two suits, two cards each' if suits[:2] == [2, 2] else 'One suited pair' if suits[0] > 1 else 'No help from suits'


# ---------- habits against the usual ranges ----------

# Common ranges for winning players, by number of players dealt in. They are rules of thumb, not laws.
VPIP = {2: (50, 80), 3: (35, 50), 4: (28, 40), 5: (24, 34), 6: (21, 30), 7: (19, 26), 8: (17, 24), 9: (15, 22)}
PFR = {2: (35, 65), 3: (24, 38), 4: (20, 31), 5: (18, 27), 6: (16, 24), 7: (14, 21), 8: (13, 19), 9: (12, 18)}


# Big blinds per 100 hands a winning hold'em player tends to make in each seat, one-on-one and at
# bigger tables. Rough figures: they depend a lot on who else is playing.
SEAT_RATES = {
    True: {'Big blind': (-30, 0), 'Button': (5, 35)},
    False: {'Small blind': (-30, -10), 'Big blind': (-45, -20), 'Under the gun': (0, 15), 'Early': (0, 15),
            'Middle': (5, 20), 'Cutoff': (10, 30), 'Button': (20, 45)},
}
SEAT_MARGIN = 25                              # a margin of error above this says too little to compare


def seat(name, nets, pairs, game):
    """What a player makes per 100 hands in one seat. pairs: how many of the hands were one-on-one."""
    n = len(nets)
    mean = sum(nets) / n
    spread = (sum((x - mean) ** 2 for x in nets) / (n - 1)) ** .5 if n > 1 else 0
    margin = 100 * 1.96 * spread / n ** .5 if n >= 30 else None
    mix = [(SEAT_RATES[pair].get(name), k) for pair, k in ((True, pairs), (False, n - pairs)) if k]
    typical = [round(sum(r[i] * k for r, k in mix) / n) for i in (0, 1)] if game == 'holdem' else None
    return {'rate': round(100 * mean, 1), 'margin': margin and round(margin, 1), 'typical': typical,
            'early': margin is None or margin > SEAT_MARGIN}


def usual(key, game, n):
    omaha, pair = game == 'omaha', n == 2
    if key in ('vpip', 'pfr'):
        low, high = (VPIP if key == 'vpip' else PFR)[n]
        return (low + 4, high + 8) if omaha and key == 'vpip' else (low - 3, high) if omaha else (low, high)
    return {
        'limp': (0, 45) if pair else (0, 30) if omaha else (0, 15),
        'threebet': ((8, 20) if pair else (4, 9)) if omaha else (10, 22) if pair else (6, 12),
        'fold_3bet': (20, 45) if omaha else (35, 55) if pair else (40, 60),
        'steal': (55, 85) if pair else (30, 50),
        'fold_steal': (20, 45) if pair else (45, 70),
        'cbet': (45, 65) if omaha else (50, 75),
        'fold_cbet': (35, 55),
        'cbet_turn': (40, 65),
        'checkraise': (6, 16),
        'wtsd': (28, 40) if pair else (24, 33),
        'wsd': (47, 58),
        'wwsf': (45, 56) if pair else (38, 52),
    }[key]


# key: name, group, what it means, made, chances, how much it matters,
# (headline, why it costs, what to do) when it is too low, and the same when it is too high.
HABITS = {
    'vpip': ('Hands played', 'Before the flop', 'You chose to put chips in (VPIP)', 'vpip', 'played', 3,
             ('You play too few hands', 'Blinds eat your chips while you wait, and others can fold when you finally bet.',
              'Add more hands when you act last: pairs, suited aces, and suited cards next to each other.'),
             ('You play too many hands', 'Weak starting cards make second-best hands, and those lose the big pots.',
              'Fold the weakest third of what you play now, starting with unsuited cards and early seats.')),
    'pfr': ('Raised first round', 'Before the flop', 'You raised before the flop (PFR)', 'pfr', 'played', 2.5,
            ('You raise too little before the flop', 'Calling lets others see a cheap flop, and you can only win by having the best hand.',
             'If a hand is good enough to play and nobody has raised, raise it to 2 or 3 big blinds.'),
            ('You raise too often before the flop', 'Good players will call or re-raise you with better cards.',
             'Drop the weakest raises from early seats and keep the ones on the button.')),
    'limp': ('Just called the blind', 'Before the flop', 'First chips in were a call, not a raise', 'limp', 'limp_n', 2,
             None,
             ('You often just call the big blind', 'It never wins the blinds outright, and it invites several players in against you.',
              'Raise or fold when nobody has raised yet.')),
    'threebet': ('Re-raised', 'Before the flop', 'You re-raised a raise (3-bet)', 'threebet', 'threebet_n', 1.5,
                 ('You rarely re-raise', 'Your best hands win small pots, and a re-raise from you gives them away.',
                  'Always re-raise your biggest pairs and ace-king. Add a few suited aces as bluffs.'),
                 ('You re-raise very often', 'Opponents can trap you by re-raising again with strong hands.',
                  'Keep the strong ones and cut the bluffs, above all against players who never fold.')),
    'fold_3bet': ('Folded to a re-raise', 'Before the flop', 'You raised, then folded to a re-raise', 'fold_3bet', 'fold_3bet_n', 1,
                  ('You call too many re-raises', 'You play big pots with hands that are often behind.',
                   'Fold more of your weaker raises when someone re-raises, above all when they act after you.'),
                  ('You fold too often to re-raises', 'Anyone can re-raise you with any two cards and take the pot.',
                   'Raise fewer weak hands, and call with pairs and suited high cards when you act last.')),
    'steal': ('Tried for the blinds', 'Before the flop', 'Everyone folded to you in a late seat and you raised', 'steal', 'steal_n', 1.5,
              ('You miss chances to win the blinds', 'In late seats there are few players left, so a raise often wins at once.',
               'When everyone folds to you on the button or next to it, raise any pair, any ace and most suited cards.'),
              ('You go for the blinds almost every time', 'People in the blinds will notice and re-raise you.',
               'Fold the very worst hands, such as nine-three unsuited.')),
    'fold_steal': ('Gave up the blind', 'Before the flop', 'You folded your blind to a late raise', 'fold_steal', 'fold_steal_n', 1,
                   ('You defend your blinds with too much', 'You then play the whole hand acting first with weak cards.',
                    'Fold unsuited hands with nothing going for them. Keep pairs, aces and connected suited cards.'),
                   ('You give up your blinds too easily', 'Late raises are often weak, and you already have chips in.',
                    'Call more in the big blind with any pair, any suited ace and most connected cards.')),
    'cbet': ('Bet the flop after raising', 'After the flop', 'You raised last before the flop, then bet it (C-bet)', 'cbet', 'cbet_n', 1.5,
             ('You raise, then give up on the flop', 'Most flops miss everyone, so the first bet often takes it.',
              'Bet about a third of the pot on dry flops such as king-seven-two, even when you missed.'),
             ('You bet nearly every flop', 'Watchful opponents will raise or call you with anything.',
              'Check when several people called, or when the flop is low and connected and you have nothing.')),
    'fold_cbet': ('Folded to a flop bet', 'After the flop', 'You folded to the raiser\'s flop bet', 'fold_cbet', 'fold_cbet_n', 1.5,
                  ('You call too many flop bets', 'You pay to see cards that rarely help.',
                   'Continue with a pair, a strong draw, or two high cards with some back-up. Fold the rest.'),
                  ('You fold too often to flop bets', 'Others can bet any flop and win from you without a hand.',
                   'Call one bet with any pair, a flush draw or a straight draw.')),
    'cbet_turn': ('Bet again on the turn', 'After the flop', 'You bet the flop, then the turn', 'cbet_turn', 'cbet_turn_n', 1,
                  ('You often stop after one bet', 'Opponents learn to call the flop and take the pot on the turn.',
                   'Bet again with your good hands, and when a high card or a draw helps your story.'),
                  ('You keep firing on the turn', 'People who called the flop usually have something.',
                   'Check the turn when you have little and the new card changes nothing.')),
    'checkraise': ('Check-raised', 'After the flop', 'You checked, someone bet and you raised', 'checkraise', 'checkraise_n', .7,
                   ('You almost never check and raise', 'When you check, others can bet safely.',
                    'Check-raise two pair or better sometimes, and a strong draw now and then.'),
                   ('You check-raise very often', 'It makes big pots with hands that may not deserve one.',
                    'Save it for strong hands and good draws. Just call with the middle ones.')),
    'wtsd': ('Went to showdown', 'Showdown', 'You saw the flop and stayed to the end', 'showdowns', 'saw_flop', 2,
             ('You fold before the end too often', 'You may be folding the best hand to bluffs.',
              'With a decent pair, call one more reasonable bet from players who bet a lot.'),
             ('You stay in too long', 'River bets are the biggest, and calling them with weak pairs is the costliest habit in poker.',
              'Before calling the river, name two worse hands they would bet. If you cannot, fold.')),
    'wsd': ('Won at showdown', 'Showdown', 'You won chips when cards were shown', 'won_showdown', 'showdowns', 1.5,
            ('You lose too many showdowns', 'You reach the end with hands that are not good enough.',
             'Be pickier before the flop and on the river. One pair is rarely good in a big pot.'),
            ('You only show down very strong hands', 'You win nearly always, so you are folding some winners.',
             'Call a few more rivers with medium pairs.')),
    'wwsf': ('Won after seeing the flop', 'Showdown', 'You won the pot by any means', 'won_flop', 'saw_flop', 1,
             ('You win too few pots after the flop', 'Most hands miss, so the player who bets wins more than their share.',
              'When everyone checks to you, bet more often.'), None),
}
# Habits that are one mistake seen from different sides. Only the worst of each set is worth pointing out.
TWINS = [{('limp', 'high'), ('pfr', 'low'), ('steal', 'low')}, {('wtsd', 'high'), ('wsd', 'low'), ('fold_cbet', 'low')}]
ENOUGH = 12                                   # chances before a habit is judged at all


def likely(made, n, z=1.28):
    """The range the true rate is probably in (Wilson, 80 percent)."""
    p, d = made / n, 1 + z * z / n
    middle, spread = (p + z * z / (2 * n)) / d, z * (p * (1 - p) / n + z * z / (4 * n * n)) ** .5 / d
    return 100 * (middle - spread), 100 * (middle + spread)


def habits(count, sizes, game):
    """Every habit with its value, the usual range for the table sizes played, and a verdict."""
    out, total = [], sum(sizes.values())
    for key, (name, group, meaning, made, all_, weight, low_text, high_text) in HABITS.items():
        n, got = count[all_], count[made]
        ranges = [(usual(key, game, size), hands) for size, hands in sizes.items()]
        low, high = (round(sum(r[k] * hands for r, hands in ranges) / total) if total else 0 for k in (0, 1))
        row = {'key': key, 'name': name, 'group': group, 'meaning': meaning, 'made': got, 'n': n,
               'low': low, 'high': high, 'verdict': 'early' if n < ENOUGH else 'ok', 'sure': False, 'weight': 0}
        if n >= ENOUGH:
            value, (least, most) = 100 * got / n, likely(got, n)
            text = low_text if value < low else high_text if value > high else None
            if value > high and not text:
                row['verdict'] = 'good'
            if text:
                row['verdict'], row['sure'] = 'low' if value < low else 'high', most < low or least > high
                off = low - value if value < low else value - high
                row['weight'] = round(weight * off / max(8, high - low) * (1 if row['sure'] else .4), 3)
                row['title'], row['why'], row['fix'] = text
        out.append(row)
    found = {row['key']: row for row in out}
    if found['wsd']['verdict'] == 'high' and found['wtsd']['verdict'] != 'low':
        found['wsd'].update(verdict='good', weight=0)       # winning a lot is only a worry for someone who folds a lot
    return out


def focus(checks):
    """The three habits most worth working on, the costliest first."""
    out, used = [], []
    for row in sorted(checks, key=lambda row: -row['weight']):
        twins = [k for k, group in enumerate(TWINS) if (row['key'], row['verdict']) in group]
        if row['weight'] >= .1 and not any(k in used for k in twins) and len(out) < 3:
            out.append(row['key'])
            used += twins
    return out


# ---------- everything together ----------

def tip(count, sizes, game):
    """One line on how to play against someone, from what they have done so far."""
    if count['played'] < 20:
        return ''
    odd = {h['key']: h['verdict'] for h in habits(count, sizes, game) if h['verdict'] in ('low', 'high')}
    if odd.get('fold_cbet') == 'high':
        return 'Folds to most flop bets. Bet the flop more often against them.'
    if odd.get('vpip') == 'high' and count['pfr'] < .4 * count['vpip']:
        return 'Calls with almost anything. Bet your good hands bigger and do not bluff.'
    if odd.get('vpip') == 'high' and count['aggr'] > 2.5 * max(1, count['calls']):
        return 'Bets and raises with weak hands. Call them down more with a decent pair.'
    if odd.get('vpip') == 'low':
        return 'Waits for strong cards. Raise their blinds, and fold when they raise.'
    if odd.get('wtsd') == 'high':
        return 'Hates folding. Bet for value and skip the bluffs.'
    if odd.get('fold_steal') == 'high':
        return 'Gives up the blinds easily. Raise when they are in them.'
    if odd.get('vpip') == 'high':
        return 'Plays too many hands. Wait for good ones and bet them.'
    return 'No clear weakness yet.'


def comment(hand, pid, seen, chance):
    """What decided this hand for the player, in one sentence."""
    mine = [m for m in seen['moves'] if m['pid'] == pid]
    net = next(p['net'] for p in hand['players'] if p['pid'] == pid)
    if chance is not None:
        return f"All in {STREET[seen['all_in']]} with a {100 * chance:.0f}% chance of winning."
    last = mine[-1] if mine else None
    if not last:
        return 'Everyone else folded.' if net > 0 else 'Lost the blind.'
    where = STREET[last['street']]
    if last['kind'] == 'fold':
        return f'Folded {where} after putting chips in.'
    if not seen['showdown']:
        return f'Won {where} without a showdown.'
    if last['kind'] == 'call' and last['street'] == 3:
        price = 100 * last['to_call'] / (last['pot'] + last['to_call'])
        return f"Called {last['to_call']:,} on the river. That needs to win {price:.0f}% of the time."
    if last['kind'] in ('bet', 'raise'):
        return f"{'Bet' if last['kind'] == 'bet' else 'Raised'} {where} and got called{'' if net > 0 else ' by a better hand'}."
    return 'Won at showdown.' if net > 0 else 'Lost at showdown.'


def hidden(hand, pid):
    """The hand as this player may see it."""
    return {**hand, 'players': [{**p, 'cards': p['cards'] if p.get('shown') or p['pid'] == pid else ['?'] * len(p['cards'])}
                                for p in hand['players']]}


def known_as(player):
    """Bots get a new id at each table, so they go by their style. People go by their account."""
    return 'bot:' + re.sub(r' \d+$', '', player['name']) if player.get('bot') else player['pid']


def analyse(rows, pid, game):
    """rows: [(id, table code, hand, stored luck-free net or None)], oldest first and all of one game.

    Returns the report and {id: net} for all-ins worked out just now, so they can be stored."""
    count, sizes, places, cards = Counter(), Counter(), defaultdict(Counter), defaultdict(Counter)
    streets, ends, bets, rivers = [Counter() for _ in range(4)], defaultdict(lambda: [0, 0]), [Counter() for _ in range(4)], Counter()
    others, tables, names, fresh = {}, {}, {}, {}
    seats, pairs = defaultdict(list), Counter()
    line, nets, facts, sums = [[0, 0, 0, 0]], [], [], [0, 0, 0, 0]
    chips, allins, price = 0, [0, 0, 0], 0
    for key, code, hand, stored in rows:
        seen, me = replay(hand), next(p for p in hand['players'] if p['pid'] == pid)
        bb, c, n = hand['bb'], seen['count'][pid], len(hand['players'])
        net, chance = me['net'] / bb, None
        fair = net
        if seen['all_in'] is not None and pid not in seen['folded']:
            if stored is None:
                worked = expected(hand, pid, seen)
                stored = fresh[key] = list(worked)
            fair, chance = stored[0] / bb, stored[1]
            allins = [allins[0] + 1, allins[1] + net, allins[2] + fair]
        count += c
        count['played'] += not c['walks']
        sizes[n] += 1
        chips += me['net']
        nets.append(net)
        for k, v in enumerate((net, fair, net if c['showdowns'] else 0, 0 if c['showdowns'] else net)):
            sums[k] += v
        line.append([round(v, 1) for v in sums])
        spot = place(hand, pid)
        seats[spot].append(net)
        pairs[spot] += n == 2
        for book in (places[spot], cards[shape(me['cards'], game)]):
            book.update({'hands': 1, 'vpip': c['vpip'], 'pfr': c['pfr']})
            book['net'] += net
        mine = [m for m in seen['moves'] if m['pid'] == pid]
        for m in mine:
            streets[m['street']][m['kind']] += 1
        if pid in seen['folded']:
            how = ('Folded before the flop', 'Folded on the flop', 'Folded on the turn', 'Folded on the river')[mine[-1]['street']]
        elif not seen['showdown']:
            how = 'Won without showing'
        else:
            how = 'Won at showdown' if me['net'] > 0 else 'Lost at showdown' if me['net'] < 0 else 'Split the pot'
        ends[how][0] += 1
        ends[how][1] += net
        # A bet "worked" when nobody continued after it.
        final = seen['moves'][-1] if seen['moves'] else None
        for m in mine:
            if m['street'] and m['kind'] in ('bet', 'raise'):
                after = seen['moves'][next(i for i, x in enumerate(seen['moves']) if x is m) + 1:]
                book = bets[m['street']]
                book['n'] += 1
                book['worked'] += not seen['showdown'] and all(x['kind'] == 'fold' for x in after) and final is not None
                book['need'] += m['cost'] / (m['cost'] + m['pot'])
                book['size'] += (m['cost'] - m['to_call']) / (m['pot'] + m['to_call'])
            if m['street'] == 3 and m['kind'] == 'call' and seen['showdown']:
                rivers['n'] += 1
                rivers['won'] += me['net'] > 0
                rivers['net'] += me['net'] / bb
                price += m['to_call'] / (m['pot'] + m['to_call'])
        t = tables.setdefault(code, {'code': code, 'hands': 0, 'net': 0, 'at': None})
        t['hands'] += 1
        t['net'] += net
        t['at'] = hand.get('at') or t['at']
        # What each opponent won from you, or lost to you: your result shared out by theirs.
        far = [p for p in hand['players'] if p['net'] * me['net'] < 0]
        pool = sum(p['net'] for p in far)
        for p in hand['players']:
            if p is me:
                continue
            o = others.setdefault(known_as(p), {'count': Counter(), 'sizes': Counter(), 'net': 0})
            names[known_as(p)] = re.sub(r' \d+$', '', p['name']) if p.get('bot') else p['name'], bool(p.get('bot'))
            o['count'] += seen['count'][p['pid']]
            o['count']['played'] += not seen['count'][p['pid']]['walks']
            o['sizes'][n] += 1
            if p in far:
                o['net'] += net * p['net'] / pool
        facts.append((net, key, code, hand, seen, chance))

    n = len(nets)
    mean = sum(nets) / n if n else 0
    spread = (sum((x - mean) ** 2 for x in nets) / (n - 1)) ** .5 if n > 1 else 0
    margin = 100 * 1.96 * spread / n ** .5 if n >= 30 else None
    step = max(1, -(-len(line) // POINTS))
    dots = sorted({*range(0, len(line), step), len(line) - 1})
    checks = habits(count, sizes, game)

    def summed(book):
        return {**{k: book[k] for k in ('hands', 'vpip', 'pfr')}, 'net': round(book['net'], 1)}

    ranked = sorted(facts, key=lambda f: f[0])
    pick = [f for f in ranked[:8] if f[0] <= -2] + [f for f in ranked[::-1][:4] if f[0] >= 2]
    report = {
        'game': game, 'hands': n, 'chips': chips, 'net': round(sum(nets), 1), 'rate': round(100 * mean, 1),
        'margin': margin and round(margin, 1), 'players': round(sum(k * v for k, v in sizes.items()) / n, 1) if n else 0,
        'luck': {'n': allins[0], 'won': round(allins[1], 1), 'fair': round(allins[2], 1)},
        'line': [[i, *line[i]] for i in dots],
        'habits': checks,
        'focus': focus(checks),
        'aggression': [count['aggr'], count['calls']],
        'places': [{'name': p, **summed(places[p]), **seat(p, seats[p], pairs[p], game)} for p in PLACES if p in places],
        'cards': {k: summed(v) for k, v in cards.items()},
        'streets': [dict(s) for s in streets],
        'ends': [{'name': k, 'hands': ends[k][0], 'net': round(ends[k][1], 1)} for k in (
            'Folded before the flop', 'Folded on the flop', 'Folded on the turn', 'Folded on the river',
            'Won without showing', 'Won at showdown', 'Split the pot', 'Lost at showdown') if k in ends],
        'bets': [{'n': b['n'], 'worked': b['worked'], 'need': round(100 * b['need'] / b['n']),
                  'size': round(100 * b['size'] / b['n'])} if b['n'] else None for b in bets[1:]],
        'rivers': {'n': rivers['n'], 'won': rivers['won'], 'net': round(rivers['net'], 1),
                   'price': round(100 * price / rivers['n'])} if rivers['n'] else None,
        'review': [{'id': key, 'code': code, 'net': round(net, 1), 'why': comment(hand, pid, seen, chance),
                    'hand': hidden(hand, pid)} for net, key, code, hand, seen, chance in pick],
        'others': sorted(({'name': names[k][0], 'bot': names[k][1], 'net': round(o['net'], 1), 'hands': o['count']['hands'],
                           **{f: o['count'][f] for f in ('played', 'vpip', 'pfr', 'showdowns', 'saw_flop')},
                           'tip': tip(o['count'], o['sizes'], game)} for k, o in others.items()), key=lambda o: -o['hands'])[:30],
        'tables': [{**t, 'net': round(t['net'], 1)} for t in reversed(tables.values())][:30],
    }
    return report, fresh
