# NBA points study, December 26, 2026 through January 1, 2027

The first saved line for each game/team/player counts once. 550 matched player-games yielded 530 decisions across 45 games. Twenty had no confirmed positive-minute score. December 31 had no captured picks. The archive ends at forecast-history commit 62c11440672e05123d7729fb25095e954380f774 for this analysis. January 1 used the [daily box scores](https://floaterfantasy.com/days/2027-01-01) pending automatic grading. Other days used archived grades.

Errors are in points. Bias is projection minus score. The line is a numeric baseline, with no directional pick of its own.

| Group | V1 W–L | V1 mean absolute error | Line mean absolute error | V1 bias |
|---|---:|---:|---:|---:|
| All | 260–270 | 5.27 | 5.03 | −1.08 |
| Line below 10 | 70–74 | 4.34 | 4.33 | −0.73 |
| Line 10 to below 20 | 160–148 | 5.22 | 5.00 | −0.94 |
| Line 20 or higher | 30–48 | 7.17 | 6.46 | −2.26 |
| Projected minutes below 20 | 22–27 | 5.42 | 5.15 | −2.87 |
| Projected minutes 20 to below 30 | 131–127 | 4.76 | 4.60 | −0.77 |
| Projected minutes 30 or higher | 107–116 | 5.83 | 5.50 | −1.04 |
| No projected teammate minutes missing | 133–136 | 4.99 | 4.76 | −0.93 |
| Above 0 to below 40 missing | 84–94 | 5.63 | 5.49 | −0.51 |
| At least 40 missing | 43–40 | 5.41 | 4.93 | −2.76 |
| Absolute gap below 1 | 128–136 | 4.78 | 4.77 | −0.13 |
| Gap 1 to below 3 | 112–109 | 5.52 | 5.34 | −1.32 |
| Gap 3 to below 5 | 19–19 | 6.11 | 4.95 | −5.05 |
| Gap at least 5 | 1–6 | 11.48 | 5.79 | −7.46 |
| First and latest available line differ | 19–27 | 5.69 | 5.15 | −0.49 |

V1 high, medium and low groups went 12–12, 52–49 and 196–209. Overs went 96–102 and unders 164–168. The season average had 5.29 points of mean absolute error and the minutes-rate baseline had 5.21. The clearest areas to investigate are large disagreements and high scoring lines. These overlapping slices span only six dates. Neither the sample nor the available injury data establishes a cause. The latest collected line may be well before tipoff.

## Experimental V3

Fit a ridge regression of actual points minus line on a constant, scaled line, and capped deviations of V1 and season average from the line. Penalize all coefficients toward zero, with a fixed penalty of 250. Train only on earlier settled dates and keep the first saved observation per player-game. Save the weights and training count with each prediction. V3 uses the same market request as V1 and V2. It has no calibrated confidence tiers.

In an exploratory replay, December 26 seeded the training set. Each subsequent date used only earlier dates' outcomes, assuming past scores were available. V3 went 217–223 versus 210–230 for V1. Mean absolute error was 4.992 for V3, 5.292 for V1 and 4.989 for the line. The design was informed by this sample. These results are not independent validation. The dashboard starts the three-way comparison on newly captured triples only. Evaluate on new dates before changing the controls.
