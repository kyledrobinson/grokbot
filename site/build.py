#!/usr/bin/env python3
"""Step 2 of the site pipeline: rebuild index.html from saved records. Paper only.

    python3 site/export_box_data.py   # step 1: write data/ from the box's source files
    python3 site/build.py             # step 2: rebuild + validate index.html (refuses to write on failure)

Reads only: the newest official record in captain-v3/research/math_momentum/records/, data/crypto/, data/sports/,
and (to verify Kyle's record) /workspace/sports-picks/picks.jsonl. Writes only: index.html, data/site/*.
Never writes under captain-v3/. Stdlib only, no network."""
import datetime as dt, hashlib, heapq, html, json, math, os, re, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
UTC = dt.timezone.utc
REPO = "https://github.com/kyledrobinson/grokbot"
PAGES_URL = "https://kyledrobinson.github.io/grokbot/"
MM = "captain-v3/research/math_momentum"

# ---- sports page rules (the box's approved rules; nothing here sizes or places a bet) ----
PRICE_MAX_AGE_MIN = 60   # a price older than this is stale -> the board's BET is shown as unverified
PRICE_AGREE_CENTS = 3.0  # Polymarket vs live DraftKings further apart than this -> conflicting odds
VERDICT_MIN = 10         # FOLLOW / FADE verdicts need 10+ graded picks (callers_section.py)
TRUSTED_MIN = 30         # a source counts for the board only after 30 graded picks (consensus.py)
PICKS_JSONL = os.environ.get("PICKS_JSONL", "/workspace/sports-picks/picks.jsonl")


class _EasternTZ(dt.tzinfo):
    """Exact America/Toronto (US/Canada Eastern post-2007 DST) without zoneinfo/tzdata import overhead."""
    _STD = dt.timedelta(hours=-5)
    _DST = dt.timedelta(hours=-4)
    _ONE = dt.timedelta(hours=1)
    _ZERO = dt.timedelta(0)
    _CACHE = {}

    @classmethod
    def _bounds(cls, year):
        b = cls._CACHE.get(year)
        if b is None:
            mar1_wd = dt.date(year, 3, 1).weekday()
            dst_start = dt.datetime(year, 3, 1 + (6 - mar1_wd) % 7 + 7, 2, 0)
            nov1_wd = dt.date(year, 11, 1).weekday()
            dst_end = dt.datetime(year, 11, 1 + (6 - nov1_wd) % 7, 2, 0)
            b = (dst_start, dst_end, dst_start + dt.timedelta(hours=5), dst_end + dt.timedelta(hours=4))
            cls._CACHE[year] = b
        return b

    def _is_dst(self, d):
        if d is None:
            return False
        s, e, _, _ = self._bounds(d.year)
        naive = d.replace(tzinfo=None)
        if naive < s or naive >= e:
            return False
        if naive >= e - self._ONE:
            return getattr(d, "fold", 0) == 0
        return True

    def fromutc(self, dt_utc):
        naive_utc = dt_utc.replace(tzinfo=None)
        _, _, u_start, u_end = self._bounds(naive_utc.year)
        if u_start <= naive_utc < u_end:
            return (naive_utc + self._DST).replace(tzinfo=self, fold=0)
        fold = 1 if u_end <= naive_utc < u_end + self._ONE else 0
        return (naive_utc + self._STD).replace(tzinfo=self, fold=fold)

    def utcoffset(self, d):
        return self._DST if self._is_dst(d) else self._STD

    def dst(self, d):
        return self._ONE if self._is_dst(d) else self._ZERO

    def tzname(self, d):
        return "EDT" if self._is_dst(d) else "EST"


ET = _EasternTZ()
_MONTHS = {"JAN": 1, "FEB": 2, "MAR": 3, "APR": 4, "MAY": 5, "JUN": 6,
           "JUL": 7, "AUG": 8, "SEP": 9, "OCT": 10, "NOV": 11, "DEC": 12}
_MM_REC_RE = re.compile(r"^\? captain-v3/research/math_momentum/records/MM-[0-9]{8}-[0-9]{4}-v[0-9.]+\.json$")
_MM_REC_V1_RE = re.compile(r"^\?\? captain-v3/research/math_momentum/records/MM-[0-9]{8}-[0-9]{4}-v[0-9.]+\.json$")
_KV_RE = re.compile(r"(\w+)=(\S+)")
_OPEN_BLOCK_RE = re.compile(r"<(?:div|table)\b")
_P_TAG_RE = re.compile(r"</?p(?:\s[^>]*)?>")
_HTML_TAG_STRIP_RE = re.compile(r"<[^>]+>")


def rd(rel):
    with open(os.path.join(ROOT, rel), encoding="utf-8") as f:
        return f.read()


def rdb(rel):
    """Read file once as LF-normalized bytes (no-op on Linux LF; matches repo LF on Windows CRLF)."""
    with open(os.path.join(ROOT, rel), "rb") as f:
        raw = f.read()
    return raw.replace(b"\r\n", b"\n") if b"\r\n" in raw else raw


def jl(rel):
    return json.loads(rdb(rel))


def sha(text):
    return hashlib.sha256(text.encode() if isinstance(text, str) else text).hexdigest()


def git(*a):
    try:
        return subprocess.run(("git",) + a, cwd=ROOT, capture_output=True, text=True, timeout=20,
                              env={**os.environ, "GIT_OPTIONAL_LOCKS": "0"}).stdout.strip()
    except Exception:
        return ""


def _start_git_info():
    """Launch combined git commit + captain-v3 dirty check asynchronously."""
    try:
        return subprocess.Popen(
            ("git", "status", "--porcelain=v2", "--branch", "--", "captain-v3"),
            cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
            env={**os.environ, "GIT_OPTIONAL_LOCKS": "0"},
        )
    except Exception:
        return None


def _finish_git_info(proc):
    commit, v3_dirty = "", []
    if proc is not None:
        try:
            out, _ = proc.communicate(timeout=20)
            for line in out.splitlines():
                if line.startswith("# branch.oid "):
                    oid = line[13:].strip()
                    if oid and oid != "(initial)":
                        commit = oid
                elif not line.startswith("#") and line:
                    if _MM_REC_RE.match(line):
                        continue
                    v3_dirty.append(line)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass
    if not commit:
        commit = git("rev-parse", "HEAD")
    return commit, v3_dirty


def esc(x):
    return html.escape(str(x), quote=True)


def parse_z(s):
    if len(s) > 17:
        return dt.datetime.fromisoformat(s[:19] + "+00:00")
    return dt.datetime.fromisoformat(s[:-1] + ":00+00:00")


def fmt_dt(d, fmt):
    """Cross-platform strftime supporting POSIX %-d and %-I on Windows and Unix."""
    if "%-" in fmt:
        fmt = fmt.replace("%-d", str(d.day)).replace("%-I", str(d.hour % 12 or 12))
    return d.strftime(fmt)


def et(s, fmt="%a %b %-d, %-I:%M %p ET"):
    return fmt_dt(parse_z(s).astimezone(ET), fmt)


def money(x, nd=2):
    if x is None:
        return "–"
    return ("−$" if x < 0 else "+$" if x > 0 else "$") + f"{abs(x):.{nd}f}"


def pct(x, nd=0):
    return "–" if x is None else f"{x * 100:.{nd}f}%"


def cls(x):
    return "pos" if (x or 0) > 0 else "neg" if (x or 0) < 0 else ""


def table(head, rows, klass=""):
    """rows: list of cell lists, or (raw_tr_attrs, cells) tuples.
    Head items: (label, css_class) or (label, css_class, title_attr).
    Cells: string or (extra_td_class, html_str) tuple."""
    cols = []
    th_parts = []
    for item in head:
        t, c = item[0], item[1]
        ttl = f' title="{item[2]}"' if len(item) > 2 and item[2] else ""
        cols.append(c)
        th_parts.append(f'<th{f" class=\"{c}\"" if c else ""}{ttl}>{t}</th>')
    parts = []
    for r in rows:
        if isinstance(r, tuple):
            attrs, cells = r
        else:
            attrs, cells = "", r
        tds = []
        for i, v in enumerate(cells):
            c = cols[i]
            if isinstance(v, tuple):
                ec, val = v
                fc = f"{c} {ec}".strip() if ec else c
            else:
                fc, val = c, v
            tds.append(f'<td{f" class=\"{fc}\"" if fc else ""}>{val}</td>')
        parts.append(f"<tr{attrs}>{''.join(tds)}</tr>")
    kattr = f' class="{klass}"' if klass else ""
    return f'<div class="tw"><table{kattr}><thead><tr>{"".join(th_parts)}</tr></thead><tbody>{"".join(parts)}</tbody></table></div>'


def chip(text, kind):
    return f'<span class="chip {kind}">{esc(text)}</span>'


def _strip_x(u):
    if not u:
        return ""
    return u[14:] if u.startswith("https://x.com/") else u


# ======================= crypto shadow block =======================
CLASS_TXT = {"UP": "UP (above +{b}%)", "RANGE": "RANGE (within ±{b}%)", "DOWN": "DOWN (below −{b}%)"}
GATE_TXT = {"data_quality": "Data", "ev_lcb_positive": "EV>0", "conformal_singleton": "Conformal", "prob_above_lcb": "Prob", "margin": "Margin",
            "disagreement": "Agree", "uphill_candidate": "Momentum", "risk": "Risk", "switching": "Hysteresis"}
GATE_HELP = {"data_quality": "bars at cutoff, no gaps, Binance vs Coinbase within 0.35%, cost quote present", "ev_lcb_positive": "cautious net EV after stressed costs above $0",
             "conformal_singleton": "conformal set is one direction and coverage is on target", "prob_above_lcb": "calibrated probability reliably above base rate",
             "margin": "top-class margin above its 75th percentile, in the trade direction", "disagreement": "sub-models agree (below median disagreement)",
             "uphill_candidate": "uphill momentum score and slope past threshold with the 1h trend (regime)", "risk": "inside 06:00–11:45 ET, planned loss ≤ 2% of $50, ≤ 2×",
             "switching": "gain over current position clears switch cost plus hysteresis buffer"}


def crypto(cfg, cfg_bytes=None):
    if cfg_bytes is None:
        cfg_bytes = rdb("captain-v3/config/math-momentum-v1.0.1.json")
    rec_dir = os.path.join(ROOT, MM, "records")
    latest_name = None
    with os.scandir(rec_dir) as it:
        for e in it:
            nm = e.name
            if nm.startswith("MM-") and nm.endswith(".json") and (latest_name is None or nm > latest_name):
                latest_name = nm
    rp = os.path.join(rec_dir, latest_name)
    with open(rp, "rb") as f:
        raw_b = f.read()
    if b"\r\n" in raw_b:
        raw_b = raw_b.replace(b"\r\n", b"\n")
    r = json.loads(raw_b)
    rel = f"{MM}/records/{latest_name}"
    band = cfg["outcomes"]["15m"]["band_pct"]
    mm_dir = os.path.join(ROOT, MM)
    py_names = sorted(e.name for e in os.scandir(mm_dir) if e.name.endswith(".py") and e.is_file())
    code_h = hashlib.sha256()
    for nm in py_names:
        with open(os.path.join(mm_dir, nm), "rb") as f:
            b = f.read()
        code_h.update(b.replace(b"\r\n", b"\n") if b"\r\n" in b else b)
    checks = {"config_hash_matches_repo": r["config_hash"] == sha(cfg_bytes),
              "code_hash_matches_repo": r["code_hash"] == code_h.hexdigest(),
              "states_enumerated": len(r["joint_state"]["all_states"]),
              "shadow_only": r.get("shadow_only") is True and r.get("affects_official_v3") is False}
    mk = list(r["assets"])
    # recompute the one-leg state mu from the per-asset record (independent consistency check across all 27 states)
    ok = True
    max_open = cfg["risk"]["max_open_positions"]
    all_states = r["joint_state"]["all_states"]
    for st in all_states:
        sv = st["state"]
        legs = [(i, s) for i, s in enumerate(sv) if s]
        if len(legs) == 1:
            i, s = legs[0]; a = r["assets"][mk[i]]
            mu = a["opportunity"]["LONG" if s > 0 else "SHORT"]["ev_lcb"] / a["ev_detail"]["notional_usd"]
            ok &= abs(mu - st["mu"]) < 1e-9
        ok &= st["feasible"] == (sum(abs(x) for x in sv) <= max_open)
    checks["joint_state_recomputed_from_assets"] = bool(ok)
    non_wait = [g for g in r["gates_by_alternative"] if not g["failed"]]
    checks["at_most_one_action"] = (r["action"] == "WAIT" and not non_wait) or (r["action"] != "WAIT" and len(r["action"].split()) == 2)

    rows, evrows, scrows = [], [], []
    for m in mk:
        a = r["assets"][m]
        p_up, p_range, p_down = a["p_up"], a["p_range"], a["p_down"]
        top = "UP" if (p_up >= p_range and p_up >= p_down) else ("RANGE" if p_range >= p_down else "DOWN")
        cset_list = a["conformal_set"]
        cset = "/".join(x[0] + x[1:].lower() for x in cset_list)
        conf = "low" if len(cset_list) > 1 else "single-direction set"
        rows.append([f"<b>{m}</b>", CLASS_TXT[top].format(b=band), pct(p_up), pct(p_range), pct(p_down),
                     f'{a["confidence_margin"]:.2f} <span class="muted">({conf}: {cset})</span>',
                     f'15 min → {et(a["target_end_ts"], "%-I:%M %p ET")}'])
        for side, ck in (("LONG", "costs_long"), ("SHORT", "costs_short")):
            sl = side.lower()
            c = a[ck]; net = a["ev_" + sl + "_net"]; lcb = a["ev_" + sl + "_lcb"]
            gross = net + c["total_stressed"]
            fees = c["open_fee"] + c["close_fee_est"]
            spread = c["open_price_impact"] + c["close_price_impact_est"] + c["collateral_conversion"]
            other = c["network_open"] + c["network_close_est"] + c["borrow_hold"] + (c["total_stressed"] - c["total_base"])
            evrows.append([f"{m} {sl}", money(gross, 3), money(-fees, 3), money(-spread, 3), money(-c["modeled_slippage"], 3), money(-other, 3),
                           (cls(net), money(net, 3)), money(lcb - net, 3), f'<b class="{cls(lcb)}">{money(lcb, 3)}</b>',
                           a["quote_" + sl]["status"]])
        s = a["session_close"]
        scrows.append([m, pct(s["p_up"]), pct(s["p_range"]), pct(s["p_down"]), "/".join(x.title() for x in s["conformal_set"]), et(s["target_end_ts"], "%a %-I:%M %p ET")])
    order = cfg["gates_order"]
    grows = []
    for g in r["gates_by_alternative"]:
        cells = []
        gg = g["gates"]; gf = g["failed"]
        first_k = gf[0] if gf else None
        for k in order:
            passed = gg[k]
            if first_k == k:
                cells.append('<span class="no first">✗</span>')
            else:
                cells.append(("ok", "✓") if passed else ("no", "✗"))
        grows.append([f'{g["market"]} {g["side"].lower()}', money(g["ev_lcb"], 3), f'{money(g["switch"]["required"], 3)[1:]}'] + cells +
                     [f'{len(order) - len(gf)}/{len(order)}'])
    lab = lambda st: " ".join(f'{m}{"▲" if s > 0 else "▼" if s < 0 else "·"}' for m, s in zip(mk, st))
    feas_rows, infeas_rows = [], []
    for i, s in enumerate(all_states):
        st_lbl = lab(s["state"])
        j_s, mu_s, sig_s, es_s = f'{s["J"] * 1e4:+.1f}', f'{s["mu"] * 1e4:+.1f}', f'{math.sqrt(s["var"]) * 1e4:.1f}', f'{s["tail_es95"] * 1e4:.1f}'
        if s["feasible"]:
            feas_rows.append(((' class="flat"' if not any(s["state"]) else ""), [i + 1, st_lbl, j_s, mu_s, sig_s, es_s, "yes"]))
        else:
            infeas_rows.append([i + 1, st_lbl, j_s, mu_s, sig_s, es_s])
    feas = len(feas_rows)
    best_non_flat = next(s for s in all_states if any(s["state"]) and s["feasible"])
    js = r["joint_state"]
    best = max(((m, sd, r["assets"][m]["ev_" + sd + "_lcb"]) for m in mk for sd in ("long", "short")), key=lambda x: x[2])
    return {"record": r, "rel": rel, "sha": sha(raw_b), "checks": checks, "band": band, "asset_rows": rows, "ev_rows": evrows, "sc_rows": scrows,
            "gate_rows": grows, "state_rows_feas": feas_rows, "state_rows_infeas": infeas_rows, "feasible": feas,
            "best_non_flat": (lab(best_non_flat["state"]), best_non_flat["J"]),
            "best_lcb": best, "stress": js["stressed_toward_one"], "mean_corr": js["mean_corr"]}


# ======================= sports =======================
VERDICT = {"follow": ("FOLLOW", "good"), "fade": ("FADE", "bad"), "neutral": ("NEUTRAL", "neutral"), "small": ("small sample", "warn")}
TIER_RANK = {"30+": 0, "10-29": 1, "<10": 2}
_KIND_CODE = {"x": 0, "kyle": 1, "kyle_seed": 2, "sc": 3}
_V_CODE = {"follow": 0, "fade": 1, "neutral": 2, "small": 3}
_COMPACT_KEYS = ("g", "w", "l", "p", "wp", "roi", "clv", "aw", "al", "fw", "fl", "froi", "v", "sp", "last")


def tier(g):
    return "30+" if g >= TRUSTED_MIN else "10-29" if g >= VERDICT_MIN else "<10"


def _make_pick_ts_parser(as_of):
    yr = as_of.year
    yr_prev = yr - 1
    cutoff = as_of + dt.timedelta(days=2)
    cache = {}
    months = _MONTHS
    datetime_cls = dt.datetime

    def parse(s):
        d = cache.get(s)
        if d is not None:
            return d
        sp1 = s.find(" ")
        sp2 = s.find(" ", sp1 + 1)
        col = s.find(":", sp2 + 1)
        if sp1 == 3 and sp2 > 4 and col > sp2:
            mon = months.get(s[:3].upper())
            if mon is not None:
                day = int(s[4:sp2])
                hr = int(s[sp2 + 1:col])
                mn = int(s[col + 1:col + 3])
                ampm = s[col + 3:].upper()
                if ampm == "PM":
                    if hr != 12:
                        hr += 12
                elif hr == 12:
                    hr = 0
                d = datetime_cls(yr, mon, day, hr, mn, tzinfo=ET)
                if d > cutoff:
                    d = datetime_cls(yr_prev, mon, day, hr, mn, tzinfo=ET)
                cache[s] = d
                return d
        d = datetime_cls.strptime(f"{yr} {s.upper()}", "%Y %b %d %I:%M%p").replace(tzinfo=ET)
        if d > cutoff:
            d = d.replace(year=yr_prev)
        cache[s] = d
        return d

    return parse


def verify_kyle(led):
    """Recount Kyle's own logged picks straight from picks.jsonl (independent of sp_common) and compare
    with the ledger row the page shows. Any mismatch is a validation failure."""
    K = led["K"]
    kyle_idx, kyle_row = None, None
    for idx, f in enumerate(led["F"]):
        if f[1] == "kyle":
            kyle_idx = idx
            kyle_row = dict(zip(K, f[3]))
            break
    shown = {"w": kyle_row["w"], "l": kyle_row["l"], "pnl": kyle_row["pnl"]} if kyle_row else None

    if os.path.exists(PICKS_JSONL):
        with open(PICKS_JSONL, encoding="utf-8") as f:
            raw = f.read()
        picks, settle, repl = {}, {}, set()
        if "\\u" not in raw:
            kyle_pids = set()
            pos = 0
            n = len(raw)
            seen_starts = set()
            while True:
                hit = raw.find("kyle", pos)
                if hit < 0:
                    break
                ls = raw.rfind("\n", 0, hit) + 1
                le = raw.find("\n", hit)
                if le < 0:
                    le = n
                pos = le + 1
                if ls in seen_starts:
                    continue
                seen_starts.add(ls)
                line = raw[ls:le].strip()
                if not line:
                    continue
                r = json.loads(line)
                if r.get("type") == "pick" and r.get("source") == "kyle" and r.get("pick_id"):
                    kyle_pids.add(r["pick_id"])
            if kyle_pids:
                pat = re.compile("|".join(re.escape(pid) for pid in kyle_pids))
                seen_lines = set()
                for m in pat.finditer(raw):
                    ls = raw.rfind("\n", 0, m.start()) + 1
                    if ls in seen_lines:
                        continue
                    seen_lines.add(ls)
                    le = raw.find("\n", m.end())
                    line = raw[ls:n if le < 0 else le].strip()
                    if not line:
                        continue
                    r = json.loads(line)
                    t = r.get("type")
                    pid = r.get("pick_id")
                    if t == "pick" and pid not in picks:
                        picks[pid] = r
                        if r.get("replaces"):
                            repl.add(r["replaces"])
                    elif t == "settle" and pid not in settle:
                        settle[pid] = r
        else:
            for line in raw.splitlines():
                if not line.strip():
                    continue
                r = json.loads(line)
                t = r.get("type")
                pid = r.get("pick_id")
                if t == "pick" and pid not in picks:
                    picks[pid] = r
                    if r.get("replaces"):
                        repl.add(r["replaces"])
                elif t == "settle" and pid not in settle:
                    settle[pid] = r
        own = [p for k, p in picks.items() if p.get("source") == "kyle" and k not in repl and (p.get("call") or "side") == "side"]
        res = [settle[p["pick_id"]] for p in own if p["pick_id"] in settle]
        w = sum(1 for s in res if s.get("result") == "W")
        l = sum(1 for s in res if s.get("result") == "L")
        pnl = round(sum(s.get("pnl_usd") or 0 for s in res), 2)
        ok = bool(kyle_row) and (w, l) == (kyle_row["w"], kyle_row["l"]) and abs(pnl - (kyle_row["pnl"] or 0)) < 0.005
        return {"ok": ok, "picks_jsonl": {"picks": len(own), "w": w, "l": l, "pnl": pnl}, "page": shown}

    kc = (led.get("kyle_check") or {}).get("own")
    if kc and kyle_idx is not None:
        w = l = 0
        pnl = 0.0
        for p in led["P"]:
            if p[0] == kyle_idx:
                if p[5] == "W":
                    w += 1
                elif p[5] == "L":
                    l += 1
                if p[6] is not None:
                    pnl += p[6]
        pnl = round(pnl, 2)
        ok = (
            bool(kyle_row)
            and (w, l) == (kyle_row["w"], kyle_row["l"]) == (kc["w"], kc["l"])
            and abs(pnl - (kyle_row["pnl"] or 0)) < 0.005
            and abs(pnl - (kc["net_usd"] or 0)) < 0.005
        )
        return {"ok": ok, "picks_jsonl": {"picks": kc["picks"], "w": kc["w"], "l": kc["l"], "pnl": kc["net_usd"]}, "page": shown}

    return {"ok": False, "why": f"{PICKS_JSONL} not found"}


def sports(input_hashes=None):
    if input_hashes is None:
        input_hashes = {}
    led_b = rdb("data/sports/ledger.json")
    up_b = rdb("data/sports/upcoming.json")
    sched_b = rdb("data/sports/schedule_snapshot.psv")
    input_hashes["data/sports/ledger.json"] = sha(led_b)
    input_hashes["data/sports/upcoming.json"] = sha(up_b)
    input_hashes["data/sports/schedule_snapshot.psv"] = sha(sched_b)

    led = json.loads(led_b)
    up = json.loads(up_b)
    as_of = parse_z(led["meta"]["generated_utc"]).astimezone(ET)
    parse_pick_ts = _make_pick_ts_parser(as_of)

    K, G, F_list = led["K"], led["G"], led["F"]
    k_pos = {name: i for i, name in enumerate(K)}
    IG, IROI, IV, ISP = k_pos["g"], k_pos["roi"], k_pos["v"], k_pos["sp"]

    bettors = []
    idx = {}
    ranked_src = []
    vc = {"follow": 0, "fade": 0, "neutral": 0, "small": 0}
    kb = sb = None
    for i, f in enumerate(F_list):
        o_raw = f[3]
        g_cnt = o_raw[IG]
        b = {"i": i, "name": f[0], "kind": f[1], "x": f[2] or None, "o_raw": o_raw, "sp_raw": f[4]}
        bettors.append(b)
        idx[f[0]] = b
        if f[1] == "kyle" and kb is None:
            kb = b
        elif f[1] == "kyle_seed" and sb is None:
            sb = b
        if g_cnt:
            ranked_src.append(b)
            v = o_raw[IV]
            if v in vc:
                vc[v] += 1

    def _sort_key_raw(row):
        g_cnt = row[IG]
        roi = row[IROI]
        return (0 if g_cnt >= TRUSTED_MIN else 1 if g_cnt >= VERDICT_MIN else 2, -(roi if roi is not None else -9), -g_cnt)

    ranked = sorted(ranked_src, key=lambda b: _sort_key_raw(b["o_raw"]))
    for k, b in enumerate(ranked):
        b["rank"] = k + 1

    games = []
    for g in up["games"]:
        tr = []
        for t in g["tracked"]:
            b = idx.get(t["name"])
            if b:
                o_raw = b["o_raw"]
                tr.append(dict(t, v=o_raw[IV], g=o_raw[IG]))
            else:
                tr.append(dict(t, v="small", g=0))
        games.append(dict(g, tracked=tr))

    pend = []
    done_count = 0
    done_heap = []
    kyle_idx = kb["i"] if kb else None
    kyle_pts = []
    for seq, p in enumerate(led["P"]):
        res = p[5]
        if res == "":
            b = bettors[p[0]]
            o_raw = b["o_raw"]
            ts = parse_pick_ts(p[2]) if p[2] else None
            gm = G[p[1]]
            pend.append({"name": b["name"], "x": p[7] or b["x"], "game": gm[0], "sport": gm[1], "side": p[3], "price": p[4],
                         "made": fmt_dt(ts, "%b %-d %-I:%M %p") if ts else "", "v": o_raw[IV], "g": o_raw[IG]})
        elif res in ("W", "L", "P") and p[2]:
            done_count += 1
            ts = parse_pick_ts(p[2])
            if p[0] == kyle_idx and p[6] is not None:
                kyle_pts.append((ts, seq, p[6]))
            b = bettors[p[0]]
            key = (ts, b["name"], -seq)
            if len(done_heap) < 15:
                gm = G[p[1]]
                heapq.heappush(done_heap, (key, (ts, b["name"], gm[0], gm[1], p[3], p[4], res, p[6], p[7])))
            elif key > done_heap[0][0]:
                gm = G[p[1]]
                heapq.heapreplace(done_heap, (key, (ts, b["name"], gm[0], gm[1], p[3], p[4], res, p[6], p[7])))
    done_heap.sort(key=lambda x: x[0], reverse=True)
    done_top15 = [item[1] for item in done_heap]
    kyle_pts.sort(key=lambda x: (x[0], x[1]))

    sched_count, smeta = 0, {}
    for line in sched_b.decode("utf-8").split("\n"):
        if line.startswith("#"):
            for k, v in _KV_RE.findall(line):
                smeta[k] = v
        elif line:
            sched_count += 1

    by_sport = {}
    for b in ranked:
        sp_raw = b["sp_raw"]
        if sp_raw:
            for s, row in sp_raw.items():
                if row[IG]:
                    by_sport.setdefault(s, []).append((b, row))
        else:
            o_raw = b["o_raw"]
            if o_raw[IG]:
                for s in o_raw[ISP]:
                    by_sport.setdefault(s, []).append((b, o_raw))

    return {"led": led, "up": up, "bettors": bettors, "ranked": ranked, "games": games, "pending": pend, "done_top15": done_top15,
            "done_count": done_count, "kyle_pts": kyle_pts, "sched_count": sched_count, "sched_meta": smeta, "kyle": verify_kyle(led), "kb": kb, "sb": sb,
            "by_sport": by_sport, "k_pos": k_pos, "sort_key_raw": _sort_key_raw,
            "counts": {"forecasters": len(F_list), "with_graded": len(ranked), "picks": len(led["P"]), "graded": done_count, "games": len(G),
                       "follow": vc["follow"], "fade": vc["fade"], "neutral": vc["neutral"], "small": vc["small"]}}


def _write_lazy_shards(S, C, input_hashes):
    """Write derived lazy JSON artifacts under data/site/ (skipped when input hashes are unchanged)."""
    out_dir = os.path.join(ROOT, "data", "site")
    os.makedirs(out_dir, exist_ok=True)
    sig = {"v": 1, "ledger": input_hashes["data/sports/ledger.json"], "upcoming": input_hashes["data/sports/upcoming.json"], "crypto": C["sha"]}
    sig_path = os.path.join(out_dir, "shards_manifest.json")
    if os.path.exists(sig_path):
        try:
            if json.loads(rdb("data/site/shards_manifest.json")) == sig and os.path.exists(os.path.join(out_dir, "picks_15.json")):
                return
        except Exception:
            pass

    k_pos = S["k_pos"]
    c_idx = [k_pos[k] for k in _COMPACT_KEYS]
    iv_pos = 12  # index of "v" in _COMPACT_KEYS

    def pack_o(raw):
        arr = [raw[i] for i in c_idx]
        arr[iv_pos] = _V_CODE.get(arr[iv_pos], 3)
        return arr

    # 1. Infeasible 20 states of the 27-state crypto matrix
    with open(os.path.join(out_dir, "crypto_states_infeasible.json"), "wb") as f:
        f.write(json.dumps({"run_id": C["record"]["run_id"], "rows": C["state_rows_infeas"]}, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))

    # 2. Lazy below-the-fold sports/session-close tables (sc, pend, done, top-8 sport boards)
    sort_key_raw = S["sort_key_raw"]
    sb_out = {}
    for s in sorted(S["by_sport"]):
        entries = S["by_sport"][s]
        top8 = heapq.nsmallest(8, enumerate(entries), key=lambda pair: (*sort_key_raw(pair[1][1]), pair[0]))
        sb_out[s] = [[b["name"], b["kind"], _strip_x(b["x"]), pack_o(row)] for _, (b, row) in top8]
    pend_sorted = sorted(S["pending"], key=lambda p: (p["game"], p["side"]))
    pend_compact = [[p["name"], _strip_x(p["x"]), p["game"], p["sport"], p["side"], p["price"], p["made"], p["v"], p["g"]] for p in pend_sorted]
    done_compact = [[fmt_dt(d[0], "%b %-d"), d[1], d[2], d[3], d[4], d[5], d[6], d[7], _strip_x(d[8])] for d in S["done_top15"]]
    with open(os.path.join(out_dir, "sports_lazy.json"), "wb") as f:
        f.write(json.dumps({"sc": C["sc_rows"], "pend": pend_compact, "done": done_compact, "sb": sb_out}, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))

    # 3. Compact bettors index (all 1,205) + verdicted-only index (44 FOLLOW/FADE/NEUTRAL)
    b_all, b_verd = [], []
    iv_raw = k_pos["v"]
    for b in S["ranked"]:
        sp_c = {s: pack_o(v) for s, v in b["sp_raw"].items()} if b["sp_raw"] else 0
        row = [b["i"], b["name"], _KIND_CODE.get(b["kind"], 0), _strip_x(b["x"]), pack_o(b["o_raw"]), sp_c]
        b_all.append(row)
        if b["o_raw"][iv_raw] != "small":
            b_verd.append(row)
    with open(os.path.join(out_dir, "bettors_index.json"), "wb") as f:
        f.write(json.dumps({"B": b_all}, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    with open(os.path.join(out_dir, "bettors_verdicted.json"), "wb") as f:
        f.write(json.dumps({"B": b_verd}, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))

    # 4. 16 pick shards partitioned by bettor_idx & 15
    G = S["led"]["G"]
    shard_p = [{} for _ in range(16)]
    shard_g_map = [{} for _ in range(16)]
    shard_g_list = [[] for _ in range(16)]
    for p in S["led"]["P"]:
        bi = p[0]
        sh = bi & 15
        g_orig = p[1]
        gm = shard_g_map[sh]
        g_loc = gm.get(g_orig)
        if g_loc is None:
            g_loc = len(shard_g_list[sh])
            gm[g_orig] = g_loc
            shard_g_list[sh].append(G[g_orig])
        shard_p[sh].setdefault(str(bi), []).append([g_loc, p[2], p[3], p[4], p[5], p[6], _strip_x(p[7]), p[8]])
    for sh in range(16):
        with open(os.path.join(out_dir, f"picks_{sh}.json"), "wb") as f:
            f.write(json.dumps({"G": shard_g_list[sh], "P": shard_p[sh]}, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))

    with open(sig_path, "wb") as f:
        f.write(json.dumps(sig, separators=(",", ":")).encode("utf-8"))


def board_call(g, now):
    """The board's own call (consensus.py: BET needs a 3c edge and a source with 30+ graded picks), checked for freshness."""
    b = g.get("board")
    started = parse_z(g["start_utc"]) <= now
    if not b:
        return {"state": "none", "started": started, "age_min": None}
    age = (now - parse_z(b["price_as_of"])).total_seconds() / 60 if b.get("price_as_of") else 1e9
    st = "started" if started else ("bet" if b["action"] == "BET" and age <= PRICE_MAX_AGE_MIN else "bet_stale" if b["action"] == "BET" else "wait")
    return {"state": st, "started": started, "age_min": round(age)}


# ======================= page =======================
def age_span(ts, max_min, now, prefix=""):
    """Age text rendered at build time; the browser refreshes it on every view."""
    m = (now - parse_z(ts)).total_seconds() / 60
    txt = "just now" if m < 1 else f"{round(m)} min old" if m < 90 else f"{m / 60:.1f} h old" if m < 2880 else f"{round(m / 1440)} days old"
    pa = f' data-prefix="{esc(prefix)}"' if prefix else ""
    return f'<span data-age="{esc(ts)}" data-max="{max_min}"{pa}>{esc(prefix)}{txt} {chip("fresh" if m <= max_min else "stale", "good" if m <= max_min else "bad")}</span>'


def vchip(v, g=None):
    t, k = VERDICT.get(v, VERDICT["small"])
    return chip(t, k) + (f' <span class="muted">{g} graded</span>' if g is not None else "")


def name_cell(b):
    if b["x"]:
        return f'<a href="{esc(b["x"])}" target="_blank">{esc(b["name"])}</a>'
    tag = {"kyle": "you", "kyle_seed": "seeded", "sc": "agent"}.get(b["kind"], "")
    return esc(b["name"]) + (f' <span class="tag">{tag}</span>' if tag else "")


def wl(w, l):
    return f"{w}-{l}" if (w or l) else "–"


def _row_dict(K, raw):
    return dict(zip(K, raw))


def bettor_row(b, K, raw_o=None, rank=None):
    o = _row_dict(K, raw_o if raw_o is not None else b["o_raw"])
    froi = o["froi"]
    return [rank or b["rank"], name_cell(b), o["g"], f'{o["w"]}-{o["l"]}' + (f'-{o["p"]}' if o["p"] else ""), pct(o["wp"]),
            (cls(o["roi"]), pct(o["roi"])), "–" if o["clv"] is None else (cls(o["clv"]), f'{o["clv"]:+.2f}¢'),
            wl(o["aw"], o["al"]), f'{o["fw"]}-{o["fl"]} <span class="{cls(froi)}">{pct(froi)}</span>' if froi is not None else "–",
            vchip(o["v"]), " ".join(x.upper() for x in o["sp"]), (o["last"] or "")[5:]]


BET_HEAD = [("#", "n"), ("Bettor", ""), ("Graded", "n"), ("W-L", "n"), ("Win", "n"), ("ROI", "n"), ("CLV", "n hide-s"), ("Against crowd W-L", "n"),
            ("Fade W-L · ROI", "n hide-s"), ("Verdict", ""), ("Sports", "hide-s"), ("Last", "n hide-s")]


def v3_changes():
    """Working-tree changes under captain-v3/, ignoring new official MM-*.json records synced from the box."""
    out = []
    for line in git("status", "--porcelain", "--", "captain-v3").splitlines():
        if _MM_REC_V1_RE.match(line):
            continue
        out.append(line)
    return out


def _minify_css(s):
    return "".join(line.strip() for line in s.splitlines() if line.strip())


def _minify_js(s):
    return "\n".join(line.strip() for line in s.splitlines() if line.strip() and not line.lstrip().startswith("//"))


def _clean_box_html(h):
    """Strip redundant empty class attrs and duplicate n n classes in SSR track-record fragment."""
    return h.replace(' class=""', "").replace(' class="n n"', ' class="n"')


def _crypto_viz_html(C):
    """Inline regime probability stacked bars + cautious EV bar chart (zero JS, theme-aware)."""
    r = C["record"]
    prob_rows = []
    ev_items = []
    for m, a in r["assets"].items():
        pu, pr, pd = a["p_up"] * 100, a["p_range"] * 100, a["p_down"] * 100
        prob_rows.append(
            f'<div class="st-row"><div class="st-top"><b>{esc(m)}</b>'
            f'<span><span class="pos">↑{pu:.0f}%</span> · <span style="color:var(--cyan)">↔{pr:.0f}%</span> · <span class="neg">↓{pd:.0f}%</span></span></div>'
            f'<div class="st-bar"><span class="st-up" style="width:{pu:.1f}%"></span><span class="st-rg" style="width:{pr:.1f}%"></span><span class="st-dn" style="width:{pd:.1f}%"></span></div></div>'
        )
        for sd in ("long", "short"):
            ev_items.append((f"{m} {sd}", a["ev_" + sd + "_lcb"]))
    ev_items.sort(key=lambda x: x[1], reverse=True)
    max_ev = max([abs(v) for _, v in ev_items] + [0.01])
    ev_rows = []
    for lbl, v in ev_items:
        w = min(100.0, max(3.0, abs(v) / max_ev * 100.0))
        bc = "pos-b" if v > 0 else "neg-b"
        ev_rows.append(
            f'<div class="hb-row"><span class="hb-lbl">{esc(lbl)}</span>'
            f'<div class="hb-trk"><div class="hb-fill {bc}" style="width:{w:.1f}%"></div></div>'
            f'<span class="hb-val {cls(v)}">{money(v, 3)}</span></div>'
        )
    return (
        '<div class="viz-grid">'
        '<div class="viz-card"><div class="viz-hd"><span class="viz-title">15m Regime Probabilities</span>'
        '<span class="viz-leg"><b class="pos">UP</b> <b style="color:var(--cyan)">RANGE</b> <b class="neg">DOWN</b></span></div>'
        + "".join(prob_rows) + '</div>'
        '<div class="viz-card"><div class="viz-hd"><span class="viz-title">Cautious EV vs WAIT ($0)</span>'
        '<span class="viz-leg">per $50 notional</span></div>'
        + "".join(ev_rows) + '</div></div>'
    )


def _sports_viz_html(S, K):
    """Inline Kyle cumulative P&L SVG line chart + Top bettors ROI horizontal bar chart."""
    # 1. Kyle cumulative P&L SVG chart (explicit closing tags for strict HTML validator)
    cum = [0.0]
    acc = 0.0
    for _, _, pnl in S["kyle_pts"]:
        acc = round(acc + pnl, 2)
        cum.append(acc)
    W, H, pL, pR, pT, pB = 420, 122, 8, 8, 12, 12
    pw, ph = W - pL - pR, H - pT - pB
    lo, hi = min(cum + [0.0]), max(cum + [0.0])
    span = max(hi - lo, 10.0)
    x_at = lambda i: pL + (pw * i / max(1, len(cum) - 1))
    y_at = lambda v: pT + ph - ((v - lo) / span) * ph
    z_y = y_at(0.0)
    pts = " ".join(f"{x_at(i):.1f},{y_at(v):.1f}" for i, v in enumerate(cum))
    area = f"{x_at(0):.1f},{z_y:.1f} {pts} {x_at(len(cum) - 1):.1f},{z_y:.1f}"
    col = "var(--emerald)" if cum[-1] >= 0 else "var(--rose)"
    last_x, last_y = x_at(len(cum) - 1), y_at(cum[-1])
    kyle_svg = (
        f'<svg class="spark" viewBox="0 0 {W} {H}" role="img" aria-label="Kyle cumulative paper P&amp;L">'
        f'<line x1="{pL}" y1="{z_y:.1f}" x2="{W - pR}" y2="{z_y:.1f}" stroke="var(--amber)" stroke-opacity="0.55" stroke-width="1" stroke-dasharray="4 3"></line>'
        f'<polygon points="{area}" fill="{col}" fill-opacity="0.14"></polygon>'
        f'<polyline fill="none" stroke="{col}" stroke-width="2.2" stroke-linejoin="round" stroke-linecap="round" points="{pts}"></polyline>'
        f'<circle cx="{last_x:.1f}" cy="{last_y:.1f}" r="3.8" fill="var(--bg)" stroke="{col}" stroke-width="2.2"></circle>'
        f'</svg>'
        f'<div class="spark-meta"><span>Start $0 · Peak {money(max(cum))}</span><span>Low {money(min(cum))} · Now <b class="{cls(cum[-1])}">{money(cum[-1])}</b></span></div>'
    )

    # 2. Top 6 ranked bettors ROI bar chart
    roi_rows = []
    top6 = [(b["name"], _row_dict(K, b["o_raw"])) for b in S["ranked"][:6]]
    max_r = max([abs(o["roi"] or 0.0) for _, o in top6] + [0.05])
    for nm, o in top6:
        rv = o["roi"] or 0.0
        w = min(100.0, max(4.0, abs(rv) / max_r * 100.0))
        bc = "pos-b" if o["v"] == "follow" else "neg-b" if o["v"] == "fade" else "neu-b"
        short_nm = nm if len(nm) <= 12 else nm[:11] + "…"
        roi_rows.append(
            f'<div class="hb-row"><span class="hb-lbl" title="{esc(nm)} ({o["g"]} graded)">{esc(short_nm)}</span>'
            f'<div class="hb-trk"><div class="hb-fill {bc}" style="width:{w:.1f}%"></div></div>'
            f'<span class="hb-val {cls(rv)}">{pct(rv)}</span></div>'
        )
    return (
        '<div class="viz-grid">'
        f'<div class="viz-card"><div class="viz-hd"><span class="viz-title">Kyle Paper P&amp;L Curve</span>'
        f'<span class="viz-leg">{len(S["kyle_pts"])} graded picks</span></div>{kyle_svg}</div>'
        '<div class="viz-card"><div class="viz-hd"><span class="viz-title">Top Ranked Bettors · ROI</span>'
        '<span class="viz-leg"><b class="pos">FOLLOW</b> <b class="neg">FADE</b></span></div>'
        + "".join(roi_rows) + '</div></div>'
    )


def main():
    git_proc = _start_git_info()
    now = dt.datetime.now(UTC)
    input_hashes = {}
    cfg_b = rdb("captain-v3/config/math-momentum-v1.0.1.json")
    cfg = json.loads(cfg_b)
    C = crypto(cfg, cfg_b)
    r = C["record"]
    box_b = rdb("data/crypto/box_summary.json")
    input_hashes["data/crypto/box_summary.json"] = sha(box_b)
    box = json.loads(box_b)
    S = sports(input_hashes)
    _write_lazy_shards(S, C, input_hashes)
    up = S["up"]
    v3_hash = sha(rdb("captain-v3/config/strategy-v3.1.1.json"))
    commit, v3_dirty = _finish_git_info(git_proc)
    calls = {g["id"]: board_call(g, now) for g in S["games"]}

    # ---- NOW cards ----
    q0 = r["opportunity_queue"][0]
    b_m, b_s, b_v = q0["market"], q0["side"].lower(), q0["ev_lcb"]
    crypto_now = (f'<div class="card"><div class="lab">Crypto · math-momentum shadow</div><div class="big {"wait" if r["action"] == "WAIT" else r["action"].split()[0].lower()}">{esc(r["action"])}</div>'
                  f'<p>Best offer {b_m} {b_s}: cautious net EV <b class="{cls(b_v)}">{money(b_v)}</b> vs $0 for waiting. First failed gate: <b>{GATE_TXT.get(r["decisive_gate"], "none")}</b>.</p>'
                  f'<p class="muted">Block {et(r["cutoff_ts"])} · {age_span(r["cutoff_ts"], 22, now)} · decision window 06:00–11:45 ET, WAIT outside it</p></div>')
    bets, stale, open_g = [], [], []
    for g in S["games"]:
        cs = calls[g["id"]]
        st = cs["state"]
        if st == "bet":
            bets.append(g)
        elif st == "bet_stale":
            stale.append(g)
        if not cs["started"]:
            open_g.append(g)
    if bets:
        g = bets[0]
        sports_big, sports_txt = "BET (paper)", f'{esc(g["board"]["bet_side"])} at {g["board"]["bet_price"]:g}¢ · board edge {g["board"]["edge_cents"]:+.1f}¢' + (f" · {len(bets) - 1} more below" if len(bets) > 1 else "")
    else:
        sports_big = "NO QUALIFYING BET / WAIT"
        if not up["board_shown"]:
            sports_txt = f'The price board is {up["board_age_hours"]:.0f} h old, so no games are shown.'
        elif not open_g:
            sports_txt = "No tracked game is still upcoming."
        elif stale:
            sports_txt = f'The board had a BET on {esc(stale[0]["board"]["bet_side"])}, but its price is over {PRICE_MAX_AGE_MIN} min old (unverified).'
        else:
            sports_txt = f'The board has no BET on any of {len(open_g)} upcoming game{"s" if len(open_g) != 1 else ""}: none has an edge of {up["hurdle_cents"]:g}¢ or more backed by a source with {TRUSTED_MIN}+ graded picks.'
    sports_now = (f'<div class="card"><div class="lab">Sports · paper picks</div><div class="big {"go" if bets else "wait"}" id="sp-big">{sports_big}</div><p id="sp-why">{sports_txt}</p>'
                  f'<p class="muted">{len(open_g)} upcoming games · {len(S["pending"])} pending picks · <a href="#upcoming">details</a></p></div>')

    # ---- freshness ----
    lm = S["led"]["meta"]
    now_et = now.astimezone(ET)
    now_z = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    fres = [
        ["Shadow block (latest official)", f'<a href="{REPO}/blob/{commit}/{C["rel"]}">{r["run_id"]}</a>', et(r["cutoff_ts"]), age_span(r["cutoff_ts"], 22, now)],
        ["Captain v3.1.1 (official paper)", "frozen · " + ("unchanged vs commit" if not v3_dirty else "MODIFIED"), "summary " + box["meta"]["generated_text"], age_span(box["meta"]["generated_utc"], 1560, now)],
        ["Sports ledger (picks.jsonl)", '<a href="data/sports/ledger.json">ledger.json</a>', lm["generated_text"], age_span(lm["generated_utc"], 1560, now)],
        ["Polymarket / DraftKings no-vig prices", "fetch_board.py", et(up["prices_as_of_utc"]) if up["prices_as_of_utc"] else "–",
         age_span(up["prices_as_of_utc"], PRICE_MAX_AGE_MIN, now) if up["prices_as_of_utc"] else chip("missing", "bad")],
        ["Board BET / WAIT calls", "consensus.py", et(up["consensus_as_of_utc"]) if up["consensus_as_of_utc"] else "–",
         age_span(up["consensus_as_of_utc"], PRICE_MAX_AGE_MIN, now) if up["consensus_as_of_utc"] else chip("missing", "bad")],
        ["Schedules + live lines (ESPN, DraftKings)", '<span id="live-src">snapshot</span>', f'<span id="live-ts">{et(S["sched_meta"]["fetched_utc"])}</span>',
         age_span(S["sched_meta"]["fetched_utc"], PRICE_MAX_AGE_MIN, now).replace("<span data-age", '<span id="live-age" data-age', 1)],
        ["Page calculations", f'build <a href="{REPO}/commit/{commit}">{commit[:7]}</a> + working tree', fmt_dt(now_et, "%a %b %-d, %-I:%M %p ET"),
         age_span(now_z, 1560, now)],
    ]
    fresh_html = table([("Source", ""), ("Record", ""), ("As of", "n hide-s"), ("Status", "n")], fres, "fresh")

    # ---- crypto section (7 feasible states SSR + 20 infeasible states collapsed/lazy; deduplicated 9-gate tooltips) ----
    ck = C["checks"]
    th = r["thresholds"]; cf = r["conformal"]
    gate_head = [("Alternative", ""), ("Cautious EV", "n"), ("Hysteresis need", "n hide-s")] + [(GATE_TXT[k], "c") for k in cfg["gates_order"]] + [("Passed", "n")]
    n_infeas = len(C["state_rows_infeas"])
    crypto_html = (
        f'<p class="why"><b>{esc(r["action"])}</b> — {esc(r["decisive_gate_explanation"])} At most one paper action is ever allowed.</p>'
        + _crypto_viz_html(C)
        + table([("Asset", ""), ("Direction (most likely)", ""), ("P up", "n"), ("P range", "n"), ("P down", "n"), ("Confidence (margin)", ""), ("Horizon", "n")], C["asset_rows"])
        + "<h3>Expected value per $50 paper position (after every deduction)</h3>"
        + table([("Trade", ""), ("Gross", "n"), ("Fees", "n"), ("Spread + impact", "n hide-s"), ("Slippage", "n hide-s"), ("Network, borrow, stress", "n hide-s"), ("Net EV", "n"),
                 ("Uncertainty", "n"), ("Cautious EV", "n"), ("Quote", "n hide-s")], C["ev_rows"])
        + '<p class="muted">Net EV = gross − stressed costs from the read-only Jupiter quote. Cautious EV = net − 1.645 × standard error. WAIT = $0.00 and wins unless a cautious EV is above zero.</p>'
        + f'<details><summary>Gate audit: {sum(1 for g in r["gates_by_alternative"] if not g["failed"])} of {len(r["gates_by_alternative"])} long/short alternatives passed all {len(cfg["gates_order"])} gates</summary>'
        + table(gate_head, C["gate_rows"], "gates")
        + f'<p class="muted">✗ outlined = the first gate that stopped it. Thresholds this block: margin ≥ {th["theta_M"]:.2f}, disagreement ≤ {th["theta_D"]:.4f}, '
          f'conformal coverage {pct(cf["rolling_coverage"], 1)} (target {pct(1 - cf["alpha"])}; action permission {"on" if cf["action_permission"] else "off"}). Hover a column header for the rule.</p></details>'
        + f'<details><summary>All 27 long / neutral / short states ({C["feasible"]} feasible under the one-position limit; best is flat at 0.0, best non-flat {C["best_non_flat"][0]} at {C["best_non_flat"][1] * 1e4:+.1f} bp)</summary>'
        + table([("#", "n"), ("State", ""), ("J (bp)", "n"), ("Net μ (bp)", "n"), ("σ (bp)", "n"), ("ES95 (bp)", "n"), ("Feasible", "")], C["state_rows_feas"], "states")
        + f'<details data-inf="1"><summary>Show {n_infeas} infeasible states (over 1 position)</summary><div class="inf-body"><p class="muted">Opens on click.</p></div></details>'
        + f'<p class="muted">J = cautious net return − 10·variance − 0.5·ES95, in basis points of notional. ▲ long, ▼ short, · neutral. Mean correlation {C["mean_corr"]:.2f}; '
          f'{"correlations stressed halfway to 1 (high volatility)" if C["stress"] else "no correlation stress"}; shrinkage 0.3.</p></details>'
        + '<details data-lazy="sc"><summary>Session-close forecast (reported only, never drives the action)</summary><div class="lz-body"><p class="muted">Opens on click.</p></div></details>')
    oph = (box["open_positions_html"] or "–")
    v3note = "<b>Captain v3.1.1:</b> frozen and separate; this page reads it and never writes to it."
    if _OPEN_BLOCK_RE.search(oph):
        open_block = f'<p class="muted"><b>Open paper positions:</b></p>{oph}<p class="muted">{v3note}</p>'
    else:
        inner = _P_TAG_RE.sub("", oph).strip()
        open_block = f'<p class="muted"><b>Open paper positions:</b> {inner} {v3note}</p>'
    crypto_html += (f'{box["morning_tags_html"] or ""}{open_block}'
                    f'<p class="muted">Reproduce: commit <a href="{REPO}/commit/{commit}"><code>{commit[:12]}</code></a> · run <code>{r["run_id"]}</code> · cutoff <code>{r["cutoff_ts"]}</code> · '
                    f'knowledge <code>{r["knowledge_ts"]}</code> · config <code>{r["config_hash"][:12]}</code> {"✓" if ck["config_hash_matches_repo"] else "✗"} · '
                    f'code <code>{r["code_hash"][:12]}</code> {"✓" if ck["code_hash_matches_repo"] else "✗"} · record sha256 <code>{C["sha"][:12]}</code></p>')

    # ---- sports: upcoming games (compact dynamic buttons, zero duplicated mailto blobs) ----
    price_ts = up["prices_as_of_utc"]
    urows = []
    for g in S["games"]:
        c = calls[g["id"]]; b = g.get("board")
        matchup = " vs ".join(esc(s["team"]) for s in g["sides"])
        price = " · ".join(f'{esc(s["team"])} <b>{s["pm"]:g}¢</b>' + (f' <span class="muted">DK {s["dk"]:g}</span>' if s["dk"] is not None else "") for s in g["sides"])
        by_side, uns, has_small = {}, [], False
        for t in g["tracked"]:
            tc = t["call"]
            if tc == "side":
                by_side.setdefault(t["side"], []).append(t)
                if t["v"] == "small":
                    has_small = True
            elif tc == "unsure":
                uns.append(t)
        side_picks = []
        for s in g["sides"]:
            who = by_side.get(s["team"])
            if who:
                side_picks.append(f'<b>{esc(s["team"])}</b>: ' + ", ".join(
                    (f'<a href="{esc(t["post"])}" target="_blank">{esc(t["name"])}</a>' if t["post"] and t["post"].startswith("https://x.com/") else esc(t["name"]))
                    + (" " + vchip(t["v"]) if t["v"] != "small" else "") for t in who))
        if has_small:
            side_picks.append(f'<span class="muted">no chip = under {VERDICT_MIN} graded picks, no verdict</span>')
        if uns:
            side_picks.append("Unsure: " + ", ".join(esc(t["name"]) for t in uns))
        if b:
            if c["state"] == "bet":
                call = chip(f'BET {b["bet_side"]} {b["bet_price"]:g}¢', "good")
            elif c["state"] == "bet_stale":
                call = chip(f'BET {b["bet_side"]}', "warn") + "<br>" + chip("price stale · unverified", "bad")
            elif c["state"] == "started":
                call = chip("STARTED", "neutral")
            else:
                call = chip("WAIT", "neutral")
            why = (f'market {b["market_a"]:g}% → combined {b["combined_a"]:g}% for {esc(g["sides"][0]["team"])}; '
                   f'edge {b["edge_cents"]:+.1f}¢ on {esc(b["edge_side"])} · {b["qualified_sources"]} trusted source{"s" if b["qualified_sources"] != 1 else ""}')
        else:
            call, why = (chip("STARTED", "neutral") if c["started"] else chip("WAIT", "neutral")), "no board call for this game"
        call = f'<span data-verdict>{call}</span><br><span class="muted">{why}</span>'
        gid_esc = esc(g["id"])
        btns = "".join(f'<button type="button" class="pick" data-k="{i}">{esc(s["team"])}</button>' for i, s in enumerate(g["sides"]))
        btns += '<button type="button" class="pick unsure" data-k="u">Unsure</button>'
        urows.append((f' data-game="{gid_esc}"', [
            f'<b>{matchup}</b> <span class="tag">{g["sport"].upper()}</span><br><span class="muted">{et(g["start_utc"], "%a %-I:%M %p ET")} · Moneyline</span>',
            f'{price}<br><span class="muted">Polymarket · {et(g["price_as_of"], "%-I:%M %p")}</span>',
            '<span data-live><span class="muted">Live line…<br>DraftKings · ESPN</span></span>',
            "<br>".join(side_picks) if side_picks else '<span class="muted">no tracked picks</span>',
            call, f'<span class="calls">{btns}</span>']))
    up_head = [("Game · start", ""), ("Price (Polymarket, DK no-vig)", "n"), ("Live line (DraftKings)", "n hide-s"), ("Tracked picks · verdict", ""), ("Board call", ""), ("Your paper call", "")]
    up_html = table(up_head, urows, "up") if urows else '<p class="muted">No upcoming games on the board.</p>'
    cnt = S["counts"]

    # ---- Kyle's record (own logged picks; seeded locks shown separately) ----
    K = S["led"]["K"]
    kb, sb, kv = S["kb"], S["sb"], S["kyle"]
    if kb:
        o = _row_dict(K, kb["o_raw"])
        kyle_html = (f'<div class="cand"><b>Kyle (your own logged picks): {o["w"]}-{o["l"]}' + (f'-{o["p"]}' if o["p"] else "") + f', <span class="{cls(o["pnl"])}">{money(o["pnl"])}</span></b> '
                     f'over {o["g"]} graded at $10 flat · ROI {pct(o["roi"])} · verdict {vchip(o["v"])} · fading you would be {o["fw"]}-{o["fl"]} ({pct(o["froi"])}). '
                     f'<span class="muted">Checked against picks.jsonl at build: {"✓ matches" if kv["ok"] else "✗ MISMATCH"}.</span></div>')
        if sb:
            so = _row_dict(K, sb["o_raw"])
            kyle_html += (f'<p class="muted">Counted separately: {so["g"]} Sports Captain-seeded locks from Oct 1–6, {so["w"]}-{so["l"]}, {money(so["pnl"])}. '
                          f'They are not in your record above. Other tallies of your picks (for example Sports Captain\'s own count) are not used on this page.</p>')
    else:
        kyle_html = '<p class="muted">No picks logged for Kyle.</p>'

    IG = S["k_pos"]["g"]
    sports_sorted = sorted(S["by_sport"])
    sport_boards_html = "".join(
        f'<details data-sb="{s}"><summary>{s.upper()} leaderboard: {len(S["by_sport"][s])} bettors, '
        f'{sum(1 for _, row in S["by_sport"][s] if row[IG] >= TRUSTED_MIN)} with {TRUSTED_MIN}+ graded</summary><div class="sb-body"><p class="muted">Opens on click.</p></div></details>'
        for s in sports_sorted
    )

    # Compact #gb-data without embedded schedule snapshot (fetched lazily from schedule_snapshot.psv on ESPN failure)
    default_pa = S["games"][0]["price_as_of"] if S["games"] else price_ts
    compact_games = []
    for g in S["games"]:
        s0, s1 = g["sides"][0], g["sides"][1]
        b = g.get("board")
        bet_t = [b["bet_side"], b["bet_price"], b["edge_cents"], 0 if b["price_as_of"] == default_pa else b["price_as_of"]] if (b and b["action"] == "BET") else 0
        row = [g["id"], g["sport"], g["start_utc"], [s0["team"], s0["code"], s0["pm"], s1["team"], s1["code"], s1["pm"]]]
        if bet_t or g["price_as_of"] != default_pa:
            row.append(bet_t)
            if g["price_as_of"] != default_pa:
                row.append(g["price_as_of"])
        compact_games.append(row)
    data = {"st": S["sched_meta"]["fetched_utc"], "pa": default_pa,
            "c": [PRICE_MAX_AGE_MIN, PRICE_AGREE_CENTS, VERDICT_MIN, TRUSTED_MIN, up["hurdle_cents"]],
            "g": compact_games}

    track = "".join(
        f'<details{" open" if s["n"] == 2 else ""} data-track="{s["n"]}"><summary>{esc(s["title"])}</summary><div class="tr-body"><p class="muted">{"Loading track record…" if s["n"] == 2 else "Opens on click."}</p></div></details>'
        for s in box["sections"]
    )
    css, js = _minify_css(rd("site/style.css")), _minify_js(rd("site/app.js"))
    data_json = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    cr = up.get("consensus_record") or {}
    ssr_n = 5
    sport_opts = "".join(f'<option value="{s}">{s.upper()}</option>' for s in sports_sorted)
    btable_rows = [(f' data-i="{b["i"]}"', bettor_row(b, K)) for b in S["ranked"][:ssr_n]]
    btable_html = table(BET_HEAD, btable_rows)
    page = (
        f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
        f'<meta name="generator" content="grokbot-site-builder 1.2"><meta name="robots" content="noindex">'
        f'<link rel="preconnect" href="https://site.api.espn.com" crossorigin>'
        f'<link rel="stylesheet" href="styles/theme.css">'
        f'<script>try{{var t=localStorage.getItem("gb-theme");if(t)document.documentElement.dataset.theme=t}}catch(e){{}}</script>'
        f'<title>GrokBot decisions</title><style>{css}</style></head><body><main>'
        f'<header><h1>GrokBot <span class="paper">PAPER ONLY · no real trades or bets</span></h1>'
        f'<nav><a href="#now">Now</a><a href="#crypto">Crypto block</a><a href="#upcoming">Upcoming bets</a><a href="#bettors">Bettors</a><a href="#completed">Completed</a><a href="#schedule">Schedules</a><a href="#track">Track record</a><a href="#fresh">Freshness</a>'
        f'<span class="nav-tools"><a href="benchmarks/" class="nav-bench" title="Performance optimization telemetry">Benchmarks</a><button type="button" id="theme-toggle" class="theme-btn" aria-label="Toggle light or dark theme">☀ Light</button></span></nav></header>'
        f'<section id="now"><h2>Now</h2><div class="cards">{crypto_now}{sports_now}</div></section>'
        f'<section id="crypto"><h2>Crypto: math-momentum shadow block <span class="sub">{et(r["cutoff_ts"])}</span></h2>{crypto_html}</section>'
        f'<section id="upcoming"><h2>Upcoming / pending bets</h2>'
        f'<div class="cand" id="cand"><b id="cand-h">{sports_big}</b> <span id="cand-t">{sports_txt}</span></div>'
        f'{up_html}'
        f'<p class="muted">Board call = the box\'s consensus (consensus.py): <b>BET</b> only when the combined estimate beats the Polymarket price by {up["hurdle_cents"]:g}¢ or more and a source with {TRUSTED_MIN}+ graded picks is behind it; otherwise WAIT. A BET whose price is over {PRICE_MAX_AGE_MIN} min old is shown as unverified. Verdicts: FOLLOW = positive ROI and a win rate above the prices they took; FADE = betting the other side would have made money; {VERDICT_MIN}+ graded picks needed. Prices as of {age_span(price_ts, PRICE_MAX_AGE_MIN, now, et(price_ts) + " · ") if price_ts else "–"}. Paper calls are logged by email at the price shown and rejected after kickoff. Board record so far: {cr.get("bets", 0)} BETs ({cr.get("w", 0)}-{cr.get("l", 0)}, {money(cr.get("net_usd", 0))}) over {cr.get("games_graded", 0)} graded games.</p>'
        f'<details data-lazy="pend"><summary>Pending picks ({len(S["pending"])})</summary><div class="lz-body"><p class="muted">Opens on click.</p></div></details>'
        f'</section>'
        f'<section id="bettors"><h2>Bettors: follow or fade <span class="sub">{cnt["with_graded"]:,} with graded picks · {cnt["follow"]} FOLLOW · {cnt["fade"]} FADE · {cnt["neutral"]} neutral · {cnt["small"]:,} under {VERDICT_MIN} graded</span></h2>'
        f'{kyle_html}{_sports_viz_html(S, K)}'
        f'<div class="cbf"><input id="bq" type="search" placeholder="Search a name or @handle" aria-label="Search bettor"><select id="bsport" aria-label="Sport"><option value="">All sports</option>{sport_opts}</select>'
        f'<select id="btier" aria-label="Verdict"><option value="">Any verdict</option><option value="follow">FOLLOW</option><option value="fade">FADE</option><option value="neutral">NEUTRAL</option><option value="small">Small sample</option></select>'
        f'<button id="bmore" type="button">Show 50 more</button></div>'
        f'<div id="btable">{btable_html}</div><p class="muted" id="bcount">Top {ssr_n} of {len(S["ranked"]):,}. Tap a row for that bettor\'s picks.</p>'
        f'{sport_boards_html}'
        f'<p class="muted">Ranked by sample first ({TRUSTED_MIN}+ graded, then {VERDICT_MIN}–{TRUSTED_MIN - 1}, then under {VERDICT_MIN}), then ROI, so a 2–0 record never outranks a 30-pick one. $10 flat per pick at the Polymarket price when it was posted. CLV = closing price minus pick price. Against crowd = their record when they went against the majority of 3+ other tracked handicappers. Fade = $10 on the other side at 100 minus their price.</p></section>'
        f'<section id="completed"><h2>Completed picks <span class="sub">latest 15 of {cnt["graded"]:,} graded</span></h2>'
        f'<details data-lazy="done"><summary>Show latest 15 graded picks (of {cnt["graded"]:,})</summary><div class="lz-body"><p class="muted">Opens on click.</p></div></details>'
        f'<p class="muted">Graded from Polymarket results. Every pick is in <a href="data/sports/ledger.json">ledger.json</a> (opened via compact shards in the bettor table).</p></section>'
        f'<section id="schedule"><h2>Schedules <span class="sub" id="sched-note">Eastern time · snapshot {et(S["sched_meta"]["fetched_utc"])}</span></h2>'
        f'<div class="tabs" id="sched-tabs"><button type="button" data-v="today" class="on">Today</button></div><div id="sched-body"><p class="muted">Live ESPN schedules populate automatically when scrolled into view.</p></div>'
        f'<p class="muted">NFL, college football (FBS), NBA and NHL from ESPN\'s public scoreboard; lines are DraftKings as relayed by ESPN and are shown for reference only. A game is tagged <span class="tag pk">tracked</span> when it is on the price board. If the live load fails, the saved snapshot is shown and marked stale.</p></section>'
        f'<section id="track"><h2>Track record <span class="sub">box summary {esc(box["meta"]["generated_text"])}</span></h2>{track}</section>'
        f'<section id="fresh"><h2>Data freshness and sources</h2>{fresh_html}<p class="muted">Status is recomputed in your browser each time the page opens. Anything past its limit is labelled stale and cannot support a decision.</p></section>'
        f'<footer><b>Paper only. Live trading off. No real trade, wallet, signing or bet is possible from this page.</b><br>'
        f'Built {fmt_dt(now_et, "%a %b %-d, %Y %-I:%M %p ET")} from <a href="{REPO}/commit/{commit}">{commit[:7]}</a> · <a href="archive.html">Full archive (old dashboard)</a> · <a href="{REPO}/tree/main/{MM}/records">all shadow records</a> · <a href="{REPO}/blob/main/captain-v3/research/math-momentum-structures-v1.md">spec</a> · <a href="data/site/build.json">build record</a></footer>'
        f'</main><div id="pickbar" hidden><div id="pickbtns"></div><button id="pickclear" type="button">Clear</button></div>'
        f'<script type="application/json" id="gb-data">{data_json}</script>'
        f'<script>{js}</script></body></html>\n'
    )
    # ---- validate before writing ----
    v = validate(page)
    if not kv["ok"]:
        v["issues"].append(f"Kyle's record on the page does not match picks.jsonl: {kv}"); v["ok"] = False
    if v3_dirty:
        v["issues"].append(f"captain-v3/ has changes other than new MM- records: {v3_dirty[:5]}"); v["ok"] = False
    if not all(ck.values()):
        v["issues"].append(f"shadow record checks failed: {ck}"); v["ok"] = False
    verdict = sports_big + (f": {sports_txt}" if not bets else f" {sports_txt}")
    page_bytes = page.encode("utf-8")
    manifest = {"built_utc": now_z, "commit": commit, "pages_url": PAGES_URL,
                "captain_v3": {"version": "v3.1.1", "config_sha256": v3_hash, "working_tree_changes": v3_dirty or "none"},
                "shadow": {"latest_complete": {"run_id": r["run_id"], "path": C["rel"], "sha256": C["sha"], "cutoff_ts": r["cutoff_ts"], "action": r["action"],
                                               "decisive_gate": r.get("decisive_gate"), "checks": ck}},
                "sports": {"verdict": _HTML_TAG_STRIP_RE.sub("", verdict), "board_calls": {k: c["state"] for k, c in calls.items()}, "counts": cnt, "kyle_check": kv,
                           "price_snapshot_utc": price_ts, "consensus_utc": up["consensus_as_of_utc"], "schedule_snapshot_utc": S["sched_meta"]["fetched_utc"], "schedule_games": S["sched_count"]},
                "inputs": {p: input_hashes[p] for p in ("data/sports/ledger.json", "data/sports/upcoming.json", "data/sports/schedule_snapshot.psv", "data/crypto/box_summary.json")},
                "output": {"index_html_bytes": len(page_bytes), "index_html_sha256": sha(page_bytes)}, "validation": v}
    os.makedirs(os.path.join(ROOT, "data", "site"), exist_ok=True)
    with open(os.path.join(ROOT, "data/site/build.json"), "w", encoding="utf-8", newline="\n") as f:
        json.dump(manifest, f, indent=1)
    if not v["ok"]:
        print(json.dumps(v, indent=1)); print("VALIDATION FAILED: index.html not written"); return 1
    with open(os.path.join(ROOT, "index.html"), "wb") as f:
        f.write(page_bytes)
    print(json.dumps({"index_html_bytes": len(page_bytes), "crypto_action": r["action"], "decisive_gate": r.get("decisive_gate"), "shadow_checks": ck,
                      "sports_verdict": manifest["sports"]["verdict"], "kyle_check": kv, "counts": cnt, "validation": v}, indent=1))
    return 0


_VOID_TAGS = frozenset({"meta", "br", "input", "img", "link", "hr"})
_STRIP_RAW_RE = re.compile(r"(<(?:script|style)\b[^>]*>).*?(</(?:script|style)>)", re.S | re.I)
_COMMENT_RE = re.compile(r"<!--.*?-->", re.S)
_TAG_RE = re.compile(r"<(/?)([a-zA-Z][a-zA-Z0-9]*)\b([^>]*)>")
_ID_ATTR_RE = re.compile(r'\bid="([^"]*)"')
_HREF_ATTR_RE = re.compile(r'\bhref="([^"]*)"')
_ROOT_ABS_RE = re.compile(r'(?:src|href)="/(?!/)')
_INSECURE_HTTP_RE = re.compile(r"http://(?!www\.w3\.org)")
_INLINE_SCRIPT_RE = re.compile(r"<script>(.*?)</script>", re.S)
_REPO_LINK_RE = re.compile(re.escape(REPO) + r"/(?:blob|tree)/[^/]+/(.+)$")
_JS_CACHE_FILE = os.path.join(os.environ.get("TEMP") or os.environ.get("TMP") or os.environ.get("TMPDIR") or "/tmp", "grokbot_js_check_cache.json")


def _check_js_syntax(js_blob):
    """Verify JS syntax with `node --check` via stdin (no temp file), cached by sha256."""
    digest = sha(js_blob)
    cache = {}
    try:
        with open(_JS_CACHE_FILE, encoding="utf-8") as f:
            cache = json.load(f)
        if isinstance(cache, dict) and cache.get(digest) is True:
            return True
    except Exception:
        cache = {}
    import shutil
    node = shutil.which("node")
    if not node:
        return None
    ok = subprocess.run([node, "--check"], input=js_blob, capture_output=True, text=True, encoding="utf-8").returncode == 0
    if ok:
        try:
            cache[digest] = True
            if len(cache) > 64:
                cache = {digest: True}
            with open(_JS_CACHE_FILE, "w", encoding="utf-8") as f:
                json.dump(cache, f)
        except Exception:
            pass
    return ok


def validate(page):
    stripped = _COMMENT_RE.sub("", _STRIP_RAW_RE.sub(r"\1\2", page))
    stack, err = [], []
    seen_ids, dup_ids = set(), set()
    id_count = 0
    local, ext, anchors = set(), set(), set()
    for m in _TAG_RE.finditer(stripped):
        closing, tag, attrs = m.group(1), m.group(2).lower(), m.group(3)
        if not closing:
            if attrs:
                im = _ID_ATTR_RE.search(attrs)
                if im:
                    iv = im.group(1)
                    id_count += 1
                    if iv in seen_ids:
                        dup_ids.add(iv)
                    else:
                        seen_ids.add(iv)
                if tag == "a":
                    hm = _HREF_ATTR_RE.search(attrs)
                    if hm:
                        h = hm.group(1)
                        if "&" in h:
                            h = html.unescape(h)
                        if h.startswith("#"):
                            anchors.add(h[1:])
                        elif h.startswith("mailto:"):
                            pass
                        elif h.startswith("https://") or h.startswith("http://"):
                            ext.add(h)
                        else:
                            local.add(h.split("#", 1)[0])
            if tag not in _VOID_TAGS:
                stack.append(tag)
        else:
            if tag in _VOID_TAGS:
                continue
            if not stack or stack[-1] != tag:
                if len(err) < 5:
                    err.append(f"unbalanced </{tag}> (open: {stack[-3:]})")
            else:
                stack.pop()
    issues = err + [f"unclosed <{t}>" for t in stack]
    if dup_ids:
        issues.append(f"duplicate ids {sorted(dup_ids)}")
    for a in anchors:
        if a not in seen_ids:
            issues.append(f"anchor #{a} has no target")
    for l in local:
        if l.startswith("/"):
            issues.append(f"root-absolute link {l} breaks under /grokbot/")
        if l != "data/site/build.json" and not os.path.exists(os.path.join(ROOT, l)):
            issues.append(f"missing local file {l}")
    repo_links = 0
    for h in ext:
        if h.startswith(REPO):
            repo_links += 1
            rm = _REPO_LINK_RE.match(h)
            if rm and not os.path.exists(os.path.join(ROOT, rm.group(1))):
                issues.append(f"repo link to missing path {rm.group(1)}")
    has_root_abs = bool(_ROOT_ABS_RE.search(page))
    if has_root_abs:
        issues.append("root-absolute asset path")
    if _INSECURE_HTTP_RE.search(page):
        issues.append("insecure http:// reference (mixed content on Pages)")
    scripts = _INLINE_SCRIPT_RE.findall(page)
    interact_path = os.path.join(ROOT, "site", "interact.js")
    js_blobs = list(scripts)
    if os.path.exists(interact_path):
        js_blobs.append(rd("site/interact.js"))
    js_ok = _check_js_syntax("\n;".join(js_blobs))
    if js_ok is False:
        issues.append("script failed node --check")
    try:
        gi = page.find('id="gb-data">')
        gj = page.find("</script>", gi)
        if gi < 0 or gj < 0:
            raise ValueError("gb-data script tag missing")
        json.loads(page[gi + 13:gj].replace("<\\/", "</"))
    except Exception as e:
        issues.append(f"embedded data not valid JSON: {e}")
    return {"ok": not issues, "issues": issues, "ids": id_count, "anchors_checked": len(anchors), "local_links_checked": sorted(local),
            "external_links": len(ext), "repo_links_checked": repo_links, "js_syntax_ok": js_ok, "has_viewport_meta": 'name="viewport"' in page,
            "relative_urls_only": not has_root_abs, "tables_scroll_wrapped": page.count("<table") == page.count('<div class="tw"><table')}


if __name__ == "__main__":
    sys.exit(main())
