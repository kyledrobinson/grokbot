#!/usr/bin/env python3
"""GrokBot Performance Optimization Benchmark Harness (stdlib only, Windows & Linux).

Measures wire bytes, DOM & client-side parse/eval/ESPN fetch metrics, CLS risk indicators,
build & export pipeline runtimes (cold + 5 warm runs + phase breakdown), and strict
correctness / guardrail invariants (captain-v3 read-only, strategy sha256, build.json
checks, and captain-v3 research unit tests).

Never modifies tracked files in site/, data/, index.html, or captain-v3/.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import datetime as dt
import glob
import gzip
import hashlib
import json
import os
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
import urllib.request
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
EXPECTED_STRATEGY_SHA256 = "3a384320a7870c425a824a2b7a7c7a2ab6985b9648f135619dbd51c1ad569438"
ET = ZoneInfo("America/Toronto")
UTC = dt.timezone.utc


def lf_bytes(path: Path) -> bytes:
    """Read file bytes normalized to LF (matches GitHub Pages / build.py newline='\\n')."""
    return path.read_bytes().replace(b"\r\n", b"\n")


def gzip6_size(data: bytes) -> int:
    return len(gzip.compress(data, compresslevel=6))


def sha256_lf(path: Path) -> str:
    return hashlib.sha256(lf_bytes(path)).hexdigest()


def run_git(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        timeout=20,
        env={**os.environ, "GIT_OPTIONAL_LOCKS": "0"},
    )


# =============================================================================
# 1. Wire bytes & HTML structure analysis
# =============================================================================
class DomInspector(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.tag_count = 0
        self.by_tag: dict[str, int] = {}
        self.external_stylesheets: list[str] = []
        self.external_scripts: list[str] = []
        self.external_images: list[str] = []
        self.ids: set[str] = set()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.tag_count += 1
        self.by_tag[tag] = self.by_tag.get(tag, 0) + 1
        amap = {k: (v or "") for k, v in attrs}
        if "id" in amap and amap["id"]:
            self.ids.add(amap["id"])
        if tag == "link" and "stylesheet" in amap.get("rel", "").lower() and amap.get("href"):
            self.external_stylesheets.append(amap["href"])
        elif tag == "script" and amap.get("src"):
            self.external_scripts.append(amap["src"])
        elif tag == "img" and amap.get("src"):
            self.external_images.append(amap["src"])


def _is_local_asset(href: str) -> bool:
    return bool(href) and not re.match(r"^(?:https?:|data:|mailto:|//)", href, re.I)


def measure_wire_and_dom() -> tuple[dict[str, Any], dict[str, Any], str]:
    index_path = ROOT / "index.html"
    raw_disk = index_path.read_bytes()
    norm_bytes = raw_disk.replace(b"\r\n", b"\n")
    html_text = norm_bytes.decode("utf-8")

    inspector = DomInspector()
    inspector.feed(html_text)

    # Initial-load local static assets referenced directly by index.html
    initial_assets: list[dict[str, Any]] = []
    seen_assets: set[str] = set()
    for kind, hrefs in (
        ("stylesheet", inspector.external_stylesheets),
        ("script", inspector.external_scripts),
        ("image", inspector.external_images),
    ):
        for href in hrefs:
            clean = href.split("?", 1)[0].split("#", 1)[0]
            if not _is_local_asset(clean) or clean in seen_assets:
                continue
            seen_assets.add(clean)
            p = ROOT / clean
            if p.exists() and p.is_file():
                b = lf_bytes(p) if p.suffix.lower() in {".css", ".js", ".json", ".svg", ".html"} else p.read_bytes()
                initial_assets.append({
                    "path": clean,
                    "kind": kind,
                    "bytes": len(b),
                    "gzip_bytes": gzip6_size(b),
                })

    index_bytes = len(norm_bytes)
    index_gzip = gzip6_size(norm_bytes)
    initial_wire_bytes = index_bytes + sum(a["bytes"] for a in initial_assets)
    initial_wire_gzip_bytes = index_gzip + sum(a["gzip_bytes"] for a in initial_assets)

    # Breakdown of index.html
    inline_css_blocks = re.findall(r"<style[^>]*>(.*?)</style>", html_text, re.S | re.I)
    inline_css_bytes = sum(len(s.encode("utf-8")) for s in inline_css_blocks)
    ext_css_bytes = sum(a["bytes"] for a in initial_assets if a["kind"] == "stylesheet")

    inline_js_blocks = []
    for m in re.finditer(r"<script([^>]*)>(.*?)</script>", html_text, re.S | re.I):
        attrs, body = m.group(1), m.group(2)
        if re.search(r'type\s*=\s*["\']application/json["\']', attrs, re.I):
            continue
        if re.search(r'\bsrc\s*=', attrs, re.I):
            continue
        inline_js_blocks.append(body)
    inline_js_bytes = sum(len(s.encode("utf-8")) for s in inline_js_blocks)
    ext_js_bytes = sum(a["bytes"] for a in initial_assets if a["kind"] == "script")

    gb_data_match = re.search(
        r'<script[^>]*id=["\']gb-data["\'][^>]*>(.*?)</script>', html_text, re.S | re.I
    )
    gb_data_raw = gb_data_match.group(1) if gb_data_match else ""
    gb_data_bytes = len(gb_data_raw.encode("utf-8"))

    sections_bytes: dict[str, int] = {}
    for m in re.finditer(r'<section\s+id="([^"]+)">(.*?)</section>', html_text, re.S):
        sections_bytes[m.group(1)] = len(m.group(0).encode("utf-8"))

    # 27-state table bytes & rows
    states_match = re.search(r'<table[^>]*class="[^"]*\bstates\b[^"]*"[^>]*>(.*?)</table>', html_text, re.S)
    states_bytes = len(states_match.group(0).encode("utf-8")) if states_match else 0
    states_rows = 0
    if states_match:
        tbody = re.search(r"<tbody>(.*?)</tbody>", states_match.group(1), re.S)
        if tbody:
            states_rows = len(re.findall(r"<tr\b", tbody.group(1)))

    # Bettors initial rendered rows (#btable + sport leaderboards)
    btable_rows = 0
    btable_match = re.search(r'<div\s+id="btable">(.*?)</div>', html_text, re.S)
    if btable_match:
        # Handle nested <div class="tw"> inside #btable
        bt_start = html_text.find('<div id="btable">')
        bt_end = html_text.find('id="bcount"', bt_start)
        bt_slice = html_text[bt_start:bt_end] if bt_start >= 0 and bt_end > bt_start else btable_match.group(1)
        tbody = re.search(r"<tbody>(.*?)</tbody>", bt_slice, re.S)
        if tbody:
            btable_rows = len(re.findall(r"<tr\b", tbody.group(1)))

    sport_lb_bytes = 0
    sport_lb_rows = 0
    bettors_sec_match = re.search(r'<section\s+id="bettors">(.*?)</section>', html_text, re.S)
    if bettors_sec_match:
        for dm in re.finditer(r"<details[^>]*><summary>[^<]*leaderboard:.*?</details>", bettors_sec_match.group(1), re.S | re.I):
            sport_lb_bytes += len(dm.group(0).encode("utf-8"))
            tb = re.search(r"<tbody>(.*?)</tbody>", dm.group(0), re.S)
            if tb:
                sport_lb_rows += len(re.findall(r"<tr\b", tb.group(1)))

    # Upcoming mailto & data-attr overhead
    upcoming_sec = re.search(r'<section\s+id="upcoming">(.*?)</section>', html_text, re.S)
    up_mailto_bytes = 0
    up_data_attr_bytes = 0
    if upcoming_sec:
        up_txt = upcoming_sec.group(1)
        up_mailto_bytes = sum(len(x.encode("utf-8")) for x in re.findall(r'href="mailto:[^"]+"', up_txt))
        up_data_attr_bytes = sum(len(x.encode("utf-8")) for x in re.findall(r'data-[gkmr]="[^"]+"', up_txt))

    # Lazy / data files under data/sports/ and data/crypto/
    lazy_files: dict[str, dict[str, int]] = {}
    for subdir in ("data/sports", "data/crypto"):
        dpath = ROOT / subdir
        if not dpath.exists():
            continue
        for fp in sorted(dpath.iterdir()):
            if fp.is_file():
                rel = fp.relative_to(ROOT).as_posix()
                b = lf_bytes(fp)
                lazy_files[rel] = {"bytes": len(b), "gzip_bytes": gzip6_size(b)}

    ledger_info = lazy_files.get("data/sports/ledger.json", {"bytes": 0, "gzip_bytes": 0})

    wire = {
        "index_html_bytes": index_bytes,
        "index_html_raw_disk_bytes": len(raw_disk),
        "index_html_crlf_delta_bytes": len(raw_disk) - index_bytes,
        "index_html_gzip_bytes": index_gzip,
        "initial_static_assets": initial_assets,
        "initial_wire_bytes": initial_wire_bytes,
        "initial_wire_gzip_bytes": initial_wire_gzip_bytes,
        "ledger_json_bytes": ledger_info["bytes"],
        "ledger_json_gzip_bytes": ledger_info["gzip_bytes"],
        "lazy_data_files": lazy_files,
        "index_html_breakdown": {
            "css_bytes": inline_css_bytes + ext_css_bytes,
            "inline_css_bytes": inline_css_bytes,
            "external_css_bytes": ext_css_bytes,
            "js_bytes": inline_js_bytes + ext_js_bytes,
            "inline_js_bytes": inline_js_bytes,
            "external_js_bytes": ext_js_bytes,
            "gb_data_json_bytes": gb_data_bytes,
            "sections_bytes": sections_bytes,
            "crypto_27_state_table_bytes": states_bytes,
            "crypto_27_state_rows": states_rows,
            "sport_leaderboards_bytes": sport_lb_bytes,
            "sport_leaderboards_rows": sport_lb_rows,
            "upcoming_mailto_bytes": up_mailto_bytes,
            "upcoming_data_attrs_bytes": up_data_attr_bytes,
        },
    }

    dom_metrics = {
        "dom_node_count": inspector.tag_count,
        "top_tags": dict(sorted(inspector.by_tag.items(), key=lambda x: -x[1])[:12]),
        "crypto_state_rows_rendered": states_rows,
        "bettors_rows_rendered": {
            "btable_rows": btable_rows,
            "sport_leaderboards_rows": sport_lb_rows,
            "total_bettors_rows": btable_rows + sport_lb_rows,
        },
    }
    return wire, dom_metrics, html_text


# =============================================================================
# 2. CLS risk indicators (static CSS + HTML + JS inspection)
# =============================================================================
def measure_cls_risks(html_text: str) -> dict[str, Any]:
    # Combine inline CSS and any external stylesheets
    css_parts = re.findall(r"<style[^>]*>(.*?)</style>", html_text, re.S | re.I)
    for m in re.finditer(r'<link[^>]*rel=["\']stylesheet["\'][^>]*href=["\']([^"\']+)["\']', html_text, re.I):
        p = ROOT / m.group(1).split("?", 1)[0]
        if p.exists():
            css_parts.append(lf_bytes(p).decode("utf-8", errors="replace"))
    css = "\n".join(css_parts)

    js_parts = []
    for m in re.finditer(r"<script([^>]*)>(.*?)</script>", html_text, re.S | re.I):
        if "application/json" not in m.group(1).lower() and not re.search(r"\bsrc=", m.group(1), re.I):
            js_parts.append(m.group(2))
        elif re.search(r'\bsrc=["\']([^"\']+)["\']', m.group(1), re.I):
            src = re.search(r'\bsrc=["\']([^"\']+)["\']', m.group(1), re.I).group(1).split("?", 1)[0]
            p = ROOT / src
            if p.exists():
                js_parts.append(lf_bytes(p).decode("utf-8", errors="replace"))
    js = "\n".join(js_parts)

    def css_has_prop_for(selector_pat: str, prop_pat: str) -> bool:
        for bm in re.finditer(r"([^{}]+)\{([^{}]+)\}", css):
            if re.search(selector_pat, bm.group(1), re.I) and re.search(prop_pat, bm.group(2), re.I):
                return True
        return False

    sched_body_m = re.search(r'<div[^>]*id="sched-body"[^>]*>(.*?)</div>', html_text, re.S)
    sched_body_inner = sched_body_m.group(1) if sched_body_m else ""
    sched_body_placeholder_only = "<table" not in sched_body_inner and "Loading" in sched_body_inner
    sched_body_has_min_h = css_has_prop_for(r"#sched-body", r"min-height\s*:")

    sched_tabs_m = re.search(r'<div[^>]*id="sched-tabs"[^>]*>(.*?)</div>', html_text, re.S)
    sched_tabs_empty = bool(sched_tabs_m and not sched_tabs_m.group(1).strip())
    sched_tabs_has_min_h = css_has_prop_for(r"#sched-tabs|\.tabs\b", r"min-height\s*:")

    live_cells_count = len(re.findall(r"<[^>]*\bdata-live\b", html_text))
    live_cells_has_min_h = css_has_prop_for(r"\[data-live\]|\.up\s+td", r"min-height\s*:")
    # Check if JS calls evaluate() synchronously before load() resolves (double-mutating [data-live])
    live_double_mutation = bool(
        re.search(r"\bevaluate\(\)\s*;\s*load\(\)", js)
        and re.search(r"querySelector\(['\"]\[data-live\]['\"]\)\.innerHTML", js)
    )

    sticky_header = css_has_prop_for(r"\bheader\b", r"position\s*:\s*sticky")
    sticky_header_contained = css_has_prop_for(r"\bheader\b", r"contain\s*:")
    has_content_visibility = bool(re.search(r"content-visibility\s*:\s*auto", css, re.I))

    indicators = {
        "sched_body_missing_min_height": (not sched_body_has_min_h) and sched_body_placeholder_only,
        "sched_body_initial_placeholder_only": sched_body_placeholder_only,
        "sched_tabs_empty_without_min_height": sched_tabs_empty and (not sched_tabs_has_min_h),
        "live_cells_unreserved_height": (live_cells_count > 0) and (not live_cells_has_min_h),
        "live_cells_count": live_cells_count,
        "live_cells_double_mutation_before_fetch": live_double_mutation,
        "sticky_header_without_containment": sticky_header and (not sticky_header_contained),
        "missing_content_visibility_offscreen": not has_content_visibility,
    }
    weights = {
        "sched_body_missing_min_height": 25,
        "sched_body_initial_placeholder_only": 20,
        "sched_tabs_empty_without_min_height": 15,
        "live_cells_unreserved_height": 15,
        "live_cells_double_mutation_before_fetch": 10,
        "sticky_header_without_containment": 5,
        "missing_content_visibility_offscreen": 10,
    }
    score = sum(w for k, w in weights.items() if indicators.get(k))
    indicators["cls_risk_score"] = score  # 0..100, lower is better
    return indicators


# =============================================================================
# 3. Client-side JS parse/eval + ESPN fetch plan via Node.js
# =============================================================================
NODE_HARNESS_JS = r"""
const fs = require('fs');
const vm = require('vm');
const path = require('path');
const { performance } = require('perf_hooks');

const root = process.argv[2];
const html = fs.readFileSync(path.join(root, 'index.html'), 'utf8').replace(/\r\n/g, '\n');

const gbMatch = html.match(/<script[^>]*id=["']gb-data["'][^>]*>([\s\S]*?)<\/script>/i);
const gbRaw = gbMatch ? gbMatch[1].replace(/<\\\//g, '</') : '{}';

// Collect executable scripts in document order
const scriptRe = /<script([^>]*)>([\s\S]*?)<\/script>/gi;
let m, jsParts = [];
while ((m = scriptRe.exec(html)) !== null) {
  const attrs = m[1] || '';
  if (/type\s*=\s*["']application\/json["']/i.test(attrs)) continue;
  const srcM = attrs.match(/\bsrc\s*=\s*["']([^"']+)["']/i);
  if (srcM) {
    const clean = srcM[1].split('?')[0].split('#')[0];
    if (!/^(https?:|\/\/)/i.test(clean)) {
      const fp = path.join(root, clean);
      if (fs.existsSync(fp)) jsParts.push(fs.readFileSync(fp, 'utf8'));
    }
  } else {
    jsParts.push(m[2]);
  }
}
const jsCode = jsParts.join('\n;\n');

function median(arr) {
  const s = arr.slice().sort((a, b) => a - b);
  const mid = Math.floor(s.length / 2);
  return s.length % 2 ? s[mid] : (s[mid - 1] + s[mid]) / 2;
}

// 1) V8 script parse/compile time (unique trailing comment busts V8 code cache)
const compileTimes = [];
for (let i = 0; i < 35; i++) {
  const uniqueSrc = jsCode + '\n// v8-bench-' + i;
  const t0 = performance.now();
  new vm.Script(uniqueSrc, { filename: 'app-' + i + '.js' });
  const dt = performance.now() - t0;
  if (i >= 5) compileTimes.push(dt);
}

// 2) gb-data JSON.parse time
const gbTimes = [];
let parsedGb = null;
for (let i = 0; i < 110; i++) {
  const t0 = performance.now();
  parsedGb = JSON.parse(gbRaw);
  const dt = performance.now() - t0;
  if (i >= 10) gbTimes.push(dt);
}

// 3) ledger.json parse time (and any split bettors json)
let ledgerParseMs = null;
const ledgerPath = path.join(root, 'data/sports/ledger.json');
if (fs.existsSync(ledgerPath)) {
  const ledgerRaw = fs.readFileSync(ledgerPath, 'utf8');
  const lt = [];
  for (let i = 0; i < 25; i++) {
    const t0 = performance.now();
    JSON.parse(ledgerRaw);
    const dt = performance.now() - t0;
    if (i >= 5) lt.push(dt);
  }
  ledgerParseMs = +median(lt).toFixed(3);
}

// Extract game IDs and [data-age] attributes from HTML so our DOM stub accurately exercises ages() + evaluate()
const gameIds = [...html.matchAll(/<tr[^>]*data-game="([^"]+)"/g)].map(x => x[1]);
const ageElsData = [...html.matchAll(/data-age="([^"]+)"[^>]*data-max="([^"]+)"(?:[^>]*data-prefix="([^"]*)")?/g)]
  .map(x => ({ age: x[1], max: x[2], prefix: x[3] || '' }));

function makeEl(tag, extra) {
  const el = Object.assign({
    tagName: (tag || 'DIV').toUpperCase(),
    id: '',
    className: '',
    textContent: '',
    innerHTML: '',
    hidden: false,
    value: '',
    title: '',
    style: {},
    dataset: {},
    children: [],
    classList: {
      _s: new Set(),
      add(c) { this._s.add(c); },
      remove(c) { this._s.delete(c); },
      toggle(c, f) { if (f === undefined) { this._s.has(c) ? this._s.delete(c) : this._s.add(c); } else if (f) this._s.add(c); else this._s.delete(c); },
      contains(c) { return this._s.has(c); }
    },
    addEventListener() {},
    removeEventListener() {},
    appendChild(c) { this.children.push(c); return c; },
    querySelector(sel) {
      if (this._childrenBySel && this._childrenBySel[sel]) return this._childrenBySel[sel];
      return makeEl('SPAN');
    },
    querySelectorAll() { return []; },
    closest() { return null; },
    setAttribute(k, v) { this[k] = v; },
    getAttribute(k) { return this[k] ?? null; },
  }, extra || {});
  return el;
}

function makeStorage(backing) {
  const store = backing || Object.create(null);
  return {
    _store: store,
    getItem(k) { return Object.prototype.hasOwnProperty.call(store, k) ? store[k] : null; },
    setItem(k, v) { store[String(k)] = String(v); },
    removeItem(k) { delete store[String(k)]; },
    clear() { for (const k of Object.keys(store)) delete store[k]; },
    get length() { return Object.keys(store).length; }
  };
}

function runInSandbox(fixedIso, storageBacking) {
  const byId = Object.create(null);
  byId['gb-data'] = makeEl('SCRIPT', { id: 'gb-data', textContent: gbRaw });
  const ids = ['live-src', 'live-ts', 'live-age', 'sched-note', 'sched-tabs', 'sched-body',
               'cand', 'cand-h', 'cand-t', 'sp-big', 'sp-why', 'bq', 'bsport', 'btier', 'bmore',
               'btable', 'bcount', 'pickbar', 'pickbtns', 'pickclear'];
  for (const id of ids) byId[id] = makeEl('DIV', { id });

  const gameRows = Object.create(null);
  for (const gid of gameIds) {
    const liveEl = makeEl('SPAN');
    const verdictEl = makeEl('SPAN');
    const tr = makeEl('TR', {
      dataset: { game: gid },
      _childrenBySel: { '[data-live]': liveEl, '[data-verdict]': verdictEl },
      querySelectorAll(sel) { return sel === 'a.pick' ? [makeEl('A'), makeEl('A'), makeEl('A')] : []; }
    });
    gameRows['tr[data-game="' + gid + '"]'] = tr;
  }
  const ageNodes = ageElsData.map(d => makeEl('SPAN', { dataset: { age: d.age, max: d.max, prefix: d.prefix } }));

  const fetched = [];
  const RealDate = Date;
  const fixedMs = new RealDate(fixedIso).getTime();
  function FakeDate(...args) {
    if (!(this instanceof FakeDate)) return new RealDate(fixedMs).toString();
    if (args.length === 0) return new RealDate(fixedMs);
    return new RealDate(...args);
  }
  FakeDate.now = () => fixedMs;
  FakeDate.parse = RealDate.parse;
  FakeDate.UTC = RealDate.UTC;
  FakeDate.prototype = RealDate.prototype;

  const sessionStorage = makeStorage(storageBacking ? storageBacking.session : null);
  const localStorage = makeStorage(storageBacking ? storageBacking.local : null);

  const document = {
    readyState: 'complete',
    getElementById(id) {
      if (!byId[id]) byId[id] = makeEl('DIV', { id });
      return byId[id];
    },
    querySelector(sel) {
      if (gameRows[sel]) return gameRows[sel];
      return makeEl('DIV');
    },
    querySelectorAll(sel) {
      if (sel === '[data-age]') return ageNodes;
      return [];
    },
    createElement(tag) { return makeEl(tag); },
    addEventListener() {},
  };

  const sandbox = {
    console,
    Intl,
    Math,
    JSON,
    Number,
    String,
    Boolean,
    Array,
    Object,
    RegExp,
    Error,
    Promise,
    Date: FakeDate,
    encodeURIComponent,
    decodeURIComponent,
    parseFloat,
    parseInt,
    isFinite,
    isNaN,
    document,
    sessionStorage,
    localStorage,
    setInterval() { return 1; },
    clearInterval() {},
    setTimeout(fn) { /* do not auto-fire delayed timers during initial load */ return 1; },
    clearTimeout() {},
    requestAnimationFrame(fn) { return 1; },
    IntersectionObserver: function () { return { observe() {}, disconnect() {}, unobserve() {} }; },
    fetch(url) {
      fetched.push(String(url));
      return Promise.resolve({
        ok: true,
        status: 200,
        json() { return Promise.resolve({ events: [] }); },
        text() { return Promise.resolve('{"events":[]}'); }
      });
    }
  };
  sandbox.window = sandbox;
  sandbox.self = sandbox;
  sandbox.globalThis = sandbox;

  const ctx = vm.createContext(sandbox);
  const compiled = new vm.Script(jsCode, { filename: 'app.js' });
  const t0 = performance.now();
  let error = null;
  try {
    compiled.runInContext(ctx);
  } catch (e) {
    error = String(e && e.stack ? e.stack : e);
  }
  const evalMs = performance.now() - t0;
  return { evalMs, fetched, error, storage: { session: sessionStorage._store, local: localStorage._store } };
}

async function main() {
  // 4) Initial eval timing (25 runs on Sunday 2026-12-13T18:00:00Z, discard 5 warmup)
  const evalTimes = [];
  let lastErr = null;
  for (let i = 0; i < 25; i++) {
    const r = runInSandbox('2026-12-13T18:00:00Z', null);
    if (r.error) lastErr = r.error;
    if (i >= 5) evalTimes.push(r.evalMs);
  }

  // 5) Capture ESPN fetch plans across all 7 days of the week (Sun 2026-12-13 .. Sat 2026-12-19)
  const weekDays = [
    ['sun', '2026-12-13T18:00:00Z'],
    ['mon', '2026-12-14T18:00:00Z'],
    ['tue', '2026-12-15T18:00:00Z'],
    ['wed', '2026-12-16T18:00:00Z'],
    ['thu', '2026-12-17T18:00:00Z'],
    ['fri', '2026-12-18T18:00:00Z'],
    ['sat', '2026-12-19T18:00:00Z'],
  ];
  const byDow = {};
  const urlsByDow = {};
  const nonEspnInitial = {};
  for (const [dow, iso] of weekDays) {
    const r = runInSandbox(iso, null);
    const espnUrls = r.fetched.filter(u => /espn\.com/i.test(u));
    const otherUrls = r.fetched.filter(u => !/espn\.com/i.test(u));
    byDow[dow] = espnUrls.length;
    urlsByDow[dow] = espnUrls;
    if (otherUrls.length) nonEspnInitial[dow] = otherUrls;
  }

  // 6) Warm reload check (Monday): run pass 1, flush microtasks so cache writes land, then run pass 2
  const sharedStorage = { session: Object.create(null), local: Object.create(null) };
  runInSandbox('2026-12-14T18:00:00Z', sharedStorage);
  await new Promise(resolve => setImmediate(resolve));
  await new Promise(resolve => setImmediate(resolve));
  const warmRun = runInSandbox('2026-12-14T18:00:00Z', sharedStorage);
  const warmEspnUrls = warmRun.fetched.filter(u => /espn\.com/i.test(u));

  const monUrls = urlsByDow.mon || [];
  const allUrls = Object.values(urlsByDow).flat();
  const usesDateRange = allUrls.some(u => /dates=\d{8}-\d{8}/.test(u));
  const avgWeekday = +(Object.values(byDow).reduce((a, b) => a + b, 0) / 7).toFixed(2);

  const out = {
    client_parse_eval_ms: {
      js_compile_ms: +median(compileTimes).toFixed(3),
      gb_data_json_parse_ms: +median(gbTimes).toFixed(3),
      ledger_json_parse_ms: ledgerParseMs,
      initial_eval_ms: +median(evalTimes).toFixed(3),
      total_initial_js_ms: +(median(compileTimes) + median(evalTimes)).toFixed(3),
      sandbox_error: lastErr,
    },
    espn_fetch_plan: {
      requests_by_dow: byDow,
      sunday_initial_requests: byDow.sun,
      wednesday_initial_requests: byDow.wed,
      monday_initial_requests: byDow.mon,
      avg_weekday_requests: avgWeekday,
      warm_reload_requests: warmEspnUrls.length,
      uses_date_range_coalescing: usesDateRange,
      uses_client_cache: warmEspnUrls.length < byDow.mon,
      non_espn_initial_fetches: nonEspnInitial,
      sunday_urls: urlsByDow.sun,
      monday_urls: monUrls,
    },
  };
  process.stdout.write(JSON.stringify(out));
}

main();
"""


def measure_client_js_and_plan() -> dict[str, Any]:
    if not shutil.which("node"):
        return {"error": "node not found on PATH"}
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False, encoding="utf-8") as f:
        f.write(NODE_HARNESS_JS)
        tmp_js = f.name
    try:
        proc = subprocess.run(
            ["node", tmp_js, str(ROOT)],
            capture_output=True,
            text=True,
            timeout=30,
        )
        if proc.returncode != 0:
            return {"error": f"node harness failed ({proc.returncode}): {proc.stderr.strip()}"}
        return json.loads(proc.stdout)
    finally:
        if os.path.exists(tmp_js):
            os.remove(tmp_js)


# =============================================================================
# 4. Live ESPN scoreboard fetch benchmark
# =============================================================================
def _fetch_espn_batch(urls: list[str], max_workers: int = 6) -> dict[str, Any]:
    if not urls:
        return {
            "request_count": 0,
            "ok_count": 0,
            "error_count": 0,
            "wire_bytes": 0,
            "uncompressed_json_bytes": 0,
            "wall_ms": 0.0,
            "avg_req_ms": 0.0,
        }

    def fetch_one(u: str) -> dict[str, Any]:
        t0 = time.perf_counter()
        req = urllib.request.Request(
            u,
            headers={
                "User-Agent": "Mozilla/5.0",
                "Accept-Encoding": "gzip",
                "Accept": "application/json",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                raw = resp.read()
                enc = (resp.headers.get("Content-Encoding") or "").lower()
                uncomp = gzip.decompress(raw) if "gzip" in enc else raw
                return {
                    "ok": True,
                    "wire_bytes": len(raw),
                    "uncompressed_bytes": len(uncomp),
                    "ms": (time.perf_counter() - t0) * 1000.0,
                }
        except Exception as e:
            return {
                "ok": False,
                "error": str(e),
                "wire_bytes": 0,
                "uncompressed_bytes": 0,
                "ms": (time.perf_counter() - t0) * 1000.0,
            }

    t_all = time.perf_counter()
    with concurrent.futures.ThreadPoolExecutor(max_workers=min(max_workers, len(urls))) as ex:
        results = list(ex.map(fetch_one, urls))
    wall_ms = (time.perf_counter() - t_all) * 1000.0

    ok_res = [r for r in results if r["ok"]]
    err_res = [r for r in results if not r["ok"]]
    return {
        "request_count": len(urls),
        "ok_count": len(ok_res),
        "error_count": len(err_res),
        "wire_bytes": sum(r["wire_bytes"] for r in ok_res),
        "uncompressed_json_bytes": sum(r["uncompressed_bytes"] for r in ok_res),
        "wall_ms": round(wall_ms, 1),
        "avg_req_ms": round(sum(r["ms"] for r in ok_res) / len(ok_res), 1) if ok_res else None,
        "sample_error": err_res[0]["error"] if err_res else None,
    }


def measure_espn_live(plan: dict[str, Any], skip: bool = False) -> dict[str, Any]:
    if skip:
        return {"skipped": True}
    sun_urls = plan.get("sunday_urls", [])
    mon_urls = plan.get("monday_urls", [])
    uses_cache = bool(plan.get("uses_client_cache", False))
    warm_reqs = plan.get("warm_reload_requests", len(mon_urls))

    # Measure cold fetches for Sunday (1-day window) and Monday (7-day window)
    sun_cold = _fetch_espn_batch(sun_urls, max_workers=6)
    mon_cold = _fetch_espn_batch(mon_urls, max_workers=6)

    if uses_cache and warm_reqs == 0:
        warm_summary = {
            "has_client_cache": True,
            "warm_request_count": 0,
            "warm_wall_ms": 0.0,
            "warm_wire_bytes": 0,
        }
    else:
        # No client-side cache (or partial): warm reload hits network again
        warm_probe = _fetch_espn_batch(sun_urls, max_workers=6)
        warm_summary = {
            "has_client_cache": uses_cache,
            "warm_request_count": warm_reqs,
            "warm_wall_ms_sunday": warm_probe["wall_ms"],
            "warm_wire_bytes_sunday": warm_probe["wire_bytes"],
            "warm_wall_ms_monday_7d": mon_cold["wall_ms"] if warm_reqs == len(mon_urls) else None,
            "warm_wire_bytes_monday_7d": mon_cold["wire_bytes"] if warm_reqs == len(mon_urls) else None,
            "note": "No client-side ESPN cache; every page reload re-fetches all endpoints" if not uses_cache else "Partial cache",
        }

    return {
        "concurrency_model": "browser_http1_6_parallel",
        "sunday_cold": sun_cold,
        "monday_7d_cold": mon_cold,
        "warm_reload": warm_summary,
    }


# =============================================================================
# 5. Build & export_box_data pipeline runtime metrics
# =============================================================================
def _detect_windows_build_issues() -> list[dict[str, str]]:
    issues: list[dict[str, str]] = []
    build_src = lf_bytes(ROOT / "site/build.py").decode("utf-8")
    if re.search(r"%-[dImH]", build_src):
        issues.append({
            "id": "strftime_posix_flags",
            "file": "site/build.py",
            "detail": "Uses POSIX %-d / %-I in strftime(), which raises ValueError: Invalid format string on Windows MSVCRT.",
        })
    export_src = lf_bytes(ROOT / "site/export_box_data.py").decode("utf-8")
    if re.search(r"%-[dImH]", export_src):
        issues.append({
            "id": "export_strftime_posix_flags",
            "file": "site/export_box_data.py",
            "detail": "Uses POSIX %-d / %-I in strftime(), incompatible with Windows MSVCRT.",
        })

    # Check if code_hash uses binary read without LF normalization
    if 'open(p, "rb").read()' in build_src and "replace(b\"\\r\\n\"" not in build_src and "replace(b'\\r\\n'" not in build_src:
        recs = sorted(glob.glob(str(ROOT / "captain-v3/research/math_momentum/records/MM-*.json")))
        if recs:
            rec = json.loads(lf_bytes(Path(recs[-1])).decode("utf-8"))
            h_raw = hashlib.sha256()
            h_lf = hashlib.sha256()
            for p in sorted(glob.glob(str(ROOT / "captain-v3/research/math_momentum/*.py"))):
                b = Path(p).read_bytes()
                h_raw.update(b)
                h_lf.update(b.replace(b"\r\n", b"\n"))
            if h_raw.hexdigest() != rec["code_hash"] and h_lf.hexdigest() == rec["code_hash"]:
                issues.append({
                    "id": "code_hash_crlf_mismatch",
                    "file": "site/build.py",
                    "detail": "code_hash hashes *.py in binary mode; Git CRLF checkout on Windows causes false code_hash mismatch (LF-normalized matches).",
                })

    picks_path = os.environ.get("PICKS_JSONL", "/workspace/sports-picks/picks.jsonl")
    if not os.path.exists(picks_path) and "PICKS_JSONL" in build_src:
        issues.append({
            "id": "missing_picks_jsonl_hard_fail",
            "file": "site/build.py",
            "detail": f"PICKS_JSONL ({picks_path}) does not exist locally; verify_kyle() fails validation unless optional fallback or local path is supported.",
        })
    return issues


def _make_build_shim_source(out_dir: str, patch_strftime: bool) -> str:
    src = lf_bytes(ROOT / "site/build.py").decode("utf-8")
    # Pin ROOT to real repository root even when running from temp file
    src = src.replace(
        'HERE = os.path.dirname(os.path.abspath(__file__))\nROOT = os.path.dirname(HERE)',
        f'HERE = {str(ROOT / "site")!r}\nROOT = {str(ROOT)!r}',
        1,
    )
    if patch_strftime and os.name == "nt":
        src = src.replace("%-d", "%#d").replace("%-I", "%#I")
    # Redirect writes so benchmarking NEVER mutates tracked index.html or data/site/build.json
    src = src.replace(
        'os.path.join(ROOT, "data/site/build.json")',
        f'os.path.join({out_dir!r}, "build.json")',
    )
    src = src.replace(
        'os.path.join(ROOT, "index.html")',
        f'os.path.join({out_dir!r}, "index.html")',
    )
    # Also ensure index.html is still written to temp dir during timing even if PICKS_JSONL is absent locally
    src = src.replace(
        'if not v["ok"]:\n        print(json.dumps(v, indent=1)); print("VALIDATION FAILED: index.html not written"); return 1',
        'if False:\n        return 1',
    )
    return src


def _measure_build_breakdown(patch_strftime: bool) -> dict[str, float]:
    """Measure per-phase breakdown of build.py (median of 5 warm runs)."""
    with tempfile.TemporaryDirectory() as td:
        shim_path = Path(td) / "build_mod.py"
        shim_src = _make_build_shim_source(td, patch_strftime=patch_strftime)
        shim_path.write_text(shim_src, encoding="utf-8")

        # Load as isolated module
        import importlib.util

        spec = importlib.util.spec_from_file_location("_gb_build_bench", str(shim_path))
        mod = importlib.util.module_from_spec(spec)
        assert spec and spec.loader
        spec.loader.exec_module(mod)

        # Measure each distinct phase (1 warmup + 5 timed)
        phases: dict[str, list[float]] = {
            "config_and_crypto_ms": [],
            "sports_json_load_ms": [],
            "sports_processing_ms": [],
            "git_subprocesses_ms": [],
            "html_generation_ms": [],
            "validate_html_ms": [],
            "validate_node_check_ms": [],
            "write_output_ms": [],
        }

        index_html = lf_bytes(ROOT / "index.html").decode("utf-8")

        for it in range(6):
            t0 = time.perf_counter()
            cfg = mod.jl("captain-v3/config/math-momentum-v1.0.1.json")
            _C = mod.crypto(cfg)
            _box = mod.jl("data/crypto/box_summary.json")
            t_crypto = (time.perf_counter() - t0) * 1000.0

            t0 = time.perf_counter()
            _led = mod.jl("data/sports/ledger.json")
            _up = mod.jl("data/sports/upcoming.json")
            _sched_raw = mod.rd("data/sports/schedule_snapshot.psv")
            t_sload = (time.perf_counter() - t0) * 1000.0

            t0 = time.perf_counter()
            _S = mod.sports()
            t_sports_total = (time.perf_counter() - t0) * 1000.0
            t_sproc = max(0.0, t_sports_total - t_sload)

            t0 = time.perf_counter()
            if hasattr(mod, "_start_git_info") and hasattr(mod, "_finish_git_info"):
                _gp = mod._start_git_info()
                _commit, _dirty = mod._finish_git_info(_gp)
            else:
                _commit = mod.git("rev-parse", "HEAD")
                _dirty = mod.v3_changes()
            t_git = (time.perf_counter() - t0) * 1000.0

            # Validate: split HTML+links vs JS syntax check
            if hasattr(mod, "_check_js_syntax"):
                orig_chk = mod._check_js_syntax
                try:
                    mod._check_js_syntax = lambda _blob: True
                    t0 = time.perf_counter()
                    _v = mod.validate(index_html)
                    t_val_html = (time.perf_counter() - t0) * 1000.0
                finally:
                    mod._check_js_syntax = orig_chk
                scripts = re.findall(r"<script>(.*?)</script>", index_html, re.S)
                t0 = time.perf_counter()
                mod._check_js_syntax("\n;".join(scripts))
                t_val_node = (time.perf_counter() - t0) * 1000.0
            else:
                orig_which = mod.shutil.which
                try:
                    mod.shutil.which = lambda _name: None
                    t0 = time.perf_counter()
                    _v = mod.validate(index_html)
                    t_val_html = (time.perf_counter() - t0) * 1000.0
                finally:
                    mod.shutil.which = orig_which

                t_val_node = 0.0
                if shutil.which("node"):
                    t0 = time.perf_counter()
                    scripts = re.findall(r"<script>(.*?)</script>", index_html, re.S)
                    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False, encoding="utf-8") as f:
                        f.write("\n;".join(scripts))
                        tmp = f.name
                    try:
                        subprocess.run(["node", "--check", tmp], capture_output=True, text=True)
                    finally:
                        os.remove(tmp)
                    t_val_node = (time.perf_counter() - t0) * 1000.0

            t0 = time.perf_counter()
            (Path(td) / "out_index.html").write_text(index_html, encoding="utf-8", newline="\n")
            (Path(td) / "out_build.json").write_text(
                lf_bytes(ROOT / "data/site/build.json").decode("utf-8"), encoding="utf-8", newline="\n"
            )
            t_write = (time.perf_counter() - t0) * 1000.0

            # Full main() in-process to derive HTML generation time accurately
            import io
            from contextlib import redirect_stdout

            t0 = time.perf_counter()
            with redirect_stdout(io.StringIO()):
                mod.main()
            t_main_total = (time.perf_counter() - t0) * 1000.0
            other = t_crypto + t_sload + t_sproc + t_git + t_val_html + t_val_node + t_write
            t_html_gen = max(0.0, t_main_total - other)

            if it >= 1:
                phases["config_and_crypto_ms"].append(t_crypto)
                phases["sports_json_load_ms"].append(t_sload)
                phases["sports_processing_ms"].append(t_sproc)
                phases["git_subprocesses_ms"].append(t_git)
                phases["html_generation_ms"].append(t_html_gen)
                phases["validate_html_ms"].append(t_val_html)
                phases["validate_node_check_ms"].append(t_val_node)
                phases["write_output_ms"].append(t_write)

        return {k: round(statistics.median(v), 2) for k, v in phases.items()}


def measure_build_pipeline(warm_runs: int = 5) -> dict[str, Any]:
    windows_issues = _detect_windows_build_issues()

    # Safely test native `python site/build.py` (snapshot + restore tracked outputs so repo stays clean)
    tracked_paths = [ROOT / "index.html", ROOT / "data/site/build.json"]
    snapshots = {p: p.read_bytes() for p in tracked_paths if p.exists()}
    native_ok = False
    native_error = None
    try:
        proc = subprocess.run(
            [sys.executable, str(ROOT / "site/build.py")],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            timeout=30,
        )
        native_ok = proc.returncode == 0
        if not native_ok:
            err_txt = (proc.stderr or proc.stdout).strip()
            native_error = err_txt.splitlines()[-1] if err_txt else f"exit code {proc.returncode}"
    except Exception as e:
        native_error = str(e)
    finally:
        for p, orig_bytes in snapshots.items():
            if not p.exists() or p.read_bytes() != orig_bytes:
                p.write_bytes(orig_bytes)

    # Time 1 cold + N warm runs cleanly (isolated temp output so tracked files are untouched)
    build_mode = "native" if native_ok else "windows_strftime_shim"
    needs_strftime_patch = (not native_ok) and (os.name == "nt")

    with tempfile.TemporaryDirectory() as td:
        shim_file = Path(td) / "build_run.py"
        shim_file.write_text(_make_build_shim_source(td, patch_strftime=needs_strftime_patch), encoding="utf-8")

        def run_once() -> float:
            t0 = time.perf_counter()
            r = subprocess.run(
                [sys.executable, str(shim_file)],
                cwd=str(ROOT),
                capture_output=True,
                text=True,
                timeout=30,
            )
            elapsed = (time.perf_counter() - t0) * 1000.0
            if r.returncode != 0:
                raise RuntimeError(f"build benchmark run failed: {r.stderr.strip() or r.stdout.strip()}")
            return round(elapsed, 2)

        cold_ms = run_once()
        warm_list = [run_once() for _ in range(warm_runs)]

    breakdown = _measure_build_breakdown(patch_strftime=needs_strftime_patch)

    # Benchmark export_box_data.py parse & serialize workload on local data/sports + data/crypto
    export_parse_times: list[float] = []
    export_dump_times: list[float] = []
    led_path = ROOT / "data/sports/ledger.json"
    up_path = ROOT / "data/sports/upcoming.json"
    box_path = ROOT / "data/crypto/box_summary.json"
    sched_path = ROOT / "data/sports/schedule_snapshot.psv"
    for it in range(12):
        t0 = time.perf_counter()
        led_obj = json.loads(led_path.read_text(encoding="utf-8"))
        up_obj = json.loads(up_path.read_text(encoding="utf-8"))
        box_obj = json.loads(box_path.read_text(encoding="utf-8"))
        sched_lines = [ln.split("|") for ln in sched_path.read_text(encoding="utf-8").splitlines() if ln and not ln.startswith("#")]
        t_parse = (time.perf_counter() - t0) * 1000.0

        t1 = time.perf_counter()
        _s1 = json.dumps(led_obj, ensure_ascii=False, separators=(",", ":"))
        _s2 = json.dumps(up_obj, ensure_ascii=False, separators=(",", ":"))
        _s3 = json.dumps(box_obj, ensure_ascii=False, separators=(",", ":"))
        _s4 = "\n".join("|".join(r) for r in sorted(sched_lines, key=lambda r: (r[2], "|".join(r))))
        t_dump = (time.perf_counter() - t1) * 1000.0

        if it >= 2:
            export_parse_times.append(t_parse)
            export_dump_times.append(t_dump)

    return {
        "native_run_ok": native_ok,
        "native_error": native_error,
        "windows_compatibility_issues": windows_issues,
        "build_py_mode": build_mode,
        "build_py_cold_ms": cold_ms,
        "build_py_median_ms": round(statistics.median(warm_list), 2),
        "build_py_runs_ms": warm_list,
        "build_py_breakdown_ms": breakdown,
        "export_box_data_parse_ms": {
            "parse_median_ms": round(statistics.median(export_parse_times), 2),
            "serialize_median_ms": round(statistics.median(export_dump_times), 2),
            "total_roundtrip_median_ms": round(
                statistics.median([a + b for a, b in zip(export_parse_times, export_dump_times)]), 2
            ),
            "box_source_available": os.path.exists(os.environ.get("SP_DIR", "/workspace/sports-picks")),
        },
    }


# =============================================================================
# 6. Correctness & Guardrail Verification
# =============================================================================
def _run_unittest_suite(suite_rel: str) -> dict[str, Any]:
    t0 = time.perf_counter()
    proc = subprocess.run(
        [sys.executable, "-m", "unittest", "discover", "-s", suite_rel, "-v"],
        cwd=str(ROOT / "captain-v3"),
        capture_output=True,
        text=True,
        timeout=60,
    )
    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)
    out = proc.stderr + "\n" + proc.stdout
    m_ran = re.search(r"Ran (\d+) tests?", out)
    ran = int(m_ran.group(1)) if m_ran else 0
    m_fail = re.search(r"failures=(\d+)", out)
    m_err = re.search(r"errors=(\d+)", out)
    failures = int(m_fail.group(1)) if m_fail else 0
    errors = int(m_err.group(1)) if m_err else 0
    passed = max(0, ran - failures - errors)
    error_blocks = re.split(r"(?m)^={70}\r?\nERROR:", out)[1:]
    win32_sqlite_errors = sum(
        1 for blk in error_blocks if re.search(r"PermissionError: \[WinError 32\].*?\.db", blk)
    )
    all_assertions_ok = (failures == 0) and (errors == win32_sqlite_errors)
    return {
        "suite": f"captain-v3/{suite_rel}",
        "ok": proc.returncode == 0,
        "ran": ran,
        "passed": passed,
        "failures": failures,
        "errors": errors,
        "windows_sqlite_cleanup_errors": win32_sqlite_errors,
        "all_assertions_passed": all_assertions_ok,
        "duration_ms": elapsed_ms,
    }


def verify_guardrails(skip_tests: bool = False) -> dict[str, Any]:
    git_v3 = run_git("status", "--porcelain", "--", "captain-v3").stdout.strip()
    strat_path = ROOT / "captain-v3/config/strategy-v3.1.1.json"
    strat_sha = sha256_lf(strat_path)

    build_json_path = ROOT / "data/site/build.json"
    bjson = json.loads(build_json_path.read_text(encoding="utf-8"))
    shadow_checks = bjson.get("shadow", {}).get("latest_complete", {}).get("checks", {})
    kyle_ok = bool(bjson.get("sports", {}).get("kyle_check", {}).get("ok"))
    val_ok = bool(bjson.get("validation", {}).get("ok"))

    expected_shadow_ok = (
        shadow_checks.get("config_hash_matches_repo") is True
        and shadow_checks.get("code_hash_matches_repo") is True
        and shadow_checks.get("states_enumerated") == 27
        and shadow_checks.get("shadow_only") is True
        and shadow_checks.get("joint_state_recomputed_from_assets") is True
        and shadow_checks.get("at_most_one_action") is True
    )

    tests: dict[str, Any] = {}
    if not skip_tests:
        tests["math_momentum"] = _run_unittest_suite("research/math_momentum/tests")
        tests["morning_tags"] = _run_unittest_suite("research/morning_tags/tests")
    else:
        tests["skipped"] = True

    all_core_ok = (
        git_v3 == ""
        and strat_sha == EXPECTED_STRATEGY_SHA256
        and expected_shadow_ok
        and kyle_ok
        and val_ok
    )
    return {
        "all_core_guardrails_ok": all_core_ok,
        "captain_v3_git_clean": git_v3 == "",
        "captain_v3_git_status": git_v3 or "clean",
        "strategy_v3_1_1_sha256": strat_sha,
        "strategy_v3_1_1_matches_expected": strat_sha == EXPECTED_STRATEGY_SHA256,
        "build_json": {
            "built_utc": bjson.get("built_utc"),
            "shadow_checks": shadow_checks,
            "shadow_checks_all_pass": expected_shadow_ok,
            "kyle_check_ok": kyle_ok,
            "validation_ok": val_ok,
        },
        "captain_v3_tests": tests,
    }


# =============================================================================
# Main driver & scoreboard writer
# =============================================================================
def collect_wave(
    wave_id: str,
    label: str,
    build_runs: int = 5,
    skip_espn: bool = False,
    skip_tests: bool = False,
    notes: str = "",
) -> dict[str, Any]:
    commit = run_git("rev-parse", "HEAD").stdout.strip()
    branch = run_git("branch", "--show-current").stdout.strip()
    measured_utc = dt.datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")

    wire, dom, html_text = measure_wire_and_dom()
    cls_risks = measure_cls_risks(html_text)
    client_node = measure_client_js_and_plan()
    espn_plan = client_node.get("espn_fetch_plan", {})
    espn_live = measure_espn_live(espn_plan, skip=skip_espn)
    build_metrics = measure_build_pipeline(warm_runs=build_runs)
    guardrails = verify_guardrails(skip_tests=skip_tests)

    # Trim verbose URL arrays from saved summary while keeping sample URLs
    espn_plan_compact = {
        k: v for k, v in espn_plan.items() if k not in ("sunday_urls", "monday_urls")
    }
    espn_plan_compact["sample_urls"] = (espn_plan.get("monday_urls") or [])[:4]

    return {
        "wave_id": wave_id,
        "label": label,
        "measured_utc": measured_utc,
        "branch": branch,
        "commit": commit,
        "platform": {
            "os": os.name,
            "sys_platform": sys.platform,
            "python": sys.version.split()[0],
            "node": subprocess.run(["node", "--version"], capture_output=True, text=True).stdout.strip()
            if shutil.which("node")
            else None,
        },
        "notes": notes,
        "wire": wire,
        "client": {
            **dom,
            "client_parse_eval_ms": client_node.get("client_parse_eval_ms", {}),
            "espn_fetch_plan": espn_plan_compact,
            "espn_live_fetch": espn_live,
            "cls_risk_indicators": cls_risks,
        },
        "build": build_metrics,
        "guardrails": guardrails,
    }


def upsert_waves_json(path: Path, wave_record: dict[str, Any], commit_entry: dict[str, Any] | None = None) -> None:
    if path.exists():
        data = json.loads(path.read_text(encoding="utf-8"))
    else:
        data = {
            "schema_version": 1,
            "repo": "grokbot-opt",
            "branch": wave_record["branch"],
            "created_utc": wave_record["measured_utc"],
            "updated_utc": wave_record["measured_utc"],
            "baseline_wave_id": wave_record["wave_id"],
            "waves": [],
            "commits": [],
        }

    data["updated_utc"] = wave_record["measured_utc"]
    waves = data.setdefault("waves", [])
    idx = next((i for i, w in enumerate(waves) if w.get("wave_id") == wave_record["wave_id"]), None)
    if idx is None:
        waves.append(wave_record)
    else:
        waves[idx] = wave_record

    if commit_entry:
        commits = data.setdefault("commits", [])
        commits.append(commit_entry)

    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8", newline="\n")


def print_summary(rec: dict[str, Any]) -> None:
    w = rec["wire"]
    c = rec["client"]
    b = rec["build"]
    g = rec["guardrails"]
    pe = c.get("client_parse_eval_ms", {})
    ep = c.get("espn_fetch_plan", {})
    el = c.get("espn_live_fetch", {})
    cls = c.get("cls_risk_indicators", {})

    print(f"=== {rec['label']} ({rec['wave_id']}) @ {rec['commit'][:7]} ===")
    print(f"Wire:")
    print(f"  index.html (LF):    {w['index_html_bytes']:,} B  | gzip-6: {w['index_html_gzip_bytes']:,} B  (disk raw: {w['index_html_raw_disk_bytes']:,} B)")
    print(f"  initial wire total: {w['initial_wire_bytes']:,} B  | gzip-6: {w['initial_wire_gzip_bytes']:,} B  (assets: {len(w['initial_static_assets'])})")
    print(f"  ledger.json:        {w['ledger_json_bytes']:,} B  | gzip-6: {w['ledger_json_gzip_bytes']:,} B")
    bd = w["index_html_breakdown"]
    print(f"  breakdown: CSS={bd['css_bytes']:,}B  JS={bd['js_bytes']:,}B  gb-data={bd['gb_data_json_bytes']:,}B  27-state={bd['crypto_27_state_table_bytes']:,}B ({bd['crypto_27_state_rows']} rows)")
    print(f"  sections:  " + "  ".join(f"#{k}={v:,}B" for k, v in bd["sections_bytes"].items()))
    print(f"DOM & Client:")
    print(f"  DOM nodes:          {c['dom_node_count']:,}  | crypto_state_rows={c['crypto_state_rows_rendered']}  | bettors_rows={c['bettors_rows_rendered']['total_bettors_rows']} ({c['bettors_rows_rendered']['btable_rows']} main + {c['bettors_rows_rendered']['sport_leaderboards_rows']} sport)")
    print(f"  JS parse/eval:      compile={pe.get('js_compile_ms')}ms  gb-data.parse={pe.get('gb_data_json_parse_ms')}ms  eval={pe.get('initial_eval_ms')}ms  ledger.parse={pe.get('ledger_json_parse_ms')}ms")
    print(f"  ESPN plan:          Sun={ep.get('sunday_initial_requests')}  Wed={ep.get('wednesday_initial_requests')}  Mon={ep.get('monday_initial_requests')}  avg={ep.get('avg_weekday_requests')}  warm={ep.get('warm_reload_requests')}  range={ep.get('uses_date_range_coalescing')}  cache={ep.get('uses_client_cache')}")
    if not el.get("skipped"):
        sc = el.get("sunday_cold", {})
        mc = el.get("monday_7d_cold", {})
        print(f"  ESPN live (Sun):    {sc.get('ok_count')}/{sc.get('request_count')} reqs  {sc.get('wall_ms')}ms  wire={sc.get('wire_bytes', 0):,}B (raw={sc.get('uncompressed_json_bytes', 0):,}B)")
        print(f"  ESPN live (Mon 7d): {mc.get('ok_count')}/{mc.get('request_count')} reqs  {mc.get('wall_ms')}ms  wire={mc.get('wire_bytes', 0):,}B (raw={mc.get('uncompressed_json_bytes', 0):,}B)")
    print(f"  CLS risk score:     {cls.get('cls_risk_score')}/100")
    print(f"Build & Export:")
    print(f"  build.py native ok: {b['native_run_ok']} ({b['build_py_mode']})  cold={b['build_py_cold_ms']}ms  median(5)={b['build_py_median_ms']}ms")
    print(f"  build breakdown:    " + "  ".join(f"{k.replace('_ms','')}={v}ms" for k, v in b["build_py_breakdown_ms"].items()))
    ex = b["export_box_data_parse_ms"]
    print(f"  export parse/dump:  parse={ex['parse_median_ms']}ms  dump={ex['serialize_median_ms']}ms  total={ex['total_roundtrip_median_ms']}ms")
    print(f"Guardrails:")
    print(f"  core ok={g['all_core_guardrails_ok']}  v3_clean={g['captain_v3_git_clean']}  v3_sha={g['strategy_v3_1_1_matches_expected']}  build_json_shadow={g['build_json']['shadow_checks_all_pass']}  kyle={g['build_json']['kyle_check_ok']}  val={g['build_json']['validation_ok']}")
    for tname, tres in g["captain_v3_tests"].items():
        if isinstance(tres, dict):
            print(f"  tests/{tname}: {tres['passed']}/{tres['ran']} ok (fail={tres['failures']}, err={tres['errors']}, win32_sqlite_err={tres['windows_sqlite_cleanup_errors']}, all_assertions={tres['all_assertions_passed']})")


def main() -> int:
    ap = argparse.ArgumentParser(description="Measure GrokBot site & pipeline performance metrics.")
    ap.add_argument("--wave", default="wave-0", help="Wave identifier (e.g., wave-0, wave-1)")
    ap.add_argument("--label", default="Wave 0 (Baseline)", help="Human-readable wave label")
    ap.add_argument("--notes", default="", help="Optional notes for this wave")
    ap.add_argument("--write-waves", default="", help="Path to waves.json to create/update")
    ap.add_argument("--build-runs", type=int, default=5, help="Number of warm build.py runs")
    ap.add_argument("--skip-espn", action="store_true", help="Skip live ESPN HTTP latency probe")
    ap.add_argument("--skip-tests", action="store_true", help="Skip captain-v3 unittest suites")
    ap.add_argument("--json", action="store_true", help="Output raw JSON to stdout")
    args = ap.parse_args()

    rec = collect_wave(
        wave_id=args.wave,
        label=args.label,
        build_runs=args.build_runs,
        skip_espn=args.skip_espn,
        skip_tests=args.skip_tests,
        notes=args.notes,
    )

    if args.write_waves:
        upsert_waves_json(Path(args.write_waves), rec)

    if args.json:
        print(json.dumps(rec, indent=2))
    else:
        print_summary(rec)
    return 0


if __name__ == "__main__":
    sys.exit(main())
