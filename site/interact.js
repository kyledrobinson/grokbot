(() => {
  'use strict';
  const GB = window.__gb;
  if (!GB || GB._loaded) return;
  GB._loaded = true;
  const { D, C, GAMES, $, esc, chip, ymd, timeET, words, rawEv, putRows, fetchLeague, updateFreshnessUI } = GB;
  const TZ = 'America/Toronto';
  const LG = { nfl: ['NFL', 'football/nfl', 'nfl'], cfb: ['College football (FBS)', 'football/college-football', 'college-football'], nba: ['NBA', 'basketball/nba', 'nba'], nhl: ['NHL', 'hockey/nhl', 'nhl'] };
  const F_DOW = new Intl.DateTimeFormat('en-US', { timeZone: TZ, weekday: 'short' });
  const F_DAY = new Intl.DateTimeFormat('en-US', { timeZone: TZ, weekday: 'short', month: 'short', day: 'numeric' });
  const DAYS = [];
  for (let i = 0, t = Date.now(); i < 8; i++) {
    const d = new Date(t + i * 86400000), dow = F_DOW.format(d);
    DAYS.push({ key: ymd(d), dow, label: F_DAY.format(d) });
    if (dow === 'Sun') break;
  }
  const TODAY = DAYS[0].key;
  const SUNDAY = DAYS[DAYS.length - 1].dow === 'Sun' ? DAYS[DAYS.length - 1].key : null;

  let snapP = null;
  GB.fallbackSnap = lg => {
    if (!snapP) {
      snapP = fetch('data/sports/schedule_snapshot.psv').then(r => { if (!r.ok) throw 0; return r.text(); }).then(txt => {
        const R = [], n = Date.now();
        for (const l of txt.split('\n')) {
          if (!l || l[0] === '#') continue;
          const c = l.split('|'), ms = Date.parse(c[2]), an = c[3] + ' ' + c[5], hn = c[4] + ' ' + c[6];
          R.push({ lg: c[0], id: c[1], t: c[2], ms, day: ymd(new Date(ms)), a: c[3], h: c[4], an, hn, aw: new Set(words(an)), hw: new Set(words(hn)), line: c[7], ou: c[8], mla: c[9], mlh: c[10], state: ms > n ? 'pre' : 'unknown', det: '', live: false });
        }
        return R;
      }).catch(() => []);
    }
    return snapP.then(all => { const R = all.filter(r => r.lg === lg); putRows(lg, R); return R; });
  };
  function getEV() {
    const out = [];
    for (const lg in rawEv) for (const id in rawEv[lg]) out.push(rawEv[lg][id]);
    return out.sort((x, y) => x.ms - y.ms);
  }

  // Inject interaction-only CSS once (using shared Obsidian tokens) + attach 9-gate rule tooltips
  const stEl = document.createElement('style');
  stEl.textContent = '.pick.sel{background:var(--cyan);border-color:var(--cyan);color:var(--btn-ink);font-weight:700}#pickbar{position:fixed;left:0;right:0;bottom:0;background:var(--card);border-top:1px solid var(--border-hi);padding:8px 12px calc(8px + env(safe-area-inset-bottom));display:flex;gap:8px;align-items:center;justify-content:center;box-shadow:var(--shadow);z-index:9;contain:layout style}#pickbar[hidden]{display:none}#pickbtns{display:flex;flex-wrap:wrap;gap:6px;flex:1;max-width:760px}.sendall{flex:1;text-align:center;background:var(--emerald);color:var(--btn-ink);font-weight:700;padding:10px;border-radius:8px;text-decoration:none;min-width:140px}#btable tr.det td{background:var(--surface-sub);cursor:default}#btable tr.det table{font-size:.8rem}.day{font-weight:700;margin:10px 0 2px;color:var(--text)}.lg{font-size:.76rem;font-weight:700;color:var(--muted);letter-spacing:.05em;margin:8px 0 0;font-family:var(--mono)}.chip.t-established{background:var(--cyan-bg);color:var(--cyan);border-color:var(--cyan-bd)}';
  (document.head || document.documentElement).appendChild(stEl);
  const GATE_HELP = ['bars at cutoff, no gaps, Binance vs Coinbase within 0.35%, cost quote present', 'cautious net EV after stressed costs above $0', 'conformal set is one direction and coverage is on target', 'calibrated probability reliably above base rate', 'top-class margin above its 75th percentile, in the trade direction', 'sub-models agree (below median disagreement)', 'uphill momentum score and slope past threshold with the 1h trend (regime)', 'inside 06:00–11:45 ET, planned loss ≤ 2% of $50, ≤ 2×', 'gain over current position clears switch cost plus hysteresis buffer'];
  document.querySelectorAll('table.gates thead th.c').forEach((th, i) => { if (GATE_HELP[i]) th.title = GATE_HELP[i]; });

  // ---------- lazy <details> hydration ----------
  let lazyP = null, trackP = null;
  const getLazy = () => lazyP || (lazyP = fetch('data/site/sports_lazy.json').then(r => { if (!r.ok) throw new Error(r.status); return r.json(); }));
  const getTrack = () => trackP || (trackP = fetch('data/crypto/box_summary.json').then(r => { if (!r.ok) throw new Error(r.status); return r.json(); }));
  const tbl = (head, rows, klass) => {
    const th = head.map(h => '<th' + (h[1] ? ' class="' + h[1] + '"' : '') + '>' + h[0] + '</th>').join('');
    const tb = rows.map(r => '<tr>' + r.map((v, i) => '<td' + (head[i][1] ? ' class="' + head[i][1] + '"' : '') + '>' + v + '</td>').join('') + '</tr>').join('');
    return '<div class="tw"><table' + (klass ? ' class="' + klass + '"' : '') + '><thead><tr>' + th + '</tr></thead><tbody>' + tb + '</tbody></table></div>';
  };
  const VERDICT = { follow: ['FOLLOW', 'good'], fade: ['FADE', 'bad'], neutral: ['NEUTRAL', 'neutral'], small: ['small sample', 'warn'] };
  const vchip = (v, g) => { const x = VERDICT[v] || VERDICT.small; return chip(x[0], x[1]) + (g != null ? ' <span class="muted">' + g + ' graded</span>' : ''); };
  const pc = x => x == null ? '–' : (x < 0 ? '−' : '') + Math.abs(x * 100).toFixed(0) + '%';
  const cl = x => x > 0 ? 'pos' : x < 0 ? 'neg' : '';
  const wl = (w, l) => (w || l) ? w + '-' + l : '–';
  const money = x => x == null ? '–' : (x < 0 ? '−$' : x > 0 ? '+$' : '$') + Math.abs(x).toFixed(2);
  const xHref = p => p ? (p.startsWith('https://') ? p : 'https://x.com/' + p) : null;
  const BET_HEAD = [['#', 'n'], ['Bettor', ''], ['Graded', 'n'], ['W-L', 'n'], ['Win', 'n'], ['ROI', 'n'], ['CLV', 'n hide-s'], ['Against crowd W-L', 'n'], ['Fade W-L · ROI', 'n hide-s'], ['Verdict', ''], ['Sports', 'hide-s'], ['Last', 'n hide-s']];

  function bettorCells(rank, b, o) {
    const href = xHref(b.x);
    const nm = href ? '<a href="' + esc(href) + '" target="_blank">' + esc(b.name) + '</a>'
      : esc(b.name) + (b.kind === 'kyle' ? ' <span class="tag">you</span>' : b.kind === 'kyle_seed' ? ' <span class="tag">seeded</span>' : b.kind === 'sc' ? ' <span class="tag">agent</span>' : '');
    return [rank, nm, o.g, o.w + '-' + o.l + (o.p ? '-' + o.p : ''), pc(o.wp),
      '<span class="' + cl(o.roi) + '">' + pc(o.roi) + '</span>',
      o.clv == null ? '–' : '<span class="' + cl(o.clv) + '">' + (o.clv > 0 ? '+' : '') + o.clv.toFixed(2) + '¢</span>',
      wl(o.aw, o.al), o.froi != null ? o.fw + '-' + o.fl + ' <span class="' + cl(o.froi) + '">' + pc(o.froi) + '</span>' : '–',
      vchip(o.v), o.sp.join(' ').toUpperCase(), (o.last || '').slice(5)];
  }

  GB.onDetailsOpen = d => {
    if (d.dataset.done) return;
    d.dataset.done = '1';
    const body = d.querySelector('.inf-body,.lz-body,.sb-body,.tr-body');
    if (!body) return;
    if (d.dataset.inf) {
      fetch('data/site/crypto_states_infeasible.json').then(r => r.json()).then(j => {
        const rows = j.rows.map(r => [r[0], esc(r[1]), r[2], r[3], r[4], r[5], 'no (over 1 position)']);
        body.innerHTML = tbl([['#', 'n'], ['State', ''], ['J (bp)', 'n'], ['Net μ (bp)', 'n'], ['σ (bp)', 'n'], ['ES95 (bp)', 'n'], ['Feasible', '']], rows, 'states');
      }).catch(() => { d.dataset.done = ''; body.innerHTML = '<p class="muted">Could not load infeasible states.</p>'; });
    } else if (d.dataset.lazy) {
      const k = d.dataset.lazy;
      getLazy().then(j => {
        if (k === 'sc') {
          body.innerHTML = tbl([['Asset', ''], ['P up >+0.5%', 'n'], ['P range', 'n'], ['P down', 'n'], ['Conformal set', ''], ['Target', 'n']], j.sc);
        } else if (k === 'pend') {
          const rows = j.pend.map(p => [p[1] ? '<a href="' + esc(xHref(p[1])) + '" target="_blank">' + esc(p[0]) + '</a>' : esc(p[0]),
            esc(p[2]) + ' <span class="tag">' + p[3].toUpperCase() + '</span>', '<b>' + esc(p[4]) + '</b>', p[5] + '¢', esc(p[6]), vchip(p[7], p[8])]);
          body.innerHTML = rows.length ? tbl([['Bettor', ''], ['Game', ''], ['Pick', ''], ['Price', 'n'], ['Made (ET)', 'n hide-s'], ['Verdict', '']], rows) : '<p class="muted">None.</p>';
        } else if (k === 'done') {
          const rows = j.done.map(x => [esc(x[0]), x[8] ? '<a href="' + esc(xHref(x[8])) + '" target="_blank">' + esc(x[1]) + '</a>' : esc(x[1]),
            esc(x[2]) + ' <span class="tag">' + x[3].toUpperCase() + '</span>', esc(x[4]), x[5] + '¢',
            '<span class="' + (x[6] === 'W' ? 'pos' : x[6] === 'L' ? 'neg' : '') + '">' + esc(x[6]) + '</span>',
            '<span class="' + cl(x[7]) + '">' + money(x[7]) + '</span>']);
          body.innerHTML = tbl([['Date', 'n'], ['Bettor', ''], ['Game', ''], ['Pick', ''], ['Price', 'n'], ['Result', 'n'], ['P&amp;L ($10)', 'n']], rows);
        }
      }).catch(() => { d.dataset.done = ''; body.innerHTML = '<p class="muted">Could not load records.</p>'; });
    } else if (d.dataset.sb) {
      const s = d.dataset.sb;
      getLazy().then(j => {
        const list = (j.sb && j.sb[s]) || [];
        body.innerHTML = tbl(BET_HEAD, list.map((x, idx) => bettorCells(idx + 1, { name: x[0], kind: x[1], x: x[2] }, unpackO(x[3]))));
      }).catch(() => { d.dataset.done = ''; body.innerHTML = '<p class="muted">Could not load leaderboard.</p>'; });
    } else if (d.dataset.track) {
      const n = +d.dataset.track;
      getTrack().then(j => {
        const sec = (j.sections || []).find(s => s.n === n);
        body.innerHTML = sec ? sec.html : '<p class="muted">No data.</p>';
      }).catch(() => { d.dataset.done = ''; body.innerHTML = '<p class="muted">Could not load track record.</p>'; });
    }
  };

  // ---------- schedule UI (Tier 2 Today + Tier 3 lazy Sunday/Week) ----------
  let schedInit = false, view = 'today', loadedSun = false, loadedWeek = false;
  function rowsFor(list) {
    const tids = GB.getTrackedIds();
    let h = '';
    Object.keys(LG).forEach(lg => {
      const L = list.filter(e => e.lg === lg);
      if (!L.length) return;
      h += '<div class="lg">' + LG[lg][0].toUpperCase() + ' · ' + L.length + (L[0].live ? '' : ' ' + chip('snapshot', 'warn')) + '</div><div class="tw"><table><thead><tr><th class="n">Start (ET)</th><th>Matchup</th><th class="n">Line</th><th class="n">Total</th><th class="n hide-s">Moneyline (away / home)</th><th>Status</th></tr></thead><tbody>';
      L.forEach(e => {
        const st = e.state === 'pre' ? '' : e.state === 'in' ? chip('LIVE', 'good') + ' ' + esc(e.sa + '–' + e.sh + ' ' + (e.det || '')) : e.state === 'post' ? 'Final ' + esc(e.sa + '–' + e.sh) : chip('check live', 'warn');
        h += '<tr><td class="n">' + timeET(e.t) + '</td><td><a href="https://www.espn.com/' + LG[lg][2] + '/game/_/gameId/' + e.id + '" target="_blank">' + esc(e.a) + ' at ' + esc(e.h) + '</a>' + (tids.has(e.id) ? ' <span class="tag pk">tracked</span>' : '') +
          '</td><td class="n">' + (esc(e.line) || '<span class="muted">not posted</span>') + '</td><td class="n">' + esc(e.ou) + '</td><td class="n hide-s">' + (e.mla ? esc(e.mla + ' / ' + e.mlh) : '') + '</td><td>' + st + '</td></tr>';
      });
      h += '</tbody></table></div>';
    });
    return h;
  }
  function renderSched() {
    const EV = getEV(), by = Object.create(null);
    let weekCnt = 0;
    for (let i = 0; i < EV.length; i++) {
      const e = EV[i];
      (by[e.day] = by[e.day] || []).push(e);
      if (e.day >= TODAY) weekCnt++;
    }
    const tabs = [['today', 'Today · ' + DAYS[0].label + ' (' + (by[TODAY] || []).length + ')']];
    if (SUNDAY && SUNDAY !== TODAY) tabs.push(['sunday', 'Next Sunday · ' + DAYS[DAYS.length - 1].label + (loadedSun || loadedWeek ? ' (' + (by[SUNDAY] || []).length + ')' : '')]);
    tabs.push(['week', 'All through Sunday' + (loadedWeek ? ' (' + weekCnt + ')' : '')]);
    $('sched-tabs').innerHTML = tabs.map(t => '<button type="button" data-v="' + t[0] + '"' + (view === t[0] ? ' class="on"' : '') + '>' + esc(t[1]) + '</button>').join('');
    let h = '';
    if (view === 'week') {
      DAYS.forEach(d => {
        if (!(by[d.key] || []).length) return;
        h += '<div class="day">' + esc(d.label) + (d.key === TODAY ? ' ' + chip('TODAY', 'good') : '') + (d.key === SUNDAY ? ' ' + chip('SUNDAY SLATE', 't-established') : '') + '</div>' + rowsFor(by[d.key]);
      });
    } else {
      const k = view === 'sunday' ? SUNDAY : TODAY;
      h = (by[k] || []).length ? rowsFor(by[k]) : '<p class="muted">No games on this day.</p>';
    }
    $('sched-body').innerHTML = h || '<p class="muted">No games found.</p>';
  }
  GB.onData = () => { if (schedInit) renderSched(); };
  GB.initSched = () => {
    if (schedInit) return;
    schedInit = true;
    renderSched();
    // Tier 2: fetch Today only for leagues not yet loaded (max 4 requests total vs 28)
    const jobs = Object.keys(LG).map(lg => fetchLeague(lg, (lg === 'nfl' || lg === 'cfb') ? '' : TODAY));
    Promise.all(jobs).then(() => { updateFreshnessUI(); renderSched(); });
  };
  GB.onSchedTab = v => {
    view = v;
    GB.initSched();
    renderSched();
    if (v === 'sunday' && SUNDAY && !loadedSun) {
      loadedSun = true;
      const jobs = ['nba', 'nhl'].map(lg => fetchLeague(lg, SUNDAY));
      Promise.all(jobs).then(() => { updateFreshnessUI(); renderSched(); });
    } else if (v === 'week' && !loadedWeek) {
      loadedWeek = loadedSun = true;
      const jobs = [];
      DAYS.slice(1).forEach(d => ['nba', 'nhl'].forEach(lg => jobs.push(fetchLeague(lg, d.key))));
      Promise.all(jobs).then(() => { updateFreshnessUI(); renderSched(); });
    }
  };

  // ---------- bettor table (sharded index + paginated + O(1) pick shards) ----------
  const KIND_MAP = ['x', 'kyle', 'kyle_seed', 'sc'];
  const V_MAP = ['follow', 'fade', 'neutral', 'small'];
  function unpackO(a) {
    return { g: a[0], w: a[1], l: a[2], p: a[3], wp: a[4], roi: a[5], clv: a[6], aw: a[7], al: a[8], fw: a[9], fl: a[10], froi: a[11], v: V_MAP[a[12]], sp: a[13], last: a[14] };
  }
  function unpackB(row) {
    const o = unpackO(row[4]);
    const sports = Object.create(null);
    if (row[5]) Object.keys(row[5]).forEach(s => { sports[s] = unpackO(row[5][s]); });
    else o.sp.forEach(s => { sports[s] = o; });
    const name = row[1];
    return { i: row[0], name, nameLc: name.toLowerCase(), sortName: name.toLowerCase().replace(/^@/, ''), kind: KIND_MAP[row[2]] || 'x', x: row[3] || null, o, sports };
  }

  let B_ALL = null, B_VERD = null, allP = null, verdP = null, pageLim = 15, sortK = null, sortDir = -1, debT = null;
  const pickShards = Object.create(null);
  const q = $('bq'), fs = $('bsport'), ft = $('btier'), more = $('bmore');
  const SORT_COLS = [['rank', 'n', '#'], ['name', '', 'Bettor'], ['g', 'n', 'Graded'], ['wl', 'n', 'W-L'], ['wp', 'n', 'Win'], ['roi', 'n', 'ROI'],
    ['clv', 'n hide-s', 'CLV'], ['aw', 'n', 'Against crowd W-L'], ['froi', 'n hide-s', 'Fade W-L · ROI'], ['v', '', 'Verdict'], ['sp', 'hide-s', 'Sports'], ['last', 'n hide-s', 'Last']];
  const VORD = { follow: 0, fade: 1, neutral: 2, small: 3 };
  const tierRank = g => g >= C.trusted_min ? 0 : g >= C.verdict_min ? 1 : 2;
  const needFull = () => !!(q.value.trim() || !ft.value || ft.value === 'small' || pageLim > 44);
  function loadBettors() {
    if (B_ALL) return Promise.resolve(B_ALL);
    if (!needFull()) {
      if (B_VERD) return Promise.resolve(B_VERD);
      return verdP || (verdP = fetch('data/site/bettors_verdicted.json').then(r => { if (!r.ok) throw new Error(r.status); return r.json(); }).then(j => (B_VERD = j.B.map(unpackB))));
    }
    return allP || (allP = fetch('data/site/bettors_index.json').then(r => { if (!r.ok) throw new Error(r.status); return r.json(); }).then(j => (B_ALL = j.B.map(unpackB))));
  }
  function loadPickShard(bi) {
    const sh = bi & 15;
    if (!pickShards[sh]) {
      pickShards[sh] = fetch('data/site/picks_' + sh + '.json').then(r => { if (!r.ok) throw new Error(r.status); return r.json(); });
    }
    return pickShards[sh];
  }
  function picksHtml(shard, bi) {
    const s = fs.value, list = (shard.P && shard.P[String(bi)]) || [];
    const rows = s ? list.filter(p => shard.G[p[0]][1] === s) : list;
    let h = '<div class="tw"><table><thead><tr><th>Made</th><th>Game</th><th>Side</th><th class="n">Price</th><th class="n">Result</th><th class="n">P&amp;L</th><th>Crowd</th><th>Post</th></tr></thead><tbody>';
    rows.forEach(p => {
      const g = shard.G[p[0]], u = xHref(p[6]);
      h += '<tr><td>' + esc(p[1]) + '</td><td>' + esc(g[0]) + ' <span class="tag">' + g[1].toUpperCase() + '</span></td><td>' + esc(p[2]) + '</td><td class="n">' + p[3] + '¢</td><td class="n ' + (p[4] === 'W' ? 'pos' : p[4] === 'L' ? 'neg' : '') + '">' + (p[4] || 'pending') +
        '</td><td class="n ' + cl(p[5]) + '">' + money(p[5]) + '</td><td>' + (p[7] === 'a' ? 'against' : p[7] === 'w' ? 'with' : '') + '</td><td>' + (u ? '<a href="' + esc(u) + '" target="_blank">X post</a>' : '') + '</td></tr>';
    });
    return h + '</tbody></table></div>';
  }
  function wireHeaders() {
    const tr = document.querySelector('#btable thead tr');
    if (!tr || tr.dataset.wired) return;
    tr.dataset.wired = '1';
    tr.innerHTML = SORT_COLS.map(c => {
      const ar = sortK === c[0] ? (sortDir > 0 ? ' ▲' : ' ▼') : '';
      return '<th class="' + c[1] + '" data-k="' + c[0] + '" style="cursor:pointer" title="Sort by ' + c[2] + '">' + c[2] + ar + '</th>';
    }).join('');
  }
  function updateHeaders() {
    wireHeaders();
    document.querySelectorAll('#btable thead th[data-k]').forEach((th, idx) => {
      const c = SORT_COLS[idx];
      th.textContent = c[2] + (sortK === c[0] ? (sortDir > 0 ? ' ▲' : ' ▼') : '');
    });
  }
  function cmpVal(r, k) {
    const b = r[0], o = r[1];
    if (k === 'name') return b.sortName;
    if (k === 'wl') return o.w - o.l;
    if (k === 'aw') return o.aw + o.al ? o.aw / (o.aw + o.al) : null;
    if (k === 'v') return VORD[o.v];
    if (k === 'sp') return o.sp.join(' ');
    if (k === 'last') return o.last || '';
    return o[k];
  }
  function renderB(list) {
    updateHeaders();
    const s = fs.value, t = ft.value, k = q.value.trim().toLowerCase(), L = [];
    for (let i = 0; i < list.length; i++) {
      const b = list[i], o = s ? b.sports[s] : b.o;
      if (!o || !o.g) continue;
      if (t && o.v !== t) continue;
      if (k && b.nameLc.indexOf(k) < 0) continue;
      L.push([b, o]);
    }
    const defCmp = (x, y) => tierRank(x[1].g) - tierRank(y[1].g) || (y[1].roi == null ? -9 : y[1].roi) - (x[1].roi == null ? -9 : x[1].roi) || y[1].g - x[1].g;
    if (!sortK || sortK === 'rank') L.sort((x, y) => (sortK === 'rank' ? sortDir : 1) * defCmp(x, y));
    else L.sort((x, y) => {
      const a = cmpVal(x, sortK), b = cmpVal(y, sortK);
      if (a == null && b == null) return defCmp(x, y);
      if (a == null) return 1; if (b == null) return -1;
      const d = typeof a === 'string' ? a.localeCompare(b) : a - b;
      return d ? d * sortDir : defCmp(x, y);
    });
    const lim = Math.min(pageLim, L.length);
    let h = '';
    for (let j = 0; j < lim; j++) {
      const cells = bettorCells(j + 1, L[j][0], L[j][1]);
      h += '<tr data-i="' + L[j][0].i + '">' + cells.map((v, ci) => '<td' + (BET_HEAD[ci][1] ? ' class="' + BET_HEAD[ci][1] + '"' : '') + '>' + v + '</td>').join('') + '</tr>';
    }
    document.querySelector('#btable tbody').innerHTML = h || '<tr><td colspan="12" class="muted">Nobody matches these filters.</td></tr>';
    $('bcount').textContent = 'Showing ' + lim + ' of ' + L.length + (s ? ' in ' + s.toUpperCase() : '') + '. Tap a row for picks; click any column to sort.';
    more.textContent = lim >= L.length ? (L.length > 15 ? 'Show top 15' : 'All shown') : 'Show 50 more (' + (L.length - lim) + ' left)';
    more.disabled = L.length <= 15 && lim >= L.length;
  }
  const failB = () => { $('bcount').innerHTML = chip('could not load bettors index', 'bad') + ' Open over http(s).'; };
  const refreshB = () => loadBettors().then(renderB).catch(failB);

  GB.onBettorEvt = e => {
    const t = e.target;
    if (e.type === 'input' && t === q) { clearTimeout(debT); pageLim = 50; debT = setTimeout(refreshB, 150); return; }
    if (e.type === 'change' && (t === fs || t === ft)) { pageLim = 50; refreshB(); return; }
    if (e.type === 'click') {
      if (t === more) { pageLim = (more.textContent === 'Show top 15') ? 15 : pageLim + 50; refreshB(); return; }
      const th = t.closest ? t.closest('#btable thead th') : null;
      if (th) {
        wireHeaders();
        const k = th.dataset.k;
        if (k) { sortDir = sortK === k ? -sortDir : (k === 'name' || k === 'rank' || k === 'v' || k === 'sp' ? 1 : -1); sortK = k; refreshB(); }
        return;
      }
      const tr = t.closest ? t.closest('#btable tbody tr') : null;
      if (tr && !tr.classList.contains('det') && !(t.closest && t.closest('a'))) {
        const next = tr.nextElementSibling;
        if (next && next.classList.contains('det')) { next.remove(); return; }
        const bi = +tr.dataset.i;
        tr.insertAdjacentHTML('afterend', '<tr class="det"><td></td><td colspan="11"><span class="muted">Loading picks…</span></td></tr>');
        const detCell = tr.nextElementSibling.children[1];
        loadPickShard(bi).then(sh => { detCell.innerHTML = picksHtml(sh, bi); }).catch(() => { detCell.innerHTML = '<span class="muted">Could not load picks.</span>'; });
      }
    }
  };
  wireHeaders();

  // ---------- paper calls by email (exact byte-identical PICK v1 format) ----------
  const sel = Object.create(null), LIMIT = 1900, TO = 'robinson@mail.grokbot.com', bar = $('pickbar'), pbox = $('pickbtns');
  const gameById = Object.create(null);
  GAMES.forEach(g => { gameById[g.id] = g; });
  const F_PICK = new Intl.DateTimeFormat('en-US', { timeZone: 'America/Toronto', weekday: 'short', hour: 'numeric', minute: '2-digit' });
  function buildPickMeta(gid, k) {
    const g = gameById[gid];
    const st = F_PICK.format(new Date(g.startMs)).replace(',', '');
    if (k === 'u') {
      return {
        k: 'u',
        r: 'Unsure: ' + g.sides[0].team + ' vs ' + g.sides[1].team + ' (' + st + ')',
        m: 'PICK v1 | sport=' + g.sport + ' | game_id=' + g.id + ' | side=UNSURE | team= | price= | shown_at=' + g.pa
      };
    }
    const si = +k, s = g.sides[si], o = g.sides[1 - si];
    return {
      k: String(si),
      r: s.team + ' to win vs ' + o.team + ', ' + s.pm + 'c (' + st + ')',
      m: 'PICK v1 | sport=' + g.sport + ' | game_id=' + g.id + ' | side=' + s.code.toUpperCase() + ' | team=' + s.team + ' | price=' + s.pm + ' | shown_at=' + g.pa
    };
  }
  function mailUrl(items, part, parts) {
    const subj = 'PICKS ' + GB.ymd(new Date()) + ' (' + items.length + ')' + (parts > 1 ? ' ' + part + ' of ' + parts : '');
    const body = ['Paper picks (no real money)', ''];
    items.forEach((it, i) => { body.push((i + 1) + '. ' + it.r, it.m, ''); });
    return 'mailto:' + TO + '?subject=' + encodeURIComponent(subj) + '&body=' + encodeURIComponent(body.join('\r\n'));
  }
  function chunks(items) {
    const out = []; let cur = [];
    items.forEach(it => { const t = cur.concat([it]); if (cur.length && mailUrl(t, 9, 9).length > LIMIT) { out.push(cur); cur = [it]; } else cur = t; });
    if (cur.length) out.push(cur);
    return out;
  }
  function renderPicks() {
    const items = Object.keys(sel).map(k => sel[k]);
    document.querySelectorAll('button.pick[data-k]').forEach(btn => {
      const tr = btn.closest('tr[data-game]'), s = tr && sel[tr.dataset.game];
      btn.classList.toggle('sel', !!(s && s.k === btn.dataset.k));
    });
    pbox.innerHTML = '';
    if (!items.length) { bar.hidden = true; return; }
    bar.hidden = false;
    const cs = chunks(items);
    cs.forEach((c, i) => {
      const a = document.createElement('a');
      a.className = 'sendall';
      a.href = mailUrl(c, i + 1, cs.length);
      a.textContent = cs.length > 1 ? 'Email picks ' + (i + 1) + ' of ' + cs.length + ' (' + c.length + ')' : 'Email all picks (' + items.length + ')';
      pbox.appendChild(a);
    });
  }
  GB.onPickClick = btn => {
    const tr = btn.closest('tr[data-game]');
    if (!tr) return;
    const gid = tr.dataset.game, k = btn.dataset.k;
    if (sel[gid] && sel[gid].k === k) delete sel[gid];
    else sel[gid] = buildPickMeta(gid, k);
    renderPicks();
  };
  const clr = $('pickclear');
  if (clr) clr.addEventListener('click', () => { Object.keys(sel).forEach(k => delete sel[k]); renderPicks(); });
})();
