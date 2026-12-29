/* Past hands, in the side panel. Needs h(), api(), $(), num() and card() from app.js. */
(() => {
  const KEEP = 100;
  const STREETS = ['Before the flop', 'Flop', 'Turn', 'River'];
  const BOARD = [0, 3, 4, 5];
  const FILTERS = [
    ['all', 'All hands', 'All hands', () => true],
    ['played', 'I played', 'Hands where I put chips in beyond the blinds', x => x.played],
    ['showdown', 'Showdowns', 'Hands that went to a showdown', x => x.hand.pots.some(p => p.hand)]
  ];
  const signed = n => (n > 0 ? '+' : n < 0 ? '\u2212' : '') + num(Math.abs(n));
  const tone = n => n > 0 ? 'ph-up' : n < 0 ? 'ph-down' : '';
  const and = names => names.length < 2 ? names.join('') : `${names.slice(0, -1).join(', ')} and ${names[names.length - 1]}`;
  const lower = text => text[0].toLowerCase() + text.slice(1);
  const omaha = hand => hand.game === 'omaha';

  /* ---------- working a hand out from its actions ---------- */

  // Raise, bet and all-in texts are totals for the street. Calls and blinds are the amount added.
  const WORDS = [
    [/^Small blind/, 'posts the small blind,', true],
    [/^Big blind/, 'posts the big blind,', true],
    [/^Call/, 'calls', true],
    [/^Bet/, 'bets', false],
    [/^Raise to/, 'raises to', false],
    [/^All in/, 'goes all in for', false],
    [/^Check/, 'checks'],
    [/^Fold/, 'folds']
  ];

  // Streets with their opening pot, actions and any unmatched chips handed back; plus the final pot.
  function replay(hand) {
    const paid = new Map(hand.players.map(p => [p.pid, 0])), folded = new Set();
    const names = new Map(hand.players.map(p => [p.pid, p.name]));
    const pot = () => [...paid.values()].reduce((a, b) => a + b, 0);
    const streets = [];
    const out = hand.boards ? hand.shared : hand.board.length;      // each run has a section of its own
    for (let k = 0; k < 4 && out >= BOARD[k]; k++) {
      const street = { name: STREETS[k], board: hand.board.slice(0, BOARD[k]), fresh: k ? BOARD[k - 1] : 0, pot: pot(), acts: [], back: null };
      const bets = new Map();
      for (const [when, pid, text] of hand.acts) {
        if (when !== k) continue;
        const [, words, adds] = WORDS.find(([start]) => start.test(text)) || [null, lower(text)];
        const amount = Number(text.replace(/\D/g, ''));
        if (words === 'folds') folded.add(pid);
        if (adds !== undefined) {
          const before = bets.get(pid) || 0, now = adds ? before + amount : amount;
          bets.set(pid, now);
          paid.set(pid, paid.get(pid) + now - before);
        }
        street.acts.push({ pid, name: names.get(pid), text: adds === undefined ? words : `${words} ${num(amount)}` });
      }
      const [first, second] = [...paid].sort((a, b) => b[1] - a[1]);
      const extra = first[1] - second[1];
      if (extra > 0 && !folded.has(first[0])) {
        paid.set(first[0], second[1]);
        street.back = { name: names.get(first[0]), amount: extra };
      }
      streets.push(street);
    }
    return { streets, total: pot() };
  }

  function potLine(pot) {
    const verb = pot.winners.length > 1 ? 'split' : 'wins';
    return `${and(pot.winners)} ${verb} ${num(pot.amount)}${pot.hand ? ` with ${lower(pot.hand)}` : ''}`;
  }

  function summary(hand) {
    const winners = [...new Set(hand.pots.flatMap(p => p.winners))], hands = [...new Set(hand.pots.map(p => p.hand))];
    return { text: `${and(winners)} ${winners.length > 1 ? 'shared' : 'won'} ${num(hand.total)}`, hand: hands.length === 1 ? hands[0] : '' };
  }

  /* ---------- state ---------- */

  let ui, code, mine, past, version, phase;      // from the latest table view
  let items, open, filter = 'all', mark;         // items: hand number -> { hand, key, played, row }
  let want, got, busy, failed, stale;

  function reset(newCode) {
    code = newCode;
    items = new Map();
    open = mark = null;
    want = got = -1;
    busy = failed = stale = false;
    if (ui) {
      ui.list.replaceChildren();
      ui.body.replaceChildren();
      showView();
      paint();
    }
  }

  const visible = () => ui.panel.getClientRects().length > 0;
  const newest = () => Math.max(0, ...items.keys());

  function update(s) {
    if (!$('tab-hands') || !$('hands')) return;
    $('tab-hands').hidden = s.past === undefined;
    if (s.past === undefined) return;
    if (!ui) build();
    mine = s.seats.find(x => x.i === s.me)?.pid;
    if (s.code !== code) reset(s.code);
    if (s.past !== past) failed = false;
    // Someone may show cards until the next hand starts, so look at the newest hand again.
    if (s.phase === 'done' || phase === 'done') want = s.version;
    [past, version, phase] = [s.past, s.version, s.phase];
    load();
  }

  async function load() {
    if (busy || failed || !visible() || (past <= newest() && want === got)) return;
    const forCode = code, asked = want;
    busy = true;
    paintNote();
    try {
      const { hands } = await api(`/api/rooms/${encodeURIComponent(code)}/hands?after=${Math.max(0, newest() - 1)}`);
      if (forCode !== code) return;
      got = asked;
      hands.forEach(add);
      for (const no of [...items.keys()].sort((a, b) => a - b).slice(0, -KEEP)) items.delete(no);
      busy = false;
      paint();
      if (hands.length) load();                  // more may have finished meanwhile
    } catch (e) {
      if (forCode !== code) return;
      busy = false;
      failed = e.status ? e.message : 'Check your connection.';
      paintNote();
    }
  }

  function add(hand) {
    const key = JSON.stringify(hand), old = items.get(hand.no);
    if (old?.key === key) return;
    const item = old || { row: h('button', { type: 'button', class: 'ph-row', onclick: () => show(items.get(hand.no)) }) };
    Object.assign(item, { hand, key, played: hand.acts.some(([, pid, text]) => pid === mine && /^(Call|Bet|Raise|All in)/.test(text)) });
    items.set(hand.no, item);
    fillRow(item);
    if (open === item) stale = true;
  }

  /* ---------- drawing ---------- */

  function build() {
    const button = (text, label, onclick) => h('button', { type: 'button', class: 'ph-nav', 'aria-label': label, onclick }, text);
    ui = {
      panel: $('hands'),
      note: h('div', { class: 'ph-note', role: 'status' }),
      filters: h('div', { class: 'ph-filters', role: 'group', 'aria-label': 'Which hands to list' },
        FILTERS.map(([id, text, title]) => h('button', { type: 'button', title, 'data-filter': id, onclick: () => {
          filter = id;
          paint();
          ui.panel.scrollTop = 0;
        } }, text))),
      list: h('div', { class: 'ph-list' }),
      back: button('Back', 'Back to all hands', back),
      older: button('Older', 'Older hand', () => step(-1)),
      newer: button('Newer', 'Newer hand', () => step(1)),
      body: h('div', { class: 'ph-body' })
    };
    ui.listView = h('div', null, ui.filters, ui.list);
    ui.detailView = h('div', { hidden: true }, h('div', { class: 'ph-bar' }, ui.back, ui.older, ui.newer), ui.body);
    ui.panel.replaceChildren(ui.listView, ui.note, ui.detailView);
    // Opening the tab (or coming back to it) catches up on anything missed.
    new MutationObserver(() => {
      if (!visible()) return;
      failed = false;
      want = version;
      paint();
      load();
    }).observe(ui.panel, { attributes: true, attributeFilter: ['hidden'] });
  }

  function paintNote() {
    const count = ui.list.children.length;
    const text = failed ? `Past hands did not load. ${failed}` : open || count ? ''
      : busy ? 'Loading hands\u2026' : items.size ? 'No hands like that yet.' : 'Finished hands will appear here.';
    ui.note.hidden = !text;
    ui.note.replaceChildren(h('p', { text }), failed
      ? h('button', { type: 'button', class: 'ph-nav', onclick: () => { failed = false; load(); } }, 'Try again') : '');
  }

  // Which row is at the top of the panel, and how far down it sits.
  function place() {
    const top = ui.panel.getBoundingClientRect().top;
    const row = [...ui.list.children].find(r => r.getBoundingClientRect().bottom > top);
    return ui.panel.scrollTop > 0 && row ? { row, y: row.getBoundingClientRect().top } : null;
  }

  function restore(spot) {
    if (spot?.row.isConnected) ui.panel.scrollTop += spot.row.getBoundingClientRect().top - spot.y;
  }

  function paint() {
    if (!visible()) return;                      // drawn when the tab opens
    for (const b of ui.filters.children) b.setAttribute('aria-pressed', String(b.dataset.filter === filter));
    const test = FILTERS.find(f => f[0] === filter)[3];
    const rows = [...items.values()].sort((a, b) => b.hand.no - a.hand.no).filter(test).map(x => x.row);
    const spot = open ? null : place();
    // Rows already in place are left alone, which keeps focus and scroll.
    rows.forEach((row, i) => { if (ui.list.children[i] !== row) ui.list.insertBefore(row, ui.list.children[i] || null); });
    while (ui.list.children.length > rows.length) ui.list.lastChild.remove();
    restore(spot);
    if (open) {
      if (stale) {
        const y = ui.panel.scrollTop;
        fillDetail();
        ui.panel.scrollTop = y;
      }
      paintNav();
    }
    paintNote();
  }

  const cards = (list, kind = () => '') => h('div', { class: 'ph-cards' }, list.map((c, i) => {
    const el = card(c);
    if (kind(i)) el.classList.add(kind(i));
    return el;
  }));

  // replaceChildren would write lists and missing parts out as text.
  const nodes = (...parts) => parts.flat().filter(Boolean);

  function fillRow({ hand, row }) {
    const me = hand.players.find(p => p.pid === mine), win = summary(hand);
    row.setAttribute('aria-label', `Hand ${hand.no}${omaha(hand) ? ', Omaha' : ''}. ${win.text}${win.hand ? ` with ${lower(win.hand)}` : ''}. ${me ? `Your result ${signed(me.net)}` : 'You were not dealt in'}`);
    row.replaceChildren(...nodes(
      h('span', { class: 'ph-top' },
        h('span', { class: 'ph-no' }, `Hand ${hand.no}`, omaha(hand) && h('span', { class: 'ph-game', text: 'Omaha' })),
        h('span', { class: `ph-net ${me ? tone(me.net) : 'ph-none'}`, text: me ? signed(me.net) : 'Not dealt in' })),
      h('span', { class: 'ph-win', text: win.text }),
      win.hand && h('span', { class: 'ph-made', text: win.hand }),
      hand.boards && h('span', { class: 'ph-made', text: `Run ${hand.boards.length === 2 ? 'twice' : 'three times'}` }),
      hand.board.length ? (hand.boards || [hand.board]).map(b => cards(b)) : h('span', { class: 'ph-made', text: 'Ended before the flop' })));
  }

  function fillDetail() {
    stale = false;
    ui.body.replaceChildren(...detail(open.hand, mine));
  }

  // One hand from start to finish, as seen by the player with the id `mine`.
  function detail(hand, mine) {
    const { streets } = replay(hand);
    const me = hand.players.find(p => p.pid === mine);
    const result = !me ? 'You were not dealt in.' : me.net > 0 ? `You won ${num(me.net)}.` : me.net < 0 ? `You lost ${num(-me.net)}.` : 'You broke even.';
    const potLines = pots => pots.map((p, i) => h('p', { class: 'ph-win', text: (pots.length < 2 ? '' : i ? `Side pot${pots.length > 2 ? ' ' + i : ''}: ` : 'Main pot: ') + potLine(p) }));
    return nodes(
      h('h3', { class: 'ph-title', tabindex: '-1', text: `Hand ${hand.no}` }),
      h('p', { class: 'ph-sub' }, `${omaha(hand) ? 'Pot-limit Omaha, blinds' : 'Blinds'} ${num(hand.sb)}/${num(hand.bb)}. `, h('b', { class: me ? tone(me.net) : '', text: result })),
      me && h('div', { class: 'ph-mine' }, h('span', { text: 'Your cards' }), cards(me.cards)),
      ...streets.map((s, k) => h('section', { class: 'ph-street' },
        h('div', { class: 'ph-head' }, h('h4', { text: s.name }), k > 0 && h('span', { class: 'ph-pot', text: `Pot ${num(s.pot)}` })),
        k > 0 && cards(s.board, i => i < s.fresh ? 'ph-old' : ''),
        s.acts.length ? h('ol', { class: 'ph-acts' }, s.acts.map(a => h('li', { class: a.pid === mine ? 'ph-me' : null }, h('b', { text: a.name }), ` ${a.text}`)))
          : h('p', { class: 'ph-quiet', text: 'No betting. The players left were all in.' }),
        s.back && h('p', { class: 'ph-quiet', text: `${s.back.name} gets ${num(s.back.amount)} back, as nobody matched it.` }))),
      ...(hand.boards || []).map((b, k) => h('section', { class: 'ph-street' },
        h('div', { class: 'ph-head' }, h('h4', { text: `Run ${k + 1}` })),
        cards(b, i => i < hand.shared ? 'ph-old' : ''),
        ...potLines(hand.pots.filter(p => p.run === k + 1)))),
      h('section', { class: 'ph-street' },
        h('div', { class: 'ph-head' }, h('h4', { text: 'Result' }), h('span', { class: 'ph-pot', text: `Pot ${num(hand.total)}` })),
        ...(hand.boards ? [] : potLines(hand.pots)),
        h('ul', { class: `ph-players${omaha(hand) ? ' ph-four' : ''}` }, [...hand.players].sort((a, b) => b.net - a.net).map(p => {
          const seen = p.cards[0] !== '?';
          return h('li', null,
            h('div', { class: 'ph-who' },
              h('span', { class: 'ph-name' }, p.name, p.button && h('i', { class: 'ph-button', title: 'Dealer button', 'aria-label': 'Dealer button', text: 'D' })),
              h('small', { text: p.hand || (p.folded ? 'Folded' : seen ? '' : 'Did not show') })),
            seen && cards(p.cards),
            h('span', { class: `ph-net ${tone(p.net)}`, text: signed(p.net) }));
        }))));
  }

  /* ---------- moving around ---------- */

  function showView() {
    ui.listView.hidden = !!open;
    ui.detailView.hidden = !open;
  }

  // The nearest hand in this direction that the filter lets through.
  function next(way) {
    const test = FILTERS.find(f => f[0] === filter)[3];
    const others = [...items.values()].filter(x => test(x) && (x.hand.no - open.hand.no) * way > 0);
    return others.sort((a, b) => (a.hand.no - b.hand.no) * way)[0];
  }

  function paintNav() {
    ui.older.disabled = !next(-1);
    ui.newer.disabled = !next(1);
  }

  function show(item) {
    if (!open) mark = { row: item.row, y: item.row.getBoundingClientRect().top };
    open = item;
    showView();
    fillDetail();
    paintNav();
    paintNote();
    ui.panel.scrollTop = 0;
    ui.body.querySelector('h3').focus({ preventScroll: true });
  }

  function step(way) {
    const item = next(way);
    if (item) show(item);
  }

  function back() {
    const from = open;
    open = null;
    showView();
    paint();
    // Return to where the list was, then to the hand last read if it is out of sight.
    ui.panel.scrollTop = 0;
    restore(mark);
    const row = from.row.isConnected ? from.row : ui.list.firstChild;
    row?.focus({ preventScroll: true });
    row?.scrollIntoView({ block: 'nearest' });
    mark = null;
  }

  window.PastHands = { update, replay, detail };
})();
