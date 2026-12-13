(() => {
  'use strict';
  const D = JSON.parse(document.getElementById('gb-data').textContent);
  const TZ = 'America/Toronto';
  const ESPN = 'https://site.api.espn.com/apis/site/v2/sports/';
  const LG = { nfl: ['NFL', 'football/nfl', 'nfl'], cfb: ['College football (FBS)', 'football/college-football', 'college-football'], nba: ['NBA', 'basketball/nba', 'nba'], nhl: ['NHL', 'hockey/nhl', 'nhl'] };
  const $ = id => document.getElementById(id);
  const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const F_YMD = new Intl.DateTimeFormat('en-CA', { timeZone: TZ, year: 'numeric', month: '2-digit', day: '2-digit' });
  const F_TIME = new Intl.DateTimeFormat('en-US', { timeZone: TZ, hour: 'numeric', minute: '2-digit' });
  const F_DOW = new Intl.DateTimeFormat('en-US', { timeZone: TZ, weekday: 'short' });
  const F_DAY = new Intl.DateTimeFormat('en-US', { timeZone: TZ, weekday: 'short', month: 'short', day: 'numeric' });
  const F_FULL = new Intl.DateTimeFormat('en-US', { timeZone: TZ, weekday: 'short', month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' });
  const ymd = d => F_YMD.format(d);
  const timeET = iso => F_TIME.format(new Date(iso));
  const chip = (t, k) => '<span class="chip ' + k + '">' + esc(t) + '</span>';
  const mins = iso => (Date.now() - Date.parse(iso)) / 60000;
  const ageText = m => m < 1 ? 'just now' : m < 90 ? Math.round(m) + ' min old' : m < 2880 ? (m / 60).toFixed(1) + ' h old' : Math.round(m / 1440) + ' days old';

  // Expand compact game tuples from #gb-data: [id, sport, start, [t0,c0,pm0,t1,c1,pm1], bet?, pa?]
  const C = { max_age: D.c[0], agree: D.c[1], verdict_min: D.c[2], trusted_min: D.c[3], hurdle: D.c[4] };
  const GAMES = (D.g || []).map(x => {
    const s = x[3], b = x[4];
    return {
      id: x[0], sport: x[1], start: x[2], startMs: Date.parse(x[2]), pa: x[5] || D.pa,
      sides: [{ team: s[0], code: s[1], pm: s[2] }, { team: s[3], code: s[4], pm: s[5] }],
      bet: b ? { side: b[0], price: b[1], edge: b[2], ts: b[3] || D.pa } : null
    };
  });

  // Freshness badges (cached node list, skip no-op writes)
  const ageNodes = Array.prototype.slice.call(document.querySelectorAll('[data-age]'));
  function ages(onlyEl) {
    const list = onlyEl ? [onlyEl] : ageNodes;
    for (let i = 0; i < list.length; i++) {
      const el = list[i], m = mins(el.dataset.age), max = +el.dataset.max;
      const h = esc(el.dataset.prefix || '') + ageText(m) + ' ' + chip(m <= max ? 'fresh' : 'stale', m <= max ? 'good' : 'bad');
      if (el.innerHTML !== h) el.innerHTML = h;
    }
  }
  ages();
  setInterval(() => ages(), 60000);

  // Days window (today through Sunday)
  const DAYS = [];
  for (let i = 0, t = Date.now(); i < 8; i++) {
    const d = new Date(t + i * 86400000), dow = F_DOW.format(d);
    DAYS.push({ key: ymd(d), dow, label: F_DAY.format(d) });
    if (dow === 'Sun') break;
  }
  const TODAY = DAYS[0].key;

  const words = s => String(s).toLowerCase().replace(/[^a-z0-9 ]/g, ' ').split(/\s+/).filter(Boolean);
  function teamWords(team) {
    const w = words(team).filter(x => x.length >= 4 && x !== 'state');
    return w.length ? w : words(team);
  }
  GAMES.forEach(g => { g._w0 = teamWords(g.sides[0].team); g._w1 = teamWords(g.sides[1].team); });
  const hitSet = (tw, set) => tw.some(x => set.has(x));
  function implied(a) {
    a = String(a || '').toUpperCase();
    if (a === 'EVEN') return 0.5;
    const n = parseFloat(a);
    return !isFinite(n) || !n ? null : n < 0 ? -n / (-n + 100) : 100 / (n + 100);
  }
  function norm(lg, e) {
    const c = e.competitions[0], cs = c.competitors;
    const h = cs[0].homeAway === 'home' ? cs[0] : cs[1], a = h === cs[0] ? cs[1] : cs[0];
    const o = (c.odds || [])[0] || {}, ml = o.moneyline || {};
    const nm = t => [t.location, t.displayName, t.shortDisplayName, t.abbreviation].join(' ');
    const an = nm(a.team), hn = nm(h.team), ms = Date.parse(e.date);
    return {
      lg, id: e.id, t: e.date, ms, day: ymd(new Date(ms)),
      a: a.team.shortDisplayName || a.team.displayName, h: h.team.shortDisplayName || h.team.displayName,
      an, hn, aw: new Set(words(an)), hw: new Set(words(hn)),
      line: o.details || '', ou: o.overUnder == null ? '' : o.overUnder,
      mla: (ml.away && ml.away.close && ml.away.close.odds) || '', mlh: (ml.home && ml.home.close && ml.home.close.odds) || '',
      state: e.status.type.state, det: e.status.type.shortDetail, sa: a.score, sh: h.score, live: true
    };
  }

  let EV = [], evMap = Object.create(null), evByLg = Object.create(null), liveLeagues = Object.create(null), failed = Object.create(null);
  let gameMatch = Object.create(null), trackedIds = new Set(), snapP = null, liveTs = null;

  function mergeRows(rows) {
    for (let i = 0; i < rows.length; i++) {
      const r = rows[i];
      if (!r.aw) { r.ms = Date.parse(r.t); r.day = ymd(new Date(r.ms)); r.aw = new Set(words(r.an)); r.hw = new Set(words(r.hn)); }
      const prev = evMap[r.id];
      if (!prev || (r.live && !prev.live)) evMap[r.id] = r;
    }
    EV = Object.keys(evMap).map(k => evMap[k]).sort((x, y) => x.ms - y.ms);
    evByLg = Object.create(null);
    for (let i = 0; i < EV.length; i++) (evByLg[EV[i].lg] = evByLg[EV[i].lg] || []).push(EV[i]);
    gameMatch = Object.create(null);
    trackedIds = new Set();
    for (let i = 0; i < GAMES.length; i++) {
      const g = GAMES[i], list = evByLg[g.sport] || [];
      for (let j = 0; j < list.length; j++) {
        const e = list[j];
        if (Math.abs(e.ms - g.startMs) > 600000) continue;
        if (hitSet(g._w0, e.aw) && hitSet(g._w1, e.hw)) { gameMatch[g.id] = { e, side: [g.sides[0].team, g.sides[1].team] }; trackedIds.add(e.id); break; }
        if (hitSet(g._w1, e.aw) && hitSet(g._w0, e.hw)) { gameMatch[g.id] = { e, side: [g.sides[1].team, g.sides[0].team] }; trackedIds.add(e.id); break; }
      }
    }
  }

  function loadSnap() {
    if (!snapP) {
      snapP = fetch('data/sports/schedule_snapshot.psv').then(r => { if (!r.ok) throw new Error(r.status); return r.text(); }).then(txt => {
        const rows = [], nowMs = Date.now();
        txt.split('\n').forEach(line => {
          if (!line || line[0] === '#') return;
          const c = line.split('|'), ms = Date.parse(c[2]);
          rows.push({ lg: c[0], id: c[1], t: c[2], ms, day: ymd(new Date(ms)), a: c[3], h: c[4], an: c[3] + ' ' + c[5], hn: c[4] + ' ' + c[6], line: c[7], ou: c[8], mla: c[9], mlh: c[10], state: ms > nowMs ? 'pre' : 'unknown', det: '', live: false });
        });
        return rows;
      }).catch(() => []);
    }
    return snapP;
  }

  // Cache row DOM refs once
  const rowRefs = Object.create(null);
  GAMES.forEach(g => {
    const tr = document.querySelector('tr[data-game="' + g.id + '"]');
    if (tr) rowRefs[g.id] = { tr, live: tr.querySelector('[data-live]'), verdict: tr.querySelector('[data-verdict]'), picks: tr.querySelectorAll('.pick') };
  });

  function evaluate(liveDone) {
    const nowMs = Date.now(), bets = [], staleBets = [], conflicted = [];
    let open = 0;
    for (let i = 0; i < GAMES.length; i++) {
      const g = GAMES[i], ref = rowRefs[g.id];
      if (!ref) continue;
      const m = gameMatch[g.id];
      let started = g.startMs <= nowMs, conflict = false, liveTxt = '<span class="muted">unavailable</span>';
      if (m) {
        const e = m.e, pa = implied(e.mla), ph = implied(e.mlh);
        if (e.state && e.state !== 'pre' && e.state !== 'unknown') started = true;
        const aP = pa && ph ? 100 * pa / (pa + ph) : null, hP = aP == null ? null : 100 - aP;
        const tsStr = e.live ? 'ESPN · ' + timeET(liveTs || new Date().toISOString()) : 'snapshot ' + timeET(D.st);
        liveTxt = (esc(e.line) || 'no line') + (aP != null ? ' · ' + esc(e.mla) + '/' + esc(e.mlh) : '') + '<br><span class="muted">' + tsStr + '</span>' + (e.live ? '' : ' ' + chip('stale', 'bad'));
        if (e.live && aP != null) {
          g.sides.forEach(s => {
            const p = m.side[0] === s.team ? aP : hP;
            if (Math.abs(p - s.pm) > C.agree) conflict = true;
          });
        }
      }
      if (liveDone || m) ref.live.innerHTML = liveTxt;
      if (!started) open++;
      const b = g.bet;
      let v;
      if (started) {
        v = chip('STARTED', 'neutral');
        ref.picks.forEach(a => { a.style.opacity = .4; a.title = 'Game has started: calls are rejected'; });
      } else if (b) {
        const fresh = mins(b.ts) <= C.max_age;
        if (!fresh) { v = chip('BET ' + b.side, 'warn') + '<br>' + chip('price stale · unverified', 'bad'); staleBets.push(g); }
        else if (conflict) { v = chip('BET ' + b.side, 'warn') + '<br>' + chip('conflicting odds · unverified', 'bad'); conflicted.push(g); }
        else { v = chip('BET ' + b.side + ' ' + b.price + '¢', 'good'); bets.push(g); }
      } else {
        v = chip('WAIT', 'neutral');
      }
      if (ref.verdict.innerHTML !== v) ref.verdict.innerHTML = v;
    }
    if (!GAMES.length) return;
    const box = $('cand');
    let big, txt;
    if (bets.length) {
      const p = bets[0].bet;
      big = 'BET (paper)';
      txt = esc(p.side) + ' at ' + p.price + '¢ · board edge ' + (p.edge > 0 ? '+' : '') + p.edge.toFixed(1) + '¢' + (bets.length > 1 ? ' · ' + (bets.length - 1) + ' more below' : '');
      box.className = 'cand go';
    } else {
      big = 'NO QUALIFYING BET / WAIT';
      txt = !open ? 'No tracked game is still upcoming.'
        : staleBets.length ? 'The board had a BET on ' + esc(staleBets[0].bet.side) + ', but its price is over ' + C.max_age + ' min old (unverified).'
        : conflicted.length ? 'The board had a BET on ' + esc(conflicted[0].bet.side) + ', but live DraftKings odds differ by more than ' + C.agree + '¢ (unverified).'
        : 'The board has no BET on any of ' + open + ' upcoming game' + (open === 1 ? '' : 's') + ': none has an edge of ' + C.hurdle + '¢ or more backed by a source with ' + C.trusted_min + '+ graded picks.';
      box.className = 'cand';
    }
    $('cand-h').textContent = big; $('cand-t').innerHTML = txt;
    $('sp-big').textContent = big; $('sp-why').innerHTML = txt;
    $('sp-big').className = 'big ' + (bets.length ? 'go' : 'wait');
  }

  // Tier 1 critical fetch: ONLY the leagues/dates needed for tracked GAMES (1 req when NFL-only)
  const fetchedKeys = Object.create(null);
  function fetchLeague(lg, dateKey) {
    const k = lg + ':' + (dateKey || 'def');
    if (fetchedKeys[k]) return fetchedKeys[k];
    const q = lg === 'cfb' ? '?groups=80&limit=300' + (dateKey ? '&dates=' + dateKey.replace(/-/g, '') : '') : (dateKey ? '?dates=' + dateKey.replace(/-/g, '') : '');
    const u = ESPN + LG[lg][1] + '/scoreboard' + q;
    fetchedKeys[k] = fetch(u).then(r => { if (!r.ok) throw new Error(r.status); return r.json(); }).then(j => {
      const rows = (j.events || []).map(e => norm(lg, e));
      liveLeagues[lg] = 1;
      delete failed[lg];
      liveTs = new Date().toISOString();
      mergeRows(rows);
      return rows;
    }).catch(() => {
      failed[lg] = 1;
      return loadSnap().then(all => {
        const rows = all.filter(r => r.lg === lg);
        mergeRows(rows);
        return rows;
      });
    });
    return fetchedKeys[k];
  }

  function updateFreshnessUI() {
    const liveList = Object.keys(liveLeagues), failList = Object.keys(failed);
    if (liveList.length) {
      const nowIso = liveTs || new Date().toISOString();
      $('live-src').innerHTML = 'live' + (failList.length ? ' (' + failList.map(x => x.toUpperCase()).join(', ') + ' from snapshot)' : '');
      $('live-ts').textContent = F_FULL.format(new Date(nowIso)) + ' ET';
      $('live-age').dataset.age = nowIso;
      $('sched-note').textContent = 'Eastern time · live, loaded ' + timeET(nowIso) + ' ET';
      ages($('live-age'));
    } else {
      $('live-src').innerHTML = 'snapshot ' + chip('live load failed', 'bad');
      $('sched-note').innerHTML = 'Eastern time · saved snapshot ' + chip('stale', 'bad');
    }
  }

  function loadTracked() {
    const jobs = [];
    const seen = Object.create(null);
    for (let i = 0; i < GAMES.length; i++) {
      const g = GAMES[i], lg = g.sport;
      if (lg === 'nfl' || lg === 'cfb') {
        if (!seen[lg]) { seen[lg] = 1; jobs.push(fetchLeague(lg, '')); }
      } else {
        const dk = ymd(new Date(g.startMs)), k = lg + ':' + dk;
        if (!seen[k]) { seen[k] = 1; jobs.push(fetchLeague(lg, dk)); }
      }
    }
    if (!jobs.length) { evaluate(true); return Promise.resolve(); }
    return Promise.all(jobs).then(() => {
      updateFreshnessUI();
      evaluate(true);
      if (window.__gb && window.__gb.onData) window.__gb.onData();
    });
  }

  // Expose shared state for lazy site/interact.js
  let interP = null;
  const GB = window.__gb = {
    D, C, LG, DAYS, TODAY, GAMES, $, esc, chip, ymd, timeET, F_DAY, F_FULL,
    getEV: () => EV, getTrackedIds: () => trackedIds,
    fetchLeague, updateFreshnessUI, onData: null, loadInteract
  };

  function loadInteract() {
    if (!interP) {
      interP = new Promise((res, rej) => {
        const s = document.createElement('script');
        s.src = 'site/interact.js';
        s.onload = () => res(GB);
        s.onerror = rej;
        (document.head || document.body || document.documentElement).appendChild(s);
      });
    }
    return interP;
  }

  // Lazy-load site/interact.js on first user interaction or when #schedule enters viewport
  function wireLazy() {
    const up = $('upcoming'), bt = $('bettors'), sc = $('schedule');
    if (up) up.addEventListener('click', e => {
      const b = e.target && e.target.closest ? e.target.closest('button.pick[data-k]') : null;
      if (b) { e.preventDefault(); loadInteract().then(() => GB.onPickClick && GB.onPickClick(b)); }
    });
    if (bt) {
      const trig = e => { loadInteract().then(() => GB.onBettorEvt && GB.onBettorEvt(e)); };
      ['input', 'change', 'click'].forEach(ev => bt.addEventListener(ev, trig));
    }
    document.addEventListener('toggle', e => {
      const d = e.target;
      if (d && d.open && d.dataset && (d.dataset.inf || d.dataset.lazy || d.dataset.sb || d.dataset.track)) {
        loadInteract().then(() => GB.onDetailsOpen && GB.onDetailsOpen(d));
      }
    }, true);
    if (sc) {
      sc.addEventListener('click', e => {
        const b = e.target && e.target.closest ? e.target.closest('button[data-v]') : null;
        if (b) loadInteract().then(() => GB.onSchedTab && GB.onSchedTab(b.dataset.v));
      });
      if (typeof IntersectionObserver !== 'undefined') {
        const io = new IntersectionObserver(ents => {
          if (ents.some(x => x.isIntersecting)) { io.disconnect(); loadInteract().then(() => GB.initSched && GB.initSched()); }
        }, { rootMargin: '250px' });
        io.observe(sc);
      }
    }
  }

  evaluate(false);
  wireLazy();
  loadTracked();
})();
