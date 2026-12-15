(function () {
  'use strict';
  var D = JSON.parse(document.getElementById('gb-data').textContent);
  var TZ = 'America/Toronto', ESPN = 'https://site.api.espn.com/apis/site/v2/sports/';
  var LG = { nfl: ['NFL', 'football/nfl', 'nfl'], cfb: ['College football (FBS)', 'football/college-football', 'college-football'], nba: ['NBA', 'basketball/nba', 'nba'], nhl: ['NHL', 'hockey/nhl', 'nhl'] };
  var $ = function (id) { return document.getElementById(id); };
  function esc(s) { return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]; }); }
  function fmt(d, o) { return new Intl.DateTimeFormat('en-US', Object.assign({ timeZone: TZ }, o)).format(d); }
  function ymd(d) { return new Intl.DateTimeFormat('en-CA', { timeZone: TZ, year: 'numeric', month: '2-digit', day: '2-digit' }).format(d); }
  function timeET(iso) { return fmt(new Date(iso), { hour: 'numeric', minute: '2-digit' }); }
  function chip(t, k) { return '<span class="chip ' + k + '">' + esc(t) + '</span>'; }
  function mins(iso) { return (Date.now() - new Date(iso).getTime()) / 60000; }
  function ageText(m) { return m < 1 ? 'just now' : m < 90 ? Math.round(m) + ' min old' : m < 2880 ? (m / 60).toFixed(1) + ' h old' : Math.round(m / 1440) + ' days old'; }

  // ---------- freshness: recomputed on every view ----------
  function ages() {
    document.querySelectorAll('[data-age]').forEach(function (el) {
      var m = mins(el.dataset.age), max = +el.dataset.max;
      el.innerHTML = esc(el.dataset.prefix || '') + ageText(m) + ' ' + chip(m <= max ? 'fresh' : 'stale', m <= max ? 'good' : 'bad');
    });
  }
  ages(); setInterval(ages, 60000);

  // ---------- schedules (live from ESPN, snapshot fallback) ----------
  function days() {
    var out = [], t = new Date();
    for (var i = 0; i < 8; i++) {
      var d = new Date(t.getTime() + i * 86400000), k = ymd(d);
      out.push({ key: k, dow: fmt(d, { weekday: 'short' }), label: fmt(d, { weekday: 'short', month: 'short', day: 'numeric' }) });
      if (out[i].dow === 'Sun') break;
    }
    return out;
  }
  var DAYS = days(), TODAY = DAYS[0].key, SUNDAY = DAYS[DAYS.length - 1].dow === 'Sun' ? DAYS[DAYS.length - 1].key : null;
  function norm(lg, e) {
    var c = e.competitions[0], h = c.competitors.find(function (x) { return x.homeAway === 'home'; }), a = c.competitors.find(function (x) { return x.homeAway === 'away'; });
    var o = (c.odds || [])[0] || {}, ml = o.moneyline || {};
    var nm = function (t) { return [t.location, t.displayName, t.shortDisplayName, t.abbreviation].join(' '); };
    return { lg: lg, id: e.id, t: e.date, a: a.team.shortDisplayName || a.team.displayName, h: h.team.shortDisplayName || h.team.displayName, an: nm(a.team), hn: nm(h.team),
      line: o.details || '', ou: o.overUnder == null ? '' : o.overUnder, mla: (ml.away && ml.away.close && ml.away.close.odds) || '', mlh: (ml.home && ml.home.close && ml.home.close.odds) || '',
      state: e.status.type.state, det: e.status.type.shortDetail, sa: a.score, sh: h.score, live: true };
  }
  function snapRows(lg) {
    return D.sched.filter(function (r) { return r.lg === lg; }).map(function (r) {
      return Object.assign({ an: r.a + ' ' + r.aa, hn: r.h + ' ' + r.ha, state: new Date(r.t) > new Date() ? 'pre' : 'unknown', det: '', live: false }, r);
    });
  }
  var EV = [], liveLeagues = [], failed = [], view = 'today';
  function load() {
    var jobs = Object.keys(LG).map(function (lg) {
      var q = lg === 'cfb' ? '?groups=80&limit=300&dates=' : '?dates=';
      return Promise.all(DAYS.map(function (d) {
        return fetch(ESPN + LG[lg][1] + '/scoreboard' + q + d.key.replace(/-/g, '')).then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); });
      })).then(function (js) {
        var seen = {}, rows = [];
        js.forEach(function (j) { (j.events || []).forEach(function (e) { if (!seen[e.id]) { seen[e.id] = 1; rows.push(norm(lg, e)); } }); });
        liveLeagues.push(lg); return rows;
      }).catch(function () { failed.push(lg); return snapRows(lg); });
    });
    return Promise.all(jobs).then(function (all) {
      EV = [].concat.apply([], all).sort(function (x, y) { return x.t < y.t ? -1 : x.t > y.t ? 1 : 0; });
      var now = new Date().toISOString();
      if (liveLeagues.length) {
        $('live-src').innerHTML = 'live' + (failed.length ? ' (' + failed.map(function (x) { return x.toUpperCase(); }).join(', ') + ' from snapshot)' : '');
        $('live-ts').textContent = fmt(new Date(), { weekday: 'short', month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' }) + ' ET';
        $('live-age').dataset.age = now;
        $('sched-note').textContent = 'Eastern time · live, loaded ' + timeET(now) + ' ET';
      } else {
        $('live-src').innerHTML = 'snapshot ' + chip('live load failed', 'bad');
        $('sched-note').innerHTML = 'Eastern time · saved snapshot ' + chip('stale', 'bad');
      }
      ages(); renderSched(); evaluate();
    });
  }
  function words(s) { return String(s).toLowerCase().replace(/[^a-z0-9 ]/g, ' ').split(/\s+/).filter(Boolean); }
  function teamHit(team, names) {
    var w = words(names), t = words(team).filter(function (x) { return x.length >= 4 && x !== 'state'; });
    if (!t.length) t = words(team);
    return t.some(function (x) { return w.indexOf(x) >= 0; });
  }
  function findEvent(g) {
    var t0 = new Date(g.start).getTime();
    for (var i = 0; i < EV.length; i++) {
      var e = EV[i];
      if (e.lg !== g.sport || Math.abs(new Date(e.t).getTime() - t0) > 600000) continue;
      var s0 = g.sides[0].team, s1 = g.sides[1].team;
      if (teamHit(s0, e.an) && teamHit(s1, e.hn)) return { e: e, side: [s0, s1] };
      if (teamHit(s1, e.an) && teamHit(s0, e.hn)) return { e: e, side: [s1, s0] };
    }
    return null;
  }
  function implied(a) { a = String(a).toUpperCase(); if (a === 'EVEN') return 0.5; var n = parseFloat(a); if (!isFinite(n) || !n) return null; return n < 0 ? -n / (-n + 100) : 100 / (n + 100); }
  function tracked(e) { return D.games.some(function (g) { var m = findEvent(g); return m && m.e.id === e.id; }); }
  function rowsFor(list) {
    var h = '';
    Object.keys(LG).forEach(function (lg) {
      var L = list.filter(function (e) { return e.lg === lg; });
      if (!L.length) return;
      h += '<div class="lg">' + LG[lg][0].toUpperCase() + ' · ' + L.length + (L[0].live ? '' : ' ' + chip('snapshot', 'warn')) + '</div><div class="tw"><table><thead><tr><th class="n">Start (ET)</th><th>Matchup</th><th class="n">Line</th><th class="n">Total</th><th class="n hide-s">Moneyline (away / home)</th><th>Status</th></tr></thead><tbody>';
      L.forEach(function (e) {
        var st = e.state === 'pre' ? '' : e.state === 'in' ? chip('LIVE', 'good') + ' ' + esc(e.sa + '–' + e.sh + ' ' + (e.det || '')) : e.state === 'post' ? 'Final ' + esc(e.sa + '–' + e.sh) : chip('check live', 'warn');
        h += '<tr><td class="n">' + timeET(e.t) + '</td><td><a href="https://www.espn.com/' + LG[lg][2] + '/game/_/gameId/' + e.id + '" target="_blank" rel="noopener">' + esc(e.a) + ' at ' + esc(e.h) + '</a>' + (tracked(e) ? ' <span class="tag pk">tracked</span>' : '') +
          '</td><td class="n">' + (esc(e.line) || '<span class="muted">not posted</span>') + '</td><td class="n">' + esc(e.ou) + '</td><td class="n hide-s">' + (e.mla ? esc(e.mla + ' / ' + e.mlh) : '') + '</td><td>' + st + '</td></tr>';
      });
      h += '</tbody></table></div>';
    });
    return h;
  }
  function renderSched() {
    var by = {}; EV.forEach(function (e) { var k = ymd(new Date(e.t)); (by[k] = by[k] || []).push(e); });
    var tabs = [['today', 'Today · ' + DAYS[0].label + ' (' + (by[TODAY] || []).length + ')']];
    if (SUNDAY && SUNDAY !== TODAY) tabs.push(['sunday', 'Next Sunday · ' + DAYS[DAYS.length - 1].label + ' (' + (by[SUNDAY] || []).length + ')']);
    tabs.push(['week', 'All through Sunday (' + EV.filter(function (e) { return ymd(new Date(e.t)) >= TODAY; }).length + ')']);
    $('sched-tabs').innerHTML = tabs.map(function (t) { return '<button type="button" data-v="' + t[0] + '"' + (view === t[0] ? ' class="on"' : '') + '>' + esc(t[1]) + '</button>'; }).join('');
    var h = '';
    if (view === 'week') {
      DAYS.forEach(function (d) {
        if (!(by[d.key] || []).length) return;
        h += '<div class="day">' + esc(d.label) + (d.key === TODAY ? ' ' + chip('TODAY', 'good') : '') + (d.key === SUNDAY ? ' ' + chip('SUNDAY SLATE', 't-established') : '') + '</div>' + rowsFor(by[d.key]);
      });
    } else {
      var k = view === 'sunday' ? SUNDAY : TODAY;
      h = (by[k] || []).length ? rowsFor(by[k]) : '<p class="muted">No games on this day.</p>';
    }
    $('sched-body').innerHTML = h || '<p class="muted">No games found.</p>';
  }
  $('sched-tabs').addEventListener('click', function (e) { var b = e.target.closest('button'); if (b) { view = b.dataset.v; renderSched(); } });

  // ---------- upcoming games: the board's BET / WAIT, re-checked for freshness and kickoff on every view ----------
  function evaluate() {
    var C = D.cfg, bets = [], stale = [], open = 0;
    D.games.forEach(function (g) {
      var tr = document.querySelector('tr[data-game="' + g.id + '"]'); if (!tr) return;
      var m = findEvent(g), started = new Date(g.start) <= new Date(), ref = g.bet ? g.sides.filter(function (s) { return s.team === g.bet.side; })[0] || g.sides[0] : g.sides[0];
      var liveP = null, liveTxt = '<span class="muted">unavailable</span>';
      if (m) {
        var e = m.e, isAway = m.side[0] === ref.team, pa = implied(e.mla), ph = implied(e.mlh);
        if (e.state && e.state !== 'pre' && e.state !== 'unknown') started = true;
        if (pa && ph) liveP = 100 * (isAway ? pa : ph) / (pa + ph);
        liveTxt = (esc(e.line) || 'no line') + (liveP ? ' · ' + esc(ref.team) + ' ' + esc(isAway ? e.mla : e.mlh) + ' (' + liveP.toFixed(1) + '%)' : '') + '<br><span class="muted">' + (e.live ? 'ESPN · ' + timeET(new Date().toISOString()) : 'snapshot ' + timeET(D.sched_ts)) + '</span>' + (e.live ? '' : ' ' + chip('stale', 'bad'));
      }
      tr.querySelector('[data-live]').innerHTML = liveTxt;
      if (!started) open++;
      if (g.bet) {
        var fresh = mins(g.bet.ts) <= C.max_age, conflict = liveP != null && Math.abs(liveP - ref.pm) > C.agree, v = tr.querySelector('[data-verdict]');
        var head = started ? chip('STARTED', 'neutral') : fresh && !conflict ? chip('BET ' + g.bet.side + ' ' + g.bet.price + '¢', 'good') : chip('BET ' + g.bet.side, 'warn') + '<br>' + chip(!fresh ? 'price stale · unverified' : 'conflicting odds · unverified', 'bad');
        v.innerHTML = head;
        if (!started) (fresh && !conflict ? bets : stale).push(g);
      } else if (started) {
        tr.querySelector('[data-verdict]').innerHTML = chip('STARTED', 'neutral');
      }
      if (started) tr.querySelectorAll('a.pick').forEach(function (a) { a.style.opacity = .4; a.title = 'Game has started: calls are rejected'; });
    });
    var box = $('cand'), big, txt;
    if (bets.length) {
      var p = bets[0]; big = 'BET (paper)';
      txt = esc(p.bet.side) + ' at ' + p.bet.price + '¢ · board edge +' + Number(p.bet.edge).toFixed(1) + '¢' + (bets.length > 1 ? ' · ' + (bets.length - 1) + ' more below' : '');
      box.className = 'cand go';
    } else {
      big = 'NO QUALIFYING BET / WAIT'; box.className = 'cand';
      txt = !open ? 'No tracked game is still upcoming.' : stale.length ? 'The board had a BET on ' + esc(stale[0].bet.side) + ', but its price is over ' + C.max_age + ' min old or conflicts with the live line (unverified).'
        : 'The board has no BET on any of ' + open + ' upcoming game' + (open === 1 ? '' : 's') + ': none has an edge of ' + C.hurdle + '¢ or more backed by a source with ' + C.trusted_min + '+ graded picks.';
    }
    $('cand-h').textContent = big; $('cand-t').innerHTML = txt; $('sp-big').textContent = big; $('sp-why').innerHTML = txt;
    $('sp-big').className = 'big ' + (bets.length ? 'go' : 'wait');
  }
  evaluate();
  load().catch(function () { renderSched(); });

  // ---------- bettor table (lazy data from ledger.json) ----------
  var B = null, LED = null, openRow = {}, showAll = false;
  var q = $('bq'), fs = $('bsport'), ft = $('btier'), more = $('bmore');
  function tierRank(g) { return g >= D.cfg.trusted_min ? 0 : g >= D.cfg.verdict_min ? 1 : 2; }
  function rankCmp(x, y) { return tierRank(x.g) - tierRank(y.g) || (y.roi == null ? -9 : y.roi) - (x.roi == null ? -9 : x.roi) || y.g - x.g; }
  function need() {
    if (B) return Promise.resolve();
    return fetch('data/sports/ledger.json').then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); }).then(function (j) {
      LED = j; var obj = function (a) { var o = {}; j.K.forEach(function (k, i) { o[k] = a[i]; }); return o; };
      B = j.F.map(function (f, i) { var o = obj(f[3]), sp = {}; Object.keys(f[4]).forEach(function (s) { sp[s] = obj(f[4][s]); }); if (!Object.keys(sp).length) o.sp.forEach(function (s) { sp[s] = o; });
        return { i: i, name: f[0], kind: f[1], x: f[2] || null, o: o, sports: sp }; }).filter(function (b) { return b.o.g > 0; });
    });
  }
  function pc(x) { return x == null ? '–' : (x < 0 ? '−' : '') + Math.abs(x * 100).toFixed(0) + '%'; }
  function cl(x) { return x > 0 ? 'pos' : x < 0 ? 'neg' : ''; }
  var VB = { follow: ['FOLLOW', 'good'], fade: ['FADE', 'bad'], neutral: ['NEUTRAL', 'neutral'], small: ['small sample', 'warn'] };
  function picksHtml(b) {
    if (!LED) return '<span class="muted">Loading picks…</span>';
    var s = fs.value, rows = LED.P.filter(function (p) { return p[0] === b.i && (!s || LED.G[p[1]][1] === s); });
    var h = '<div class="tw"><table><thead><tr><th>Made</th><th>Game</th><th>Side</th><th class="n">Price</th><th>Crowd</th><th class="n">Result</th><th class="n">P&amp;L</th><th>Post</th></tr></thead><tbody>';
    rows.forEach(function (p) {
      var g = LED.G[p[1]];
      h += '<tr><td>' + esc(p[2]) + '</td><td>' + esc(g[0]) + ' <span class="tag">' + g[1].toUpperCase() + '</span></td><td>' + esc(p[3]) + '</td><td class="n">' + p[4] + '¢</td><td>' + esc(p[8] || '') + '</td><td class="n ' + (p[5] === 'W' ? 'pos' : p[5] === 'L' ? 'neg' : '') + '">' + (p[5] || 'pending') +
        '</td><td class="n ' + cl(p[6]) + '">' + (p[6] == null ? '–' : (p[6] < 0 ? '−$' : '+$') + Math.abs(p[6]).toFixed(2)) + '</td><td>' + (/^https:\/\/x\.com\//.test(p[7]) ? '<a href="' + esc(p[7]) + '" target="_blank" rel="noopener">X post</a>' : '') + '</td></tr>';
    });
    return h + '</tbody></table></div>';
  }
  function renderB() {
    var s = fs.value, t = ft.value, k = q.value.trim().toLowerCase(), L = [];
    B.forEach(function (b) { var o = s ? b.sports[s] : b.o; if (!o || !o.g) return; if (t && o.v !== t) return; if (k && b.name.toLowerCase().indexOf(k) < 0) return; L.push([b, o]); });
    L.sort(function (x, y) {
      if (sortCol != null) { var a = sortVal(x, sortCol), b2 = sortVal(y, sortCol);
        if (a == null && b2 != null) return 1; if (b2 == null && a != null) return -1;
        if (a != null && b2 != null && a !== b2) return (a < b2 ? -1 : 1) * sortDir; }
      return rankCmp(x[1], y[1]);
    });
    markSort();
    var lim = showAll || k ? L.length : 15, h = '';
    L.slice(0, lim).forEach(function (r, j) {
      var b = r[0], o = r[1], safe = b.x && /^https:\/\/x\.com\//.test(b.x), tag = { kyle: 'you', kyle_seed: 'seeded', sc: 'agent' }[b.kind], v = VB[o.v] || VB.small;
      h += '<tr data-i="' + b.i + '"><td class="n">' + (j + 1) + '</td><td>' + (safe ? '<a href="' + esc(b.x) + '" target="_blank" rel="noopener">' + esc(b.name) + '</a>' : esc(b.name) + (tag ? ' <span class="tag">' + tag + '</span>' : '')) +
        '</td><td class="n">' + o.g + '</td><td class="n">' + o.w + '-' + o.l + (o.p ? '-' + o.p : '') + '</td><td class="n">' + pc(o.wp) + '</td><td class="n ' + cl(o.roi) + '">' + pc(o.roi) +
        '</td><td class="n hide-s ' + cl(o.clv) + '">' + (o.clv == null ? '–' : (o.clv > 0 ? '+' : '') + o.clv.toFixed(2) + '¢') + '</td><td class="n">' + (o.aw || o.al ? o.aw + '-' + o.al : '–') +
        '</td><td class="n hide-s">' + (o.froi == null ? '–' : o.fw + '-' + o.fl + ' <span class="' + cl(o.froi) + '">' + pc(o.froi) + '</span>') + '</td><td>' + chip(v[0], v[1]) +
        '</td><td class="hide-s">' + o.sp.join(' ').toUpperCase() + '</td><td class="n hide-s">' + (o.last || '').slice(5) + '</td></tr>';
      if (openRow[b.i]) h += '<tr class="det"><td></td><td colspan="11">' + picksHtml(b) + '</td></tr>';
    });
    document.querySelector('#btable tbody').innerHTML = h || '<tr><td colspan="12" class="muted">Nobody matches these filters.</td></tr>';
    $('bcount').textContent = 'Showing ' + Math.min(lim, L.length) + ' of ' + L.length + (s ? ' in ' + s.toUpperCase() : '') + '. Tap a row for picks.';
    more.textContent = showAll ? 'Show top 15' : 'Show all';
  }
  // ---------- tap a column header to sort (tap again to flip, third tap resets) ----------
  var sortCol = null, sortDir = -1, VR = { follow: 0, fade: 1, neutral: 2, small: 3 };
  function sortVal(r, c) {
    var b = r[0], o = r[1];
    switch (c) {
      case 1: return b.name.toLowerCase().replace(/^@/, '');
      case 2: return o.g; case 3: return o.w; case 4: return o.wp; case 5: return o.roi; case 6: return o.clv;
      case 7: return (o.aw || o.al) ? o.aw / (o.aw + o.al) : null;
      case 8: return o.froi; case 9: return o.v in VR ? VR[o.v] : 3; case 10: return o.sp.join(' ');
      case 11: return o.last || null;
    }
    return null;
  }
  function markSort() {
    var ths = document.querySelectorAll('#btable thead th');
    for (var c = 0; c < ths.length; c++) {
      var th = ths[c]; if (th.dataset.lab == null) th.dataset.lab = th.textContent;
      th.style.cursor = c ? 'pointer' : ''; th.title = c ? 'Tap to sort' : '';
      th.textContent = th.dataset.lab + (c === sortCol ? (sortDir < 0 ? ' ▼' : ' ▲') : '');
    }
  }
  function fail() { $('bcount').innerHTML = chip('could not load ledger.json', 'bad') + ' Open the page over http(s), not from a file.'; }
  [q, fs, ft].forEach(function (el) { el.addEventListener(el === q ? 'input' : 'change', function () { need().then(renderB).catch(fail); }); });
  more.addEventListener('click', function () { showAll = !showAll; need().then(renderB).catch(fail); });
  $('btable').addEventListener('click', function (e) {
    var th = e.target.closest('thead th');
    if (th) {
      var c = Array.prototype.indexOf.call(th.parentNode.children, th); if (c < 1) return;
      var asc = c === 1 || c === 9 || c === 10;
      if (sortCol !== c) { sortCol = c; sortDir = asc ? 1 : -1; }
      else if (sortDir === (asc ? 1 : -1)) sortDir = -sortDir;
      else sortCol = null;
      need().then(renderB).catch(fail); return;
    }
    var tr = e.target.closest('tbody tr'); if (!tr || tr.classList.contains('det') || e.target.closest('a')) return;
    var rank = +tr.children[0].textContent;
    need().then(function () {
      var i = tr.dataset.i != null ? +tr.dataset.i : null;
      if (i == null) { var L = B.filter(function (b) { return b.o.g; }).sort(function (x, y) { return rankCmp(x.o, y.o); }); i = (L[rank - 1] || {}).i; }
      openRow[i] = !openRow[i]; renderB();
    }).catch(fail);
  });

  // ---------- paper calls by email (unchanged behaviour) ----------
  var sel = {}, LIMIT = 1900, TO = 'robinson@mail.grokbot.com', bar = $('pickbar'), box = $('pickbtns');
  function today() { return ymd(new Date()); }
  function url(items, part, parts) {
    var subj = 'PICKS ' + today() + ' (' + items.length + ')' + (parts > 1 ? ' ' + part + ' of ' + parts : ''), body = ['Paper picks (no real money)', ''];
    items.forEach(function (it, i) { body.push((i + 1) + '. ' + it.r); body.push(it.m); body.push(''); });
    return 'mailto:' + TO + '?subject=' + encodeURIComponent(subj) + '&body=' + encodeURIComponent(body.join('\r\n'));
  }
  function chunks(items) {
    var out = [], cur = [];
    items.forEach(function (it) { var t = cur.concat([it]); if (cur.length && url(t, 9, 9).length > LIMIT) { out.push(cur); cur = [it]; } else cur = t; });
    if (cur.length) out.push(cur); return out;
  }
  function renderPicks() {
    var items = Object.keys(sel).map(function (k) { return sel[k]; });
    document.querySelectorAll('a.pick').forEach(function (a) { var s = sel[a.dataset.g]; a.classList.toggle('sel', !!(s && s.k === a.dataset.k)); });
    box.innerHTML = ''; if (!items.length) { bar.hidden = true; return; } bar.hidden = false;
    var cs = chunks(items);
    cs.forEach(function (c, i) { var a = document.createElement('a'); a.className = 'sendall'; a.href = url(c, i + 1, cs.length); a.textContent = cs.length > 1 ? 'Email picks ' + (i + 1) + ' of ' + cs.length + ' (' + c.length + ')' : 'Email all picks (' + items.length + ')'; box.appendChild(a); });
  }
  document.querySelectorAll('a.pick[data-g]').forEach(function (a) {
    a.addEventListener('click', function (e) { e.preventDefault(); var g = a.dataset.g; if (sel[g] && sel[g].k === a.dataset.k) delete sel[g]; else sel[g] = { k: a.dataset.k, r: a.dataset.r, m: a.dataset.m }; renderPicks(); });
  });
  $('pickclear').addEventListener('click', function () { sel = {}; renderPicks(); });
})();

// ---------- theme toggle (light / dark; remembers the choice, defaults to the OS setting) ----------
(function () {
  'use strict';
  var KEY = 'gb-theme', root = document.documentElement;
  var mq = window.matchMedia ? window.matchMedia('(prefers-color-scheme: dark)') : null;
  function stored() { try { var v = localStorage.getItem(KEY); return v === 'light' || v === 'dark' ? v : null; } catch (e) { return null; } }
  function eff() { return stored() || (mq && mq.matches ? 'dark' : 'light'); }
  var btn = document.createElement('button');
  btn.id = 'themebtn'; btn.type = 'button';
  function paint() {
    var s = stored(), e = eff();
    if (s) root.setAttribute('data-theme', s); else root.removeAttribute('data-theme');
    btn.textContent = e === 'dark' ? '☀ Light' : '☾ Dark';
    btn.setAttribute('aria-label', 'Switch to ' + (e === 'dark' ? 'light' : 'dark') + ' theme');
    btn.title = s ? 'Theme saved on this device' : 'Following your device setting';
  }
  btn.addEventListener('click', function () { var n = eff() === 'dark' ? 'light' : 'dark'; try { localStorage.setItem(KEY, n); } catch (e) {} paint(); });
  if (mq && mq.addEventListener) mq.addEventListener('change', paint);
  var h1 = document.querySelector('header h1'); if (h1) h1.appendChild(btn);
  paint();
})();

// ---------- charts (inline SVG, no libraries, no external requests beyond the page's own data/ files) ----------
(function () {
  'use strict';
  var NS = 'data/';
  var MON = { Jan: 0, Feb: 1, Mar: 2, Apr: 3, May: 4, Jun: 5, Jul: 6, Aug: 7, Sep: 8, Oct: 9, Nov: 10, Dec: 11 };
  function esc(s) { return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]; }); }
  function money(v, nd) { nd = nd == null ? 2 : nd; return (v < 0 ? '−' : v > 0 ? '+' : '') + '$' + Math.abs(v).toFixed(nd).replace(/\B(?=(\d{3})+(?!\d))/g, ','); }
  function axisMoney(v) { return (v < 0 ? '−' : '') + '$' + Math.abs(v).toLocaleString('en-US'); }
  function cls(v) { return v > 0 ? 'pos' : v < 0 ? 'neg' : ''; }
  function niceTicks(lo, hi, n) {
    if (hi === lo) { hi = lo + 1; }
    var raw = (hi - lo) / n, mag = Math.pow(10, Math.floor(Math.log(raw) / Math.LN10)), f = raw / mag;
    var step = (f < 1.5 ? 1 : f < 3 ? 2 : f < 7 ? 5 : 10) * mag, a = Math.floor(lo / step) * step, b = Math.ceil(hi / step) * step, t = [];
    for (var v = a; v <= b + step / 2; v += step) t.push(Math.round(v / step) * step);
    return t;
  }
  function stamp(made, year, month0) {
    var m = /^([A-Za-z]{3})\s+(\d+)\s+(\d+):(\d+)\s*(am|pm)$/i.exec(made || ''); if (!m || !(m[1] in MON)) return null;
    var h = parseInt(m[3], 10) % 12 + (m[5].toLowerCase() === 'pm' ? 12 : 0), mo = MON[m[1]], y = mo > month0 ? year - 1 : year;
    return { t: Date.UTC(y, mo, parseInt(m[2], 10), h, parseInt(m[4], 10)), day: m[1] + ' ' + parseInt(m[2], 10), dayT: Date.UTC(y, mo, parseInt(m[2], 10)) };
  }
  function width(host) { return Math.max(280, Math.floor(host.clientWidth || host.parentNode.clientWidth || 360)); }

  // line chart: pts [{x,y,tip}], opts {xl:[{x,label}], h}
  function lineChart(host, pts, o) {
    var W = width(host), H = o.h || 200, L = 52, R = 14, T = 12, B = 24, ys = pts.map(function (p) { return p.y; }).concat([0]);
    var tk = niceTicks(Math.min.apply(null, ys), Math.max.apply(null, ys), 4), y0 = tk[0], y1 = tk[tk.length - 1];
    var xs = pts.map(function (p) { return p.x; }), x0 = Math.min.apply(null, xs), x1 = Math.max.apply(null, xs); if (x1 === x0) x1 = x0 + 1;
    var X = function (x) { return L + (x - x0) / (x1 - x0) * (W - L - R); }, Y = function (y) { return T + (y1 - y) / (y1 - y0) * (H - T - B); };
    var s = '<svg viewBox="0 0 ' + W + ' ' + H + '" role="img" aria-label="' + esc(o.label) + '">';
    tk.forEach(function (v) { s += '<line class="ch-grid" x1="' + L + '" x2="' + (W - R) + '" y1="' + Y(v).toFixed(1) + '" y2="' + Y(v).toFixed(1) + '"/><text class="ch-t" x="' + (L - 6) + '" y="' + (Y(v) + 3.5).toFixed(1) + '" text-anchor="end">' + o.yfmt(v) + '</text>'; });
    s += '<line class="ch-zero" x1="' + L + '" x2="' + (W - R) + '" y1="' + Y(0).toFixed(1) + '" y2="' + Y(0).toFixed(1) + '"/>';
    var d = pts.map(function (p, i) { return (i ? 'L' : 'M') + X(p.x).toFixed(1) + ' ' + Y(p.y).toFixed(1); }).join('');
    if (pts.length > 1) s += '<path class="ch-area" d="' + d + 'L' + X(pts[pts.length - 1].x).toFixed(1) + ' ' + Y(0).toFixed(1) + 'L' + X(pts[0].x).toFixed(1) + ' ' + Y(0).toFixed(1) + 'Z"/>';
    s += '<path class="ch-line" d="' + d + '"/>';
    if (pts.length <= 80) pts.forEach(function (p) { s += '<circle class="ch-dot" r="3.5" cx="' + X(p.x).toFixed(1) + '" cy="' + Y(p.y).toFixed(1) + '"><title>' + esc(p.tip) + '</title></circle>'; });
    var lp = pts[pts.length - 1], lx = X(lp.x), ly = Y(lp.y);
    s += '<circle class="ch-dot" r="4.5" cx="' + lx.toFixed(1) + '" cy="' + ly.toFixed(1) + '"><title>' + esc(lp.tip) + '</title></circle>';
    s += '<text class="ch-tb" x="' + (lx - 8).toFixed(1) + '" y="' + (ly + ((pts.length > 1 ? pts[pts.length - 2].y : lp.y) < lp.y ? -9 : 17)).toFixed(1) + '" text-anchor="end">' + esc(o.yfmt(lp.y, true)) + '</text>';
    (o.xl || []).forEach(function (l, i, a) { s += '<text class="ch-t" x="' + X(l.x).toFixed(1) + '" y="' + (H - 6) + '" text-anchor="' + (i === 0 ? 'start' : i === a.length - 1 ? 'end' : 'middle') + '">' + esc(l.label) + '</text>'; });
    host.innerHTML = s + '</svg>';
  }

  // vertical bars: bars [{label, sub, v, tip}], opts {yfmt, valfmt}
  function vbars(host, bars, o) {
    var W = width(host), H = o.h || 200, L = 52, R = 10, T = 14, B = bars.some(function (b) { return b.sub; }) ? 40 : 26;
    var vs = bars.map(function (b) { return b.v; }).concat([0]), tk = niceTicks(Math.min.apply(null, vs), Math.max.apply(null, vs), 4), y0 = tk[0], y1 = tk[tk.length - 1];
    var Y = function (y) { return T + (y1 - y) / (y1 - y0) * (H - T - B); }, slot = (W - L - R) / bars.length, bw = Math.max(3, Math.min(46, slot * 0.68));
    var s = '<svg viewBox="0 0 ' + W + ' ' + H + '" role="img" aria-label="' + esc(o.label) + '">';
    tk.forEach(function (v) { s += '<line class="ch-grid" x1="' + L + '" x2="' + (W - R) + '" y1="' + Y(v).toFixed(1) + '" y2="' + Y(v).toFixed(1) + '"/><text class="ch-t" x="' + (L - 6) + '" y="' + (Y(v) + 3.5).toFixed(1) + '" text-anchor="end">' + o.yfmt(v) + '</text>'; });
    var maxLen = Math.max.apply(null, bars.map(function (b) { return String(b.label).length; })), every = Math.max(1, Math.ceil(maxLen * 6.4 / slot));
    bars.forEach(function (b, i) {
      var cx = L + slot * (i + .5), top = Y(Math.max(b.v, 0)), h = Math.max(Math.abs(Y(b.v) - Y(0)), b.v === 0 ? 0 : 1.5);
      s += '<rect class="' + (b.v > 0 ? 'ch-pos' : b.v < 0 ? 'ch-neg' : 'ch-neu') + '" x="' + (cx - bw / 2).toFixed(1) + '" y="' + top.toFixed(1) + '" width="' + bw.toFixed(1) + '" height="' + h.toFixed(1) + '" rx="2"><title>' + esc(b.tip) + '</title></rect>';
      if (slot >= 34 || bars.length <= 8) s += '<text class="ch-tb" x="' + cx.toFixed(1) + '" y="' + (b.v >= 0 ? top - 4 : top + h + 11).toFixed(1) + '" text-anchor="middle">' + esc(o.valfmt(b.v)) + '</text>';
      if (i % every === 0 || i === bars.length - 1 && every === 1) {
        s += '<text class="ch-t" x="' + cx.toFixed(1) + '" y="' + (H - (b.sub ? 20 : 8)) + '" text-anchor="middle">' + esc(b.label) + '</text>';
        if (b.sub) s += '<text class="ch-t" x="' + cx.toFixed(1) + '" y="' + (H - 6) + '" text-anchor="middle">' + esc(b.sub) + '</text>';
      }
    });
    s += '<line class="ch-axis" x1="' + L + '" x2="' + (W - R) + '" y1="' + Y(0).toFixed(1) + '" y2="' + Y(0).toFixed(1) + '"/>';
    host.innerHTML = s + '</svg>';
  }

  // horizontal bars: rows [{label, bars:[{v (0..1), cls, text, tip}]}], opts {gate:true}
  function hbars(host, rows, o) {
    var W = width(host), narrow = W < 420, LW = narrow ? 104 : 132, RW = narrow ? 92 : 112, per = rows[0].bars.length, bh = per > 1 ? 11 : 14, gap = 5, rh = per * bh + (per - 1) * 2 + gap + 8, T = 6, H = T + rows.length * rh + 4;
    var tw = W - LW - RW, s = '<svg viewBox="0 0 ' + W + ' ' + H + '" role="img" aria-label="' + esc(o.label) + '">';
    rows.forEach(function (r, i) {
      var y = T + i * rh;
      s += '<text class="ch-tb" x="' + (LW - 8) + '" y="' + (y + (per * bh + (per - 1) * 2) / 2 + 4).toFixed(1) + '" text-anchor="end">' + esc(r.label) + '</text>';
      r.bars.forEach(function (b, j) {
        var by = y + j * (bh + 2), w = Math.max(2, Math.min(1, b.v) * tw);
        s += '<rect class="ch-track" x="' + LW + '" y="' + by + '" width="' + tw + '" height="' + bh + '" rx="2"/><rect class="' + b.cls + '" x="' + LW + '" y="' + by + '" width="' + w.toFixed(1) + '" height="' + bh + '" rx="2"><title>' + esc(b.tip || b.text) + '</title></rect>';
        s += '<text class="ch-t" x="' + (LW + tw + 8) + '" y="' + (by + bh - 2) + '">' + esc(b.text) + '</text>';
      });
    });
    if (o.gate) s += '<line class="ch-gate" x1="' + (LW + tw) + '" x2="' + (LW + tw) + '" y1="0" y2="' + (H - 2) + '"/>';
    host.innerHTML = s + '</svg>';
  }

  // ---- data ----
  function getJSON(u) { return fetch(u).then(function (r) { if (!r.ok) throw new Error(u + ' ' + r.status); return r.json(); }); }
  function tablesIn(sections) {
    var out = []; sections.forEach(function (s) { var d = new DOMParser().parseFromString(s.html, 'text/html'); [].slice.call(d.querySelectorAll('table')).forEach(function (t) { out.push(t); }); }); return out;
  }
  function txt(c) { return (c.textContent || '').replace(/\s+/g, ' ').trim(); }
  function headOf(t) { var th = t.querySelector('th'); return th ? txt(th) : ''; }
  function rowsOf(t) { return [].slice.call(t.querySelectorAll('tbody tr')).map(function (tr) { return [].slice.call(tr.children).map(txt); }); }
  function ratio(s) { var m = /(\d[\d,]*)\s*\/\s*(\d[\d,]*)/.exec(s || ''); return m ? [parseInt(m[1].replace(/,/g, ''), 10), parseInt(m[2].replace(/,/g, ''), 10)] : null; }
  function rate(s) { var m = /(\d+)%\s*\((\d[\d,]*)\/(\d[\d,]*)\)/.exec(s || ''); return m ? { pct: +m[1], k: +m[2].replace(/,/g, ''), n: +m[3].replace(/,/g, '') } : null; }

  function sportsPicks(led) {
    var gen = new Date(led.meta.generated_utc), yr = gen.getUTCFullYear(), mo = gen.getUTCMonth(), out = [];
    led.P.forEach(function (p) {
      if (p[5] !== 'W' && p[5] !== 'L' && p[5] !== 'P') return;
      var st = stamp(p[2], yr, mo); if (!st) return;
      out.push({ f: led.F[p[0]], lg: (led.G[p[1]] || [])[1] || '?', t: st.t, day: st.day, dayT: st.dayT, r: p[5], pnl: +p[6] });
    });
    out.sort(function (a, b) { return a.t - b.t; });
    return out;
  }
  function wlp(a) { var w = 0, l = 0, p = 0; a.forEach(function (x) { if (x.r === 'W') w++; else if (x.r === 'L') l++; else p++; }); return w + '-' + l + (p ? '-' + p : ''); }
  function dshort(t) { var d = new Date(t); return d.toLocaleDateString('en-US', { month: 'short', day: 'numeric', timeZone: 'UTC' }); }

  var CHARTS = [], LEDGER = null, BOX = null, LEDGER_STATE = 0; // LEDGER_STATE: 0 = not requested yet, 1 = loading, 2 = settled (loaded or failed)
  function card(id, title, cap) { return '<div class="chart" id="' + id + '"><h3>' + esc(title) + '</h3><p class="muted cap">' + cap + '</p><div class="legendhost"></div><div class="body"></div><p class="sum"></p></div>'; }
  var sec = document.createElement('section'); sec.id = 'charts';
  sec.innerHTML = '<h2>Charts <span class="sub">paper results at a glance · losses shown as they are</span></h2><div class="chgrid">' +
    card('c-gates', 'How close is each bot to being trusted?', 'Progress toward the review gates stated in the track record below. The vertical line is the gate. Nothing here changes any trading rule.') +
    card('c-calls', "How often Crypto Captain's 15-minute calls were right", 'Long/short is right only if price moved more than 0.25% its way (about one round trip of fees); flat is right if price stayed within ±0.25%. The always-flat row is the baseline to beat.') +
    card('c-kline', "Kyle's own picks: running paper P&L", '$10 flat per pick at the Polymarket price, graded picks only, oldest to newest. Sports Captain-seeded locks are not included.') +
    card('c-kday', "Kyle's paper P&L by day", 'Each bar is one day of graded picks (most recent days shown).') +
    card('c-klg', "Kyle's paper P&L by league", 'Net result per league, with the W-L record under each name.') +
    card('c-crowd', 'Backing every tracked bettor: running P&L', '$10 flat on every graded pick from every tracked source, by day. This is the crowd baseline, not a strategy Kyle bets.') +
    '</div><p class="muted chnote">Not charted: paper book balances over time (long book, short book, Captain v3). The built data holds only today’s balance table, not a daily series, so no line is drawn rather than inventing one. All charts read <a href="data/sports/ledger.json">ledger.json</a> and <a href="data/crypto/box_summary.json">box_summary.json</a>; hover a point or bar for its value.</p>';
  var now = document.getElementById('now'); if (now && now.parentNode) now.parentNode.insertBefore(sec, now.nextSibling); else document.querySelector('main').appendChild(sec);
  var nav = document.querySelector('header nav');
  if (nav) { var a = document.createElement('a'); a.href = '#charts'; a.textContent = 'Charts'; nav.insertBefore(a, nav.children[1] || null); }
  function put(id, fn) { var el = document.getElementById(id); try { fn(el, el.querySelector('.body'), el.querySelector('.sum'), el.querySelector('.legendhost')); } catch (e) { el.querySelector('.body').innerHTML = '<p class="muted">Chart unavailable: ' + esc(e.message) + '</p>'; } }
  function legend(items) { return '<div class="chlegend">' + items.map(function (i) { return '<span><i style="background:' + i[1] + '"></i>' + esc(i[0]) + '</span>'; }).join('') + '</div>'; }

  function draw() {
    if (BOX) {
      var tabs = tablesIn(BOX.sections);
      put('c-gates', function (el, body, sum) {
        var rows = [], coin = tabs.filter(function (t) { return headOf(t) === 'Coin'; })[0], meas = tabs.filter(function (t) { return headOf(t) === 'Measure'; })[0];
        function add(label, r, what) { if (!r) return; var done = r[0] >= r[1], f = r[1] ? r[0] / r[1] : 0; rows.push({ label: label, bars: [{ v: Math.min(f, 1), cls: done ? 'ch-pos' : 'ch-amber', text: r[0].toLocaleString('en-US') + ' / ' + r[1] + (done ? ' ✓' : ' · ' + Math.round(f * 100) + '%'), tip: label + ': ' + r[0] + ' of ' + r[1] + ' ' + what }] }); }
        if (coin) rowsOf(coin).forEach(function (c) { add(c[0] + ' forecasts', ratio(c[1]), 'graded forecasts'); });
        if (coin) rowsOf(coin).forEach(function (c) { add(c[0] + ' days', ratio(c[2]), 'trading days'); });
        if (meas) rowsOf(meas).forEach(function (c) { add('v3 ' + c[0].toLowerCase(), ratio(c[1]), c[0].toLowerCase()); });
        if (!rows.length) throw new Error('gate table not found');
        hbars(body, rows, { label: 'Progress toward review gates', gate: true });
        sum.innerHTML = '<span class="muted">Green = gate met; amber = still short. Math-momentum needs both forecasts and days per coin.</span>';
      });
      put('c-calls', function (el, body, sum, lh) {
        var t = tabs.filter(function (x) { return headOf(x) === 'Call'; })[0]; if (!t) throw new Error('call table not found');
        var want = ['Called long', 'Called short', 'Called flat', 'All calls', 'Always say flat (baseline)'], R = rowsOf(t), rows = [];
        want.forEach(function (w) {
          var r = R.filter(function (x) { return x[0] === w; })[0]; if (!r) return; var a = rate(r[1]), b = rate(r[2]); if (!a || !b) return;
          rows.push({ label: w.replace(' (baseline)', ''), bars: [{ v: a.pct / 100, cls: 'ch-a', text: a.pct + '% of ' + a.n.toLocaleString('en-US'), tip: w + ' · right after 1 hour: ' + a.k + '/' + a.n }, { v: b.pct / 100, cls: 'ch-b', text: b.pct + '% of ' + b.n.toLocaleString('en-US'), tip: w + ' · right by 12:00 close: ' + b.k + '/' + b.n }] });
        });
        if (!rows.length) throw new Error('no call rows');
        lh.innerHTML = legend([['Right after 1 hour', 'var(--accent)'], ['Right by 12:00 close', 'var(--violet)']]);
        hbars(body, rows, { label: 'Share of calls that were right' });
        var all = rows.filter(function (r) { return r.label === 'All calls'; })[0], base = rows.filter(function (r) { return /Always/.test(r.label); })[0];
        if (all && base) sum.innerHTML = 'All calls ' + all.bars[0].text.split(' ')[0] + ' / ' + all.bars[1].text.split(' ')[0] + ' vs always-flat ' + base.bars[0].text.split(' ')[0] + ' / ' + base.bars[1].text.split(' ')[0] + ' (1 hour / close)';
      });
    } else ['c-gates', 'c-calls'].forEach(function (id) { document.querySelector('#' + id + ' .body').innerHTML = '<p class="muted">Could not load box_summary.json. Open the page over http(s), not from a file.</p>'; });
    if (!LEDGER && LEDGER_STATE < 2) { /* ledger cards keep their placeholder until ledger.json is requested and settles */ }
    else if (LEDGER) {
      var all = sportsPicks(LEDGER), mine = all.filter(function (p) { return p.f[1] === 'kyle'; });
      put('c-kline', function (el, body, sum) {
        if (!mine.length) throw new Error('no graded picks'); var c = 0, n = 0;
        var pts = mine.map(function (p) { c += p.pnl; n++; return { x: n, y: +c.toFixed(2), tip: '#' + n + ' · ' + p.day + ' · ' + p.lg.toUpperCase() + ' · ' + (p.r === 'W' ? 'win' : p.r === 'L' ? 'loss' : 'push') + ' ' + money(p.pnl) + ' · running ' + money(c) }; });
        pts.unshift({ x: 0, y: 0, tip: 'Start' });
        lineChart(body, pts, { label: "Kyle's running paper P&L", yfmt: function (v, last) { return last ? money(v) : axisMoney(v); }, xl: [{ x: 0, label: 'start' }, { x: n, label: 'pick ' + n + ' · ' + mine[n - 1].day }] });
        sum.innerHTML = wlp(mine) + ' over ' + n + ' graded · <span class="' + cls(c) + '">' + money(c) + '</span> · ROI <span class="' + cls(c) + '">' + (c / (n * 10) * 100).toFixed(1) + '%</span>';
      });
      put('c-kday', function (el, body, sum) {
        var by = {}, order = []; mine.forEach(function (p) { if (!by[p.dayT]) { by[p.dayT] = []; order.push(p.dayT); } by[p.dayT].push(p); });
        order.sort(function (a, b) { return a - b; }); var shown = order.slice(-21);
        vbars(body, shown.map(function (k) { var v = +by[k].reduce(function (s, p) { return s + p.pnl; }, 0).toFixed(2); return { label: by[k][0].day, v: v, tip: by[k][0].day + ': ' + wlp(by[k]) + ', ' + money(v) }; }), { label: "Kyle's daily paper P&L", yfmt: axisMoney, valfmt: function (v) { return money(v, 0); } });
        var up = shown.filter(function (k) { return by[k].reduce(function (s, p) { return s + p.pnl; }, 0) > 0; }).length;
        sum.innerHTML = up + ' green day' + (up === 1 ? '' : 's') + ' of ' + shown.length + ' shown' + (order.length > shown.length ? ' (latest ' + shown.length + ' of ' + order.length + ' pick days)' : '');
      });
      put('c-klg', function (el, body, sum) {
        var by = {}; mine.forEach(function (p) { (by[p.lg] = by[p.lg] || []).push(p); });
        var bars = Object.keys(by).map(function (k) { var v = +by[k].reduce(function (s, p) { return s + p.pnl; }, 0).toFixed(2); return { label: k.toUpperCase(), sub: wlp(by[k]), v: v, tip: k.toUpperCase() + ': ' + wlp(by[k]) + ', ' + money(v) }; }).sort(function (a, b) { return b.v - a.v; });
        if (!bars.length) throw new Error('no graded picks');
        vbars(body, bars, { label: "Kyle's paper P&L by league", yfmt: axisMoney, valfmt: function (v) { return money(v, 0); } });
        var worst = bars[bars.length - 1], best = bars[0]; sum.innerHTML = 'Best ' + best.label + ' <span class="' + cls(best.v) + '">' + money(best.v) + '</span> · worst ' + worst.label + ' <span class="' + cls(worst.v) + '">' + money(worst.v) + '</span>';
      });
      put('c-crowd', function (el, body, sum) {
        var by = {}, order = [], n = 0, net = 0; all.forEach(function (p) { if (!(p.dayT in by)) { by[p.dayT] = 0; order.push(p.dayT); } by[p.dayT] += p.pnl; n++; net += p.pnl; });
        order.sort(function (a, b) { return a - b; }); var c = 0;
        var pts = order.map(function (k) { c += by[k]; return { x: k, y: +c.toFixed(2), tip: dshort(k) + ' · day ' + money(by[k]) + ' · running ' + money(c) }; });
        lineChart(body, pts, { label: 'Running P&L backing every tracked bettor', yfmt: function (v, last) { return last ? money(v, 0) : axisMoney(v); }, xl: [{ x: order[0], label: dshort(order[0]) }, { x: order[order.length - 1], label: dshort(order[order.length - 1]) }] });
        sum.innerHTML = n.toLocaleString('en-US') + ' graded picks · ' + wlp(all) + ' · <span class="' + cls(net) + '">' + money(net) + '</span> · ROI <span class="' + cls(net) + '">' + (net / (n * 10) * 100).toFixed(1) + '%</span>';
      });
    } else ['c-kline', 'c-kday', 'c-klg', 'c-crowd'].forEach(function (id) { document.querySelector('#' + id + ' .body').style.minHeight = ''; document.querySelector('#' + id + ' .body').innerHTML = '<p class="muted">Could not load ledger.json. Open the page over http(s), not from a file.</p>'; });
  }
  var tmr; window.addEventListener('resize', function () { clearTimeout(tmr); tmr = setTimeout(draw, 150); });
  // box_summary.json is small and loads right away. ledger.json is ~650 KB, so it is requested only when one of the four ledger-backed
  // chart cards is at least 25% on screen (at once where IntersectionObserver is missing). The bettor table already loads it on demand.
  // Until then each card holds its final 200px chart height and a one-line summary slot, so the chart filling in does not move the page.
  var ledgerCards = ['c-kline', 'c-kday', 'c-klg', 'c-crowd'].map(function (id) { return document.getElementById(id); });
  ledgerCards.forEach(function (c) { var b = c.querySelector('.body'); b.style.minHeight = '200px'; b.innerHTML = '<p class="muted">Loads when this chart scrolls into view.</p>'; c.querySelector('.sum').innerHTML = '&nbsp;'; });
  function loadLedger() {
    if (LEDGER_STATE) return; LEDGER_STATE = 1;
    getJSON(NS + 'sports/ledger.json').catch(function () { return null; }).then(function (j) { LEDGER = j; LEDGER_STATE = 2; draw(); });
  }
  // Watch the ledger cards only once box_summary.json has filled the cards above them, so the 25% test uses their final position.
  function watchLedger() {
    if ('IntersectionObserver' in window) {
      var io = new IntersectionObserver(function (es) { if (es.some(function (e) { return e.isIntersecting; })) { io.disconnect(); loadLedger(); } }, { threshold: 0.25 });
      ledgerCards.forEach(function (c) { io.observe(c); });
    } else loadLedger();
  }
  getJSON(NS + 'crypto/box_summary.json').catch(function () { return null; }).then(function (b) { BOX = b; draw(); watchLedger(); });
})();
