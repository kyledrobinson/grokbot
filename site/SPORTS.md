# What did the votes add?

Paper review of 27 committed boards through [December 14, 2026](https://github.com/kyledrobinson/grokbot/tree/400543c56afd3b68f5277d851d9dbd34ab848f70). **23 of 24 settled majorities picked the favourite.** Only one game separated the crowd rule from a mechanical tilt toward the favourite. That leaves too little evidence to credit the accounts for finding a mispriced underdog.

## Where coverage disappears

| Check | Games |
| --- | ---: |
| Distinct scheduled event IDs in the saved boards | 402 |
| Usable pregame snapshot | 200 |
| At least one eligible account | 70 |
| At least three accounts and a clear majority | 25 |
| Majority with an unambiguous settlement | 24 |
| Same majority still qualifies after removing any one voter | 12 |

A snapshot is the last commit between 24 hours and 30 minutes before start. Reject conflicting identities, duplicate matchup keys, invalid two-way midpoint pairs, future prices and prices over an hour old at commit. No fallback to a more favourable earlier board. Deduplicate accounts before voting. A shared post ID removes the affected accounts and opposing calls cancel an account. Sources with separate posts may still copy each other. Outcomes in the historical check require one ledger game and one winner by league, exact teams and Toronto date. The compact ledger infers the year.

In a separate timing check, **13 of 200** prices were still within one hour of observation at 30 minutes before start. Six had a majority and a result across three dates. The current refresh cadence leaves a large gap. A single daily build cannot reconstruct missing pregame observations.

## Controls on identical games

Each game contributes once per row. Brier error measures squared probability error. Lower is better. The crowd and favourite rules each move the midpoint three percentage points toward their chosen side, clipped to 1–99%.

| Test | Games | Test error | Control error | Difference |
| --- | ---: | ---: | ---: | ---: |
| Crowd vs midpoint | 24 | .19472 | .19434 | +.00038 |
| Crowd vs favourite tilt | 24 | .19472 | .19279 | +.00193 |
| Survives any one removal vs midpoint | 12 | .23984 | .23364 | +.00620 |
| Fresh at 30 minutes vs midpoint | 6 | .12326 | .13296 | −.00970 |

On the 19 games with a complete price pair from DraftKings and a matching official timestamp and midpoint, the common Polymarket midpoint error was .20254.

| Forecast | Brier error | Difference vs midpoint | 95% date interval |
| --- | ---: | ---: | ---: |
| Official combined | .19992 | −.00262 | −.00568 to +.00138 |
| Crowd tilt | .20238 | −.00016 | −.01095 to +.01795 |
| DraftKings no-vig | .20406 | +.00152 | −.00127 to +.00537 |

All three intervals include zero. The archive provides a common snapshot, but the underlying feeds can update at different times. These scores do not establish a return at executable odds.

## Fixed league panel v1

[Panel and sample sizes](watch_v1.json) use 23 distinct accounts from the December 14 export. Include every account with ten or more eligible settled games in one league through December 10. No ranking by profit or win rate. This yields 18 college football entries, 10 NFL entries and one MLB entry. MLB alone cannot reach quorum. This is a research panel, not a claim about anyone's skill.

For boards committed from December 15 Toronto time, require a market ID, a price still fresh 30 minutes before kickoff and at least two distinct panel voters with post references in the same league. A tie abstains. Keep the same three-point adjustment and report the underdog subset separately. The dashboard filter only changes what is displayed. It cannot rewrite the roster or past scores.

The build uses the existing private picks log to grade this panel by game ID. Exclude superseded picks, ambiguous outcomes and pushes. No private rows are published. An offline report without that log shows coverage only for this panel. Use `python3 site/evidence.py --picks /path/to/picks.jsonl` where the log is available. The regular build retains the independent record check.

The dashboard scans the latest 120 first-parent board changes in the checkout. A shallow or stale checkout reduces coverage. Git commit times approximate when the saved data existed. The current export omits superseded posts, precise first-seen times, executable prices and available size. Keep these results separate from the official board. No collector or schedule changed.
