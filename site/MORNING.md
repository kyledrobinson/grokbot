# How much room was there after costs?

Paper research on [the December 14 snapshot](https://github.com/kyledrobinson/grokbot/tree/400543c56afd3b68f5277d851d9dbd34ab848f70). This check keeps the original WAIT decisions. All times are Toronto local. The 06:15 to 07:30 slice has 290 records across 51 dates, including 289 matching the latest hashes. The wider [direction study](DIRECTION.md) covers more hours.

## Picking the better side with hindsight

At 06:15, 06:30, 06:45 and 07:00, select the eligible asset with the highest forecast breakout risk. Break ties by descending ticker. Start at the next quarter hour and hold for 15 minutes. Use the same features and freshness checks as the direction study, with no training period. A missing price or quote never triggers a substitution.

There were 161 selections, 112 with an observed return and 83 with verified cost estimates for both sides across 25 dates. Of those 83, SOL supplied 79 and ETH supplied four. The ≥50% risk subset had nine selections, three observed returns and **zero** with both quotes. It remains untested after costs.

For each paired window take the greater of the long spot return less estimated long cost and the short equivalent. This is a ceiling for choosing a side in every one of those windows under the stated assumptions. A selective rule could skip losses. WAIT earns zero. Positive means strictly above zero after estimated costs.

| Stressed cost multiplier | Positive windows | Mean best side, bp | 95% date resampling interval, bp |
| --- | ---: | ---: | ---: |
| 1× | 12 / 83 | −17.89 | −21.51 to −13.60 |
| 1.5× | 3 / 83 | −35.52 | −39.19 to −31.10 |
| 2× | 1 / 83 | −53.08 | −56.86 to −48.63 |

An improvement in direction alone cannot make forced participation profitable on this subset under those costs. These are forecast-time estimates applied to later unleveraged spot moves. No venue fills were recorded. Missing coverage may be systematic. The intervals resample dates 1,500 times and do not address selection or multiple comparisons.

## Hold the same selection longer

Of 35 eligible 06:15 selections, 18 had two nonzero signals and all five consecutive closes from 06:30 through 07:30. All 18 were SOL. Each column uses those same mornings and a single 06:30 entry. The 15-minute cost profile cannot price the longer holds, so the table is entirely gross.

| Hold | Mean absolute move, bp | Original direction, bp | Previous 15-minute direction, bp |
| --- | ---: | ---: | ---: |
| 15 min | 23.62 | −11.23 | −13.88 |
| 30 min | 34.34 | −19.84 | −17.26 |
| 60 min | 43.75 | −27.10 | −22.84 |

Larger moves coincided with worse average directional results. This small exploratory sample does not justify reversing the signal. The next useful observation is a new, preselected window with timely two-sided prices and matched entry and exit costs.

From a full checkout run `python3 site/evidence.py` and inspect `crypto.windows`. The all-day row uses all available cutoffs on rebuild. This note reports only the fixed morning study. Database minute mode omits these quarter-hour comparisons.
