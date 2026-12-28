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

function card(c, extra = '') {
  if (c === '?') return h('div', { class:'card back', role:'img', 'aria-label':'Hidden card' });
  const [r, s] = c;
  return h('div', { class:`card ${s} ${extra}`, role:'img', 'aria-label':`${RANK_NAME[r] || r} of ${SUIT_NAME[s]}` },
    h('b', null, RANK[r] || r), h('span', { class:'pip', text:SUIT[s] + '\uFE0E' }), h('span', { class:'art', text:SUIT[s] + '\uFE0E' }));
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
  if (me) $('hello').textContent = `Playing as ${me.name}`;
  const code = codeInPath(), last = store.get('rh.table');
  $('signin-title').textContent = code ? `Sign in to join ${code}` : 'Take a seat';
  $('variant').closest('label').hidden = !games;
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

const HOST_FIELDS = ['room-name', 'variant', 'sb', 'bb', 'buyin', 'limit'];
try {
  const saved = JSON.parse(store.get('rh.host')) || {};
  for (const id of HOST_FIELDS) if (saved[id]) $(id).value = saved[id];
} catch {}
onSubmit($('create'), async () => {
  const n = id => Number($(id).value);
  const r = await api('/api/rooms', { name: $('room-name').value.trim(), sb: n('sb'), bb: n('bb'), buyin: n('buyin'), limit: n('limit'),
    ...(games && { game:$('variant').value }) });
  store.set('rh.host', JSON.stringify(Object.fromEntries(HOST_FIELDS.map(id => [id, $(id).value]))));
  await enter(r.code);
});
$('resume').onclick = () => enter(store.get('rh.table'));
$('signout').onclick = signOut;
$('my-stats').onclick = () => Profile.open(me.id);
$('fan')?.append(...['Th', 'Js', 'Qd', 'Kc', 'Ah'].map(c => card(c)));

/* ---------- following a table ---------- */

let state = null, loopId = 0, poll = null;
let deadline = null;            // when the player to act runs out of time
let seenBoard, seenTurn, reminded, cheered, centreKey, actionKey, chipsKey;
let seats, panel, shownLog, ahead, auto;

function freshTable() {
  seenBoard = 0;
  seenTurn = reminded = cheered = shownLog = panel = ahead = auto = null;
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
  const planned = playAhead(s);
  $('table-code').textContent = s.code;
  $('pause').hidden = s.paused === undefined || s.host !== me.id || !(s.running || s.paused);
  name($('pause'), s.paused ? 'Resume' : 'Pause');
  $('pause').classList.toggle('main', !!s.paused);
  $('game').classList.toggle('is-paused', !!s.paused);
  drawCentre(s);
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
  seenTurn = s.paused ? null : turnKey;       // chime again when play resumes on my turn
  document.title = turnKey !== null && !planned ? 'Your turn · River House' : `${s.name} · River House`;
}

const PAUSED = 'Paused by the host';

function drawCentre(s) {
  const key = JSON.stringify([s.phase, s.paused, s.resuming, s.hand_no, s.pot, s.board, s.result, s.running, s.seats.length < 2]);
  if (key === centreKey) return;
  centreKey = key;
  if (s.phase === 'waiting') {
    seenBoard = 0;
    const text = s.paused ? PAUSED : s.resuming ? 'Waiting for players to come back' : s.running ? 'Waiting for another player' : s.seats.length < 2 ? 'Invite a friend to start' : 'Ready to deal';
    return $('centre').replaceChildren(h('div', { class:s.paused ? 'halt' : 'idle', text }));
  }
  const winners = s.seats.filter(x => x.won && x.best.length);
  const best = new Set(s.phase === 'done' ? winners.flatMap(x => x.best) : []);
  if (s.board.length < seenBoard) seenBoard = 0;
  const cards = s.board.map((c, i) =>
    card(c, (i >= seenBoard ? 'new ' : '') + (best.size ? (best.has(c) ? 'hit' : 'dim') : '')));
  seenBoard = s.board.length;
  const lines = !s.result ? [] : s.result.pots.map((p, i) => {
    const who = p.winners.map(w => nameAt(s, w)).join(' and ');
    const pot = s.result.pots.length === 1 ? '' : i ? `Side pot ${i}: ` : 'Main pot: ';
    return h('div', null, pot, h('b', { text:who }), p.winners.length > 1 ? ' split ' : ' wins ', h('b', { class:'sum', text:amt(p.amount) }),
      p.hand && h('span', { class:'with', text:` with ${p.hand.toLowerCase()}` }));
  });
  // One line above the board, whatever is going on, so the middle never outgrows the space between the seats
  $('centre').replaceChildren(
    h('div', { class:'line' },
      lines.length ? h('div', { class:'result' }, lines) : h('div', { class:'pot', text:`Pot ${amt(s.pot)}` }),
      s.paused && h('div', { class:'halt', text:'Paused' })),
    h('div', { class:'board' }, cards));
}

// Left-hand seats as [x, y] percentages for crowded tables, going clockwise from me.
// The right side mirrors them, and a table of eight adds one seat at the top.
const SLOTS = {
  wide:   { 7:[[27,80],[9,50],[30,17]], 8:[[27,80],[9,50],[25,19]], 9:[[27,80],[9,60],[11,29],[34,17]] },
  narrow: { 7:[[17,79],[12.5,51],[30,14]], 8:[[17,80],[12.5,55],[16,29]], 9:[[17,80],[12.5,57],[13,34],[36,12.5]] }
};

function place(k, n, narrow) {
  const left = SLOTS[narrow ? 'narrow' : 'wide'][n];
  if (k === 0) return [50, 99];       // my seat stands on the bottom edge, with room for big cards
  if (!left) {
    const angle = Math.PI / 2 + k * 2 * Math.PI / n;
    return [50 + Math.cos(angle) * (narrow ? 37 : 41), (narrow ? 48 : 49.5) + Math.sin(angle) * (narrow ? 36 : 33)];
  }
  if (k <= left.length) return left[k - 1];
  if (n - k > left.length) return [50, narrow ? 13 : 17];
  const [x, y] = left[n - k - 1];
  return [100 - x, y];
}

function drawSeats(s) {
  const at = s.seats.findIndex(x => x.i === s.me);
  const around = [...s.seats.slice(at), ...s.seats.slice(0, at)];    // me at the bottom, then clockwise
  const narrow = $('stage').clientWidth < 620;
  const next = new Map();
  const nodes = around.map((p, k) => {
    const turn = s.turn === p.i;
    // A seat nobody changed keeps its element, so taps and focus on it are never lost.
    const key = JSON.stringify([p, turn && [s.seq, s.paused], s.button === p.i, s.phase === 'waiting' || s.phase === 'done', p.i === s.me && s.hint, inBB, narrow, k, around.length]);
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

function drawSeat(s, p, turn, narrow, [x, y]) {
  const isMe = p.i === s.me, [hands, walks, vpip, pfr] = p.hud;
  const status = !p.online ? 'Offline' : p.leaving ? 'Leaving' : p.extra ? `+${num(p.extra)} next hand`
    : p.topup ? 'Buying chips' : p.sitout ? 'Sitting out' : p.stack === 0 && !p.in_hand ? 'Out of chips' : '';
  const done = s.phase === 'done', four = p.cards.length === 4, made = done && p.hand;
  const hand = made ? (narrow && !isMe ? made.split(',')[0] : made) : isMe && p.in_hand && !p.folded && s.hint;
  const seat = h('div', { class:`seat${isMe ? ' me' : ''}${four ? ' four' : ''}${four && p.shown ? ' open' : ''}${turn ? ' turn' : ''}${p.won ? ' win' : ''}${p.folded || (!p.in_hand && s.phase !== 'waiting') ? ' out' : ''}` },
    h('div', { class:'does' },
      s.button === p.i && s.phase !== 'waiting' && h('i', { class:'d', title:'Dealer button', text:'D' }),
      p.won ? h('i', { class:'won', text:`+${amt(p.won, narrow)}` }) : p.last && !done && lastMove(p, narrow)),
    h('div', { class:p.cards.length === 4 ? 'hole four' : 'hole' }, p.folded && !isMe && !p.shown ? []
      : highFirst(p.cards).map(c => card(c, done && p.won && four && p.best.includes(c) ? 'used' : ''))),
    h('button', { type:'button', class:'plate', 'data-key':p.pid, 'aria-label':`${p.name}, ${num(p.stack)} chips. Open stats`, onclick:() => Profile.open(p.pid, s.code, state.game) },
      h('b', { text:p.name }),
      h('span', { class:'stack', text:amt(p.stack) }),
      h('small', { class:hand ? 'hand' : status ? '' : 'hud', title:hand || 'VPIP / PFR over all hands', text: hand || status || (!hands ? 'New player'
        : narrow ? `${pct(vpip, hands - walks)} / ${pct(pfr, hands - walks)}` : `VPIP ${pct(vpip, hands - walks)} · PFR ${pct(pfr, hands - walks)}`) }),
      turn && timer(s),
      turn && h('span', { class:'secs', 'aria-hidden':'true', hidden:true })));
  seat.style.left = x + '%';
  seat.style.top = y + '%';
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
  const colours = ['#7CFF5B', '#58B544', '#3C8A2D', '#8FCB3E'];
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

function planButtons(s) {
  const price = owed(s), all = price === mine(s).stack;
  const choice = (kind, label) => h('button', {
    type:'button', 'data-key':'plan-' + kind, 'aria-pressed':String(ahead?.kind === kind),
    onclick() {
      ahead = ahead?.kind === kind ? null : { kind, price, hand:s.hand_no, street:s.street };
      drawActions(state);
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
    return box.replaceChildren(h('span', { class:'quiet', text:'Odds show here while you are in a hand' }));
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
    p.shown, p.in_hand, s.running, s.host, s.seats.length, plan && [owed(s), ahead?.kind]]);
  const box = $('actions');
  if (key !== actionKey) {
    actionKey = key;
    if (rules) box.replaceChildren(...decision(s, rules)); else drawWaiting(s, p, plan, box);
    box.dataset.paused = '';
  }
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
  if (s.turn === null) return 'The game is paused. Nothing moves until the host resumes it';
  const who = s.turn === s.me ? 'You are' : `${nameAt(s, s.turn)} is`;
  return `Timers are stopped. ${who} next, ${Math.ceil(s.left)} seconds left`;
}

function drawWaiting(s, p, plan, box) {
  const buttons = [];
  if (s.phase === 'waiting' && !s.running && s.host === me.id)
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
  else if (s.phase === 'runout') text = 'All in. Dealing the rest of the board';
  else if (s.phase === 'done') text = 'Next hand in a moment';
  else if (s.seats.length < 2) text = 'Tap Invite and send the link to your friends';
  else if (!s.running && s.host !== me.id) text = `Waiting for ${s.ledger.find(x => x.pid === s.host)?.name ?? 'the host'} to start the game`;
  else if (s.running) text = 'Waiting for another player with chips';
  const notes = [text,
    p.topup && 'Your new chips arrive before the next hand', p.extra && `The host is giving you ${num(p.extra)} chips after this hand`];
  refill(box, h('div', null, h('p', { text:notes.filter(Boolean).join('. ') })), plan ? planButtons(s) : '', h('div', null, buttons));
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
    const part = (name, n) => preset(name, n, Math.round(n) < r.min || Math.round(n) > r.max ? { class:'free', disabled:true } : {});
    const sizes = h('div', { class:'raise-box', hidden:true, role:'group', 'aria-label':'How much to bet' },
      h('div', { class:'raise-top' },       // the box covers my seat, so it shows my cards itself
        h('div', { class:'raise-cards' }, highFirst(mine(s).cards).map(c => card(c))),
        h('span', null, r.current ? 'Raise to' : 'Bet'),
        h('button', { type:'button', 'aria-label':'Close', onclick() { toggle(false); go.focus(); } }, '×')),
      h('div', { class:'raise-amount' },
        preset('−', () => amount() - s.bb, { 'aria-label':'One big blind less' }), box,
        preset('+', () => amount() + s.bb, { 'aria-label':'One big blind more' })),
      share, slide,
      h('div', { class:'raise-parts' },
        ...(potLimit ? [part('33%', ofPot(.33)), part('50%', ofPot(.5)), part('75%', ofPot(.75)), part('100%', r.max)]
          : [1, 2, 3, 4].map(n => part(`${n}x pot`, ofPot(n)))),
        r.max >= allIn && preset('All in', allIn)));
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
function drawOptions(s) {
  const p = mine(s), host = s.host === me.id, kind = [s.code, host, !!s.can_give, !!s.game].join();
  if (panel?.kind !== kind) {
    panel = { kind, sit:h('button', { onclick:() => send('sit', { out:!mine(state).sitout }) }), topup:h('button', { onclick:() => send('topup') }),
      odds:h('button', { onclick() {
        oddsOn = !oddsOn;
        store.set('rh.odds', oddsOn ? null : 'off');
        drawOdds(state);
        drawOptions(state);
      } }) };
    $('options').replaceChildren(
      h('h3', { text:'You' }), panel.sit, panel.topup, panel.odds,
      h('p', { class:'note', text:'Equity is measured against random hands. Players who bet usually hold better than that, so treat it as a best case.' }),
      h('button', { class:'fold', onclick:leave }, 'Leave table'),
      matchMedia('(pointer: fine)').matches ? h('p', { class:'note', text:'Keys on your turn: F folds, C checks or calls, R opens the raise box and Enter bets.' }) : '',
      ...(host ? hostTools(s) : []));
  }
  panel.sit.textContent = p.sitout ? "I'm back" : 'Sit out from the next hand';
  panel.odds.textContent = oddsOn ? 'Hide equity and pot odds' : 'Show equity and pot odds';
  panel.topup.disabled = p.topup || !!p.extra || p.stack >= s.buyin;
  panel.topup.textContent = p.topup || p.extra ? 'Chips on the way' : p.stack >= s.buyin ? 'No top-up needed' : `Top up to ${num(s.buyin)}`;
  if (!host) return;

  panel.run.textContent = s.running ? 'Stop after this hand' : 'Start the game';
  for (const id of ['sb', 'bb']) if (panel.seen[id] !== s[id]) {
    if (document.activeElement !== panel[id]) panel[id].value = s[id];
    panel.seen[id] = s[id];
  }
  if (panel.game) {
    const coming = s.next_game && s.next_game !== s.game ? s.next_game : null, game = coming || s.game;
    if (panel.seen.game !== game) panel.seen.game = panel.game.value = game;
    panel.coming.textContent = coming ? `${GAMES[coming] || coming} from the next hand` : '';
  }
  if (panel.who) {
    for (const o of [...panel.who.options]) if (!s.seats.some(x => x.pid === o.value)) o.remove();
    for (const x of s.seats) if (![...panel.who.options].some(o => o.value === x.pid))
      panel.who.append(h('option', { value:x.pid, text:x.pid === me.id ? `${x.name} (you)` : x.name }));
  }
  const others = s.seats.filter(x => x.pid !== me.id), players = JSON.stringify(others.map(x => [x.pid, x.name]));
  if (players !== panel.players) {
    panel.players = players;
    refill(panel.rows, ...(others.length ? others.map(x => h('div', { class:'row' }, h('span', { text:x.name }),
      h('button', { 'data-key':x.pid, onclick:() => confirm(`Remove ${x.name} from the table?`) && send('kick', { target:x.pid }) }, 'Remove')))
      : [h('p', { class:'note', text:'Nobody else is here yet. Invite some friends.' })]));
  }
}

function hostTools(s) {
  const whole = props => h('input', { type:'number', inputmode:'numeric', min:1, step:1, required:true, ...props });
  panel.run = h('button', { onclick:() => send('run', { on:!state.running }) });
  panel.sb = whole();
  panel.bb = whole();
  panel.seen = {};
  panel.rows = h('div', { class:'rows' });
  const blinds = h('form', null, h('label', null, 'Small blind', panel.sb), h('label', null, 'Big blind', panel.bb), h('button', null, 'Set'));
  onSubmit(blinds, async () => {
    const sb = Number(panel.sb.value), bb = Number(panel.bb.value);
    if (await send('blinds', { sb, bb })) toast(`Blinds will be ${num(sb)}/${num(bb)} from the next hand.`);
  });
  const game = s.game && h('form', null, h('label', null, 'Game', panel.game = h('select', null,
    h('option', { value:'holdem' }, "Hold'em, no limit"), h('option', { value:'omaha' }, 'Omaha, pot limit'))), h('button', null, 'Set'));
  if (game) onSubmit(game, () => send('game', { game:panel.game.value }));
  panel.coming = h('p', { class:'note' });
  return [h('h3', { text:'Host' }), panel.run, ...(game ? [game, panel.coming] : []), blinds, ...(s.can_give ? [h('h3', { text:'Give chips' }), giveForm(s)] : []),
    h('h3', { text:'Players' }), panel.rows];
}

function giveForm(s) {
  panel.who = h('select');
  const amount = h('input', { type:'number', inputmode:'numeric', min:1, max:10000000, step:1, value:s.buyin, required:true });
  const quick = [Math.max(1, Math.round(s.buyin / 2)), s.buyin, s.buyin * 2];
  const form = h('form', { class:'give' },
    h('label', null, 'Player', panel.who), h('label', null, 'Chips', amount),
    h('div', { class:'quick' }, quick.map(n => h('button', { type:'button', onclick:() => amount.value = n }, num(n)))),
    h('button', { class:'main' }, 'Add chips'));
  onSubmit(form, async () => {
    const x = state.seats.find(p => p.pid === panel.who.value), n = Number(amount.value);
    if (!x) return toast('Choose a player first.');
    if (await send('give', { target:x.pid, amount:n }))
      toast(x.in_hand ? `${x.name} gets ${num(n)} chips after this hand.` : `${x.name} got ${num(n)} chips.`);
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
$('sheet-close').onclick = () => { openSheet(false); $('menu').focus(); };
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
