/* Runs as a worker: how often a hand wins against opponents holding random cards. It is only ever told
   the cards the player can see. Ties count as the share of the pot they win. */
'use strict';

const RANKS = '23456789TJQKA', SUITS = 'cdhs';
const TRIALS = 30000, MAX_MS = 700, SLICE_MS = 40;
const toInt = c => RANKS.indexOf(c[0]) * 4 + SUITS.indexOf(c[1]);

// The top card of the best straight in a set of ranks, or -1. Bit 0 is a two, bit 12 an ace.
function straight(mask) {
  for (let high = 12; high >= 4; high--) if ((mask >> (high - 4) & 31) === 31) return high;
  return (mask & 0x100F) === 0x100F ? 3 : -1;       // A-2-3-4-5
}

// The n highest ranks in a set, packed four bits each
function highest(mask, n) {
  let packed = 0;
  for (let r = 12; n && r >= 0; r--) if (mask >> r & 1) { packed = packed << 4 | r; n--; }
  return packed;
}

// One number for the best five of 5 to 7 cards. A higher number is a better hand, equal numbers tie.
const counts = new Uint8Array(13), suitMask = new Uint16Array(4), suitCount = new Uint8Array(4);
function score(cards) {
  counts.fill(0); suitMask.fill(0); suitCount.fill(0);
  let all = 0, flush = 0;
  for (const c of cards) {
    const r = c >> 2, s = c & 3;
    counts[r]++; suitCount[s]++;
    suitMask[s] |= 1 << r;
    all |= 1 << r;
    if (suitCount[s] === 5) flush = s + 1;
  }
  const suited = flush ? suitMask[flush - 1] : 0, run = flush ? straight(suited) : -1;
  if (run >= 0) return 8 << 20 | run;
  let four = -1, three = -1, pair = -1, second = -1;
  for (let r = 12; r >= 0; r--) {
    const n = counts[r];
    if (n === 4) { if (four < 0) four = r; }
    else if (n === 3 && three < 0) three = r;
    else if (n >= 2) { if (pair < 0) pair = r; else if (second < 0) second = r; }
  }
  if (four >= 0) return 7 << 20 | four << 4 | highest(all & ~(1 << four), 1);
  if (three >= 0 && pair >= 0) return 6 << 20 | three << 4 | pair;
  if (flush) return 5 << 20 | highest(suited, 5);
  const line = straight(all);
  if (line >= 0) return 4 << 20 | line;
  if (three >= 0) return 3 << 20 | three << 8 | highest(all & ~(1 << three), 2);
  if (second >= 0) return 2 << 20 | pair << 8 | second << 4 | highest(all & ~(1 << pair | 1 << second), 1);
  if (pair >= 0) return 1 << 20 | pair << 12 | highest(all & ~(1 << pair), 3);
  return highest(all, 5);
}

const seven = new Array(7), five = new Array(5);
function holdem(hole, board) {
  seven[0] = hole[0]; seven[1] = hole[1];
  for (let i = 0; i < 5; i++) seven[i + 2] = board[i];
  return score(seven);
}

// Omaha uses exactly two hole cards and three from the board.
function omaha(hole, board) {
  let best = 0;
  for (let a = 0; a < 3; a++) for (let b = a + 1; b < 4; b++) {
    five[0] = hole[a]; five[1] = hole[b];
    for (let i = 0; i < 3; i++) for (let j = i + 1; j < 4; j++) for (let k = j + 1; k < 5; k++) {
      five[2] = board[i]; five[3] = board[j]; five[4] = board[k];
      best = Math.max(best, score(five));
    }
  }
  return best;
}

// Returns a function that plays one random deal and gives the share of the pot won.
function dealer(game, holeText, boardText, rivals) {
  const hole = holeText.map(toInt), board = boardText.map(toInt), known = new Set([...hole, ...board]);
  const deck = [...Array(52).keys()].filter(c => !known.has(c));
  const best = game === 'omaha' ? omaha : holdem, size = hole.length, set = board.length;
  return () => {
    let dealt = 0;
    const draw = () => {
      const i = dealt + Math.floor(Math.random() * (deck.length - dealt)), c = deck[i];
      deck[i] = deck[dealt];
      deck[dealt++] = c;
      return c;
    };
    for (let i = set; i < 5; i++) board[i] = draw();
    const mine = best(hole, board), theirs = new Array(size);
    let ties = 1;
    for (let n = 0; n < rivals; n++) {
      for (let i = 0; i < size; i++) theirs[i] = draw();
      const other = best(theirs, board);
      if (other > mine) return 0;
      if (other === mine) ties++;
    }
    return 1 / ties;
  };
}

let job = 0;
onmessage = ({ data }) => {
  const mine = ++job, start = performance.now(), play = dealer(data.game, data.hole, data.board, data.rivals);
  let won = 0, trials = 0;
  const work = () => {
    if (mine !== job) return;                       // the table has moved on
    const until = performance.now() + SLICE_MS;
    while (trials < TRIALS && performance.now() < until) for (let i = 0; i < 100; i++, trials++) won += play();
    const done = trials >= TRIALS || performance.now() - start > MAX_MS;
    if (done) postMessage({ key:data.key, equity:won / trials });
    else setTimeout(work);
  };
  work();
};
