# Bettor intelligence

The research dashboard has three views. **Accounts** separates every handle by league. **Overlap** highlights pairs with five or more shared matchups. **Panel replay** compares any chosen list with the pregame midpoint and the favourite on the same games. Everything is paper-only. Nothing changes the official board, collector, panel or staking rules.

Build a portable offline copy from the repository root with full Git history.

```sh
python3 site/evidence.py --bettors > /tmp/GrokBot-Bettor-Intelligence.html
python3 -m unittest discover -s site
```

The optional `--picks /path/to/picks.jsonl` enables forward grading by game ID. Keep that log outside the repository. The report includes public handles, prices and results. A saved custom list lives in browser storage when available. A shallow checkout can leave the replay empty even when the account view has data.

## What the December 14 sample shows

The [snapshot](https://github.com/kyledrobinson/grokbot/tree/400543c56afd3b68f5277d851d9dbd34ab848f70) has 2,964 eligible account-game observations from 1,202 handles on 304 settled games. The 1,553 league records include 1,075 with just one game. Only 29 have ten or more. The fixed list selected by earlier activity is described in [Sports](SPORTS.md).

| Historical comparison | Correct | Dates | Brier change vs midpoint |
| --- | ---: | ---: | ---: |
| Crowd, minimum three votes | 15 / 24 | 14 | +.00038 |
| Fixed league panel, minimum two votes | 16 / 19 | 8 | −.00957 |
| Same panel with prices fresh at 30 minutes | 6 / 6 | 1 | −.01370 |

Rows have different games and voting thresholds. Comparing win rates across rows cannot isolate skill. The favourite won 15 of the 19 panel games. The panel differed on three and got two of those right. Moving the price three percentage points toward the panel instead of the favourite lowered Brier error by .00420. Excluding November 29 removed eight games and left a change of −.00485 against the midpoint. Every fresh panel call came from that single date. The list was chosen using activity in the review period. These are retrospective tests.

### How to read an account

For example, @TKBPicks recorded 16–5 in NFL, including 6–1 against a majority of at least three other accounts. The total implied wins were 11.925. Average reported closing-line value was +0.48¢ across 21 closes. In college football the same handle went 10–10 with −0.68¢ across 20 closes. Only four NFL calls could be tested on settled archived boards. One changed the crowd forecast. Including the handle increased average crowd Brier error by .00975 on those four games. There is too little evidence to label this handle sharp.

- Each league record uses a single unambiguous pick per account and game. Disagreements within a handle and shared post IDs are removed. Opposing the crowd is computed after excluding that account. Some logged picks may be later than kickoff because the compact export lacks precise event timing.
- Excess measures win percentage less mean implied probability in percentage points. Removing each game date in turn checks whether one slate drives the sign. This is a sensitivity test, not a confidence interval.
- CLV is the original league aggregate in cents with its own observation count. The ledger lacks individual closing prices. Do not apply the final CLV to earlier selections. No outcome, final ranking or CLV enters the grouping rule.
- Account influence compares the full crowd with the same crowd minus one handle. An abstention falls back to the original price. All matched games containing the handle count, including unchanged forecasts. The individual comparison instead moves the midpoint three points toward that handle alone. Lower Brier error is better in both tests.

### Repeated agreement

@fsp_picks and @mistaperipheral selected the same team on all 12 shared college football games. Both chose favourites every time. The NFL pair @mistaperipheral and @neostatsai also agreed on seven of seven, all favourites. This could reflect shared preferences. It does not show who influenced whom.

The optional grouped recount uses connected components among selected voters. A link needs five earlier shared league games across three dates and at least 80% agreement, with a four-day separation. Each unanimous group contributes one vote. Mixed groups abstain. These are exploratory settings. Archive completeness and the absence of reliable first-seen times limit conclusions. The fixed forward test stays separate.

For the next independent sample, preserve the pregame timestamp, market ID, both available prices, first observation, revisions and closing quote for each call. Keep outcomes separate until settlement. A daily snapshot cannot recover an unrecorded intraday price.
