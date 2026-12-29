/* "Your stats": a full page about how you play. Needs h(), api(), $(), num(), card() and state from app.js,
   and PastHands from history.js. The numbers come from analysis.py. */
(() => {
  const DASH = '\u2013', RANKS = 'AKQJT98765432';
  const TABS = [['overview', 'Overview'], ['habits', 'Habits'], ['hands', 'Hands'], ['players', 'Opponents']];
  const size = (v, digits) => Math.abs(v).toLocaleString('en-US', { minimumFractionDigits: digits, maximumFractionDigits: digits });
  const signed = (v, digits = 1) => { const t = size(v, digits); return (Number(t.replace(/,/g, '')) === 0 ? '' : v > 0 ? '+' : '\u2212') + t; };
  const bb = v => `${signed(v)} BB`;
  const tone = v => v >= .05 ? 'an-up' : v <= -.05 ? 'an-down' : '';
  const pct = (a, n) => n ? Math.round(100 * a / n) : null;
  const percent = (a, n) => n ? `${pct(a, n)}%` : DASH;
  const plural = (n, word) => `${num(n)} ${word}${n === 1 ? '' : 's'}`;
  const put = (box, ...parts) => box.replaceChildren(...parts.flat().filter(Boolean));

  function svg(tag, props, ...kids) {
    const el = document.createElementNS('http://www.w3.org/2000/svg', tag);
    for (const [key, v] of Object.entries(props || {})) el.setAttribute(key, v);
    el.append(...kids);
    return el;
  }

  /* ---------- pieces ---------- */

  const box = (title, about, ...kids) => h('section', { class: 'an-card' },
    h('h3', { text: title }), about && h('p', { class: 'an-about', text: about }), ...kids);

  function table(heads, rows) {
    return h('div', { class: 'an-scroll' }, h('table', { class: 'an-table' },
      h('thead', null, h('tr', null, heads.map(t => h('th', { scope: 'col', text: t })))),
      h('tbody', null, rows.map(cells => h('tr', null, cells.map((c, i) =>
        h(i ? 'td' : 'th', i ? null : { scope: 'row' }, c)))))));
  }

  // Bars left and right of a middle line: lost and won.
  function bars(rows) {
    const most = Math.max(1, ...rows.map(r => Math.abs(r.net)));
    return h('ul', { class: 'an-bars' }, rows.map(r => {
      const bar = h('i', { class: r.net < 0 ? 'an-lost' : 'an-won' });
      bar.hidden = Math.abs(r.net) < .05;
      bar.style.width = `${Math.abs(r.net) / most * 50}%`;
      return h('li', null, h('span', { class: 'an-label' }, r.name, h('small', { text: r.note })),
        h('span', { class: 'an-track', 'aria-hidden': 'true' }, bar), h('b', { text: signed(r.net) }));
    }));
  }

  // Where you are against the usual range.
  function meter(x) {
    const value = pct(x.made, x.n);
    const top = Math.min(100, Math.ceil(Math.max(x.high * 1.6, (value || 0) * 1.1, 20) / 10) * 10);
    const usual = h('i', { class: 'an-usual' }), dot = value !== null && h('i', { class: `an-dot ${x.verdict}` });
    usual.style.left = `${x.low / top * 100}%`;
    usual.style.width = `${(x.high - x.low) / top * 100}%`;
    if (dot) dot.style.left = `${Math.min(100, value / top * 100)}%`;
    return h('span', { class: 'an-meter', 'aria-hidden': 'true' }, usual, dot);
  }

  const usualText = x => x.low ? `${x.low} to ${x.high}%` : `up to ${x.high}%`;
  function verdict(x) {
    if (x.verdict === 'early') return ['Too early to say', 'early'];
    if (x.verdict === 'good') return ['Better than usual', 'ok'];
    if (x.verdict === 'ok') return ['In the usual range', 'ok'];
    return [`${x.sure ? '' : 'Maybe '}${x.verdict === 'low' ? 'too low' : 'too high'}`.replace(/^./, c => c.toUpperCase()), x.sure ? 'sure' : 'maybe'];
  }

  // Two lines over the hands played, read with a pointer or the arrow keys.
  function graph(points, series) {
    const H = 240, pad = { l: 46, r: 12, t: 12, b: 26 };
    const tip = h('div', { class: 'an-tip', hidden: true });
    const plot = h('div', { class: 'an-plot', tabindex: '0', role: 'img',
      'aria-label': `${series.map(s => `${s.name}: ${bb(points.at(-1)[s.at])}`).join('. ')}, after ${plural(points.at(-1)[0], 'hand')}. Use the arrow keys to read earlier points.` });
    const legend = h('div', { class: 'an-legend' }, series.map(s => h('span', { class: s.cls }, h('i'), s.name)));
    let width = 0, at = null, x, y, cross;

    function draw() {
      const all = points.flatMap(p => series.map(s => p[s.at])), last = points.at(-1)[0] || 1;
      let low = Math.min(0, ...all), high = Math.max(0, ...all);
      const rough = Math.max(1, high - low) / 4, tens = 10 ** Math.floor(Math.log10(rough));
      const step = [1, 2, 5, 10].map(k => k * tens).find(k => k >= rough);
      low = Math.floor(low / step) * step;
      high = Math.max(low + step, Math.ceil(high / step) * step);
      x = v => pad.l + v / last * (width - pad.l - pad.r);
      y = v => pad.t + (high - v) / (high - low) * (H - pad.t - pad.b);
      const art = svg('svg', { width, height: H, viewBox: `0 0 ${width} ${H}` });
      for (let v = low; v <= high + step / 2; v += step) {
        const zero = Math.abs(v) < step / 2, label = svg('text', { x: pad.l - 8, y: y(v) + 4, 'text-anchor': 'end' });
        label.textContent = zero ? '0' : signed(v, step < 1 ? 1 : 0);
        art.append(svg('line', { x1: pad.l, x2: width - pad.r, y1: y(v), y2: y(v), class: zero ? 'an-zero' : 'an-grid' }), label);
      }
      for (const [v, anchor] of [[0, 'start'], [last, 'end']]) {
        const label = svg('text', { x: x(v), y: H - 6, 'text-anchor': anchor });
        label.textContent = v ? `Hand ${num(v)}` : 'Start';
        art.append(label);
      }
      cross = svg('line', { y1: pad.t, y2: H - pad.b, class: 'an-cross', visibility: 'hidden' });
      art.append(cross);
      for (const s of [...series].reverse()) {
        art.append(svg('path', { class: `an-line ${s.cls}`, d: points.map((p, i) => `${i ? 'L' : 'M'}${x(p[0]).toFixed(1)} ${y(p[s.at]).toFixed(1)}`).join('') }),
          svg('circle', { class: `an-end ${s.cls}`, r: 4, cx: x(last), cy: y(points.at(-1)[s.at]) }));
      }
      plot.replaceChildren(art, tip);
    }

    function read(i) {
      at = i;
      tip.hidden = i === null;
      cross?.setAttribute('visibility', i === null ? 'hidden' : 'visible');
      if (i === null) return;
      const p = points[i], here = x(p[0]);
      cross.setAttribute('x1', here);
      cross.setAttribute('x2', here);
      put(tip, h('small', { text: p[0] ? `After hand ${num(p[0])}` : 'Start' }),
        series.map(s => h('div', { class: s.cls }, h('i'), h('b', { text: bb(p[s.at]) }), h('span', { text: s.name }))));
      tip.style.left = `${Math.max(0, Math.min(width - tip.offsetWidth, here > width / 2 ? here - tip.offsetWidth - 12 : here + 12))}px`;
    }
    const follow = e => {
      const px = e.clientX - plot.getBoundingClientRect().left;
      let best = 0;
      points.forEach((p, i) => { if (Math.abs(x(p[0]) - px) < Math.abs(x(points[best][0]) - px)) best = i; });
      read(best);
    };
    plot.addEventListener('pointermove', follow);
    plot.addEventListener('pointerdown', follow);
    plot.addEventListener('pointerleave', () => read(null));
    plot.addEventListener('blur', () => read(null));
    plot.addEventListener('keydown', e => {
      const way = { ArrowLeft: -1, ArrowRight: 1 }[e.key];
      if (!way) return;
      e.preventDefault();
      read(Math.max(0, Math.min(points.length - 1, (at ?? points.length) + way)));
    });
    new ResizeObserver(([entry]) => {
      const w = Math.floor(entry.contentRect.width);
      if (w && w !== width) { width = w; draw(); read(null); }
    }).observe(plot);
    return h('div', null, legend, plot);
  }

  /* ---------- the four tabs ---------- */

  function focusCard(x, k) {
    const [word, cls] = verdict(x);
    return h('li', { class: 'an-focus' },
      h('div', { class: 'an-focus-top' }, h('span', { class: 'an-count', text: k + 1 }), h('h4', { text: x.title }),
        h('span', { class: `an-tag ${cls}`, text: x.sure ? 'Clear pattern' : 'Early sign' })),
      h('p', { class: 'an-you' }, h('b', { text: percent(x.made, x.n) }), ` ${x.meaning}`),
      meter(x), h('small', { class: 'an-range', text: `Usual range ${usualText(x)}. Based on ${plural(x.n, 'chance')}.` }),
      h('p', { text: x.why }), h('p', { class: 'an-try' }, h('b', { text: 'Try this: ' }), x.fix));
  }

  function luckText(l) {
    if (!l.n) return ['None yet', 'All-ins with cards still to come'];
    const gap = l.won - l.fair;
    return [bb(gap), `${plural(l.n, 'all-in')}: ${gap > .5 ? 'you ran better than average' : gap < -.5 ? 'you ran worse than average' : 'about average'}`];
  }

  function seatNote(p) {
    const parts = [`${plural(p.hands, 'hand')}, ${signed(p.net, 0)} in all`];
    if (p.typical) parts.push(`Typical ${signed(p.typical[0], 0)} to ${signed(p.typical[1], 0)}`);
    if (p.early) parts.push('Too few hands to judge');
    else if (p.margin) parts.push(`Give or take ${num(Math.round(p.margin))}`);
    return parts.join('. ');
  }

  function overview(d) {
    const by = Object.fromEntries(d.habits.map(x => [x.key, x])), good = d.habits.filter(x => x.verdict === 'ok' || x.verdict === 'good');
    const [luck, luckNote] = luckText(d.luck);
    const tile = (name, value, note, cls) => h('div', null, h('dt', { text: name }), h('dd', { class: cls || null, text: value }), h('small', { text: note }));
    return [
      h('dl', { class: 'an-tiles' },
        tile('Result', bb(d.net), `${signed(d.chips, 0)} chips in ${plural(d.hands, 'hand')}`, tone(d.net)),
        tile('Per 100 hands', bb(d.rate), d.margin === null ? 'Needs 30 hands to mean anything'
          : `Your true rate is likely ${signed(d.rate - d.margin, 0)} to ${signed(d.rate + d.margin, 0)}`, tone(d.rate)),
        tile('All-in luck', luck, luckNote),
        tile('Players per hand', size(d.players, 1), 'The usual ranges are set for this')),
      h('section', { class: 'an-block' },
        h('h3', { text: d.focus.length ? 'Work on these first' : 'Nothing stands out yet' }),
        h('p', { class: 'an-about', text: d.focus.length ? 'The habits furthest from how winning players usually play, the costliest first.'
          : d.hands < 50 ? 'Play about 50 hands and the first patterns will show up here.' : 'Every habit with enough hands behind it is in the usual range.' }),
        d.focus.length > 0 && h('ol', { class: 'an-focuses' }, d.focus.map((key, k) => focusCard(by[key], k))),
        good.length > 0 && h('p', { class: 'an-good' }, h('b', { text: 'Already going well: ' }), good.map(x => x.name.toLowerCase()).join(', ') + '.')),
      box('Your results', 'In big blinds. The second line counts every all-in at its average result, so the gap between the lines is luck.',
        graph(d.line, [{ name: 'Your result', at: 1, cls: 'an-one' }, { name: 'With average luck', at: 2, cls: 'an-two' }])),
      h('div', { class: 'an-pair' },
        box('By seat', `Big blinds won or lost per 100 hands. Even good players lose in the blinds, and the button should be your best seat.${d.game === 'holdem' ? ' Typical is a rough guide to what winning players make.' : ''}`,
          bars(d.places.map(p => ({ name: p.name, net: p.rate ?? p.net, note: seatNote(p) })))),
        box('How your hands ended', 'Big blinds won or lost by the way each hand finished.',
          bars(d.ends.map(p => ({ name: p.name, net: p.net, note: plural(p.hands, 'hand') }))))),
      box('With and without showing cards', 'Winning without a showdown comes from betting. Losing a lot there usually means folding too often after putting chips in.',
        graph(d.line, [{ name: 'At showdown', at: 3, cls: 'an-one' }, { name: 'Without showdown', at: 4, cls: 'an-two' }]))
    ];
  }

  function habits(d) {
    const groups = [...new Set(d.habits.map(x => x.group))];
    const kinds = [['Bet or raise', s => (s.bet || 0) + (s.raise || 0), 'an-k1'], ['Call', s => s.call || 0, 'an-k2'],
      ['Check', s => s.check || 0, 'an-k3'], ['Fold', s => s.fold || 0, 'an-k4']];
    const names = ['Before the flop', 'Flop', 'Turn', 'River'], [bets, calls] = d.aggression;
    return [
      box('Your habits', `The shaded part is the usual range for winning players, set for the number of players at your tables. The dot is you. These are rules of thumb${d.game === 'omaha' ? ', and looser for Omaha' : ''}.${d.mixed ? ' You played at tables of different sizes, so these ranges are a mix. Pick a table size above for a fair comparison.' : ''}`,
        groups.map(g => h('div', { class: 'an-group' }, h('h4', { text: g }), h('ul', { class: 'an-habits' }, d.habits.filter(x => x.group === g).map(x => {
          const [word, cls] = verdict(x);
          return h('li', null,
            h('span', { class: 'an-label' }, x.name, h('small', { text: x.meaning })),
            h('b', { text: percent(x.made, x.n) }), meter(x),
            h('span', { class: 'an-note' }, h('span', { class: `an-tag ${cls}`, text: word }), h('small', { text: `${usualText(x)}, ${plural(x.n, 'chance')}` })));
        }))))),
      box('What you do on each street', `After the flop you bet or raise ${calls ? `${size(bets / calls, 1)} times for every call` : `${plural(bets, 'time')} and never call`}. Between 1.5 and 3.5 is usual.`,
        h('div', { class: 'an-legend an-blocks' }, kinds.map(([name, , cls]) => h('span', { class: cls }, h('i'), name))),
        h('ul', { class: 'an-stacks' }, d.streets.map((s, k) => {
          const total = kinds.reduce((sum, [, get]) => sum + get(s), 0);
          return h('li', null, h('span', { class: 'an-label' }, names[k], h('small', { text: plural(total, 'decision') })),
            h('span', { class: 'an-stack', role: 'img', 'aria-label': kinds.map(([name, get]) => `${name} ${percent(get(s), total)}`).join(', ') },
              kinds.map(([name, get, cls]) => {
                const n = get(s);
                if (!n) return null;
                const el = h('i', { class: cls, title: `${name}: ${num(n)} of ${num(total)}, ${percent(n, total)}` }, n / total >= .14 && percent(n, total));
                el.style.flexGrow = n;
                return el;
              })));
        }))),
      h('div', { class: 'an-pair' },
        box('Did your bets take the pot?', 'How often everyone folded, next to how often a pure bluff of that size would need to work. Good hands can bet and be called, so being below is fine if you win when called.',
          d.bets.some(Boolean) ? table(['Street', 'Bets', 'Size', 'All folded', 'Bluff needs'], d.bets.map((b, k) => [names[k + 1],
            b ? num(b.n) : '0', b ? `${b.size}% of pot` : DASH, b ? percent(b.worked, b.n) : DASH, b ? `${b.need}%` : DASH]))
            : h('p', { class: 'an-none', text: 'No bets after the flop yet.' })),
        box('Were your river calls worth it?', 'A call is worth it when you win more often than its price.',
          d.rivers ? [h('div', { class: 'an-versus' },
            h('div', null, h('small', { text: 'You won' }), h('b', { text: percent(d.rivers.won, d.rivers.n) })),
            h('div', null, h('small', { text: 'You needed' }), h('b', { text: `${d.rivers.price}%` })),
            h('div', null, h('small', { text: 'River calls' }), h('b', { text: num(d.rivers.n) }))),
          h('p', { text: d.rivers.n < 10 ? 'Too few calls to judge yet.' : pct(d.rivers.won, d.rivers.n) < d.rivers.price
            ? 'These calls are losing chips. Fold more of your weaker pairs on the river.'
            : pct(d.rivers.won, d.rivers.n) > d.rivers.price + 30 ? 'You win far more often than you need to, so you could call a little more.' : 'These calls are making chips.' })]
            : h('p', { class: 'an-none', text: 'No river calls yet.' })))
    ];
  }

  function handGrid(cards) {
    const said = h('p', { class: 'an-said', 'aria-live': 'polite', text: 'Point at a hand to see how it went.' });
    const say = key => {
      const c = cards[key];
      said.replaceChildren(h('b', { text: key }), c ? ` dealt ${plural(c.hands, 'time')}, played ${percent(c.vpip, c.hands)}, raised ${percent(c.pfr, c.hands)}, result ${bb(c.net)}` : ' not dealt yet');
    };
    const grid = h('div', { class: 'an-grid13', role: 'img', 'aria-label': 'Starting hands, brighter when you play them more often. The table below lists the same hands.' });
    for (let r = 0; r < 13; r++) for (let c = 0; c < 13; c++) {
      const key = r === c ? RANKS[r] + RANKS[c] : r < c ? `${RANKS[r]}${RANKS[c]}s` : `${RANKS[c]}${RANKS[r]}o`;
      const got = cards[key], cell = h('span', { 'data-hand': key, class: got ? 'dealt' : null, text: key.slice(0, 2) });
      if (got) cell.style.setProperty('--share', `${Math.round(100 * got.vpip / got.hands)}%`);
      grid.append(cell);
    }
    const point = e => { const key = e.target.dataset?.hand; if (key) say(key); };
    grid.addEventListener('pointerover', point);
    grid.addEventListener('pointerdown', point);
    return [grid, h('div', { class: 'an-scale' }, h('span', { text: 'Always folded' }), h('i'), h('span', { text: 'Always played' }),
      h('span', { class: 'an-never' }, h('i'), 'Not dealt yet')), said];
  }

  function hands(d) {
    const kinds = Object.entries(d.cards).sort((a, b) => b[1].net - a[1].net);
    const row = ([key, c]) => [key, num(c.hands), percent(c.vpip, c.hands), percent(c.pfr, c.hands), h('span', { class: tone(c.net), text: bb(c.net) })];
    const heads = [d.game === 'holdem' ? 'Hand' : 'Kind of hand', 'Dealt', 'Played', 'Raised', 'Result'];
    return [
      box('Hands worth another look', 'Your biggest losses, then your biggest wins, from 2 big blinds up. Open one to see it street by street, and ask what you would do now.',
        d.review.length ? h('ul', { class: 'an-review' }, d.review.map(x => {
          const mine = x.hand.players.find(p => p.pid === me.id);
          return h('li', null, h('button', { type: 'button', 'data-key': x.id, onclick: () => showHand(x) },
            h('span', { class: 'an-cards' }, mine.cards.map(c => card(c))),
            h('span', { class: 'an-label' }, x.why, h('small', { text: `Table ${x.code}, hand ${num(x.hand.no)}` })),
            h('b', { class: tone(x.net), text: bb(x.net) })));
        })) : h('p', { class: 'an-none', text: 'No big pots yet.' })),
      d.game === 'holdem'
        ? box('Starting hands', 'Suited hands are above the diagonal, unsuited below. A good chart is bright in the top left and dark in the bottom right.', handGrid(d.cards),
          h('details', null, h('summary', { text: 'Show as a table' }), table(heads, kinds.map(row))))
        : box('Starting hands', 'Omaha rewards four cards that work together: two suits, and ranks close to each other.', table(heads, kinds.map(row)))
    ];
  }

  function players(d) {
    return [
      box('Opponents', 'Your result is shared out by who won or lost in the same hand. Tips appear after 20 hands together. Bots of one style count as one opponent.',
        d.others.length ? h('ul', { class: 'an-others' }, d.others.map(o => h('li', null,
          h('span', { class: 'an-label' }, o.name, o.bot && h('i', { text: 'Bot' }), h('small', { text: `${plural(o.hands, 'hand')}, plays ${percent(o.vpip, o.played)}, raises ${percent(o.pfr, o.played)}, goes to showdown ${percent(o.showdowns, o.saw_flop)}` })),
          h('b', { class: tone(o.net), text: bb(o.net) }), o.tip && h('p', { text: o.tip })))) : h('p', { class: 'an-none', text: 'Nobody yet.' })),
      box('Tables', 'The newest first.',
        table(['Table', 'Last played', 'Hands', 'Result', 'Per 100'], d.tables.map(t => [t.code,
          t.at ? new Date(t.at * 1000).toLocaleDateString(undefined, { day: 'numeric', month: 'short' }) : 'Earlier',
          num(t.hands), h('span', { class: tone(t.net), text: bb(t.net) }), t.hands >= 30 ? signed(100 * t.net / t.hands, 0) : DASH])))
    ];
  }

  /* ---------- the page ---------- */

  const DRAW = { overview, habits, hands, players };
  let dialog, main, tabs, filters, turn, data, tab = 'overview', request = 0, watch, scrolled = 0;
  const want = { game: '', who: '', last: '', size: '' };

  function build() {
    const tabButton = ([key, text]) => h('button', { type: 'button', role: 'tab', id: `an-tab-${key}`, 'aria-controls': 'an-main', text, onclick: () => { tab = key; paint(); dialog.scrollTop = 0; } });
    dialog = h('dialog', { class: 'an-dialog', 'aria-labelledby': 'an-title' },
      h('div', { class: 'an-head' },
        h('div', { class: 'an-bar' }, h('h2', { id: 'an-title', text: 'Your stats' }),
          turn = h('button', { type: 'button', class: 'main', hidden: true, text: 'Your turn. Back to the table', onclick: () => dialog.close() }),
          h('button', { type: 'button', autofocus: true, text: 'Close', onclick: () => dialog.close() })),
        tabs = h('div', { class: 'tabs an-tabs', role: 'tablist' }, TABS.map(tabButton))),
      h('div', { class: 'an-page' }, filters = h('div', { class: 'an-filters' }),
        main = h('div', { class: 'an-main', id: 'an-main', role: 'tabpanel' })));
    dialog.addEventListener('close', () => { request++; clearInterval(watch); });
    tabs.addEventListener('keydown', e => {
      const way = { ArrowLeft: -1, ArrowRight: 1 }[e.key];
      if (!way) return;
      const k = (TABS.findIndex(t => t[0] === tab) + way + TABS.length) % TABS.length;
      tabs.children[k].click();
      tabs.children[k].focus();
    });
    document.body.append(dialog);
  }

  function drawFilters() {
    const pick = (name, key, options, on) => h('div', { class: 'pf-switch', role: 'group', 'aria-label': name }, options.map(([v, text]) =>
      h('button', { type: 'button', 'data-key': key + v, 'aria-pressed': String(v === on), text, onclick: () => { want[key] = v; load(); } })));
    keepFocus(filters, () => put(filters,
      pick('Which hands', 'last', [['', 'All hands'], ['200', 'Last 200'], ['50', 'Last 50']], want.last),
      pick('Which game', 'game', [['holdem', "Hold'em"], ['omaha', 'Omaha']], data.game),
      pick('Against whom', 'who', [['', 'Everyone'], ['people', 'People only'], ['bots', 'With bots']], want.who),
      pick('How many players', 'size', [['', 'Any table'], ['two', 'One-on-one'], ['few', '3 to 5'], ['many', '6 or more']], want.size)));
  }

  function paint() {
    [...tabs.children].forEach((b, k) => { const on = TABS[k][0] === tab; b.setAttribute('aria-selected', String(on)); b.tabIndex = on ? 0 : -1; });
    main.setAttribute('aria-labelledby', `an-tab-${tab}`);
    filters.hidden = !data;
    if (!data) return;
    drawFilters();
    if (data.hands) return put(main, DRAW[tab](data));
    const total = data.stored.holdem.concat(data.stored.omaha).reduce((a, b) => a + b);
    put(main, h('div', { class: 'an-empty' }, h('h3', { text: total ? 'No hands like that yet' : 'No finished hands yet' }),
      h('p', { text: total ? 'Choose another game, table size or other opponents above.' : 'Play a few hands and come back. Every hand from now on is kept for this page, and only you can see it.' })));
  }

  function showHand(x) {
    scrolled = dialog.scrollTop;
    const back = () => { paint(); dialog.scrollTop = scrolled; main.querySelector(`[data-key="${x.id}"]`)?.focus({ preventScroll: true }); };
    filters.hidden = true;
    put(main, h('div', { class: 'an-hand' }, h('button', { type: 'button', onclick: back }, 'Back to your hands'),
      h('p', { class: 'an-try', text: x.why }), h('div', { class: 'ph-body' }, PastHands.detail(x.hand, me.id))));
    dialog.scrollTop = 0;
    main.querySelector('h3')?.focus({ preventScroll: true });
  }

  async function load() {
    const mine = ++request;
    main.classList.add('an-busy');
    try {
      const got = await api(`/api/analysis?${new URLSearchParams(want)}`);
      if (mine !== request) return;
      data = got;
      paint();
    } catch (e) {
      if (mine !== request) return;
      put(main, h('div', { class: 'an-empty', role: 'alert' }, h('h3', { text: 'Your stats did not load' }), h('p', { text: e.message }),
        h('button', { type: 'button', text: 'Try again', onclick: load })));
    }
    main.classList.remove('an-busy');
  }

  function open() {
    if (!dialog) build();
    data = null;
    tab = 'overview';
    Object.assign(want, { game: state?.game || '', who: '', last: '', size: '' });
    put(main, h('p', { class: 'an-empty', role: 'status', text: 'Going through your hands\u2026' }));
    paint();
    dialog.showModal();
    dialog.scrollTop = 0;
    const look = () => { turn.hidden = !state?.legal; };
    look();
    watch = setInterval(look, 500);
    load();
  }

  window.Analysis = { open };
})();
