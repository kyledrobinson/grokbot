#!/usr/bin/env python3
"""Step 1 of the site pipeline: write data/*.json straight from the box's source files. Paper only.

    python3 site/export_box_data.py [--no-schedule]

Reads (read-only):
  /workspace/sports-picks/picks.jsonl            every logged pick + settlement (via sp_common.fold)
  /workspace/sports-picks/board-latest.json      Polymarket prices + DraftKings no-vig (fetch_board.py)
  /workspace/sports-picks/consensus-latest.json  the board's BET / WAIT call per game (consensus.py)
  /workspace/dashboard/build_decision.py         the box's own summary numbers (Crypto Captain ledger and
                                                 votes, Captain v3 and math-momentum, all read-only)
  ESPN public scoreboard                         schedule snapshot (fallback for the page's live load)
Writes only: data/sports/ledger.json, data/sports/upcoming.json, data/sports/schedule_snapshot.psv,
data/crypto/box_summary.json, data/export_manifest.json.
Never writes under captain-v3/. No keys, no signing, no orders, no bets. Stdlib only."""
import concurrent.futures, datetime as dt, gzip, hashlib, http.client, io, json, os, sys, threading
from contextlib import redirect_stdout

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SP = os.environ.get("SP_DIR", "/workspace/sports-picks")
DASH = os.environ.get("DASH_DIR", "/workspace/dashboard")
UTC = dt.timezone.utc
INBOX = "robinson@mail.grokbot.com"
BOARD_MAX_AGE_H = 12          # same rule as the box page: an older board is not shown
SEED_LABEL = "Kyle (Sports Captain-seeded locks, Oct 1-6)"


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
NOW = dt.datetime.now(UTC)
Z = lambda d: d.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def fmt_dt(d, fmt):
    """Cross-platform strftime supporting POSIX %-d and %-I on Windows and Unix."""
    if "%-" in fmt:
        fmt = fmt.replace("%-d", str(d.day)).replace("%-I", str(d.hour % 12 or 12))
    return d.strftime(fmt)


def write(rel, text):
    p = os.path.join(ROOT, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    raw = text.encode("utf-8")
    tmp = p + ".tmp"
    with open(tmp, "wb") as f:
        f.write(raw)
    os.replace(tmp, p)
    return {"path": rel, "bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest()}


def jdump(o):
    return json.dumps(o, ensure_ascii=False, separators=(",", ":"))


def jload(p):
    with open(p, "rb") as f:
        return json.load(f)


def is_seed(p):
    return p["source"] == "kyle" and str(p.get("origin") or "").startswith("seed:sports-captain")


# ---------------- sports ledger ----------------
def ledger(picks, spc, cb):
    """Same payload the box's 'Who's calling it best' section embeds, with Kyle's own picks and the
    Sports Captain-seeded locks split into two clearly labelled rows."""
    relab, own_picks, seed_picks = [], [], []
    for p in picks:
        if is_seed(p):
            relab.append(dict(p, source="kyle_sc_seed"))
            seed_picks.append(p)
        else:
            relab.append(p)
            if p["source"] == "kyle":
                own_picks.append(p)
    D = cb.build_payload(spc, relab)
    for f in D["F"]:
        if f["name"] == "kyle_sc_seed":
            f["name"], f["k"] = SEED_LABEL, "kyle_seed"
    out = cb.compact(D)
    own = spc.stats(own_picks)
    seed = spc.stats(seed_picks)
    out["kyle_check"] = {"source": "picks.jsonl via sp_common.fold",
                         "own": {k: own[k] for k in ("picks", "w", "l", "p", "graded", "net_usd", "pending")},
                         "sc_seeded": {k: seed[k] for k in ("picks", "w", "l", "p", "graded", "net_usd", "pending")}}
    return out


# ---------------- upcoming games ----------------
def pick_link(g, side, as_of, bd, st=None):
    if st is None:
        st = fmt_dt(bd.iso_et(g["start"]), "%a %-I:%M %p")
    if side is None:
        r = f"Unsure: {' vs '.join(g['outcomes'])} ({st})"
        m = f"PICK v1 | sport={g['sport']} | game_id={g['game_id']} | side=UNSURE | team= | price= | shown_at={as_of}"
    else:
        t, o, c = g["outcomes"][side], g["outcomes"][1 - side], g["prices_cents"][side]
        r = f"{t} to win vs {o}, {c:g}c ({st})"
        m = f"PICK v1 | sport={g['sport']} | game_id={g['game_id']} | side={g['codes'][side].upper()} | team={t} | price={c:g} | shown_at={as_of}"
    return {"k": "u" if side is None else str(side), "r": r, "m": m, "href": bd.mailto(g, side, as_of)}


def upcoming(picks, bd, spc, cb):
    board = jload(os.path.join(SP, "board-latest.json"))
    cons_path = os.path.join(SP, "consensus-latest.json")
    cons = jload(cons_path) if os.path.exists(cons_path) else {}
    as_of = board.get("as_of")
    as_of_dt = spc.parse_dt(as_of) if as_of else None
    age_h = (NOW - as_of_dt).total_seconds() / 3600 if as_of_dt else 1e9
    games = []
    if age_h <= BOARD_MAX_AGE_H:
        # Filter active upcoming games first and index picks by game_id in one O(P) pass
        active = []
        active_ids = set()
        for g in board.get("games", []):
            st_dt = spc.parse_dt(g["start"])
            if st_dt > NOW:
                active.append((g, st_dt))
                active_ids.add(g["game_id"])
        by_game = {}
        for p in picks:
            gid = p.get("game_id")
            if gid in active_ids and not p.get("superseded_by"):
                by_game.setdefault(gid, []).append(p)
        cons_games = cons.get("games") or {}
        for g, st_dt in active:
            ga = g.get("price_as_of") or as_of
            dk = (g.get("dk") or {}).get("novig_cents")
            tracked = []
            for p in by_game.get(g["game_id"], ()):
                src = "kyle_sc_seed" if is_seed(p) else p["source"]
                name = SEED_LABEL if src == "kyle_sc_seed" else spc.source_label(src)
                prob = p.get("prob")
                tracked.append({"name": name, "kind": cb._kind(p["source"]), "call": p.get("call"), "side": p.get("team"),
                                "price": p.get("paper_cents"), "prob": prob if isinstance(prob, (int, float)) else None,
                                "post": p.get("post_url") or None})
            c = cons_games.get(g["game_id"])
            st_label = fmt_dt(bd.iso_et(g["start"]), "%a %-I:%M %p")
            games.append({"id": g["game_id"], "sport": g["sport"], "title": g.get("title") or " vs ".join(g["outcomes"]), "start_utc": Z(st_dt),
                          "market_id": g.get("market_id"), "price_as_of": ga,
                          "sides": [{"team": g["outcomes"][i], "code": g["codes"][i], "pm": g["prices_cents"][i], "dk": dk[i] if dk else None,
                                     "link": pick_link(g, i, ga, bd, st_label)} for i in (0, 1)],
                          "unsure": pick_link(g, None, ga, bd, st_label), "tracked": tracked,
                          "board": None if not c else {k: c.get(k) for k in ("market_a", "combined_a", "edge_cents", "edge_side", "action", "bet_side", "bet_price", "price_as_of")}
                          | {"qualified_sources": sum(1 for s in c.get("sources", []) if s.get("qualified"))}})
    games.sort(key=lambda g: g["start_utc"])
    return {"prices_as_of_utc": Z(as_of_dt) if as_of_dt else None, "board_source": board.get("source"), "board_note": board.get("note"),
            "board_age_hours": round(age_h, 2), "board_shown": age_h <= BOARD_MAX_AGE_H,
            "consensus_as_of_utc": Z(spc.parse_dt(cons["as_of"])) if cons.get("as_of") else None, "hurdle_cents": cons.get("hurdle_cents", 3),
            "min_graded": cons.get("min_graded", spc.MIN_GRADED), "consensus_record": cons.get("record"), "games": games}


# ---------------- schedule snapshot (ESPN public scoreboard) ----------------
LG = (("nfl", "football/nfl", ""), ("cfb", "football/college-football", "&groups=80&limit=300"), ("nba", "basketball/nba", ""), ("nhl", "hockey/nhl", ""))
_ESPN_HOST = "site.api.espn.com"
_ESPN_HEADERS = {"User-Agent": f"Python-urllib/{sys.version_info.major}.{sys.version_info.minor}", "Accept": "application/json", "Accept-Encoding": "gzip", "Connection": "keep-alive"}


def _espn_fetch_batch(tasks, timeout=15):
    """Fetch ESPN scoreboard endpoints in parallel using thread-local keep-alive HTTPS + gzip."""
    local = threading.local()
    conns = []
    conns_lock = threading.Lock()

    def get_conn():
        c = getattr(local, "conn", None)
        if c is None:
            c = http.client.HTTPSConnection(_ESPN_HOST, timeout=timeout)
            local.conn = c
            with conns_lock:
                conns.append(c)
        return c

    def fetch_one(task):
        lg, path, day_str, extra = task
        url_path = f"/apis/site/v2/sports/{path}/scoreboard?dates={day_str}{extra}"
        last_err = None
        for attempt in range(2):
            conn = get_conn()
            try:
                conn.request("GET", url_path, headers=_ESPN_HEADERS)
                resp = conn.getresponse()
                body = resp.read()
                if resp.status != 200:
                    raise RuntimeError(f"HTTP {resp.status}")
                if resp.getheader("Content-Encoding", "").lower() == "gzip":
                    body = gzip.decompress(body)
                return json.loads(body), None
            except Exception as e:
                last_err = e
                try:
                    conn.close()
                except Exception:
                    pass
                local.conn = None
        return None, last_err

    workers = min(8, max(1, len(tasks)))
    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as ex:
            return list(ex.map(fetch_one, tasks))
    finally:
        for c in conns:
            try:
                c.close()
            except Exception:
                pass


def schedule():
    days, d = [], NOW.astimezone(ET).date()
    for i in range(8):
        days.append(d + dt.timedelta(days=i))
        if days[-1].weekday() == 6:
            break
    tasks = []
    task_meta = []
    for lg, path, extra in LG:
        # CFB ?groups=80&limit=300 returns the full active week/bowl slate in a single request
        lg_days = [days[0]] if lg == "cfb" else days
        for day in lg_days:
            tasks.append((lg, path, day.strftime("%Y%m%d"), extra))
            task_meta.append((lg, day))
    results = _espn_fetch_batch(tasks)
    rows, seen, ok = [], set(), 0
    for (lg, day), (sb, err) in zip(task_meta, results):
        if err is not None or sb is None:
            print(f"[export] ESPN {lg} {day}: {err}", file=sys.stderr)
            continue
        ok += 1
        for ev in sb.get("events", []):
            eid = ev["id"]
            if eid in seen:
                continue
            seen.add(eid)
            c = ev["competitions"][0]; o = (c.get("odds") or [{}])[0]; ml = o.get("moneyline") or {}
            t = {x["homeAway"]: x["team"] for x in c["competitors"]}
            g = lambda ha: ((ml.get(ha) or {}).get("close") or {}).get("odds") or ""
            cell = lambda s: str(s if s is not None else "").replace("|", "/")
            row = "|".join(cell(x) for x in (lg, eid, ev["date"], t["away"].get("shortDisplayName") or t["away"].get("displayName"),
                                             t["home"].get("shortDisplayName") or t["home"].get("displayName"), t["away"].get("abbreviation"),
                                             t["home"].get("abbreviation"), o.get("details"), o.get("overUnder"), g("away"), g("home")))
            rows.append((ev["date"], row))
    if not ok:
        return None
    rows.sort()
    head = ["# source=ESPN public scoreboard API (site.api.espn.com), odds provider as returned=DraftKings",
            f"# fetched_utc={Z(NOW)}  window={days[0]}..{days[-1]} (US Eastern days)",
            "# league|espn_id|start_utc|away|home|away_abbr|home_abbr|line|total|ml_away|ml_home"]
    return "\n".join(head + [r for _, r in rows]) + "\n"


# ---------------- crypto summary (the box's own numbers, no HTML scraping) ----------------
def box_summary():
    import build_decision as bd
    with redirect_stdout(io.StringIO()):
        rows = bd.grade_votes()
        vs = bd.vote_summary(rows) if rows else None
        X = bd.build_sections(bd.mm_data(), bd.v3_data(), bd.jload(bd.LEDGER), rows, vs)
    return bd, {"morning_tags_html": X.get("morning_tags_html") or "", "open_positions_html": X.get("open_positions_html") or "",
                "sections": [{"n": n, "title": t, "html": h} for n, t, h in X["sections"] if n != 1]}


def main():
    sys.path.insert(0, SP); sys.path.insert(0, DASH)
    import sp_common as spc
    import callers_section as cb

    meta = {"source": "box source files (export_box_data.py)", "generated_utc": Z(NOW),
            "generated_text": fmt_dt(NOW.astimezone(ET), "%a %b %-d, %Y %-I:%M %p ET")}
    sched_fut = None
    sched_ex = None
    if "--no-schedule" not in sys.argv:
        sched_ex = concurrent.futures.ThreadPoolExecutor(max_workers=1)
        sched_fut = sched_ex.submit(schedule)
    try:
        picks = spc.fold()
        bd, box = box_summary()
        out = [write("data/sports/ledger.json", jdump({"meta": meta, **ledger(picks, spc, cb)})),
               write("data/sports/upcoming.json", jdump({"meta": meta, **upcoming(picks, bd, spc, cb)})),
               write("data/crypto/box_summary.json", jdump({"meta": meta, **box}))]
        if sched_fut is not None:
            s = sched_fut.result()
            if s:
                out.append(write("data/sports/schedule_snapshot.psv", s))
            else:
                print("[export] ESPN schedule unavailable; keeping the previous snapshot", file=sys.stderr)
    finally:
        if sched_ex is not None:
            sched_ex.shutdown(wait=False)
    write("data/export_manifest.json", json.dumps({"meta": meta, "files": out}, indent=1) + "\n")
    print(json.dumps({"exported": [o["path"] for o in out], "generated": meta["generated_text"]}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
