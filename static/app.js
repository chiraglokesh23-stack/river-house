'use strict';

/* ---------- helpers (profile.js and history.js use h, api, $, num, card and pct) ---------- */

const $ = id => document.getElementById(id);
const num = n => Number(n).toLocaleString('en-US');
const sleep = ms => new Promise(done => setTimeout(done, ms));
const store = {
  get(key) { try { return localStorage.getItem(key); } catch { return null; } },
  set(key, v) { try { v === null ? localStorage.removeItem(key) : localStorage.setItem(key, v); } catch {} }
};

// Strings become text nodes, so player names can never turn into markup.
function h(tag, props, ...kids) {
  const el = document.createElement(tag);
  for (const [key, v] of Object.entries(props || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (key === 'class') el.className = v;
    else if (key === 'text') el.textContent = v;
    else if (key.startsWith('on')) el.addEventListener(key.slice(2), v);
    else el.setAttribute(key, v === true ? '' : v);
  }
  el.append(...kids.flat().filter(k => k !== null && k !== undefined && k !== false));
  return el;
}

// Runs a redraw of `box`, then puts keyboard focus back on the element with the same data-key.
function keepFocus(box, redraw) {
  const key = box.contains(document.activeElement) && document.activeElement.dataset.key;
  redraw();
  if (key && !box.contains(document.activeElement))
    box.querySelector(`[data-key="${CSS.escape(key)}"]`)?.focus({ preventScroll:true });
}
const refill = (box, ...nodes) => keepFocus(box, () => box.replaceChildren(...nodes));

let token = store.get('rh.token'), me = null, games = null;    // games: null when the server only deals hold'em
const GAMES = { holdem:"Hold'em", omaha:'Omaha' };
const BOT_NOTES = { solver:'the strongest', rock:'plays few hands', caller:'hates to fold', maniac:'raises a lot' };

async function whoAmI() {
  const r = await api('/api/me');
  me = { id:r.id, name:r.name };
  games = r.games || null;
}

async function api(path, body, signal) {
  let res;
  try {
    res = await fetch(path, {
      method: body ? 'POST' : 'GET',
      headers: { 'Content-Type': 'application/json', ...(token ? { 'X-Token': token } : {}) },
      body: body ? JSON.stringify(body) : undefined, signal
    });
  } catch (e) {
    throw e.name === 'AbortError' ? e : new Error("Can't reach River House. Check your connection and try again.");
  }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw Object.assign(new Error(data.error || 'Something went wrong. Try again.'), { status: res.status });
  return data;
}

let toastTimer;
function toast(text, ms = 4000) {
  $('toast').textContent = text;
  $('toast').hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => $('toast').hidden = true, ms);
}

const RANK = { T:'10' };
const RANK_NAME = { T:'Ten', J:'Jack', Q:'Queen', K:'King', A:'Ace' };
const SUIT = { s:'♠', h:'♥', d:'♦', c:'♣' };
const SUIT_NAME = { s:'spades', h:'hearts', d:'diamonds', c:'clubs' };

// The right half of each suit, on a 100 x 100 grid. The left half is its mirror image in a darker shade.
const SUIT_HALF = {
  s:'M50 2C55 13 97 40 97 62C97 76 87 84 76 84C64 84 55 78 50 70H49V2ZM50 78C53 83 58 87 63 91C66 94 64 97 61 97H49V78Z',
  h:'M50 24C55 13 63 8 73 8C87 8 97 19 97 34C97 56 72 74 50 95H49V24Z',
  d:'M50 3L95 50L50 97H49V3Z',
  c:'M50 3A22 22 0 0 1 68 38A23 23 0 1 1 50 72H49V3ZM50 79C53 84 58 87 63 91C66 94 64 97 61 97H49V79Z'
};
const suitArt = Object.fromEntries(Object.entries(SUIT_HALF).map(([s, d]) => {
  const make = (tag, props) => {
    const el = document.createElementNS('http://www.w3.org/2000/svg', tag);
    for (const [key, v] of Object.entries(props)) el.setAttribute(key, v);
    return el;
  };
  const svg = make('svg', { viewBox:'0 0 100 100', 'aria-hidden':'true' });
  svg.append(make('path', { d, class:'shade', transform:'matrix(-1 0 0 1 100 0)' }), make('path', { d, class:'lit' }));
  return [s, svg];
}));
function suitIcon(s, cls) {
  const svg = suitArt[s].cloneNode(true);
  svg.setAttribute('class', cls);
  return svg;
}

function card(c, extra = '') {
  if (c === '?') return h('div', { class:'card back', role:'img', 'aria-label':'Hidden card' });
  const [r, s] = c;
  return h('div', { class:`card ${s} ${extra}`, role:'img', 'aria-label':`${RANK_NAME[r] || r} of ${SUIT_NAME[s]}` },
    h('b', null, RANK[r] || r), suitIcon(s, 'pip'), suitIcon(s, 'art'));
}

/* ---------- lobby ---------- */

const codeInPath = () => (location.pathname.match(/^\/t\/([A-Za-z0-9]+)$/) || [])[1]?.toUpperCase();

function showLobby() {
  loopId++;
  poll?.abort();
  state = null;
  sleepAgain();
  document.title = 'River House';
  $('game').hidden = $('offline').hidden = true;
  openSheet(false);
  $('lobby').hidden = false;
  $('signin').hidden = !!me;
  $('rooms').hidden = !me;
  if (me) $('hello').textContent = me.name;
  const code = codeInPath(), last = store.get('rh.table');
  $('signin-title').textContent = code ? `Sign in to join ${code}` : 'Take a seat';
  $('games').hidden = !games;
  $('resume').hidden = !me || !last;
  $('resume').textContent = `Back to table ${last}`;
}

function signOut() {
  token = me = null;
  store.set('rh.token', null);
  store.set('rh.table', null);
  showLobby();
}

async function enter(code) {
  try {
    await api(`/api/rooms/${encodeURIComponent(code)}/join`, {});
  } catch (e) {
    history.replaceState(null, '', '/');
    if (e.status === 404 && store.get('rh.table') === code) store.set('rh.table', null);
    if (e.status === 401) signOut(); else showLobby();
    return toast(e.status === 404 ? `Table ${code} isn't open. Check the code, or ask for a new invite.` : e.message);
  }
  store.set('rh.table', code);
  if (codeInPath() !== code) history.pushState(null, '', '/t/' + code);
  $('lobby').hidden = true;
  $('game').hidden = false;
  follow(code);
}

function route() {
  const code = codeInPath();
  if (me && code) enter(code); else showLobby();
}

// Runs a form's request once at a time and shows any error.
function onSubmit(form, work) {
  form.addEventListener('submit', async e => {
    e.preventDefault();
    const button = form.querySelector('button:not([type=button])');
    if (button.disabled) return;
    button.disabled = true;
    try { await work(); } catch (err) { toast(err.message); }
    button.disabled = false;
  });
}

onSubmit($('signin'), async () => {
  const r = await api('/api/signin', { name: $('name').value.trim(), pin: $('pin').value });
  token = r.token;
  await whoAmI();
  store.set('rh.token', token);
  $('pin').value = '';
  toast(r.created ? `Profile made. Welcome, ${r.name}.` : `Welcome back, ${r.name}.`);
  route();
});
onSubmit($('join'), () => enter($('code').value.trim().toUpperCase()));

const hosting = $('create').elements;
const HOST_FIELDS = ['room-name', 'variant', 'sb', 'bb', 'buyin', 'limit'];
try {
  const saved = JSON.parse(store.get('rh.host')) || {};
  for (const id of HOST_FIELDS) if (saved[id]) hosting[id].value = saved[id];
} catch {}
function describeTable() {
  $('about-game').textContent = hosting.variant.value === 'omaha' ? 'Pot limit. Use two of four.' : 'No limit. Two cards.';
  const deep = hosting.buyin.value / hosting.bb.value;
  $('about-chips').textContent = deep > 0 && deep < Infinity ? `${num(+deep.toFixed(deep < 10 ? 1 : 0))} big blinds each` : '';
}
$('create').addEventListener('input', describeTable);
describeTable();
onSubmit($('create'), async () => {
  const n = id => Number(hosting[id].value);
  const r = await api('/api/rooms', { name: hosting['room-name'].value.trim(), sb: n('sb'), bb: n('bb'), buyin: n('buyin'), limit: n('limit'),
    ...(games && { game:hosting.variant.value }) });
  store.set('rh.host', JSON.stringify(Object.fromEntries(HOST_FIELDS.map(id => [id, hosting[id].value]))));
  await enter(r.code);
});
$('resume').onclick = () => enter(store.get('rh.table'));
$('signout').onclick = signOut;
$('my-stats').onclick = () => window.Analysis ? Analysis.open() : Profile.open(me.id);
$('fan')?.append(...['Th', 'Js', 'Qd', 'Kc', 'Ah'].map(c => card(c)));

/* ---------- following a table ---------- */

let state = null, loopId = 0, poll = null;
let deadline = null;            // when the player to act runs out of time
let nextAt = null, lap = null, lapKey = '';      // when the next hand starts, and the green line that shows it
let seenBoard, seenRuns, seenTurn, seenVote, reminded, cheered, centreKey, actionKey, chipsKey;
let seats, panel, shownLog, ahead, auto;

function freshTable() {
  seenBoard = seenRuns = 0;
  seenTurn = seenVote = reminded = cheered = shownLog = panel = ahead = auto = null;
  centreKey = actionKey = chipsKey = '';
  seats = new Map();
  $('log').replaceChildren();
  $('seats').replaceChildren();
  markUnread(false);
}

async function follow(code) {
  const run = ++loopId;
  let version = -1, fails = 0;
  poll?.abort();
  freshTable();
  while (run === loopId) {
    const request = poll = new AbortController();
    const giveUp = setTimeout(() => request.abort(), 30000);    // the server answers within 20 seconds
    try {
      const s = await api(`/api/rooms/${code}/state?v=${version}`, null, request.signal);
      if (run !== loopId) return;
      fails = 0;
      $('offline').hidden = true;
      if (!s.same) {
        version = s.version;
        render(s);
      }
    } catch (e) {
      if (run !== loopId) return;
      if (e.name === 'AbortError') continue;
      if (e.status === 401) return signOut();
      if (e.status === 403 || e.status === 404) {
        if (e.status === 404) store.set('rh.table', null);
        history.replaceState(null, '', '/');
        showLobby();
        return toast(e.status === 403 ? 'You are no longer at that table.' : 'That table has closed.');
      }
      if (!e.status) console.warn(e);
      $('offline').hidden = false;
      await sleep(Math.min(5000, 400 * 2 ** fails++));
    } finally {
      clearTimeout(giveUp);
    }
  }
}

async function send(type, extra) {
  try {
    await api(`/api/rooms/${state.code}/do`, { type, ...extra });
    return true;
  } catch (e) {
    toast(e.message);
    return false;
  }
}

/* ---------- drawing the table ---------- */

const pct = (made, chances) => chances ? Math.round(100 * made / chances) : '–';
const mine = s => s.seats.find(x => x.i === s.me);
const nameAt = (s, i) => s.seats.find(x => x.i === i)?.name ?? 'A player';

function render(s) {
  state = s;
  deadline = s.left === null || s.paused ? null : performance.now() + s.left * 1000;
  nextAt = s.next ? performance.now() + s.next.left * 1000 : null;
  const planned = playAhead(s);
  $('title').replaceChildren(h('b', { text:s.name }), h('span', { text:`${GAMES[s.game] || "Hold'em"} · ${num(s.sb)}/${num(s.bb)}` }),
    h('code', { title:'Table code', text:s.code }));
  $('pause').hidden = s.paused === undefined || s.host !== me.id || !(s.running || s.paused);
  name($('pause'), s.paused ? 'Resume' : 'Pause');
  $('pause').classList.toggle('main', !!s.paused);
  $('game').classList.toggle('is-paused', !!s.paused);
  drawCentre(s);
  drawLap(s);
  drawSeats(s);
  drawActions(s);
  drawOdds(s);
  drawLog(s);
  drawChips(s);
  drawOptions(s);
  if ($('tab-hands')) $('tab-hands').hidden = s.past === undefined;    // older servers keep no history
  window.PastHands?.update(s);
  celebrate(s);
  tick();
  stayAwake();

  const turnKey = s.turn === s.me ? s.seq : null;
  if (turnKey !== null && turnKey !== seenTurn && !planned && !s.paused) {
    play([523, 784]);
    buzz(80);
  }
  const voteKey = s.vote && !s.paused && s.vote.chosen[s.me] === null ? s.hand_no : null;
  if (voteKey !== null && voteKey !== seenVote) {
    play([523, 784]);
    buzz(80);
  }
  seenVote = voteKey;
  seenTurn = s.paused ? null : turnKey;       // chime again when play resumes on my turn
  document.title = turnKey !== null && !planned ? 'Your turn · River House' : `${s.name} · River House`;
}

const PAUSED = 'Paused by the host';

// The line round the table that fills up, clockwise from the top, until the next hand is dealt.
function drawLap(s) {
  const key = s.next ? [s.code, s.hand_no, !!s.paused].join() : '';
  if (key === lapKey) return;
  lapKey = key;
  lap?.cancel();
  lap = null;
  $('lap').classList.toggle('on', !!key);
  if (!key) return;
  const line = $('lap').firstElementChild, { width } = line.getBBox();
  // The outline of a rounded box begins where its top left corner ends, so move the start to the middle.
  const start = (50 - parseFloat(getComputedStyle(line).rx)) * width / line.getTotalLength();
  line.style.strokeDashoffset = -start;
  lap = line.animate([{ strokeDasharray:'0 100' }, { strokeDasharray:'100 0' }], { duration:s.next.limit * 1000, fill:'both' });
  lap.currentTime = (s.next.limit - s.next.left) * 1000;
  if (s.paused) lap.pause();
}

function drawCentre(s) {
  const key = JSON.stringify([s.phase, s.paused, s.resuming, s.hand_no, s.pot, s.board, s.boards, s.won, s.result, s.running, s.seats.length < 2]);
  if (key === centreKey) return;
  centreKey = key;
  if (s.phase === 'waiting') {
    seenBoard = 0;
    const text = s.paused ? PAUSED : s.resuming ? 'Waiting for players to come back' : s.running ? 'Waiting for another player' : s.seats.length < 2 ? s.bots && s.host === me.id ? 'Invite a friend or add a bot' : 'Invite a friend to start' : 'Ready to deal';
    return $('centre').replaceChildren(h('div', { class:s.paused ? 'halt' : 'idle', text }));
  }
  const winners = s.seats.filter(x => x.won && x.best.length);
  const best = new Set(s.phase === 'done' ? winners.flatMap(x => x.best) : []);
  const runs = s.boards?.length ? s.boards : null, wins = (s.result ? s.result.runs : s.won) || [];     // the board dealt more than once
  const dealt = runs ? (runs.length - 1) * 5 + s.board.length : s.board.length;
  if (dealt < seenBoard) seenBoard = 0;
  const draw = (c, i, hit) => card(c, (i >= seenBoard ? 'new ' : '') + (hit ? 'hit' : ''));
  const cards = !runs ? s.board.map((c, i) => draw(c, i, best.has(c)))
    : [0, 1, 2, 3, 4].map(i => i < s.shared ? draw(runs[0][i], i, wins.some(w => w.cards.includes(runs[0][i])))
      : h('div', { class:s.runs > 2 ? 'stack fan' : 'stack' }, Array.from({ length:s.runs }, (_, k) => {
        const c = runs[k]?.[i];
        return c ? draw(c, k * 5 + i, wins[k]?.cards.includes(c)) : h('div', { class:'card blank' });
      })));
  seenBoard = dealt;
  // Every run has its line from the start, so nothing moves when one is won
  const lines = runs && (s.won || s.result) ? Array.from({ length:s.runs }, (_, k) => wins[k] ? runLine(s, wins[k].wins, k, k >= seenRuns)
    : h('div', { class:'later', text:`Run ${k + 1}: ${k < runs.length ? 'dealing' : 'to come'}` })) : !s.result ? [] : s.result.pots.map((p, i) => {
    const who = p.winners.map(w => nameAt(s, w)).join(' and ');
    const pot = s.result.pots.length === 1 ? '' : i ? `Side pot ${i}: ` : 'Main pot: ';
    return h('div', null, pot, h('b', { text:who }), p.winners.length > 1 ? ' split ' : ' wins ', h('b', { class:'sum', text:amt(p.amount) }),
      p.hand && h('span', { class:'with', text:` with ${p.hand.toLowerCase()}` }));
  });
  seenRuns = wins.length;
  // One line above the board, whatever is going on, so the middle never outgrows the space between the seats
  $('centre').replaceChildren(
    h('div', { class:'line' },
      lines.length ? h('div', { class:runs ? 'result many' : 'result' }, lines)
        : h('div', { class:'pot' }, 'Pot', h('b', { text:amt(s.pot) }), runs && `Run ${runs.length} of ${s.runs}`),
      s.paused && h('div', { class:'halt', text:'Paused' })),
    h('div', { class:runs ? 'board runs' : 'board' }, cards));
}

// Who won one of several runs. With side pots there can be winners with different hands.
function runLine(s, wins, k, fresh) {
  const sum = n => h('b', { class:'sum', text:amt(n) }), who = i => h('b', { text:nameAt(s, i) });
  if (wins.some(w => w[2] !== wins[0][2]))
    return h('div', { class:fresh && 'fresh' }, `Run ${k + 1}: `, wins.flatMap(([i, chips], n) => [n ? ', ' : '', who(i), ' wins ', sum(chips)]));
  return h('div', { class:fresh && 'fresh' }, `Run ${k + 1}: `, wins.flatMap(([i], n) => [n ? ' and ' : '', who(i)]), wins.length > 1 ? ' split ' : ' wins ',
    sum(wins.reduce((all, w) => all + w[1], 0)), h('span', { class:'with', text:` with ${wins[0][2].toLowerCase()}` }));
}

// Left-hand seats as [x, y] percentages, going clockwise from me. The right side mirrors them, and an even
// number of players adds one seat at the top. A phone keeps the middle free, so the board has the same place at
// every table: the others sit in pairs above it and beside my cards.
const SLOTS = {
  wide:   { 7:[[27,80],[9,50],[30,17]], 8:[[27,80],[9,50],[25,19]], 9:[[27,80],[9,60],[11,29],[34,17]] },
  narrow: { 2:[], 3:[[20,20]], 4:[[13,31]], 5:[[12.5,79],[22,18]], 6:[[12.5,79],[13,33]], 7:[[12.5,79],[12.5,37],[32,13]],
    8:[[12.5,79],[12.5,36],[16,14]], 9:[[12.5,79],[12.5,37],[12.5,15],[37.5,12]] }
};

function place(k, n, narrow) {
  const left = SLOTS[narrow ? 'narrow' : 'wide'][n];
  if (k === 0) return [50, 99];       // my seat stands on the bottom edge, with room for big cards
  if (!left) {
    const angle = Math.PI / 2 + k * 2 * Math.PI / n;
    return [50 + Math.cos(angle) * 41, 49.5 + Math.sin(angle) * 33];
  }
  if (k <= left.length) return left[k - 1];
  if (n - k > left.length) return [50, narrow ? 13 : 17];
  const [x, y] = left[n - k - 1];
  return [100 - x, y];
}

function drawSeats(s) {
  const at = s.seats.findIndex(x => x.i === s.me);
  const gone = p => p.leaving && p.i !== s.me && (p.folded || !p.in_hand);      // the server keeps the seat until the hand ends
  const around = [...s.seats.slice(at), ...s.seats.slice(0, at)].filter(p => !gone(p));    // me at the bottom, then clockwise
  const narrow = $('stage').clientWidth < 620;
  $('stage').dataset.seats = around.length;
  const next = new Map();
  const nodes = around.map((p, k) => {
    const turn = s.turn === p.i;
    // A seat nobody changed keeps its element, so taps and focus on it are never lost.
    const key = JSON.stringify([p, turn && [s.seq, s.paused], s.button === p.i, s.phase === 'waiting' || s.phase === 'done', p.i === s.me && [s.hint, s.board], inBB, narrow, k, around.length]);
    const old = seats.get(p.pid);
    const node = old?.key === key ? old.node : drawSeat(s, p, turn, narrow, place(k, around.length, narrow));
    next.set(p.pid, { key, node });
    return node;
  });
  seats = next;
  const box = $('seats'), now = [...box.children];
  keepFocus(box, () => {
    if (now.length === nodes.length && nodes.every((n, i) => n === now[i] || !box.contains(n)))
      nodes.forEach((n, i) => n === now[i] || now[i].replaceWith(n));
    else box.replaceChildren(...nodes);
  });
}

// Long amounts are shortened on small seats: 12,500 becomes 12.5k
const short = n => n >= 1e6 ? +(n / 1e6).toFixed(1) + 'M' : n >= 1e4 ? +(n / 1e3).toFixed(1) + 'k' : num(n);
let inBB = store.get('rh.units') === 'bb';
// An amount on the table, in chips or in big blinds
const amt = (n, narrow) => inBB && state ? +(n / state.bb).toFixed(1) + ' BB' : narrow ? short(n) : num(n);
const highFirst = cards => [...cards].sort((a, b) => '23456789TJQKA'.indexOf(b[0]) - '23456789TJQKA'.indexOf(a[0]));

// What one more card could make of my hand on the flop or turn, such as "Flush draw + gutshot".
// Only draws that need my own cards count: a straight the board makes alone belongs to everyone.
function draws(game, hole, board, made) {
  if (board.length < 3 || board.length > 4 || /flush|^full|^four/i.test(made)) return '';
  const order = '23456789TJQKA', omaha = game === 'omaha', of = (cards, suit) => cards.filter(c => c[1] === suit).length;
  const flush = [...'cdhs'].some(x => omaha ? of(hole, x) >= 2 && of(board, x) === 2 : of(hole, x) && of(hole, x) + of(board, x) === 4);

  const bits = cards => cards.reduce((m, c) => m | 1 << order.indexOf(c[0]), 0);
  const top = mask => {                       // the top card of the best straight, or -1
    for (let high = 12; high >= 4; high--) if ((mask >> (high - 4) & 31) === 31) return high;
    return (mask & 0x100F) === 0x100F ? 3 : -1;
  };
  const best = cards => {
    if (!omaha) return top(bits([...hole, ...cards]));
    let high = -1;                            // exactly two of mine and three from the board
    for (let a = 0; a < 3; a++) for (let b = a + 1; b < 4; b++)
      for (let i = 0; i < cards.length; i++) for (let j = i + 1; j < cards.length; j++) for (let k = j + 1; k < cards.length; k++)
        high = Math.max(high, top(bits([hole[a], hole[b], cards[i], cards[j], cards[k]])));
    return high;
  };
  const seen = [...hole, ...board], outs = [];
  if (best(board) < 0) for (let r = 0; r < 13; r++) {
    const next = [...board, order[r] + '?'];
    if (seen.filter(c => c[0] === order[r]).length < 4 && best(next) > (omaha ? -1 : top(bits(next)))) outs.push(r);
  }
  const [low, high] = outs, ends = high - low === 5 || low === 4 && high === 12;     // 2-3-4-5 takes an ace or a six
  const line = !outs.length ? '' : outs.length === 1 ? 'gutshot' : outs.length > 2 ? 'wrap' : ends ? 'open-ended' : 'straight draw';
  if (flush) return 'Flush draw' + (line && ' + ' + line);
  return { gutshot:'Gutshot straight draw', wrap:'Wrap straight draw', 'open-ended':'Open-ended straight draw', 'straight draw':'Straight draw' }[line] || '';
}

function drawSeat(s, p, turn, narrow, [x, y]) {
  const isMe = p.i === s.me, [hands, walks, vpip, pfr] = p.hud;
  const status = !p.online ? 'Offline' : p.leaving ? 'Last hand' : p.extra ? `+${num(p.extra)} next hand`
    : p.topup ? 'Buying chips' : p.sitout ? 'Sitting out' : p.stack === 0 && !p.in_hand ? 'Out of chips' : '';
  const done = s.phase === 'done', four = p.cards.length === 4, made = done && p.hand;
  const hand = made ? (narrow && !isMe ? made.split(',')[0].replace(/ runs$| to the .*/, '').replace(/^.*-high (\w)/, (_, c) => c.toUpperCase()) : made) : isMe && p.in_hand && !p.folded && s.hint;
  const draw = isMe && !done && hand ? draws(s.game, p.cards, s.board, hand) : '';
  const seat = h('div', { class:`seat${isMe ? ' me' : ''}${four ? ' four' : ''}${four && p.shown ? ' open' : ''}${p.shown ? ' shown' : ''}${turn ? ' turn' : ''}${p.won ? ' win' : ''}${p.folded || (!p.in_hand && s.phase !== 'waiting') ? ' out' : ''}` },
    h('div', { class:'does' },
      s.button === p.i && s.phase !== 'waiting' && h('i', { class:'d', title:'Dealer button', text:'D' }),
      p.won ? h('i', { class:'won', text:`+${amt(p.won, narrow)}` }) : p.last && !done && lastMove(p, narrow)),
    h('div', { class:p.cards.length === 4 ? 'hole four' : 'hole' }, p.folded && !isMe && !p.shown ? []
      : highFirst(p.cards).map(c => card(c, done && p.won && four && p.best.includes(c) ? 'used' : ''))),
    h('button', { type:'button', class:'plate', 'data-key':p.pid, 'aria-label':`${p.name}, ${num(p.stack)} chips. Open stats`, onclick:() => Profile.open(p.pid, s.code, state.game) },
      h('b', { title:p.bot ? 'Computer player' : null }, p.bot && h('i', { class:'bot', role:'img', 'aria-label':'Bot' }), p.name),
      h('span', { class:'stack', text:amt(p.stack) }),
      h('small', { class:hand ? 'hand' : status ? '' : 'hud', title:hand || 'VPIP / PFR over all hands', text: hand || status || (!hands ? 'New player'
        : narrow ? `${pct(vpip, hands - walks)} / ${pct(pfr, hands - walks)}` : `VPIP ${pct(vpip, hands - walks)} · PFR ${pct(pfr, hands - walks)}`) }),
      draw && h('small', { class:'hand draw', text:draw }),
      turn && timer(s),
      turn && h('span', { class:'secs', 'aria-hidden':'true', hidden:true })));
  seat.style.left = x + '%';
  seat.style.top = narrow && !isMe ? `max(${y}%, 72px)` : y + '%';      // a short phone must not cut off the top seats
  return seat;
}

function lastMove(p, narrow) {
  const kind = /blind/.test(p.last) ? 'blind' : p.last === 'All in' ? 'allin' : p.last.split(' ')[0].toLowerCase();
  const amount = (kind === 'blind' || kind === 'allin') && p.bet ? ' ' + num(p.bet) : '', text = p.last + amount;
  return h('i', { class:`act act-${kind}`, text:(narrow ? text.replace(/^(Small|Big) blind/, m => m[0] + 'B') : text)
    .replace(/[\d,]+/, n => amt(Number(n.replace(/,/g, '')), narrow)) });
}

function timer(s) {
  const bar = h('span', { class:'timer' });
  bar.style.animationDuration = s.limit + 's';
  bar.style.animationDelay = Math.min(0, s.left - s.limit) + 's';
  if (s.paused) bar.style.animationPlayState = 'paused';
  return bar;
}

// Shows the last ten seconds as a number, and nudges me once when my own time is running low.
function tick() {
  const count = nextAt !== null && document.querySelector('#actions .count');
  if (count && !state.paused) count.textContent = Math.max(1, Math.ceil((nextAt - performance.now()) / 1000));
  if (!state || state.left === null) return;
  const left = Math.max(0, Math.ceil(state.paused ? state.left : (deadline - performance.now()) / 1000));
  const box = document.querySelector('.seat.turn .secs');
  if (box) {
    box.hidden = left > 10;
    box.textContent = left;
  }
  if (state.turn === state.me && !state.paused && auto !== state.seq && reminded !== state.seq && left <= Math.min(10, state.limit / 3)) {
    reminded = state.seq;
    play([392], .06);
    buzz([60, 80, 60]);
  }
}
setInterval(tick, 250);

function celebrate(s) {
  if (s.phase !== 'done' || cheered === s.hand_no) return;
  cheered = s.hand_no;
  if (!$('confetti') || document.hidden || matchMedia('(prefers-reduced-motion: reduce)').matches) return;
  const colours = ['#F5C451', '#FFE3A1', '#6FE57B', '#F1F5F2'];
  for (const p of s.seats.filter(x => x.won)) {
    const from = seats.get(p.pid).node.style;
    for (let n = 0; n < 20; n++) {
      const bit = h('i', { text:'$+*#1'[n % 5] }), angle = Math.random() * 2 * Math.PI, far = 40 + Math.random() * 90;
      Object.assign(bit.style, { left:from.left, top:from.top, color:colours[n % colours.length] });
      $('confetti').append(bit);
      const x = Math.cos(angle) * far, y = Math.sin(angle) * far - 40;
      bit.animate([
        { transform:'translate(-50%,-50%)', opacity:1 },
        { transform:`translate(${x}px,${y}px) rotate(200deg)`, opacity:1, offset:.45 },
        { transform:`translate(${x * 1.2}px,${y + 120}px) rotate(520deg)`, opacity:0 }
      ], { duration:1100 + Math.random() * 500, easing:'ease-out' }).onfinish = () => bit.remove();
    }
  }
}

/* ---------- choosing before my turn ---------- */

// What I would have to call right now. Before the flop the price is a big blind even if the blind was short.
function owed(s) {
  const p = mine(s), price = Math.max(s.street === 0 ? s.bb : 0, ...s.seats.map(x => x.bet));
  return Math.min(price - p.bet, p.stack);
}

// Only offered while a decision of mine is still to come in this round.
function canPlan(s) {
  const p = mine(s), acted = p.last && !/blind/.test(p.last);
  return s.phase === 'betting' && s.turn !== s.me && p.in_hand && !p.folded && p.stack > 0 && (!acted || owed(s) > 0);
}

// Drops a plan that no longer fits, and plays it when my turn comes. Returns true if it was played.
// "Check or fold" outlasts a bet, since folding to one is its point. The others need the price I agreed to.
function playAhead(s) {
  const plan = ahead;
  if (!plan) return false;
  if (s.phase !== 'betting' || plan.hand !== s.hand_no || plan.street !== s.street) { ahead = null; return false; }
  const price = s.legal ? s.legal.to_call : owed(s);
  if (plan.kind !== 'out' && plan.price !== price) { ahead = null; return false; }
  if (!s.legal || s.paused) return false;
  ahead = null;
  auto = s.seq;
  const kind = plan.kind === 'out' ? (price ? 'fold' : 'check') : plan.kind;
  send('act', { kind, seq:s.seq }).then(ok => {
    if (ok || auto !== s.seq) return;
    auto = null;                      // it did not go through, so hand the controls back
    if (state) drawActions(state);
  });
  return true;
}

// Lights the chosen button in place, so it can fade instead of being swapped for a new one.
function markPlan() {
  for (const b of $('actions').querySelectorAll('[data-key^="plan-"]'))
    b.setAttribute('aria-pressed', b.dataset.key === 'plan-' + ahead?.kind);
}

function planButtons(s) {
  const price = owed(s), all = price === mine(s).stack;
  const choice = (kind, label) => h('button', {
    type:'button', 'data-key':'plan-' + kind, 'aria-pressed':String(ahead?.kind === kind),
    onclick() {
      ahead = ahead?.kind === kind ? null : { kind, price, hand:s.hand_no, street:s.street };
      markPlan();
    }
  }, label);
  return h('div', { class:'ahead', role:'group', 'aria-label':'Choose before your turn' },
    choice('out', price ? 'Fold' : 'Check or fold'),
    price ? choice('call', `Call ${all ? 'all in ' : ''}${amt(price)}`) : choice('check', 'Check'));
}

/* ---------- equity and pot odds ---------- */

let oddsOn = store.get('rh.odds') !== 'off', oddsWorker = null, oddsKey = '', equity = null;

// Works out my equity in the background, once for each new set of cards or opponents.
function askEquity(s, hole, rivals) {
  const key = JSON.stringify([s.game, s.hand_no, hole, s.board, rivals]);
  if (key === oddsKey) return;
  oddsKey = key;
  equity = null;
  if (!oddsWorker) {
    oddsWorker = new Worker('/odds.js');
    oddsWorker.onmessage = ({ data }) => {
      if (data.key !== oddsKey) return;
      equity = data.equity;
      if (state) drawOdds(state);
    };
  }
  oddsWorker.postMessage({ key, game:s.game, hole, board:s.board, rivals });
}

// What a call costs and what it can win. A short stack can only win its own amount from each player.
function potOdds(s) {
  const p = mine(s), price = s.legal ? s.legal.to_call : owed(s);
  if (price <= 0) return null;
  const most = p.committed + price;
  const pot = s.seats.reduce((sum, x) => sum + Math.min(x.committed, most), 0);
  return { price, pot, need:price / (pot + price) };
}

const percent = x => x > 0 && x < .01 ? '<1%' : x < 1 && x > .99 ? '>99%' : Math.round(x * 100) + '%';

function drawOdds(s) {
  const box = $('odds'), p = mine(s);
  box.hidden = !oddsOn;
  if (!oddsOn) return;
  const rivals = s.seats.filter(x => x !== p && x.in_hand && !x.folded).length;
  if (!p.in_hand || p.folded || !rivals || (s.phase !== 'betting' && s.phase !== 'runout'))
    return box.replaceChildren();
  askEquity(s, p.cards, rivals);
  const odds = s.phase === 'betting' && p.stack > 0 ? potOdds(s) : null, known = equity !== null;
  const good = odds && known && equity >= odds.need;
  const item = (name, value, tone, title) => h('span', { title }, name + ' ', h('b', { class:tone, text:value }));
  box.replaceChildren(
    item('Equity', known ? percent(equity) : '…', odds && known ? good ? 'up' : 'down' : '',
      `Your average share of the pot against ${rivals} random ${rivals === 1 ? 'hand' : 'hands'}`),
    ...(odds ? [
      item('Pot odds', percent(odds.need), '', `Call ${amt(odds.price)} to win ${amt(odds.pot)}. Calling breaks even when your equity is ${percent(odds.need)}`),
      known && h('b', { class:good ? 'up' : 'down', text:good ? 'Good price' : 'Bad price' })
    ].filter(Boolean) : [h('span', { class:'quiet', text:p.stack ? 'Nothing to call' : 'All in' })]));
}

/* ---------- my decisions ---------- */

function drawActions(s) {
  const p = mine(s), rules = auto === s.seq ? null : s.legal, plan = canPlan(s);
  // Leave the controls alone while nothing about the decision has changed.
  const turnKey = JSON.stringify([s.hand_no, s.seq]);
  const keep = s.paused && s.turn === s.me && actionKey === turnKey;      // paused in the middle of my decision
  const key = rules || keep ? turnKey : JSON.stringify([s.phase, s.paused, s.resuming, s.seq, s.turn, auto, s.hint, p.stack, p.sitout, p.topup, p.extra,
    p.shown, p.in_hand, !!s.next, s.running, s.host, s.seats.length, s.vote?.chosen, s.boards?.length, s.won?.length, inBB, plan && owed(s)]);
  const box = $('actions');
  if (key !== actionKey) {
    actionKey = key;
    if (rules) box.replaceChildren(...decision(s, rules)); else drawWaiting(s, p, plan, box);
    box.dataset.paused = '';
  }
  markPlan();
  if (key === turnKey) freeze(box, !!s.paused);
}

// Fold stays greyed out when checking is free, whatever else is switched back on.
const lock = (box, on) => box.querySelectorAll('button,input[type=range]').forEach(b => b.disabled = on || b.classList.contains('free'));

// Stops the betting controls during a pause without touching what was typed.
function freeze(box, on) {
  if (box.dataset.paused === (on ? 'yes' : '')) return;
  box.dataset.paused = on ? 'yes' : '';
  lock(box, on);
  box.querySelectorAll('input[type=number]').forEach(b => b.readOnly = on);
  box.querySelector('.paused')?.remove();
  if (on) box.prepend(h('div', { class:'paused' }, h('p', { text:stopped(state) })));
}

function stopped(s) {
  if (s.turn === null) return s.host === me.id ? 'Paused. Press play at the top to carry on' : 'Paused until the host carries on';
  const who = s.turn === s.me ? 'You are' : `${nameAt(s, s.turn)} is`;
  return `Timers are stopped. ${who} next, ${Math.ceil(s.left)} seconds left`;
}

const TIMES = { 1:'once', 2:'twice', 3:'three times' };

// Two players all in against each other say how often to deal the rest of the board. The lower number counts.
function drawVote(s, box) {
  const shownAt = performance.now(), { chosen, limit, left } = s.vote, my = chosen[s.me];
  const names = s.seats.filter(x => x.i !== s.me && chosen[x.i] === null).map(x => x.name).join(' and ');
  const bar = timer({ limit, left });
  if (my !== null) return box.replaceChildren(h('div', { class:'vote' }, h('p', { text:my === undefined
    ? `All in. ${names} can choose to run it more than once` : `You chose ${TIMES[my]}. Waiting for ${names}` }), bar));
  const buttons = Object.entries(TIMES).map(([n, text]) => h('button', { 'data-key':`runs${n}`, onclick:async () => {
    if (performance.now() - shownAt < 250) return;      // a tap meant for the button that was here before
    buttons.forEach(b => b.disabled = true);
    if (!await send('runs', { times:Number(n), seq:s.seq })) buttons.forEach(b => b.disabled = false);
  } }, text[0].toUpperCase() + text.slice(1)));
  const others = s.seats.filter(x => x.i !== s.me && chosen[x.i]).map(x => `${x.name} says ${TIMES[chosen[x.i]]}. `).join('');
  refill(box, h('div', { class:'vote' }, h('p', { text:`${others}Run it how many times? The lower choice counts` }),
    h('div', { class:'choices' }, buttons), bar));
}

function drawWaiting(s, p, plan, box) {
  if (s.vote && !s.paused) return drawVote(s, box);
  const buttons = [], shownAt = performance.now();
  if (s.next && !s.paused && s.host === me.id)
    buttons.push(h('button', { class:p.stack || p.topup || p.extra ? 'main' : '', 'data-key':'next', onclick:async e => {
      if (performance.now() - shownAt < 250) return;      // a tap meant for the button that was here before
      const button = e.currentTarget;
      button.disabled = true;
      if (!await send('next', { hand:s.hand_no })) button.disabled = false;
    } }, 'Start next hand'));
  if ((s.phase === 'waiting' || s.phase === 'done') && !s.running && s.host === me.id)
    buttons.push(h('button', { class:'main', disabled:s.seats.length < 2, onclick:() => send('run', { on:true }) }, 'Start the game'));
  if (p.sitout) buttons.push(h('button', { class:'main', onclick:() => send('sit', { out:false }) }, "I'm back"));
  const inPlay = p.in_hand && !p.folded && (s.phase === 'betting' || s.phase === 'runout');
  if (p.stack === 0 && !inPlay && !p.topup && !p.extra)
    buttons.push(h('button', { class:'main', onclick:() => send('topup') }, `Buy ${num(s.buyin)} more chips`));
  if (s.phase === 'done' && p.in_hand && !p.shown) buttons.push(h('button', { onclick:() => send('show') }, 'Show my cards'));

  let text = '';
  if (s.paused) text = stopped(s);
  else if (s.resuming) text = 'The server restarted. Play carries on once everyone is back.';
  else if (s.turn === s.me) text = 'Playing the choice you made';
  else if (s.phase === 'betting') text = `Waiting for ${nameAt(s, s.turn)}`;
  else if (s.phase === 'runout') text = s.boards?.length ? `All in for ${amt(s.pot)}. ${s.won?.length === s.boards.length ? `Run ${s.boards.length} is over` : `Dealing run ${s.boards.length} of ${s.runs}`}` : 'All in. Dealing the rest of the board';
  else if (s.next) text = 'Next hand in ';
  else if (s.phase === 'done') text = s.running ? 'Waiting for another player with chips' : 'The game stops here';
  else if (s.seats.length < 2) text = 'Tap Invite and send the link to your friends';
  else if (!s.running && s.host !== me.id) text = `Waiting for ${s.ledger.find(x => x.pid === s.host)?.name ?? 'the host'} to start the game`;
  else if (s.running) text = 'Waiting for another player with chips';
  const notes = [
    p.topup && 'Your new chips arrive before the next hand', p.extra && `The host is giving you ${num(p.extra)} chips after this hand`];
  refill(box, h('div', null, h('p', null, text,
    // screen readers hear the line once, not every second
    s.next && !s.paused && [h('span', { class:'count', 'aria-live':'off', text:Math.max(1, Math.ceil(s.next.left)) }), ' s'],
    notes.filter(Boolean).map((note, i) => (text || i ? '. ' : '') + note))), plan ? planButtons(s) : '', h('div', null, buttons));
}

function decision(s, r) {
  const shownAt = performance.now();
  let busy = false;
  const choose = async (kind, amount) => {
    // A tap meant for the buttons that were here a moment ago must not count as a decision.
    if (busy || state.paused || performance.now() - shownAt < 250) return;
    busy = true;
    lock($('actions'), true);
    if (!await send('act', { kind, amount, seq:s.seq })) lock($('actions'), !!state?.paused);
    busy = false;
  };
  const stack = mine(s).stack, rows = [];
  const allIn = r.all_in ?? r.max, potLimit = s.game === 'omaha';    // pot limit can stop short of all in
  // Fold, call and raise always sit in the same three places.
  const callLabel = r.to_call ? `Call ${r.to_call === stack ? 'all in ' : ''}${amt(r.to_call)}` : 'Check';
  let callArmed = 0;
  const call = h('button', { class:'call', title:'Shortcut: C', onclick() {
    if (!r.to_call || r.to_call < stack) return choose(r.to_call ? 'call' : 'check');
    if (state.paused) return;
    if (callArmed) { if (performance.now() - callArmed > 350) choose('call'); return; }
    const mark = callArmed = performance.now();
    call.classList.add('armed');
    call.textContent = `Tap again: all in ${amt(r.to_call)}`;
    setTimeout(() => {
      if (callArmed !== mark || busy) return;
      callArmed = 0;
      call.classList.remove('armed');
      call.textContent = callLabel;
    }, 5000);
  } }, callLabel);
  const buttons = [h('button', { class:r.to_call ? 'fold' : 'fold free', disabled:!r.to_call,
    title:r.to_call ? 'Shortcut: F' : 'You can check for free', onclick:() => choose('fold') }, 'Fold'), call];

  if (r.can_raise) {
    const box = h('input', { type:'number', inputmode:'numeric', min:r.min, max:r.max, value:r.min, title:'Shortcut: R, then Enter to bet', 'aria-label':'Amount to bet' });
    const slide = h('input', { type:'range', min:r.min, max:r.max, value:r.min, 'aria-label':'Bet size' });
    const amount = () => Math.max(r.min, Math.min(r.max, Math.round(Number(box.value) || r.min)));
    const ofPot = f => r.current + f * (r.pot + r.to_call), simple = r.min >= r.max;     // simple: only one size is possible
    let armedAt = 0;                  // when the first of two all-in taps came
    let openAt = simple ? -1000 : null;        // when the box opened, or null while it is shut
    const relabel = () => {
      const n = amount();
      armedAt = 0;
      go.classList.remove('armed');
      const pots = (n - r.current) / (r.pot + r.to_call);
      share.textContent = potLimit ? `${Math.round(100 * pots)}% of pot` : `${+pots.toFixed(pots < 10 ? 2 : 0)}x pot`;
      slide.style.setProperty('--at', (n - r.min) / (r.max - r.min || 1));
      for (const [b, size] of sized) b.setAttribute('aria-pressed', size === n);
      go.textContent = openAt === null ? (r.current ? 'Raise' : 'Bet') : n >= allIn ? `All in ${amt(allIn)}` : `${r.current ? 'Raise to' : 'Bet'} ${amt(n)}`;
    };
    const set = n => {
      box.value = n;
      box.value = slide.value = amount();
      relabel();
    };
    const toggle = on => {
      openAt = on ? performance.now() : null;
      sizes.hidden = !on;
      go.setAttribute('aria-expanded', on);
      relabel();
    };
    // The first press opens the box, and the next one makes the bet.
    const raise = () => {
      if (state.paused) return;
      if (openAt === null) return toggle(true);
      if (performance.now() - openAt < 350) return;
      if (amount() < allIn) return choose('raise', amount());
      if (armedAt) {                  // a double tap or a held key is not a second decision
        if (performance.now() - armedAt > 350) choose('raise', allIn);
        return;
      }
      set(allIn);
      armedAt = performance.now();
      go.classList.add('armed');
      go.textContent = `Tap again: all in ${amt(allIn)}`;
      const mark = armedAt;
      setTimeout(() => { if (armedAt === mark && !busy) relabel(); }, 5000);
    };
    const go = h('button', { class:'main', onclick:raise });
    slide.addEventListener('input', () => set(Number(slide.value)));
    box.addEventListener('input', () => { slide.value = amount(); relabel(); });
    box.addEventListener('change', () => { if (Number(box.value) !== amount()) set(amount()); });
    box.addEventListener('keydown', e => {
      if (e.key !== 'Enter') return;
      e.preventDefault();
      if (!e.repeat) raise();
    });
    const share = h('span', { class:'share' });
    const preset = (name, n, props) => h('button', { type:'button', onclick:() => set(typeof n === 'function' ? n() : n), ...props }, name);
    // A size below the smallest raise or above the largest is switched off. The class keeps it off after a pause.
    const sized = [];                 // the size buttons, to light up the one that matches
    const part = (name, n) => {
      const size = Math.round(n), b = preset(name, size, size < r.min || size > r.max ? { class:'free', disabled:true } : {});
      sized.push([b, size]);
      return b;
    };
    const sizes = h('div', { class:'raise-box', hidden:true, role:'group', 'aria-label':'How much to bet' },
      h('div', { class:'raise-top' },       // the box covers my seat, so it shows my cards itself
        h('div', { class:'raise-cards' }, highFirst(mine(s).cards).map(c => card(c))),
        h('span', null, r.current ? 'Raise to' : 'Bet', share),
        h('button', { type:'button', 'aria-label':'Close', onclick() { toggle(false); go.focus(); } }, '×')),
      h('div', { class:'raise-amount' },
        preset('−', () => amount() - s.bb, { 'aria-label':'One big blind less' }), box,
        preset('+', () => amount() + s.bb, { 'aria-label':'One big blind more' })),
      h('div', { class:'raise-slide' }, slide, h('span', { text:`Min ${amt(r.min)}` }), h('span', { text:`${r.max >= allIn ? 'All in' : 'Max'} ${amt(r.max)}` })),
      h('div', { class:'raise-parts join' },
        ...(potLimit ? [part('33%', ofPot(.33)), part('50%', ofPot(.5)), part('75%', ofPot(.75)), part('100%', r.max)]
          : [1, 2, 3, 4].map(n => part(`${n}x pot`, ofPot(n)))),
        r.max >= allIn && part('All in', allIn)));
    sizes.addEventListener('keydown', e => { if (e.key === 'Escape') { toggle(false); go.focus(); } });
    relabel();
    if (!simple) {
      go.setAttribute('aria-expanded', 'false');
      rows.push(sizes);
    }
    buttons.push(go);
  }
  return [...rows, h('div', { class:'choices' }, buttons)];
}

addEventListener('keydown', e => {
  if (e.ctrlKey || e.metaKey || e.altKey || e.repeat || !state) return;
  if (e.target.closest?.('input,select,textarea') || document.querySelector('dialog[open]')) return;
  const find = { f:'.choices .fold', c:'.choices .call', r:'.raise-box' }[e.key.toLowerCase()];
  const el = find && $('actions').querySelector(find);
  if (!el) return;
  e.preventDefault();
  if (!el.matches('.raise-box')) return el.click();
  if (el.hidden) $('actions').querySelector('.choices .main').click();
  const box = el.querySelector('input[type=number]');
  box.focus();
  box.select();
});

/* ---------- side panel ---------- */

const suits = text => text.replace(/\b([2-9TJQKA])([cdhs])\b/g, (_, r, s) => (RANK[r] || r) + SUIT[s] + '\uFE0E');

// "Raise to 30" on a seat reads "raises to 30" after a name
const did = text => (text[0].toLowerCase() + text.slice(1)).replace(/^(fold|check|call|bet|raise)\b/, '$1s');

// The server sends the latest lines, so the new ones are what follows the longest overlap.
function newLines(before, now) {
  const same = (a, b) => a.who === b.who && a.text === b.text && a.chat === b.chat;
  let kept = Math.min(before.length, now.length);
  while (!now.slice(0, kept).every((x, i) => same(x, before[before.length - kept + i]))) kept--;
  return now.slice(kept);
}

function drawLog(s) {
  const added = newLines(shownLog || [], s.log), first = !shownLog;
  shownLog = s.log;
  if (!added.length) return;
  const log = $('log'), atEnd = first || log.scrollHeight - log.scrollTop - log.clientHeight < 40;
  log.append(...added.map(x => {
    if (!x.chat) return h('p', null, x.who && h('b', { text:x.who + ' ' }), x.who ? suits(did(x.text)) : suits(x.text));
    return h('p', { class:'chat' }, h('b', { text:x.who + ': ' }), h('span', { class:'said', text:x.text }));
  }));
  while (log.children.length > s.log.length) log.firstChild.remove();
  if (atEnd) log.scrollTop = log.scrollHeight;

  const news = added.filter(x => x.chat && x.who !== mine(s).name);
  if (first || !news.length) return;
  const away = innerWidth <= 860 ? $('talk').hidden || !$('game').classList.contains('sheet') : $('game').classList.contains('wide');
  if ($('talk').hidden || away) markUnread(true);
  if (away)      // on a phone the chat is inside the menu, so show the message over the table
    toast(`${news.at(-1).who}: ${news.at(-1).text}`);
}

function markUnread(on) {
  for (const el of [$('tab-talk'), $('menu')]) {
    el.querySelector('.dot')?.remove();
    if (on) el.append(h('span', { class:'dot', role:'img', 'aria-label':'New message' }));
  }
}

function drawChips(s) {
  const rows = s.ledger.map(x => ({ ...x, net:x.chips - x.bought })).sort((a, b) => b.net - a.net);
  const key = JSON.stringify(rows);
  if (key === chipsKey) return;
  chipsKey = key;
  refill($('chips'), h('table', null,
    h('thead', null, h('tr', null, ['Player', 'Bought', 'Has', 'Net'].map(t => h('th', { scope:'col', text:t })))),
    h('tbody', null, rows.map(x => h('tr', null,
      h('td', null, h('button', { type:'button', class:'link', 'data-key':x.pid, onclick:() => Profile.open(x.pid, s.code, state.game) }, x.name), x.here ? '' : ' (left)'),
      h('td', { text:num(x.bought) }), h('td', { text:num(x.chips) }),
      h('td', { class:x.net > 0 ? 'up' : x.net < 0 ? 'down' : '', text:(x.net > 0 ? '+' : '') + num(x.net) }))))));
}

// The Table tab is built once and then updated in place, so half-typed values survive.
const section = (title, ...kids) => h('section', null, h('h3', { text:title }), ...kids);
const about = (what, sub) => h('span', { class:'what' }, what, sub);
const toggle = (what, sub, onclick) => h('button', { type:'button', class:'row switch', role:'switch', onclick }, about(what, sub && h('small', { text:sub })), h('i'));

function drawOptions(s) {
  const p = mine(s), host = s.host === me.id, kind = [s.code, host, !!s.can_give, !!s.game, !!s.bots].join();
  if (panel?.kind !== kind) {
    panel = { kind,
      sit:toggle('Sit out', 'From the next hand', () => send('sit', { out:!mine(state).sitout })),
      odds:toggle('Equity and pot odds', 'Against random hands, so a best case', () => {
        oddsOn = !oddsOn;
        store.set('rh.odds', oddsOn ? null : 'off');
        drawOdds(state);
        drawOptions(state);
      }),
      topup:h('button', { type:'button', onclick:() => send('topup') }, 'Top up'), chips:h('small') };
    const keys = [['F', 'fold'], ['C', 'check or call'], ['R', 'raise'], ['Enter', 'bet']];
    $('options').replaceChildren(
      ...(host ? hostTools(s) : []),
      section('You', panel.sit, panel.odds,
        h('div', { class:'row' }, about('Your chips', panel.chips), panel.topup),
        matchMedia('(pointer: fine)').matches ? h('p', { class:'keys' }, keys.map(([key, does]) => h('span', null, h('kbd', { text:key }), does))) : '',
        h('button', { type:'button', class:'fold', onclick:leave }, 'Leave table')));
  }
  panel.sit.setAttribute('aria-checked', !!p.sitout);
  panel.odds.setAttribute('aria-checked', oddsOn);
  panel.topup.disabled = p.topup || !!p.extra || p.stack >= s.buyin;
  panel.chips.textContent = p.topup || p.extra ? 'More are on the way' : p.stack >= s.buyin ? `${num(p.stack)}, no top-up needed` : `${num(p.stack)}, top up to ${num(s.buyin)}`;
  if (!host) return;

  panel.run.textContent = s.running ? 'Stop after this hand' : 'Start the game';
  panel.run.classList.toggle('main', !s.running);
  for (const id of ['sb', 'bb']) if (panel.seen[id] !== s[id]) {
    if (document.activeElement !== panel[id]) panel[id].value = s[id];
    panel.seen[id] = s[id];
  }
  panel.checkBlinds();
  if (s.game) {
    const coming = s.next_game && s.next_game !== s.game ? s.next_game : null;
    for (const [id, button] of panel.games) button.setAttribute('aria-pressed', id === (coming || s.game));
    panel.coming.textContent = coming ? `${GAMES[coming] || coming} starts with the next hand` : '';
  }
  drawPlayers(s);
}

// One row for each player. The form for giving chips opens under the row it belongs to.
function drawPlayers(s) {
  const here = s.seats.filter(x => !x.leaving);
  if (!here.some(x => x.pid === panel.giving)) panel.giving = null;
  const key = JSON.stringify([here.map(x => [x.pid, x.name, x.bot]), panel.giving]);
  if (key !== panel.players) {
    panel.players = key;
    panel.stacks = new Map();
    refill(panel.rows, ...here.flatMap(x => {
      const stack = h('span', { class:'has' }), open = panel.giving === x.pid;
      panel.stacks.set(x.pid, stack);
      return [h('div', { class:'row' }, h('b', { class:x.bot ? 'what bot' : 'what' }, x.name, x.pid === me.id && h('i', null, ' you')), stack,
        s.can_give && h('button', { type:'button', 'data-key':'give' + x.pid, 'aria-expanded':String(open), title:'Give chips', 'aria-label':`Give chips to ${x.name}`, onclick() {
          panel.giving = open ? null : x.pid;
          drawPlayers(state);
          if (!open) panel.amount.select();
        } }, '+'),
        x.pid === me.id ? h('span', { class:'gap' }) : h('button', { type:'button', class:'fold', 'data-key':'kick' + x.pid, title:'Remove from the table', 'aria-label':`Remove ${x.name} from the table`, onclick:() => removePlayer(x) }, '×')),
      open && panel.give].filter(Boolean);
    }));
  }
  for (const x of here) {
    const stack = panel.stacks.get(x.pid);
    stack.textContent = num(x.stack);
    if (x.extra) stack.append(h('small', { text:`+${num(x.extra)} next hand` }));
  }
  for (const b of panel.bots) b.disabled = s.seats.length >= 9;
}

// Also used by the player window. Their chips are kept, so they get them back if they are invited again.
const canRemove = pid => !!state && state.host === me?.id && pid !== me.id && state.seats.some(x => x.pid === pid && !x.leaving);
async function removePlayer(x) {
  if (!confirm(`Remove ${x.name} from the table?`) || !await send('kick', { target:x.pid })) return false;
  const p = state?.seats.find(p => p.pid === x.pid);
  if (p?.in_hand && !p.folded) toast(`${p.name} is still in this hand and goes when it is over.`);
  return true;
}

function hostTools(s) {
  const whole = props => h('input', { type:'number', inputmode:'numeric', min:1, step:1, required:true, ...props });
  panel.run = h('button', { type:'button', onclick:() => send('run', { on:!state.running }) });
  panel.sb = whole({ 'aria-label':'Small blind' });
  panel.bb = whole({ 'aria-label':'Big blind' });
  panel.seen = {};
  panel.rows = h('div', { class:'rows' });
  const set = h('button', null, 'Set'), blinds = h('form', { class:'row' }, h('span', { class:'what' }, 'Blinds'), panel.sb, '/', panel.bb, set);
  panel.checkBlinds = () => set.disabled = Number(panel.sb.value) === state.sb && Number(panel.bb.value) === state.bb;
  blinds.addEventListener('input', () => panel.checkBlinds());
  onSubmit(blinds, async () => {
    const sb = Number(panel.sb.value), bb = Number(panel.bb.value);
    if (await send('blinds', { sb, bb })) toast(`Blinds will be ${num(sb)}/${num(bb)} from the next hand.`);
  });
  panel.games = Object.entries(GAMES).map(([id, text]) => [id, h('button', { type:'button', onclick:() => send('game', { game:id }) }, text)]);
  panel.coming = h('p', { class:'note', role:'status' });
  panel.bots = Object.entries(s.bots || {}).map(([id, label]) =>
    h('button', { type:'button', onclick:() => send('bot', { style:id }) }, h('b', { text:'+ ' + label }), BOT_NOTES[id] && h('small', { text:BOT_NOTES[id] })));
  panel.give = giveForm(s);
  return [
    section('Players', panel.rows, ...(panel.bots.length ? [h('h4', { text:'Add a bot' }), h('div', { class:'bots' }, panel.bots),
      h('p', { class:'note', text:'Hands with a bot in them do not count towards all-time stats.' })] : [])),
    section('Game', ...(s.game ? [h('div', { class:'join', role:'group', 'aria-label':'Game' }, panel.games.map(g => g[1])), panel.coming] : []), blinds, panel.run)];
}

function giveForm(s) {
  const amount = panel.amount = h('input', { type:'number', inputmode:'numeric', min:1, max:10000000, step:1, value:s.buyin, required:true, 'aria-label':'Chips to give', 'data-key':'amount' });
  const quick = [Math.max(1, Math.round(s.buyin / 2)), s.buyin, s.buyin * 2];
  const form = h('form', { class:'give' },
    h('div', { class:'join' }, quick.map(n => h('button', { type:'button', onclick:() => amount.value = n }, num(n)))),
    amount, h('button', { class:'main' }, 'Give'));
  onSubmit(form, async () => {
    const x = state.seats.find(p => p.pid === panel.giving), n = Number(amount.value);
    if (!x || !await send('give', { target:x.pid, amount:n })) return;
    toast(x.in_hand ? `${x.name} gets ${num(n)} chips after this hand.` : `${x.name} got ${num(n)} chips.`);
    panel.giving = null;
    drawPlayers(state);
  });
  return form;
}

async function leave() {
  const p = mine(state);
  const inHand = state.phase === 'betting' && p.in_hand && !p.folded;
  if (!confirm(inHand ? 'Leave now and give up this hand?' : 'Leave this table? Your chips are kept if you come back.')) return;
  if (!await send('leave')) return;
  history.pushState(null, '', '/');
  showLobby();
  toast('You left. Your chips are kept if you come back to this table.');
}

$('chat').addEventListener('submit', async e => {
  e.preventDefault();
  const box = $('chat-text'), text = box.value.trim();
  if (!text) return;
  box.value = '';
  if (!await send('chat', { text }) && !box.value) box.value = text;
});

const TABS = ['talk', 'hands', 'chips', 'options'].filter(t => $('tab-' + t));
function openTab(name) {
  for (const t of TABS) {
    $(t).hidden = t !== name;
    $('tab-' + t).setAttribute('aria-selected', t === name);
  }
  if (name !== 'talk') return;
  markUnread(false);
  $('log').scrollTop = $('log').scrollHeight;
}
for (const name of TABS) {
  $('tab-' + name).addEventListener('click', () => openTab(name));
  $('tab-' + name).addEventListener('keydown', e => {
    const step = { ArrowLeft:-1, ArrowRight:1 }[e.key], open = TABS.filter(t => !$('tab-' + t).hidden);
    if (!step) return;
    const next = open[(open.indexOf(name) + step + open.length) % open.length];
    $('tab-' + next).focus();
    $('tab-' + next).click();
  });
}

// The buttons at the top are icons, so their names live in the tooltip and the screen reader label
function name(button, text) {
  if (button.title !== text) { button.title = text; button.setAttribute('aria-label', text); }
}

function openSheet(on) {
  $('game').classList.toggle('sheet', on);
  $('menu').setAttribute('aria-expanded', on);
  if (on && !$('talk').hidden) openTab('talk');
}
// On a laptop the same button hides the side panel, which gives the table the whole window.
function hidePanel(on) {
  $('game').classList.toggle('wide', on);
  store.set('rh.panel', on ? 'hidden' : null);
  name($('menu'), innerWidth <= 860 ? 'Menu' : on ? 'Show panel' : 'Hide panel');
  if (!on && !$('talk').hidden) openTab('talk');
}
$('menu').onclick = () => innerWidth <= 860 ? openSheet(!$('game').classList.contains('sheet')) : hidePanel(!$('game').classList.contains('wide'));
hidePanel(store.get('rh.panel') === 'hidden');

function drawUnits() {
  name($('units'), inBB ? 'Show chips' : 'Show big blinds');
  $('units').classList.toggle('lit', inBB);
  $('units-2').textContent = inBB ? 'Show chips' : 'Show BB';
}
$('units').onclick = $('units-2').onclick = () => {
  inBB = !inBB;
  store.set('rh.units', inBB ? 'bb' : null);
  drawUnits();
  if (!state) return;
  if (deadline !== null) state.left = Math.max(0, (deadline - performance.now()) / 1000);
  centreKey = actionKey = '';
  drawCentre(state);
  drawSeats(state);
  drawActions(state);
  drawOdds(state);
};
drawUnits();
$('leave').onclick = $('leave-2').onclick = leave;
$('invite-2').onclick = () => $('invite').click();
$('sound-2').onclick = () => $('sound').click();
addEventListener('keydown', e => { if (e.key === 'Escape' && !document.querySelector('dialog[open]')) openSheet(false); });

$('pause').onclick = () => send('pause', { on:!state.paused });

$('invite').onclick = async () => {
  const link = `${location.origin}/t/${state.code}`;
  if (/^(localhost|127\.)/.test(location.hostname))
    toast('This link only works on this computer. Run start-online to get a link friends can open.', 7000);
  else if (navigator.share && matchMedia('(pointer: coarse)').matches) {
    try { return await navigator.share({ title:'River House', text:`Join my poker table, ${state.name}`, url:link }); }
    catch (e) { if (e.name === 'AbortError') return; }
  }
  try {
    await navigator.clipboard.writeText(link);
    if ($('toast').hidden) toast('Invite link copied. Paste it to your friends.');
  } catch { prompt('Copy this link', link); }
};

/* ---------- sound, vibration and keeping the screen on ---------- */

let audio, soundOn = store.get('rh.sound') !== 'off';
function drawSound() {
  name($('sound'), $('sound-2').textContent = soundOn ? 'Sound on' : 'Sound off');
  $('sound').classList.toggle('muted', !soundOn);
}
$('sound').onclick = () => {
  soundOn = !soundOn;
  store.set('rh.sound', soundOn ? 'on' : 'off');
  drawSound();
};
// Browsers differ on when a touched button looks pressed, and skip it for quick taps, so the page does it itself.
let pressed = null, pressTimer;
const press = (el, wait, on) => { clearTimeout(pressTimer); pressTimer = setTimeout(() => el.classList.toggle('press', on), wait); };
addEventListener('pointerdown', e => {
  pressed?.classList.remove('press');
  pressed = e.pointerType === 'touch' ? e.target.closest?.('button,label') : null;
  if (pressed) press(pressed, 40, true);      // a scroll that starts on a button cancels it first
}, true);
addEventListener('pointerup', () => { if (pressed) { pressed.classList.add('press'); press(pressed, 90, false); } }, true);
addEventListener('pointercancel', () => { if (pressed) press(pressed, 0, false); }, true);
// Focus rings are for the keyboard. A tap must not leave one behind.
addEventListener('pointerdown', e => document.documentElement.classList.toggle('touch', e.pointerType === 'touch'), true);
addEventListener('keydown', () => document.documentElement.classList.remove('touch'), true);
for (const type of ['pointerdown', 'keydown'])
  addEventListener(type, () => { audio ??= new AudioContext(); if (audio.state !== 'running') audio.resume(); });

function play(pitches, volume = .12) {
  if (!soundOn || !audio) return;
  pitches.forEach((pitch, i) => {
    const t = audio.currentTime + i * .12, tone = audio.createOscillator(), level = audio.createGain();
    tone.frequency.value = pitch;
    level.gain.setValueAtTime(volume, t);
    level.gain.exponentialRampToValueAtTime(.001, t + .25);
    tone.connect(level).connect(audio.destination);
    tone.start(t);
    tone.stop(t + .26);
  });
}
const buzz = pattern => { if (navigator.userActivation?.hasBeenActive) navigator.vibrate?.(pattern); };

let awake = null;
async function stayAwake() {
  if (awake || !state || document.hidden || !navigator.wakeLock) return;
  awake = 'asking';
  try {
    awake = await navigator.wakeLock.request('screen');
    awake.addEventListener('release', () => awake = null);
    if (!state) sleepAgain();
  } catch { awake = null; }
}
function sleepAgain() {
  awake?.release?.();
}

/* ---------- start ---------- */

addEventListener('popstate', route);
addEventListener('resize', () => { if (state) drawSeats(state); });
document.addEventListener('visibilitychange', () => {
  if (document.hidden || !state) return;
  stayAwake();
  poll?.abort();              // a phone may have dropped the connection while it slept
});
drawSound();
addEventListener('DOMContentLoaded', async () => {
  while (token && !me) {
    try {
      await whoAmI();
    } catch (e) {
      if (e.status === 401) { token = null; store.set('rh.token', null); }
      else { $('offline').hidden = false; await sleep(2000); }
    }
  }
  $('offline').hidden = true;
  route();
});
