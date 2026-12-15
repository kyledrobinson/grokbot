# GrokBot prediction review

Paper research through December 14, 2026. [Source snapshot](https://github.com/kyledrobinson/grokbot/tree/400543c56afd3b68f5277d851d9dbd34ab848f70). The frozen Captain portfolio, the older Crypto Captain and math-momentum are separate books. No parameters, historical decisions, records or order paths change here.

## Decision

Preserve math-momentum as a candidate **movement filter**. Test direction independently. Do not lower the trading gates or reverse the losing book based on these results. The official Captain summary has 20 wins from 65 closes and a net loss of $5.15 on $50. The repository lacks the private trade ledger needed to attribute that loss to individual fills.

### What the paper numbers mean

| Test | Observations | Model Brier | Control | Difference and indicative 95% interval |
|---|---:|---:|---:|---:|
| Original three classes | 2,485 | .4831 | .5521 | −.0689 [−.0942, −.0437] |
| Original direction only on breakouts | 893 | .2508 | .2504 | +.0004 [−.0041, +.0052] |
| Later breakout risk | 2,130 | .2122 | .2547 | −.0424 [−.0604, −.0257] |
| Later breakout risk vs trailing hour | 1,203 | .2235 | .2425 | −.0189 [−.0284, −.0091] |
| Later direction only on breakouts | 791 | .2522 | .2503 | +.0019 [−.0026, +.0062] |

Lower Brier error is better. Compare within rows. Three-class loss sums all three squared errors. Binary loss uses one event. The ordinary control uses the stored asset frequencies. The hour control blends those frequencies equally with the four previous completed blocks ending at the cutoff. The model did well on the size question even against that stronger comparison.

Across 1,070 files, 1,067 share the latest config and code hashes. We excluded three older runs. All 1,067 recorded WAIT. We require good input flags, a positive exact cutoff close, a valid probability vector, creation before expiry and matching subsequent timestamps. Missing blocks, invalid quotes and missing bounds are never filled with zero. Multiple coins in one block are dependent. Intervals resample whole Toronto dates together with a fixed seed. They cannot remove selection bias, dependence across days or repeated testing. This is retrospective research.

The original 15-minute label starts at cutoff. Median creation was 10.30 minutes later. Fourteen records were already expired. Range led 98.0% of the time in the matched sample, yielding 64.4% accuracy against 64.1% from always calling range. For direction, normalize up and down probabilities after removing range and score only moves exceeding ±0.25% in log returns. That conditioning is for evaluation. Future breakouts are unknown at entry.

The later test moves the start to the next quarter hour and holds 15 minutes. It uses consecutive saved spot closes. No fill, leverage, cross-venue basis or profitability is assumed. The optional database mode uses 16 consecutive finalized, non-synthetic one-minute closes starting strictly after creation. Neither test models when the static site was opened. The latest daily build posted after the morning window had ended.

| Predicted breakout chance | Later sample | Observed breakout rate | Median absolute change |
|---|---:|---:|---:|
| Under 25% | 884 | 20.5% | 10.4 bp |
| 25% to below 50% | 1,005 | 44.6% | 21.8 bp |
| At least 50% | 241 | 67.2% | 40.0 bp |

All three bands understate the later frequency. Treat them as a ranking until calibrated on new dates. Even the strongest band's median absolute move is near the last stored stressed round-trip estimates of 31.8–40.2 bp. Capturing the full move would require getting the direction and timing right. Forcing the larger of up and down gave −2.06 bp gross for longs and +0.30 bp for shorts. Both date intervals cross zero. These observations can overlap and must never be summed into portfolio profit.

### Fix these upstream first

1. **Quote availability.** All 1,788 side quotes from December 2–14 are stale and show MODULE_NOT_FOUND. The external perps-fees command truncates stderr before the actual package name. On the box, inspect the full error locally, restore dependencies from its lockfile and smoke-test all six read-only directions. Log sanitized error codes and timestamps. Preserve historical fallback costs for inspection. Require LIVE status, valid timestamps, expected side, size, leverage and collateral before prospective evaluation. The review uses 60 seconds at creation as an explicit research assumption. Jupiter describes variable [price impact, borrowing and network charges](https://support.jup.ag/).
2. **Ranking.** In the frozen runner, stale costs can pass data quality. 2,926 did. Multiplying negative utility by a small quality factor can promote a worse candidate. Zero quality becomes zero score, ahead of every negative figure. On the latest block ETH long ranked first at −$0.267 while ETH short had a better lower bound of −$0.239. The new card separates queue order from the best bound. In a new engine version, filter invalid sides first, include WAIT at zero and rank valid positive candidates only. Zero of 5,918 finite bounds cleared zero. Another 484 were missing. Repairing the feed alone does not show an edge.
3. **Time alignment.** Store cutoff, received, forecast committed, public availability, entry and exit separately. Record the earliest executable bid and ask on the intended venue after commit. Track quote age and slippage at both ends. Report missing opportunities and adverse gaps. Keep original labels for calibration. Score net returns only from a possible entry. A daily Pages build cannot deliver 15-minute intraday alerts.
4. **Versioning.** The runner reports promotion counts from the shared shadow database. Audit those counts by strategy hash and horizon before using them. A count threshold cannot establish profitability. The site displays overlapping alternatives as hypothetical totals. A one-position portfolio cannot realize every skipped trade simultaneously.

## Sports

The watchlist filters already collected accounts. No personal or seeded picks enter the vote. Same-handle repeats count once, opposite calls cancel the account and shared status IDs across accounts are discarded. This does not detect copied analysis across different posts. A league specialist needs ten or more prior unique game observations and positive total wins minus implied wins. A four-calendar-day separation reduces settlement leakage. The displayed excess divides by observations plus 30 for shrinkage. These are experimental defaults. The official board remains separate.

Two comparisons use a fixed three-percentage-point shift toward a majority of at least three accounts. Values are clipped to 1–99%. Each game carries one score. Split votes abstain. A stricter test uses at least two league specialists.

- The compact ledger yields 2,964 votes on 304 settled matchups after exclusions. Its median logged price is a rough benchmark sampled at different times. Across 151 majorities, Brier improved by .00417, with a date interval from −.00804 to +.00075 for model minus price. Only eight games qualified for the specialist test. The exploratory underdog slice looked better across 37 games. It was chosen after looking at results.
- A stronger check uses 27 committed versions of upcoming.json. For each game use the latest commit 30 minutes to 24 hours before start with a price no more than an hour old at commit. Require matching league, Toronto date, exact teams and one consistent settled ledger game. Of 200 games with snapshots, 25 had a qualifying majority and 24 matched a result. The shift scored .19472 against .19434 for the midpoint. Only one matched underdog majority remained. This subset does not validate the apparent underdog effect.
- The official board separately reports .19101 against .19097 on 882 games and zero paper bets. Its sample cannot be joined to the 316-game compact ledger by counts alone.

Git history is limited to the latest 120 first-parent changes of the board. Shallow clones reduce coverage. Commit time is evidence of an archived version, not independent proof of publication time. The compact ledger lacks full years, precise settlements, executable asks and kickoff for many entries. It infers dates around the export year. Add stable event IDs, year-bearing timestamps and full market keys before mixing seasons, totals, spreads, props or live markets. [Order book prices](https://docs.polymarket.com/) should distinguish the midpoint from the ask.

### Next forward experiment

Freeze one watchlist and its source groups before the next slate. For each event save all observed posts including abstentions, replacements, observed and published time, booked price, opposing price, available size, no-vig control and closing price. Keep a single decision at a fixed pregame time. Evaluate the original model, price alone and the price plus votes on identical games. Track missing coverage, Brier, closing-line value and net return after costs. Compare removing each account and each correlated group. Track the underdog hypothesis on new games without re-selecting accounts from their final records.

For crypto, freeze the current bands and use a new series starting after this audit. Compare a simple direction baseline and a separate directional model trained only on already resolved outcomes. Compare the same side rules with and without the movement filter, include WAIT, simulate a single open position and stress costs at 1×, 1.5× and 2×. Report asset, direction, date concentration, drawdown and coverage. Preserve paper mode even if the first sample looks strong.

The optional Questrade pane is a single long call or put expiry calculator. Future read-only integration should use [chains](https://www.questrade.com/api/documentation/rest-operations/market-calls/symbols-id-options) and [quotes](https://www.questrade.com/api/documentation/rest-operations/market-calls/markets-quotes-options), reject delayed or halted data and validate currency, deliverables and spread. Keep authentication off the static site.
