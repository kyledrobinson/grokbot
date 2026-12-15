# GrokBot swarm home

Paper only. No keys, no live trading.

- `index.html` is the GrokBot decision page (crypto shadow block, sports board, track record), served by GitHub Pages. It is written only by `site/build.py`.
- `captain-v3/` is the Crypto Captain v3 paper core (config v3.1.1). Its `research/math_momentum/` folder holds the math-momentum shadow research layer, and `research/math-momentum-structures-v1.md` is the spec.

Databases, raw API dumps, logs and backups are kept off the repo.

## Site pipeline (`site/`, `data/`)

`index.html` is rebuilt from saved records, never edited by hand. Paper only; nothing here can trade or bet, and nothing writes under `captain-v3/` (the routine only adds new official `MM-*.json` records the box's own math-momentum runner produced).

The box runs it daily with `/workspace/dashboard/refresh_site.sh`, in this order:

```
git pull --ff-only
python3 /workspace/dashboard/build_decision.py        # box summary numbers, archive.html, grading
python3 sports-picks/fetch_board.py && consensus.py    # fresh Polymarket/DraftKings prices + the board's BET/WAIT
python3 site/export_box_data.py                        # write data/ from source files (no HTML scraping)
cp -n <box>/captain-v3/research/math_momentum/records/MM-*.json captain-v3/research/math_momentum/records/
python3 site/build.py                                  # rebuild + validate index.html; refuses to write on failure
# commit + push only if build.py exits 0 and captain-v3/ shows only new MM-*.json files
```

- `data/sports/ledger.json` every logged pick, with each bettor's record, FOLLOW / FADE verdict and against-crowd record (same numbers as the box's "Who's calling it best"). Kyle's own logged picks and the Sports Captain-seeded locks are separate rows.
- `data/sports/upcoming.json` price board (Polymarket, DraftKings no-vig) and the board's BET / WAIT call per game.
- `data/sports/schedule_snapshot.psv` ESPN schedule fallback; the page loads NFL, CFB, NBA and NHL live from ESPN in the browser.
- `data/crypto/box_summary.json` the box's track-record tables.
- `data/site/build.json` what each build read, its hashes, the sports verdict, the Kyle record check and validation results.
- Sports verdict = the board's BET / WAIT (consensus.py rules). A BET whose price is over 60 minutes old is shown as unverified.

## Prediction review

The next validated site build embeds the [prediction review](site/REVIEW.md) in the dashboard. It measures breakout risk separately from long/short skill, tests a later entry window and replays tracked sports accounts against pregame prices. The watchlist filters existing votes locally. It does not add accounts to the upstream collector. Paper only.

Run the independent report from a full checkout with Python 3.10+ and Toronto timezone data. The report uses local files and history. No private sports log or network is required for this preview.

```sh
python3 -m unittest discover -s site
python3 site/evidence.py --html > /tmp/GrokBot-Review.html
python3 site/evidence.py > /tmp/grokbot-review.json
```

With an existing Captain database, add `--db /path/to/captain.db` to use the first minute boundary after creation instead of the next quarter hour. Keep the database and reports outside the repository. The regular page build still requires the independent picks log.

## Direction and quote checks

[Research handoff and results](site/DIRECTION.md) · [Paper replay](site/direction.py) · [Quote diagnostics](site/quote_health.py)

The prediction review includes a forward comparison from December 15, 2026 on matching v1.0.1 records. Rebuild it with the commands above. Only the separate host check below calls the existing read-only adapter. It reports six statuses and returns nonzero if any check fails.

```sh
python3 site/quote_health.py
```

[Morning cost ceiling and matched holding periods](site/MORNING.md) are included in the offline prediction review.

[Pregame controls and fixed league panel](site/SPORTS.md) compare the crowd, official board and market prices on the same games.

## Bettor intelligence

[Account evidence and replay findings](site/BETTORS.md) cover league performance, closing-line value, repeated agreement and the effect of removing one voter. The research tab and standalone report run offline. Use a full checkout to replay saved boards.

```sh
python3 site/evidence.py --bettors > /tmp/GrokBot-Bettor-Intelligence.html
```
