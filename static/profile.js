/* Player profile dialog. Needs h() and api() from app.js. */
(() => {
  const DASH = '\u2013';
  const MIN_HANDS = 50;
  const GAMES = { holdem: "Hold'em", omaha: 'Omaha' };
  const num = v => Number(v) || 0;
  const whole = v => num(v).toLocaleString('en-US');
  const signed = (v, digits = 0) => {
    const n = num(v), size = Math.abs(n).toLocaleString('en-US',
      { minimumFractionDigits: digits, maximumFractionDigits: digits });
    return (n > 0 ? '+' : n < 0 ? '\u2212' : '') + size;
  };

  const pct = (made, chances) =>
    num(chances) > 0 ? Math.round(num(made) / num(chances) * 100) + '%' : DASH;

  const played = b => Math.max(0, num(b.hands) - num(b.walks));

  // [name, explanation, counts made, counts chances]
  const chance = (key, name, why) => [name, why, b => b[key], b => b[key + '_n']];
  const GROUPS = [
    ['Before the flop', [
      ['VPIP', 'Chose to put chips in. Posting a blind does not count.', b => b.vpip, played],
      ['PFR', 'Raised before the flop.', b => b.pfr, played],
      chance('threebet', '3-bet', 'Re-raised when someone had already raised.'),
      chance('fold_3bet', 'Fold to 3-bet', 'Raised first, then folded to a re-raise.'),
      chance('steal', 'Steal', 'First to raise, from late position or the small blind.'),
      chance('fold_steal', 'Fold to steal', 'Folded a blind to a steal raise.')
    ]],
    ['After the flop', [
      chance('cbet', 'C-bet flop', 'Raised last before the flop, then bet the flop.'),
      chance('fold_cbet', 'Fold to C-bet', 'Folded the flop to a C-bet.'),
      chance('cbet_turn', 'C-bet turn', 'C-bet the flop, then bet again on the turn.'),
      chance('checkraise', 'Check-raise', 'Checked, then raised when someone bet.')
    ]],
    ['Showdown', [
      ['WTSD', 'Saw the flop and stayed in to showdown.', b => b.showdowns, b => b.saw_flop],
      ['W$SD', 'Won chips at showdown.', b => b.won_showdown, b => b.showdowns],
      ['WWSF', 'Won the pot after seeing the flop.', b => b.won_flop, b => b.saw_flop]
    ]]
  ];

  function row(name, why, value, sample, tone = '') {
    return h('tr', {},
      h('th', { scope: 'row', class: 'pf-stat' },
        h('span', { class: 'pf-name', text: name }), h('span', { class: 'pf-why', text: why })),
      h('td', { class: `pf-value ${tone}`.trim() }, value, sample && h('small', { text: sample })));
  }

  function group(title, rows) {
    return h('div', { class: 'pf-card' }, h('table', { class: 'pf-table' },
      h('caption', { text: title }),
      h('thead', { class: 'pf-hidden' }, h('tr', {},
        h('th', { scope: 'col', text: 'Stat' }), h('th', { scope: 'col', text: 'Value' }))),
      h('tbody', {}, ...rows)));
  }

  const counted = (made, chances) => num(chances) > 0 ? `${whole(made)} of ${whole(chances)}` : 'None yet';

  function groups(b) {
    const tables = GROUPS.map(([title, stats]) => {
      const rows = stats.map(([name, why, made, all]) =>
        row(name, why, pct(made(b), all(b)), counted(made(b), all(b))));
      if (title === 'After the flop') {
        const bets = num(b.aggr), calls = num(b.calls);
        rows.push(row('Aggression factor', 'Bets and raises for every call.',
          calls ? (bets / calls).toFixed(1) : DASH,
          `${whole(bets)} to ${whole(calls)}`));
      }
      return group(title, rows);
    });
    return tables;
  }

  const tone = v => v > 0 ? 'pf-up' : v < 0 ? 'pf-down' : '';
  function headline(b) {
    const hands = num(b.hands), rate = hands ? num(b.net_bb100) / hands : 0;
    return [['Hands', whole(hands)], ['Net chips', signed(b.net), tone(num(b.net))],
      ['BB/100', hands ? signed(rate, 1) : DASH, tone(rate), 'Big blinds won or lost per 100 hands'],
      ['Biggest pot', whole(b.best_pot), '', 'Most chips won in one hand']]
      .map(([name, value, cls, title]) => h('div', { title: title || null }, h('dt', { text: name }), h('dd', { class: cls || null, text: value })));
  }

  // The ranges below only suit hold'em. Normal Omaha play is looser, so it gets no label.
  function style(b, game) {
    const all = played(b);
    if (game !== 'holdem' || num(b.hands) < MIN_HANDS || !all) return '';
    const vpip = num(b.vpip) / all * 100;
    const range = vpip < 22 ? 'Tight' : vpip > 30 ? 'Loose' : 'Balanced';
    const drive = num(b.vpip) && num(b.pfr) / num(b.vpip) >= .6 ? 'aggressive' : 'passive';
    return `${range}, ${drive}`;
  }

  function note(b, scope, game) {
    const n = num(b.hands), where = scope === 'table' ? ' at this table' : '';
    const name = game === 'omaha' ? 'Omaha' : "hold'em";
    if (!n) return `No finished ${name} hands${where} yet.`;
    const count = `${whole(n)} ${name} ${n === 1 ? 'hand' : 'hands'}${where}.`;
    return n < MIN_HANDS ? `${count} The numbers are still rough until about ${MIN_HANDS}.` : count;
  }

  let dialog, title, label, body, remove, more, request = 0;

  function build() {
    title = h('h2', { class: 'pf-title', id: 'pf-title' });
    label = h('p', { class: 'pf-label' });
    body = h('div', { class: 'pf-body' });
    dialog = h('dialog', { class: 'pf-dialog', 'aria-labelledby': 'pf-title' },
      h('header', { class: 'pf-head' },
        h('div', { class: 'pf-who' }, title, label),
        more = h('button', { type: 'button', class: 'pf-close', text: 'Full analysis', onclick: () => { dialog.close(); Analysis.open(); } }),
        remove = h('button', { type: 'button', class: 'pf-close pf-remove', text: 'Remove from table' }),
        h('button', { type: 'button', class: 'pf-close', autofocus: true, text: 'Close', onclick: () => dialog.close() })),
      body);
    dialog.addEventListener('click', e => { if (e.target === dialog) dialog.close(); });
    dialog.addEventListener('close', () => { request++; });
    document.body.append(dialog);
  }

  function setLabel(text) {
    label.textContent = text;
    label.hidden = !text;
  }

  // A row of buttons where one is on. Returns the element and a function to mark the choice.
  function choice(name, options, pick) {
    const buttons = options.map(([key, text]) =>
      [key, h('button', { type: 'button', text, onclick: () => pick(key) })]);
    return {
      el: h('div', { class: 'pf-switch', role: 'group', 'aria-label': name }, ...buttons.map(b => b[1])),
      mark: on => { for (const [key, b] of buttons) b.setAttribute('aria-pressed', String(key === on)); }
    };
  }

  function render(data, wanted) {
    // Older servers send no omaha key, and then there is only hold'em to show.
    const books = { holdem: { table: data.table || {}, life: data.life || {} } };
    if (data.omaha) books.omaha = { table: data.omaha.table || {}, life: data.omaha.life || {} };
    const hands = key => books[key] ? num(books[key].life.hands) + num(books[key].table.hands) : 0;
    const firstScope = key => num(books[key].table.hands) ? 'table' : 'life';

    let game = books[wanted] ? wanted : !hands('holdem') && hands('omaha') ? 'omaha' : 'holdem';
    let scope = firstScope(game);
    const summary = h('p', { class: 'pf-note', 'aria-live': 'polite' });
    const top = h('dl', { class: 'pf-top' }), tables = h('div', { class: 'pf-groups' });
    const games = choice('Which game', Object.entries(GAMES),
      key => { if (key !== game) { game = key; scope = firstScope(key); paint(); } });
    const scopes = choice('Which hands to count', [['table', 'This table'], ['life', 'All time']],
      key => { scope = key; paint(); });

    function paint() {
      const b = books[game][scope];
      games.mark(game);
      scopes.mark(scope);
      setLabel(style(b, game));
      summary.textContent = note(b, scope, game);
      top.replaceChildren(...headline(b));
      tables.replaceChildren(...groups(b));
    }
    title.textContent = data.name;
    body.replaceChildren(
      h('div', { class: 'pf-bar' }, ...(books.omaha ? [games.el] : []), scopes.el, summary),
      top, tables);
    paint();
  }
  async function open(playerId, roomCode, game) {
    if (!dialog) build();
    const mine = ++request;
    more.hidden = !window.Analysis || playerId !== me?.id;    // everyone sees only their own
    remove.hidden = !roomCode || !canRemove(playerId);        // for the host only
    remove.onclick = async () => {
      const seat = state?.seats.find(x => x.pid === playerId);
      if (!seat || await removePlayer(seat)) dialog.close();
    };
    title.textContent = 'Player stats';
    setLabel('');
    body.replaceChildren(h('p', { class: 'pf-state', role: 'status', text: 'Loading stats\u2026' }));
    if (!dialog.open) dialog.showModal();
    try {
      const query = roomCode ? `?room=${encodeURIComponent(roomCode)}` : '';
      const data = await api(`/api/players/${encodeURIComponent(playerId)}${query}`);
      if (mine === request) render(data, game);
    } catch (error) {
      if (mine !== request) return;
      body.replaceChildren(h('div', { class: 'pf-state', role: 'alert' },
        h('p', { text: `Stats did not load. ${error.message}` }),
        h('button', { type: 'button', class: 'pf-retry', text: 'Try again', onclick: () => open(playerId, roomCode, game) })));
    }
  }

  window.Profile = { open, pct };
})();
