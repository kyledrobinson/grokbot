# GrokBot · direction and quote handoff

December 14, 2026 in Toronto · [input snapshot](https://github.com/kyledrobinson/grokbot/tree/400543c56afd3b68f5277d851d9dbd34ab848f70) · [first review](REVIEW.md)

**Keep WAIT.** The probability of a large move carries useful information. The more likely direction lost ground in the high-movement group. No strategy tested here established a positive return after estimated costs. Every one of the 1,067 matching records was a paper WAIT. These replays ask what would have happened if a side had been forced. They cannot establish actual returns.

## Does the movement filter improve direction?

The larger of the up and down probabilities supplies the side. The return starts at the next quarter hour after forecast creation and ends 15 minutes later. The 2,130 observations are coin-windows across 49 Toronto dates. All thresholds are cumulative. Gross means use every eligible window. Correct-side counts use only actual breakouts above 0.25% in absolute log return.

| Minimum forecast | Windows | Breakouts | Correct direction on breaks | Gross bp per window | 95% interval |
| --- | ---: | ---: | ---: | ---: | ---: |
| All | 2,130 | 791 | 375 / 791 (47.4%) | −0.76 | −3.77 to +2.31 |
| 25% | 1,246 | 610 | 280 / 610 (45.9%) | −2.03 | −6.70 to +2.22 |
| 50% | 241 | 162 | 64 / 162 (39.5%) | −7.78 | −18.48 to +1.31 |

The strict filter catches 20.5% of all breakouts. It concentrates movement but does not establish a profitable side. Even reversing the sign of the gross average leaves uncertainty spanning zero. No thresholds were promoted.

## What the missing quotes hide

After ten training dates, the apparent winner on gross returns was following the sign of the asset’s last completed 15-minute return when breakout probability reached 50%. Across 227 windows the mean was +5.88 bp (95% interval −5.35 to +16.27). The 183 windows without a verified side averaged +8.37 bp. The 44 with a verified quote averaged −4.47 bp before costs. Their mean stressed cost estimate was 37.09 bp, leaving −41.56 bp at 1×, −60.10 bp at 1.5× and −78.65 bp at 2×.

This split can reflect different market regimes or coverage dates. It does not establish a causal effect of quote availability. The cost is an estimate at forecast creation. A future paper fill would need the actual venue bid and ask at entry and exit, plus fees, carry and slippage. No stale fallback enters a matched cost average. A missing quote leaves the side in the gross comparison.

| Later-date diagnostic | Windows | Gross bp | 95% interval | Verified sides | Mean after estimated cost, bp |
| --- | ---: | ---: | ---: | ---: | ---: |
| Original side | 1,773 | −0.85 | −4.33 to +2.33 | 746 | −36.44 |
| Previous 15-minute direction | 1,761 | +0.02 | −3.42 to +3.06 | 744 | −39.42 |
| Ridge model | 1,773 | −1.24 | −3.79 to +1.42 | 745 | −37.86 |
| BTC direction applied to ETH | 590 | −1.25 | −5.36 to +2.57 | 250 | −41.56 |
| BTC direction applied to SOL | 588 | +0.12 | −4.34 to +4.01 | 253 | −37.96 |
| Highest risk asset, original side | 591 | −0.61 | −4.66 to +3.00 | 254 | −33.16 |
| Highest risk asset, ridge | 591 | −0.29 | −3.80 to +3.54 | 254 | −33.59 |

These tests use October 25 through December 14, excluding missing windows and zero signals. The model fits an expanding ridge regression with penalty 20 to the sign of completed spot returns. The inputs are a constant, normalized directional tilt, prior 15-minute and hourly returns, BTC return, relative return and coin indicators. Continuous features use fixed scales and clipping. Training updates once per Toronto date. Later outcomes, missing labels, delayed records crossing the date boundary and the final hour are excluded from that day's training update. All dates in the table were available during research. Treat results as exploratory. Intervals use 1,500 whole-date resamples without adjustment for multiple comparisons.

The one-asset comparison considers 792 quarter-hour blocks. Pick the highest movement forecast, breaking ties by descending ticker, then check for uninterrupted prices. Skip missing outcomes without substituting another coin. There were 591 scored blocks. Returns are unleveraged spot changes in basis points relative to WAIT at zero. The optional minute replay has overlapping windows and omits this comparison. The saved records cannot resolve one-, three- or five-minute BTC leads.

## Quote incident and recovery

Of 6,402 sides, 3,074 passed the replay checks. Only 496 blocks passed all six. There were 2,220 missing-module errors, 1,066 insufficient-funds errors, 30 invalid ages, seven network errors and five program errors. The last verified side was in the December 1 run created at 08:13 Toronto time. The next 313 runs had zero verified sides. All six sides of the latest block failed with MODULE_NOT_FOUND. The saved trace points to perps-fees/lib.js at line 3, column 57. The runner stores only the final 500 characters, which omit the module name. The error appeared under multiple Node versions.

1. On the existing quote host, run **python3 site/quote_health.py** from the research checkout. It invokes the configured read-only quote executable for BTC, ETH and SOL in both directions. The site build stays offline. Only a short failure class and a package name when recognizable are printed. No private keys, transactions or raw API dumps are needed.
2. For a missing module, inspect line 3 of the adapter and compare its declared dependencies, lockfile, Node version and working directory with the scheduled job. Restore the pinned dependencies in a separate clean installation with the same package manager. Validate it before replacing the active installation. Do not guess the missing package. For a local missing file, restore the adapter release containing that file.
3. If HTTP 422 returns, verify the authorized read-only quote configuration and whether the provider can simulate the configured collateral and amount. Keep the original profile fixed. Do not fund a wallet or substitute a different size to make a test pass.
4. Require all six probes to succeed, then inspect a newly generated record. Each request must match the configured side, $25 collateral, 2× leverage, SOL, hold duration and slippage. Require LIVE, age 0–60 seconds at creation, valid costs and price, and actual notional within 1% of $50. This tolerance allows for collateral conversion. The new checks apply to the research layer. The frozen runner still records historical fallbacks.
5. Retain the missing windows. Never regenerate a past decision using a later quote. Keep official and research books separate.

## Forward check

Starting December 15, 2026, the default replay reports matching frozen code and config hashes separately for new dates. Compare the original side and prior 15-minute momentum with WAIT. Take only the highest movement forecast per block and require at least 50%. Show scored and verified counts and gross and estimated net means. The dashboard computes this when rebuilt with new records. There is no scheduling change, live routing, or automatic promotion. The December 14 snapshot has no forward results.

Run **python3 -m unittest discover -s site** and **python3 site/evidence.py --html > /tmp/GrokBot-Review.html** from a full checkout. The production build additionally needs the independent sports picks log. Keep that validation in place.
