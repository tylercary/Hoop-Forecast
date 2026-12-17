# What the data says: market signal vs model signal in the 2026-27 pick record

Report by the market-signal auditor. Written 2026-12-16. Read-only analysis of the graded-prediction export; nothing in the repository was changed.

## Data and definitions

- Source: `/private/tmp/claude-501/s/358675841971/scratchpad/export_dec16.json` (exported 2026-12-16T23:53Z from the production API), 39,458 predictions, all with `actual_value` set and `betting_line > 0`, so all 39,458 are graded. Game nights 2026-10-20 through 2026-12-16 (55 nights). `next_game.date` is present on every row and is used as the night. No duplicate (player, prop, night) rows.
- Pushes (`actual_value == betting_line`): 7 rows (only 96 rows have integer lines). Dropped from every hit rate; none of the 5,025 post-Nov-1 picks is a push.
- Pick = `recommendation` not null (UNDER 5,201 / OVER 621 overall). Hit = actual on the picked side of `betting_line`.
- `market.*` is the pick-time snapshot of the stored book (`market.line == betting_line` on 99.99% of rows; FanDuel 56%, DraftKings 20%, PrizePicks 9%). `market.line_mean` is the mean line across `n_books` books (pick-time consensus). `market.over_prob_novig` is the no-vig probability from that book's two prices (recomputed from the odds: mean abs difference 0.0002).
- `closing.*` has no `bookmaker_key`; `closing.line` is the most-priced line across books at capture (true on 98.1% of the 36,202 rows with a lines array) and equals the stored line 84.5% of the time; `closing.lines[]` carries a no-vig probability per line, so a closing no-vig probability AT THE STORED LINE exists for 35,659 rows (98.5% of rows with closing data). Closing is captured a median 18 minutes before tip (`minutes_to_tip` 17-19 on 75% of rows).
- `first_prediction` exists on 24,482 rows (the revised ones); its `at` equals `created_at`, so it is the first look 1-3 days before the game, and the stored fields are the latest revision.
- Model versions by night: none (Oct 20-24, 2,996 rows, 797 picks incl. all 621 OVER picks), `2026-10-21-guard2` (Oct 24-25, 690 rows, 0 picks), `2026-10-25-calib1` (Oct 25-Nov 1, 5,003 rows, 0 picks), `2026-10-31-livemap1` (Nov 1-10, 5,645 rows, 366 picks), `2026-11-09-clamp1` (Nov 10-Dec 16, 25,124 rows, 4,659 picks).
- "Observed" below means computed from this file. "Suspected" is marked as such.
- Scripts: `/private/tmp/claude-501/s/358675841971/scratchpad/market-signal/` (`00_load.py` flattens the JSON to `preds.pkl`; `common.py` holds the derived columns; `s1_base_rates.py`, `s2_market_skill.py`, `s3_stale_move_pinny.py`, `s6_residual_price_indep_dnp.py`, `s10_actionable.py`, `s11_followups.py`, `s12_final.py` produce the sections; raw outputs in `out/`). Run with `python3 -E -P <script>`.

## Executive summary (observed unless marked)

1. **The pick record is 2,505 / 5,025 = 49.85% since Nov 1, all UNDER, zero pushes** (verified by both `created_at` and game night). At the stored book's own under prices the mean break-even is **53.9%**, so the record is **-7.8% ROI (-357 units on the 4,598 priced picks)**. Betting UNDER on *every* row at the same prices would have hit 52.1% and lost only -2.9%; the model's selection is worse than no selection (10b).
2. **The model's stated probability carries no information.** Log loss 0.6947 vs **0.6932 for a constant 0.5** (worse than a coin); the market's pick-time no-vig is 0.6898 and the closing no-vig at the same line 0.6883 (2e). On pick rows the model is 0.7051 vs 0.6932 (2f). Calibration is inverted at the tails: rows the model put at <40% over went over 47.2%; rows at >60% went over 51.4% (1f). In a logistic regression on realized outcomes the coefficient on the model's logit, with the market held fixed, is **-0.125 (se 0.085)** over all rows and **-0.356 (se 0.126)** since Nov 1 (2j, 2k): negative.
3. **The edge residual (`predicted_value - line`) is uncorrelated with what happens**: corr(edge_residual, actual - line) = **0.0016** over 39,458 rows, -0.014 in the clamp1 period; the realized over rate is flat at 46-49% in every residual bucket (6c, 6e). As a point forecast the model is worse than the line itself: MAE 3.82 vs 3.74 (6f). On revised rows the prediction moves 0.83 points for every 1-point line move (corr 0.91) (12a): the number is the line plus noise.
4. **Why only UNDER picks** (observed in data and config; the causal reading is my interpretation): the mean residual is *positive* (+0.27; 64-69% of rows positive in every version, 6a), but `backend/ml/models/edge_probability_map.json` (fitted 2026-10-31 on 8,023 Oct 20-31 rows) has intercept -0.116 (zero residual maps to 47.1% over) and a negative-side slope (0.159) three times the positive-side slope (0.053). It encodes the opening fortnight's 54-55% under rate; the under rate in the clamp1 period is 51.1% (1d) and the market's own no-vig P(under) is 50.4% (10a).
5. **The market is calibrated and informative.** Pick-time no-vig buckets: <0.45 realized 40.7% over, >0.55 realized 55.6% (2a); the closing no-vig at the same line has a logistic coefficient of 1.01 (2j). Following the market's favored side at the stored line wins 52.5% overall and 59.5% when |p - 0.5| > 0.07 (2m) but the price already charges for it (ROI -8%, 10b).
6. **Stale lines are not exploitable at the stored book.** Betting toward the pick-time consensus when the stored line is >=0.5 off it: 50.9% (n=8,861, 95% CI 49.8-51.9) (3a). The closing consensus does predict outcomes (relative gap <= -15%: 66% under, n=509; >= +15%: 58% over, n=678) (3g), but the stored book's pick-time price already reflects the gap (break-even 66.6% in that bucket) and ROI is negative in every gap bucket, -5.5% to -12.7% (10c); at close the stale line is still offered by ~4 books but its no-vig has adjusted to within 3 points of the realized rate (10d).
7. **Line movement is the real information, and the model throws it away.** Betting at the FIRST line in the direction the line later moved wins **57.4%** (n=13,561; 57.9% / 56.8% in the two halves) (4b, 10e). The model's first look does predict the direction (strong under leans: line fell 43% vs rose 25%; strong over leans: fell 24% vs rose 39%; corr 0.30) (11f), yet realized over at the first line is flat (~48%) across those bands because the predictable part of the move is too small to beat the vig. First picks the model later **dropped** (because the market moved toward them) hit **56-61%** at the first line; picks it **kept** hit 49.5% (4f, 10i): the revision step selects against the market's confirmation.
8. **Pinnacle** is present on 15% of rows at pick time and 33% at close (points 73%, never for pa/pr/ra) (5a). Toward Pinnacle at |gap| >= 0.5: 51.5% pick-time (n=3,479), 52.0% close (n=3,067); the UNDER side is 54.4-54.5% but priced at 56.7% (ROI -3.8%) (5c, 5d, 10b). As a veto on the model: picks with closing Pinnacle >= 0.5 above the stored line hit **45.1%** (n=370) vs 55.7% when Pinnacle agreed (n=287) (5h), but the surviving picks still lose at price (-8.3%).
9. **Price.** Closing consensus vig 6.84%; best available 3.73%; line shopping recovers 2.8-3.1 units per 100 bets at 50% (7a, 7b). Unders are priced as favorites: implied 53.8% (stored book), 54.0% (closing consensus), 52.5% (best) (10a). The model's picks at the best closing under price: -8.3%. Under-on-everything at best closing price: -1.2% (11g).
10. **Independence.** The 5,025 picks sit on **1,238 player-games** (4.06 picks each; `pa+points+pr+pra` on one player is a common 4-pick bundle), ICC of outcomes within a player-game **0.487**, design effect 2.49, **effective n ~2,020**; cluster-adjusted 95% CI for the hit rate **47.7-52.0%**. Nightly hit-rate SD is 0.129 vs 0.060 if independent (8). 39% of picks come from 265 player-games with 7-8 picks each (10j).
11. **Zeros/DNP are not the story.** 5.3% of rows have actual 0 (threes 25%, assists 10%), under rate ex-zero 49.4% vs 52.1% all; only 73 picks (1.45%) landed on zeros; ex-zero pick hit rate 49.1% (9). Only 27 player-games (106 rows) are full scratches.
12. **The one signal with information beyond the market is the per-prop XGBoost `model_value`, not the edge model.** With the market no-vig held fixed, (model_value - line)/line has coefficient **+0.317 (z 5.5)**; beyond the closing price **+0.240 (z 4.2)**; the edge residual's coefficient is +0.012 (z 0.2) (11e). Realized over is 39.9% when model_value is >=30% below the line (n=1,062) against a market no-vig of 44.9% (11b). Out of sample (fit Oct 20-Nov 15, apply Nov 16-Dec 16), betting only where the fitted market+model_value probability beats the stored price by >=2 points: **n=1,264, hit 50.6% (CI 47.8-53.3) vs break-even 47.8%, ROI +6.6% (+83 units)**; >=3 points: n=428, ROI +16% (12d). Caveats (observed): the extreme bucket is a third zero outcomes (threes, assists), ex-zero ROI is negative; the significance is ~2 SE before clustering, ~1.3 SE after. This is a lead to forward-test, not proof.

## Where real exploitable edge exists in this data, and where it does not

| Candidate | Evidence | Verdict |
|---|---|---|
| Edge model picks (current production) | 49.85% vs 53.9% break-even; -7.8% ROI; model logit coefficient negative given market; residual corr 0.002 with outcome | **No edge. Negative information.** Stop issuing picks from `over_probability` as it stands. |
| Blanket UNDER | 52.1% hit (51.1% since Nov 10) vs 53.8% break-even; -2.9% stored, -1.2% at best closing price | No edge; the market prices the under skew. |
| Stale line vs pick-time consensus / Pinnacle | 50.9% / 51.5% at |gap|>=0.5; under side 53-54% but priced at 56-58% | No edge at the stored book's price. |
| Stale line vs closing consensus | 52.7% at |gap|>=0.5; 66% in the >=15% relative bucket; but closing no-vig at the stale line is within 3 pts of realized and only ~4 books still price it | No net edge after price; execution window is ~18 min pre-tip. |
| Closing line movement (CLV) at the first line | 57.4%, stable across halves | **Real information, not directly bettable** (requires knowing the move). Model predicts direction at ~64% in its strongest band, insufficient. |
| Per-prop `model_value` vs line, combined with market price | z 5.5 incremental; OOS +6.6% on 1,264 bets at >=2 pt fitted edge (CI touches break-even); zero-heavy | **Only candidate.** Needs forward validation and clustering-aware sizing; treat as hypothesis. |
| Line shopping | 3.1 pts of vig recovered | Real but mechanical; does not make any strategy above profitable on its own. |
| Pinnacle veto on picks | 45.1% when Pinnacle disagrees vs 55.7% when it agrees (n=370/287) | Useful filter; does not rescue the pick set. |

---

## 1. Base rates

Graded rows: 39,458; pushes (actual == line): 7 (dropped from every rate below); integer lines: 96. Overall UNDER rate (all rows, ex-push): **0.5210** (n=39,451). Mean(actual - line) = +0.107, median = -0.5 (right-skewed: unders win by count, overs win by magnitude).

Picks (recommendation not null): 5,822 = UNDER 5,201 / OVER 621; pick hit rate 0.5031. Since Nov 1 (night >= 2026-11-01): 5,025 picks, 2,505 wins = 0.4985, all UNDER.

### 1a. Under rate by week (week = Monday start of game night)

| week | rows | under_rate | mean_diff | picks | pick_hit | dnp0 |
|---|---|---|---|---|---|---|
| 10-19 | 4274 | 0.528 | -0.169 | 797 | 0.532 | 0.047 |
| 10-26 | 4613 | 0.543 | -0.215 | 12 | 0.667 | 0.055 |
| 11-02 | 4954 | 0.536 | -0.085 | 347 | 0.524 | 0.057 |
| 11-09 | 5540 | 0.520 | 0.172 | 784 | 0.472 | 0.056 |
| 11-16 | 5162 | 0.519 | 0.190 | 963 | 0.539 | 0.051 |
| 11-23 | 5365 | 0.503 | 0.337 | 1019 | 0.504 | 0.051 |
| 11-30 | 4134 | 0.501 | 0.429 | 847 | 0.485 | 0.051 |
| 12-07 | 3789 | 0.522 | 0.101 | 781 | 0.474 | 0.053 |
| 12-14 | 1627 | 0.511 | 0.280 | 272 | 0.482 | 0.060 |

### 1b. Under rate by prop type

| prop_type | rows | under_rate | mean_diff | mean_line | picks | pick_hit | zero_share |
|---|---|---|---|---|---|---|---|
| assists | 4543 | 0.517 | 0.136 | 3.298 | 405 | 0.538 | 0.103 |
| pa | 4454 | 0.525 | 0.041 | 17.739 | 922 | 0.498 | 0.006 |
| points | 5471 | 0.524 | 0.181 | 12.969 | 865 | 0.499 | 0.031 |
| pr | 5130 | 0.521 | 0.114 | 18.431 | 1036 | 0.496 | 0.004 |
| pra | 5355 | 0.525 | 0.034 | 21.300 | 1189 | 0.505 | 0.002 |
| ra | 4523 | 0.507 | 0.132 | 8.488 | 629 | 0.502 | 0.008 |
| rebounds | 5311 | 0.519 | 0.107 | 4.861 | 559 | 0.494 | 0.035 |
| threes | 4671 | 0.531 | 0.107 | 1.617 | 217 | 0.525 | 0.250 |

### 1c. Under rate by line size

| line_bucket | rows | under_rate | mean_diff | picks | pick_hit | zero_share |
|---|---|---|---|---|---|---|
| 0.5-2.5 | 8043 | 0.517 | 0.162 | 299 | 0.528 | 0.209 |
| 3-5.5 | 6090 | 0.523 | 0.132 | 603 | 0.516 | 0.037 |
| 6-10.5 | 8208 | 0.524 | 0.194 | 963 | 0.507 | 0.018 |
| 11-15.5 | 6694 | 0.525 | 0.160 | 980 | 0.479 | 0.005 |
| 16-20.5 | 4375 | 0.512 | 0.126 | 816 | 0.484 | 0.001 |
| 21-30.5 | 4720 | 0.523 | -0.173 | 1464 | 0.518 | 0.000 |
| 31+ | 1328 | 0.526 | -0.218 | 697 | 0.501 | 0.000 |

### 1d. Under rate by model_version

| version | rows | first_night | last_night | under_rate | mean_diff | picks | pick_hit | mean_p_over | mean_resid |
|---|---|---|---|---|---|---|---|---|---|
| (none, Oct20-24) | 2996 | 2026-10-20 | 2026-10-24 | 0.546 | -0.296 | 797 | 0.532 | 52.445 | 0.365 |
| 2026-10-21-guard2 | 690 | 2026-10-24 | 2026-10-25 | 0.442 | 0.916 | 0 |  | 51.909 | 0.333 |
| 2026-10-25-calib1 | 5003 | 2026-10-25 | 2026-11-01 | 0.540 | -0.273 | 0 |  | 50.313 | 0.286 |
| 2026-10-31-livemap1 | 5645 | 2026-11-01 | 2026-11-10 | 0.544 | -0.139 | 366 | 0.533 | 47.610 | 0.338 |
| 2026-11-09-clamp1 | 25124 | 2026-11-10 | 2026-12-16 | 0.511 | 0.264 | 4659 | 0.496 | 47.366 | 0.232 |

### 1e. Pick hit rate by version and side

| version | recommendation | n | hit |
|---|---|---|---|
| (none, Oct20-24) | OVER | 621 | 0.491 |
| (none, Oct20-24) | UNDER | 176 | 0.676 |
| 2026-10-31-livemap1 | UNDER | 366 | 0.533 |
| 2026-11-09-clamp1 | UNDER | 4659 | 0.496 |

### 1f. Calibration: stated P(over) band vs realized over rate (all graded rows)

| p_band | n | stated_over | realized_over | gap |
|---|---|---|---|---|
| (0, 40] | 724 | 0.381 | 0.472 | 0.091 |
| (40, 42] | 635 | 0.412 | 0.483 | 0.072 |
| (42, 44] | 1301 | 0.432 | 0.477 | 0.044 |
| (44, 46] | 3572 | 0.452 | 0.492 | 0.040 |
| (46, 48] | 11292 | 0.473 | 0.485 | 0.013 |
| (48, 50] | 14297 | 0.490 | 0.470 | -0.020 |
| (50, 52] | 5522 | 0.507 | 0.478 | -0.030 |
| (52, 54] | 940 | 0.529 | 0.495 | -0.033 |
| (54, 56] | 454 | 0.550 | 0.474 | -0.077 |
| (56, 60] | 425 | 0.577 | 0.485 | -0.093 |
| (60, 100] | 296 | 0.644 | 0.514 | -0.130 |

### 1g. Same, 2026-11-09-clamp1 only

| p_band | n | stated_over | realized_over | gap |
|---|---|---|---|---|
| (0, 40] | 562 | 0.384 | 0.479 | 0.094 |
| (40, 42] | 484 | 0.412 | 0.504 | 0.093 |
| (42, 44] | 1030 | 0.432 | 0.494 | 0.062 |
| (44, 46] | 2910 | 0.452 | 0.508 | 0.056 |
| (46, 48] | 8967 | 0.473 | 0.492 | 0.019 |
| (48, 50] | 9887 | 0.489 | 0.478 | -0.011 |
| (50, 52] | 1151 | 0.506 | 0.500 | -0.007 |
| (52, 54] | 117 | 0.529 | 0.496 | -0.033 |
| (54, 56] | 16 | 0.548 | 0.562 | 0.014 |

### 1h. Under rate by the book whose line was stored (market.bookmaker_key)

| m_bookmaker_key | rows | under_rate | mean_diff | picks | pick_hit |
|---|---|---|---|---|---|
| fanduel | 22089 | 0.512 | 0.193 | 3658 | 0.499 |
| draftkings | 7903 | 0.542 | -0.132 | 1280 | 0.503 |
| prizepicks | 3459 | 0.517 | 0.057 | 388 | 0.500 |
| betonlineag | 1542 | 0.534 | 0.133 | 56 | 0.571 |
| underdog | 1396 | 0.524 | 0.170 | 224 | 0.513 |
| espnbet | 961 | 0.555 | -0.149 | 77 | 0.545 |
| hardrockbet | 468 | 0.541 | 0.194 | 35 | 0.629 |
| williamhill_us | 442 | 0.557 | 0.070 | 29 | 0.621 |
| ballybet | 312 | 0.449 | 0.923 | 21 | 0.619 |
| betrivers | 262 | 0.435 | 0.378 | 15 | 0.467 |
| betparx | 228 | 0.522 | 0.250 | 22 | 0.409 |
| fanatics | 170 | 0.512 | -0.012 | 11 | 0.455 |
## 2. The market's own skill vs the model

### 2a. Pick-time market no-vig P(over) (market.over_prob_novig, at the stored line) vs realized over at that line (n=35,237)

| b | n | mean_implied | realized_over | gap | over_ci_lo | over_ci_hi |
|---|---|---|---|---|---|---|
| <0.45 | 4685 | 0.409 | 0.407 | -0.002 | 0.393 | 0.421 |
| 0.45-0.48 | 5200 | 0.469 | 0.461 | -0.008 | 0.448 | 0.475 |
| 0.48-0.52 | 16330 | 0.501 | 0.482 | -0.019 | 0.474 | 0.490 |
| 0.52-0.55 | 5528 | 0.531 | 0.498 | -0.033 | 0.485 | 0.511 |
| >0.55 | 3494 | 0.581 | 0.556 | -0.025 | 0.539 | 0.572 |

### 2b. Closing no-vig P(over) at the SAME stored line (closing.lines[] match) vs realized over at that line (n=35,659)

| b | n | mean_implied | realized_over | gap | over_ci_lo | over_ci_hi |
|---|---|---|---|---|---|---|
| <0.45 | 4735 | 0.411 | 0.404 | -0.007 | 0.390 | 0.418 |
| 0.45-0.48 | 5185 | 0.469 | 0.449 | -0.020 | 0.435 | 0.462 |
| 0.48-0.52 | 17682 | 0.500 | 0.483 | -0.017 | 0.476 | 0.491 |
| 0.52-0.55 | 4820 | 0.531 | 0.518 | -0.014 | 0.504 | 0.532 |
| >0.55 | 3237 | 0.578 | 0.573 | -0.005 | 0.556 | 0.590 |

### 2c. Closing headline no-vig P(over) (closing.over_prob_novig at closing.line) vs realized over at the CLOSING line (n=36,147)

| b | n | mean_implied | realized_over | gap | over_ci_lo | over_ci_hi |
|---|---|---|---|---|---|---|
| <0.45 | 4457 | 0.414 | 0.398 | -0.016 | 0.384 | 0.413 |
| 0.45-0.48 | 5188 | 0.469 | 0.440 | -0.028 | 0.427 | 0.454 |
| 0.48-0.52 | 19738 | 0.499 | 0.484 | -0.016 | 0.477 | 0.491 |
| 0.52-0.55 | 3885 | 0.531 | 0.525 | -0.006 | 0.510 | 0.541 |
| >0.55 | 2879 | 0.580 | 0.587 | 0.007 | 0.569 | 0.605 |

### 2d. Model stated P(over) (over_probability/100) vs realized over at the stored line (n=39,451)

| b | n | mean_implied | realized_over | gap | over_ci_lo | over_ci_hi |
|---|---|---|---|---|---|---|
| <0.45 | 3978 | 0.424 | 0.480 | 0.056 | 0.465 | 0.496 |
| 0.45-0.48 | 13543 | 0.470 | 0.487 | 0.017 | 0.479 | 0.495 |
| 0.48-0.52 | 19816 | 0.494 | 0.472 | -0.023 | 0.465 | 0.479 |
| 0.52-0.55 | 1179 | 0.532 | 0.494 | -0.037 | 0.466 | 0.523 |
| >0.55 | 935 | 0.593 | 0.487 | -0.107 | 0.455 | 0.519 |

### 2e. Log loss / Brier, all graded rows (n=33,341 rows with all four forecasts, pushes dropped)

| forecast | n | log_loss | brier | mean_forecast | realized_over |
|---|---|---|---|---|---|
| (a) market pick-time no-vig | 33341 | 0.68976 | 0.24834 | 0.49655 | 0.47926 |
| (b) closing no-vig at same line | 33341 | 0.68831 | 0.24761 | 0.49513 | 0.47926 |
| (c) model over_probability/100 | 33341 | 0.69465 | 0.25073 | 0.48166 | 0.47926 |
| (d) constant 0.5 | 33341 | 0.69315 | 0.25000 | 0.50000 | 0.47926 |
| (c2) model shrunk 50% toward 0.5 | 33341 | 0.69321 | 0.25003 | 0.49083 | 0.47926 |
| (d2) constant = realized base rate (in-sample) | 33341 | 0.69229 | 0.24957 | 0.47926 | 0.47926 |

### 2f. Log loss / Brier, model PICK rows only (n=5,023 rows with all four forecasts, pushes dropped)

| forecast | n | log_loss | brier | mean_forecast | realized_over |
|---|---|---|---|---|---|
| (a) market pick-time no-vig | 5023 | 0.69144 | 0.24915 | 0.49624 | 0.50050 |
| (b) closing no-vig at same line | 5023 | 0.69084 | 0.24885 | 0.49504 | 0.50050 |
| (c) model over_probability/100 | 5023 | 0.70507 | 0.25580 | 0.44852 | 0.50050 |
| (d) constant 0.5 | 5023 | 0.69315 | 0.25000 | 0.50000 | 0.50050 |
| (c2) model shrunk 50% toward 0.5 | 5023 | 0.69592 | 0.25138 | 0.47426 | 0.50050 |
| (d2) constant = realized base rate (in-sample) | 5023 | 0.69315 | 0.25000 | 0.50050 | 0.50050 |

### 2g. Log loss / Brier, 2026-11-09-clamp1 rows only (n=21,365 rows with all four forecasts, pushes dropped)

| forecast | n | log_loss | brier | mean_forecast | realized_over |
|---|---|---|---|---|---|
| (a) market pick-time no-vig | 21365 | 0.68964 | 0.24828 | 0.49722 | 0.48996 |
| (b) closing no-vig at same line | 21365 | 0.68830 | 0.24761 | 0.49590 | 0.48996 |
| (c) model over_probability/100 | 21365 | 0.69519 | 0.25101 | 0.47320 | 0.48996 |
| (d) constant 0.5 | 21365 | 0.69315 | 0.25000 | 0.50000 | 0.48996 |
| (c2) model shrunk 50% toward 0.5 | 21365 | 0.69351 | 0.25018 | 0.48660 | 0.48996 |
| (d2) constant = realized base rate (in-sample) | 21365 | 0.69295 | 0.24990 | 0.48996 | 0.48996 |

### 2h. Log loss / Brier, nights >= 2026-11-01 (n=26,454 rows with all four forecasts, pushes dropped)

| forecast | n | log_loss | brier | mean_forecast | realized_over |
|---|---|---|---|---|---|
| (a) market pick-time no-vig | 26454 | 0.68991 | 0.24841 | 0.49694 | 0.48322 |
| (b) closing no-vig at same line | 26454 | 0.68851 | 0.24771 | 0.49566 | 0.48322 |
| (c) model over_probability/100 | 26454 | 0.69457 | 0.25070 | 0.47397 | 0.48322 |
| (d) constant 0.5 | 26454 | 0.69315 | 0.25000 | 0.50000 | 0.48322 |
| (c2) model shrunk 50% toward 0.5 | 26454 | 0.69321 | 0.25003 | 0.48699 | 0.48322 |
| (d2) constant = realized base rate (in-sample) | 26454 | 0.69258 | 0.24972 | 0.48322 | 0.48322 |

### 2i. Log loss by version

| version | n | ll_market | ll_closing_same_line | ll_model | ll_0.5 | realized_over |
|---|---|---|---|---|---|---|
| (none, Oct20-24) | 2345 | 0.68979 | 0.68713 | 0.69951 | 0.69315 | 0.44733 |
| 2026-10-21-guard2 | 599 | 0.68973 | 0.68853 | 0.69127 | 0.69315 | 0.56427 |
| 2026-10-25-calib1 | 4294 | 0.68874 | 0.68736 | 0.69294 | 0.69315 | 0.45459 |
| 2026-10-31-livemap1 | 4738 | 0.69125 | 0.68976 | 0.69182 | 0.69315 | 0.45842 |
| 2026-11-09-clamp1 | 21365 | 0.68964 | 0.68830 | 0.69519 | 0.69315 | 0.48996 |

### 2j. Does the model add information beyond the market? Logistic regression, all rows (n=33,341)

Coefficient on logit(model) with the market held fixed is the model's incremental information; a coefficient of 1.0 on a forecast means it is calibrated, 0 means no information.

| model | coef_market | se_market | coef_model | se_model | in_sample_logloss |
|---|---|---|---|---|---|
| logit(over) ~ market_pick_time | 0.8281 | 0.0568 |  |  | 0.6890 |
| logit(over) ~ model |  |  | -0.0696 | 0.0849 | 0.6923 |
| logit(over) ~ market_pick_time + model | 0.8319 | 0.0569 | -0.1250 | 0.0851 | 0.6890 |
| logit(over) ~ closing_same_line + model | 1.0121 | 0.0593 | -0.1339 | 0.0852 | 0.6878 |

### 2k. Same, nights >= 2026-11-01 (n=26,454)

Coefficient on logit(model) with the market held fixed is the model's incremental information; a coefficient of 1.0 on a forecast means it is calibrated, 0 means no information.

| model | coef_market | se_market | coef_model | se_model | in_sample_logloss |
|---|---|---|---|---|---|
| logit(over) ~ market_pick_time | 0.8247 | 0.0642 |  |  | 0.6894 |
| logit(over) ~ model |  |  | -0.2578 | 0.1254 | 0.6925 |
| logit(over) ~ market_pick_time + model | 0.8360 | 0.0644 | -0.3564 | 0.1259 | 0.6892 |
| logit(over) ~ closing_same_line + model | 1.0147 | 0.0671 | -0.3748 | 0.1260 | 0.6880 |

### 2l. Model minus market disagreement (p_model - market pick-time no-vig) vs realized over

| db | n | mean_market | mean_model | realized_over | picks |
|---|---|---|---|---|---|
| (-1.0, -0.1] | 1884 | 0.565 | 0.444 | 0.540 | 865 |
| (-0.1, -0.06] | 4507 | 0.539 | 0.462 | 0.514 | 1707 |
| (-0.06, -0.03] | 6754 | 0.517 | 0.474 | 0.502 | 1196 |
| (-0.03, -0.01] | 6011 | 0.504 | 0.484 | 0.481 | 319 |
| (-0.01, 0.01] | 5014 | 0.489 | 0.489 | 0.469 | 185 |
| (0.01, 0.03] | 3440 | 0.474 | 0.493 | 0.466 | 121 |
| (0.03, 0.06] | 2630 | 0.452 | 0.495 | 0.441 | 175 |
| (0.06, 0.1] | 1852 | 0.424 | 0.502 | 0.420 | 240 |
| (0.1, 1.0] | 1249 | 0.388 | 0.524 | 0.383 | 215 |

### 2m. Following the pick-time no-vig favorite side at the stored line, by |p-0.5|

| mkt_strength | n | hit_following_market |
|---|---|---|
| (-0.001, 0.01] | 6522 | 0.494 |
| (0.01, 0.02] | 8086 | 0.509 |
| (0.02, 0.04] | 8267 | 0.513 |
| (0.04, 0.07] | 4798 | 0.542 |
| (0.07, 0.5] | 4765 | 0.595 |
## 3. Stale-line edge: betting toward the consensus

### 3a. Pick-time consensus: market.line_mean minus stored betting_line (rows with reference: 39,447; |gap|<0.5 on 30,586)

| |gap|>= | n | share_of_rows | hit_toward_consensus | ci_lo | ci_hi | n_over_side | hit_over_side | n_under_side | hit_under_side |
|---|---|---|---|---|---|---|---|---|---|
| 0.500 | 8861 | 0.225 | 0.509 | 0.498 | 0.519 | 6514 | 0.499 | 2347 | 0.534 |
| 1.000 | 1427 | 0.036 | 0.507 | 0.481 | 0.533 | 1226 | 0.493 | 201 | 0.587 |
| 1.500 | 160 | 0.004 | 0.606 | 0.529 | 0.679 | 78.000 | 0.538 | 82.000 | 0.671 |
| 2.000 | 61.000 | 0.002 | 0.689 | 0.564 | 0.791 | 20.000 | 0.600 | 41.000 | 0.732 |

### 3b. Closing book line: closing.line minus stored betting_line (closing captured ~18 min before tip) (rows with reference: 36,199; |gap|<0.5 on 30,591)

| |gap|>= | n | share_of_rows | hit_toward_consensus | ci_lo | ci_hi | n_over_side | hit_over_side | n_under_side | hit_under_side |
|---|---|---|---|---|---|---|---|---|---|
| 0.500 | 5608 | 0.155 | 0.526 | 0.513 | 0.539 | 3218 | 0.503 | 2390 | 0.558 |
| 1.000 | 5554 | 0.153 | 0.526 | 0.513 | 0.540 | 3189 | 0.504 | 2365 | 0.557 |
| 1.500 | 232 | 0.006 | 0.586 | 0.522 | 0.648 | 103 | 0.553 | 129 | 0.612 |
| 2.000 | 231 | 0.006 | 0.584 | 0.520 | 0.646 | 103 | 0.553 | 128 | 0.609 |

### 3c. Closing consensus: closing.line_mean minus stored betting_line (rows with reference: 36,199; |gap|<0.5 on 30,332)

| |gap|>= | n | share_of_rows | hit_toward_consensus | ci_lo | ci_hi | n_over_side | hit_over_side | n_under_side | hit_under_side |
|---|---|---|---|---|---|---|---|---|---|
| 0.500 | 5867 | 0.162 | 0.527 | 0.514 | 0.540 | 3526 | 0.511 | 2341 | 0.552 |
| 1.000 | 1117 | 0.031 | 0.531 | 0.502 | 0.560 | 664 | 0.503 | 453 | 0.572 |
| 1.500 | 207 | 0.006 | 0.604 | 0.536 | 0.668 | 87.000 | 0.575 | 120 | 0.625 |
| 2.000 | 124 | 0.003 | 0.669 | 0.583 | 0.746 | 44.000 | 0.682 | 80.000 | 0.662 |

### 3d. Toward closing consensus (|gap|>=0.5) by prop type

| prop_type | n | hit_toward_closing_consensus |
|---|---|---|
| assists | 359 | 0.588 |
| pa | 891 | 0.490 |
| points | 970 | 0.548 |
| pr | 1193 | 0.513 |
| pra | 1143 | 0.506 |
| ra | 555 | 0.497 |
| rebounds | 520 | 0.569 |
| threes | 236 | 0.640 |

### 3e. Toward closing consensus (|gap|>=0.5) by stored book

| m_bookmaker_key | n | hit |
|---|---|---|
| fanduel | 3638 | 0.520 |
| draftkings | 1549 | 0.537 |
| betonlineag | 169 | 0.544 |
| espnbet | 125 | 0.512 |
| prizepicks | 93 | 0.570 |
| bovada | 71 | 0.577 |
| ballybet | 49 | 0.551 |
| betrivers | 44 | 0.545 |
| williamhill_us | 42 | 0.595 |
| underdog | 31 | 0.484 |

### 3f. Toward closing consensus (|gap|>=0.5) by line size

| line_bucket | n | hit |
|---|---|---|
| 0.5-2.5 | 443 | 0.628 |
| 3-5.5 | 610 | 0.556 |
| 6-10.5 | 1076 | 0.520 |
| 11-15.5 | 1242 | 0.535 |
| 16-20.5 | 926 | 0.500 |
| 21-30.5 | 1163 | 0.505 |
| 31+ | 407 | 0.496 |

### 3g. Realized over rate by relative gap (closing.line_mean - betting_line)/betting_line

| rb | n | realized_over | hit_toward_consensus |
|---|---|---|---|
| (-5.0, -0.15] | 509 | 0.338 | 0.662 |
| (-0.15, -0.08] | 632 | 0.462 | 0.538 |
| (-0.08, -0.04] | 1320 | 0.440 | 0.560 |
| (-0.04, -0.0001] | 6096 | 0.460 | 0.540 |
| (-0.0001, 0.0001] | 16255 | 0.476 |  |
| (0.0001, 0.04] | 7754 | 0.492 | 0.492 |
| (0.04, 0.08] | 2023 | 0.531 | 0.531 |
| (0.08, 0.15] | 932 | 0.554 | 0.554 |
| (0.15, 5.0] | 678 | 0.577 | 0.577 |

### 3h. Model UNDER/OVER picks split by where the closing consensus sat relative to the stored line

| cons_dir | n | pick_hit |
|---|---|---|
| consensus says OVER (line moved up) | 568 | 0.523 |
| consensus says UNDER (line moved down) | 496 | 0.548 |
| consensus within 0.5 | 4364 | 0.492 |

### 3i. Same, using pick-time consensus (market.line_mean)

| cons_dir | n | pick_hit |
|---|---|---|
| pick-time consensus <= -0.5 | 491 | 0.515 |
| pick-time consensus >= +0.5 | 1122 | 0.494 |
| within 0.5 | 4209 | 0.504 |


## 4. Line movement (rows with first_prediction)

Rows with first_prediction and graded: 24,477. Share where the stored line differs from the first line: 0.635; closing differs from first: 0.592; closing differs from stored: 0.223.

### 4a. Movement distributions (line points)

| index | first_to_stored | first_to_close | stored_to_close |
|---|---|---|---|
| count | 24477 | 22915 | 22915 |
| mean | 0.042 | 0.087 | 0.036 |
| std | 1.242 | 1.166 | 0.525 |
| min | -11.000 | -6.000 | -6.000 |
| 25% | -1.000 | -1.000 | 0.000 |
| 50% | 0.000 | 0.000 | 0.000 |
| 75% | 1.000 | 1.000 | 0.000 |
| max | 14.000 | 14.000 | 5.000 |

### 4b. Bet at the FIRST line; movement first -> closing (the CLV test)

Bet placed at `fp_betting_line`; movement = `mv_first_to_close`. Overall, betting WITH the move: 7779/13561 = **0.5736** (95% CI 0.565-0.582); against the move: 0.4264.

| mb | n | realized_over_at_bet_line | hit_betting_with_move |
|---|---|---|---|
| <=-2 | 1110 | 0.375 | 0.625 |
| -1..-1.5 | 5451 | 0.415 | 0.585 |
| -0.5 | 11 | 0.818 | 0.182 |
| 0 | 9353 | 0.478 |  |
| +0.5 | 7 | 0.143 | 0.143 |
| +1..+1.5 | 5149 | 0.532 | 0.532 |
| >=+2 | 1833 | 0.629 | 0.629 |

### 4c. Bet at the FIRST line; movement first -> stored (latest revision)

Bet placed at `fp_betting_line`; movement = `mv_first_to_stored`. Overall, betting WITH the move: 9029/15539 = **0.5811** (95% CI 0.573-0.589); against the move: 0.4189.

| mb | n | realized_over_at_bet_line | hit_betting_with_move |
|---|---|---|---|
| <=-2 | 1533 | 0.372 | 0.628 |
| -1..-1.5 | 6368 | 0.408 | 0.592 |
| -0.5 | 54 | 0.500 | 0.500 |
| 0 | 8937 | 0.480 |  |
| +0.5 | 40 | 0.300 | 0.300 |
| +1..+1.5 | 5506 | 0.539 | 0.539 |
| >=+2 | 2038 | 0.633 | 0.633 |

### 4d. Bet at the STORED line; movement stored -> closing

Bet placed at `betting_line`; movement = `mv_stored_to_close`. Overall, betting WITH the move: 2650/5105 = **0.5191** (95% CI 0.505-0.533); against the move: 0.4809.

| mb | n | realized_over_at_bet_line | hit_betting_with_move |
|---|---|---|---|
| <=-2 | 125 | 0.384 | 0.616 |
| -1..-1.5 | 1958 | 0.452 | 0.548 |
| -0.5 | 25 | 0.400 | 0.600 |
| 0 | 17810 | 0.482 |  |
| +0.5 | 28 | 0.393 | 0.393 |
| +1..+1.5 | 2868 | 0.495 | 0.495 |
| >=+2 | 101 | 0.545 | 0.545 |


### 4e. ALL graded rows with closing: bet at the stored line; movement stored -> closing

Bet placed at `betting_line`; movement = `mv_stored_to_close`. Overall, betting WITH the move: 2951/5608 = **0.5262** (95% CI 0.513-0.539); against the move: 0.4738.

| mb | n | realized_over_at_bet_line | hit_betting_with_move |
|---|---|---|---|
| <=-2 | 129 | 0.388 | 0.612 |
| -1..-1.5 | 2236 | 0.446 | 0.554 |
| -0.5 | 25 | 0.400 | 0.600 |
| 0 | 30591 | 0.481 |  |
| +0.5 | 29 | 0.414 | 0.414 |
| +1..+1.5 | 3086 | 0.502 | 0.502 |
| >=+2 | 103 | 0.553 | 0.553 |

### 4f. First-prediction picks: what happened to them at revision

| changed | n | first_pick_hit_at_first_line | final_pick_hit | mean_line_move_first_to_close |
|---|---|---|---|---|
| pick dropped at revision | 862 | 0.561 |  | -0.517 |
| pick flipped | 35 | 0.486 | 0.543 | 0.065 |
| pick kept | 3322 | 0.495 | 0.495 | 0.013 |

### 4g. First-prediction picks, hit at the first line, by whether the closing line moved with or against the pick

| mkt_vs_pick | n | first_pick_hit_at_first_line |
|---|---|---|
| market moved AGAINST pick | 1035 | 0.445 |
| market moved WITH pick | 1507 | 0.571 |
| no move | 1417 | 0.487 |

### 4h. FINAL picks, hit at the stored line, by whether the closing line moved with or against the pick (stored -> closing)

| mkt_vs_pick | n | pick_hit |
|---|---|---|
| market moved AGAINST pick | 524 | 0.548 |
| market moved WITH pick | 528 | 0.538 |
| no move | 4376 | 0.490 |


## 5. Pinnacle

market.pinnacle_line present on 5,950 of 39,451 graded rows (0.151); closing.pinnacle_line on 12,929 (0.328); either on 13,388.

### 5a. Pinnacle presence by prop type

| prop_type | rows | pinny_pick_time | pinny_closing |
|---|---|---|---|
| assists | 4542 | 0.146 | 0.401 |
| pa | 4454 | 0.000 | 0.000 |
| points | 5471 | 0.459 | 0.730 |
| pr | 5130 | 0.000 | 0.000 |
| pra | 5355 | 0.242 | 0.300 |
| ra | 4518 | 0.000 | 0.000 |
| rebounds | 5310 | 0.187 | 0.554 |
| threes | 4671 | 0.105 | 0.549 |

### 5b. Pinnacle presence by week

| week | rows | pinny_pick_time | pinny_closing |
|---|---|---|---|
| 10-19 | 4273 | 0.190 | 0.309 |
| 10-26 | 4612 | 0.178 | 0.367 |
| 11-02 | 4953 | 0.186 | 0.362 |
| 11-09 | 5539 | 0.167 | 0.316 |
| 11-16 | 5161 | 0.127 | 0.302 |
| 11-23 | 5363 | 0.132 | 0.323 |
| 11-30 | 4134 | 0.117 | 0.335 |
| 12-07 | 3789 | 0.117 | 0.333 |
| 12-14 | 1627 | 0.111 | 0.269 |

### 5c. Toward pick-time Pinnacle: market.pinnacle_line minus stored betting_line (rows with reference: 5,950; |gap|<0.5 on 2,471)

| |gap|>= | n | share_of_rows | hit_toward_consensus | ci_lo | ci_hi | n_over_side | hit_over_side | n_under_side | hit_under_side |
|---|---|---|---|---|---|---|---|---|---|
| 0.500 | 3479 | 0.585 | 0.515 | 0.498 | 0.532 | 2170 | 0.498 | 1309 | 0.544 |
| 1.000 | 3474 | 0.584 | 0.516 | 0.499 | 0.532 | 2167 | 0.498 | 1307 | 0.545 |
| 1.500 | 334 | 0.056 | 0.497 | 0.444 | 0.550 | 200 | 0.475 | 134 | 0.530 |
| 2.000 | 334 | 0.056 | 0.497 | 0.444 | 0.550 | 200 | 0.475 | 134 | 0.530 |

### 5d. Toward closing Pinnacle: closing.pinnacle_line minus stored betting_line (rows with reference: 12,929; |gap|<0.5 on 9,862)

| |gap|>= | n | share_of_rows | hit_toward_consensus | ci_lo | ci_hi | n_over_side | hit_over_side | n_under_side | hit_under_side |
|---|---|---|---|---|---|---|---|---|---|
| 0.500 | 3067 | 0.237 | 0.520 | 0.503 | 0.538 | 1979 | 0.507 | 1088 | 0.545 |
| 1.000 | 3061 | 0.237 | 0.521 | 0.503 | 0.539 | 1976 | 0.507 | 1085 | 0.547 |
| 1.500 | 244 | 0.019 | 0.496 | 0.434 | 0.558 | 153 | 0.490 | 91.000 | 0.505 |
| 2.000 | 244 | 0.019 | 0.496 | 0.434 | 0.558 | 153 | 0.490 | 91.000 | 0.505 |

### 5e. Toward closing Pinnacle (|gap|>=0.5) by prop type

| prop_type | n | hit_toward_pinnacle |
|---|---|---|
| assists | 265 | 0.528 |
| points | 1466 | 0.514 |
| pra | 781 | 0.504 |
| rebounds | 430 | 0.556 |
| threes | 125 | 0.552 |

### 5f. Toward closing Pinnacle (|gap|>=0.5) by stored book

| m_bookmaker_key | n | hit_toward_pinnacle |
|---|---|---|
| fanduel | 2019 | 0.527 |
| draftkings | 922 | 0.503 |
| bovada | 27 | 0.593 |
| betonlineag | 23 | 0.565 |
| betrivers | 16 | 0.688 |
| prizepicks | 14 | 0.571 |
| ballybet | 12 | 0.500 |
| williamhill_us | 11 | 0.455 |

### 5g. Pinnacle and consensus together

Rows where both closing Pinnacle and closing consensus sit >=0.5 from the stored line: 1,224; they point the same way on 1,206; hit toward that shared direction: 0.5323.

### 5h. Model picks (all UNDER since Nov 1) split by where closing Pinnacle sat

| dir | n | pick_hit |
|---|---|---|
| Pinnacle <= -0.5 below stored line | 287 | 0.557 |
| Pinnacle >= +0.5 above stored line | 370 | 0.451 |
| Pinnacle within 0.5 | 1555 | 0.498 |
## 6. Model residual

### 6a. edge_residual (= predicted - line) by version vs realized (actual - line)

| version | n | resid_mean | resid_sd | resid_share_neg | resid_share_pos | realized_mean_actual_minus_line | realized_median | realized_over_rate | stated_p_over_mean | bias_resid_minus_realized |
|---|---|---|---|---|---|---|---|---|---|---|
| (none, Oct20-24) | 2996 | 0.365 | 0.983 | 0.310 | 0.687 | -0.296 | -0.500 | 0.454 | 0.524 | 0.661 |
| 2026-10-21-guard2 | 690 | 0.333 | 0.965 | 0.328 | 0.672 | 0.916 | 0.500 | 0.558 | 0.519 | -0.583 |
| 2026-10-25-calib1 | 5003 | 0.286 | 0.971 | 0.334 | 0.663 | -0.273 | -0.500 | 0.460 | 0.503 | 0.559 |
| 2026-10-31-livemap1 | 5645 | 0.338 | 0.903 | 0.315 | 0.681 | -0.139 | -0.500 | 0.456 | 0.476 | 0.477 |
| 2026-11-09-clamp1 | 25124 | 0.232 | 0.931 | 0.359 | 0.637 | 0.264 | -0.500 | 0.489 | 0.474 | -0.031 |

### 6b. Same by prop type

| prop_type | n | resid_mean | resid_sd | share_neg | realized_mean | realized_over | stated_p_over | bias |
|---|---|---|---|---|---|---|---|---|
| assists | 4543 | 0.161 | 0.521 | 0.363 | 0.136 | 0.483 | 0.484 | 0.025 |
| pa | 4454 | 0.355 | 1.196 | 0.331 | 0.041 | 0.475 | 0.481 | 0.315 |
| points | 5471 | 0.365 | 0.968 | 0.302 | 0.181 | 0.476 | 0.483 | 0.184 |
| pr | 5130 | 0.369 | 1.207 | 0.335 | 0.114 | 0.479 | 0.481 | 0.255 |
| pra | 5355 | 0.347 | 1.325 | 0.352 | 0.034 | 0.475 | 0.480 | 0.313 |
| ra | 4523 | 0.207 | 0.681 | 0.346 | 0.132 | 0.493 | 0.481 | 0.076 |
| rebounds | 5311 | 0.165 | 0.542 | 0.362 | 0.107 | 0.481 | 0.482 | 0.058 |
| threes | 4671 | 0.134 | 0.482 | 0.373 | 0.107 | 0.469 | 0.488 | 0.027 |

### 6c. Realized over rate by residual bucket (all graded rows)

| rb | n | stated_p_over | realized_over | realized_mean_diff | picks |
|---|---|---|---|---|---|
| (-99.0, -2.0] | 776 | 0.393 | 0.459 | -0.185 | 661 |
| (-2.0, -1.0] | 2214 | 0.436 | 0.465 | -0.125 | 1649 |
| (-1.0, -0.5] | 3361 | 0.457 | 0.476 | 0.133 | 1840 |
| (-0.5, -0.2] | 3905 | 0.469 | 0.485 | 0.151 | 1051 |
| (-0.2, 0.0] | 3514 | 0.476 | 0.489 | 0.226 | 0 |
| (0.0, 0.2] | 4141 | 0.482 | 0.483 | 0.122 | 0 |
| (0.2, 0.5] | 6171 | 0.487 | 0.472 | 0.030 | 0 |
| (0.5, 1.0] | 9038 | 0.496 | 0.486 | 0.151 | 86 |
| (1.0, 2.0] | 5183 | 0.506 | 0.471 | 0.184 | 406 |
| (2.0, 99.0] | 1155 | 0.530 | 0.487 | -0.179 | 129 |

### 6d. Realized over rate by RELATIVE residual bucket (residual / line); 15% is the cap

| relb | n | stated_p_over | realized_over | picks |
|---|---|---|---|---|
| (-9.0, -0.15] | 1842 | 0.468 | 0.452 | 543 |
| (-0.15, -0.1] | 1761 | 0.442 | 0.472 | 957 |
| (-0.1, -0.05] | 3358 | 0.447 | 0.466 | 1771 |
| (-0.05, -0.02] | 3672 | 0.459 | 0.496 | 1592 |
| (-0.02, 0.0] | 3137 | 0.473 | 0.492 | 338 |
| (0.0, 0.02] | 3436 | 0.481 | 0.482 | 0 |
| (0.02, 0.05] | 4738 | 0.487 | 0.476 | 17 |
| (0.05, 0.1] | 6762 | 0.495 | 0.472 | 175 |
| (0.1, 0.15] | 4275 | 0.503 | 0.472 | 202 |
| (0.15, 9.0] | 6477 | 0.504 | 0.492 | 227 |

### 6e. Same as 6c, clamp1 only (Nov 10 onward)

| rb | n | stated_p_over | realized_over | picks |
|---|---|---|---|---|
| (-99.0, -2.0] | 528 | 0.385 | 0.462 | 528 |
| (-2.0, -1.0] | 1404 | 0.427 | 0.509 | 1318 |
| (-1.0, -0.5] | 2249 | 0.450 | 0.494 | 1762 |
| (-0.5, -0.2] | 2618 | 0.463 | 0.501 | 1051 |
| (-0.2, 0.0] | 2319 | 0.470 | 0.495 | 0 |
| (0.0, 0.2] | 2648 | 0.475 | 0.497 | 0 |
| (0.2, 0.5] | 3870 | 0.481 | 0.487 | 0 |
| (0.5, 1.0] | 5694 | 0.489 | 0.488 | 0 |
| (1.0, 2.0] | 3191 | 0.493 | 0.463 | 0 |
| (2.0, 99.0] | 603 | 0.507 | 0.488 | 0 |

- all: corr(edge_residual, actual-line) = 0.0016; OLS slope of (actual-line) on residual = 0.009 (1.0 would mean the residual is unbiased in magnitude); n=39,458
- clamp1: corr(edge_residual, actual-line) = -0.0141; OLS slope of (actual-line) on residual = -0.081 (1.0 would mean the residual is unbiased in magnitude); n=25,124
- since Nov 1: corr(edge_residual, actual-line) = -0.0134; OLS slope of (actual-line) on residual = -0.077 (1.0 would mean the residual is unbiased in magnitude); n=31,149

### 6f. Point-forecast accuracy: the model's number vs the line itself

| slice | n | MAE_predicted_value | MAE_model_value | MAE_line | MAE_closing_line_mean | RMSE_predicted | RMSE_line |
|---|---|---|---|---|---|---|---|
| all | 39458 | 3.821 | 3.931 | 3.742 | 3.751 | 5.443 | 5.355 |
| clamp1 | 25124 | 3.827 | 3.900 | 3.737 | 3.744 | 5.456 | 5.361 |

### 6g. UNDER picks since Nov 1: stated P(under) band vs realized under rate

| pb | n | stated_under | realized_under |
|---|---|---|---|
| (0.0, 38.01] | 390 | 0.623 | 0.531 |
| (38.01, 40.0] | 259 | 0.608 | 0.502 |
| (40.0, 42.0] | 577 | 0.588 | 0.494 |
| (42.0, 44.0] | 1205 | 0.568 | 0.514 |
| (44.0, 46.0] | 2594 | 0.548 | 0.487 |


## 7. Best price / line shopping at closing

Rows with closing consensus odds and best prices: 36,147. best_over line == closing.line on 1.000; best_under line == closing.line on 1.000.

### 7a. Vig (implied over + implied under - 1), same-line rows only (n=36,147)

| index | consensus_closing | best_price_closing | stored_book_pick_time |
|---|---|---|---|
| count | 36147 | 36147 | 35237 |
| mean | 0.0684 | 0.0373 | 0.0679 |
| std | 0.0021 | 0.0175 | 0.0031 |
| min | 0.0128 | -0.1179 | 0.0178 |
| 25% | 0.0673 | 0.0265 | 0.0664 |
| 50% | 0.0685 | 0.0384 | 0.0683 |
| 75% | 0.0696 | 0.0494 | 0.0697 |
| max | 0.0900 | 0.0900 | 0.1090 |

### 7b. Expected units per 100 flat 1-unit bets at a given hit rate: consensus closing odds vs best available closing odds (same line)

| hit_rate | units_per_100_consensus_under | units_per_100_best_under | units_per_100_consensus_over | units_per_100_best_over | line_shopping_gain_under | line_shopping_gain_over |
|---|---|---|---|---|---|---|
| 0.50 | -6.75 | -3.97 | -4.49 | -1.41 | 2.78 | 3.08 |
| 0.50 | -7.03 | -4.26 | -4.78 | -1.71 | 2.77 | 3.07 |
| 0.52 | -2.27 | 0.64 | 0.09 | 3.32 | 2.91 | 3.23 |
| 0.55 | 2.57 | 5.63 | 5.06 | 8.45 | 3.06 | 3.39 |

Break-even hit rate at the mean consensus under price (-95): 0.5402; at the mean best under price (-61): 0.5250. Pick-time stored-book under price mean -88 -> break-even 0.5377.

### 7c. Realized units on the UNDER picks since Nov 1 (flat 1u), by which price you got

| price_source | n_picks | units | units_per_100 |
|---|---|---|---|
| stored book under odds at pick time | 4598 | -357.35 | -7.77 |
| closing consensus under odds (same line rows) | 3821 | -415.42 | -10.87 |
| closing best under odds (same line rows) | 3821 | -316.82 | -8.29 |
| flat -110 (reference) | 5025 | -242.73 | -4.83 |

### 7d. Books most often holding the best closing under price (same-line rows)

| c_best_under_book | best_under_count | share |
|---|---|---|
| fanduel | 6501 | 0.180 |
| draftkings | 5843 | 0.162 |
| betmgm | 5109 | 0.141 |
| bovada | 4751 | 0.131 |
| betparx | 3568 | 0.099 |
| espnbet | 3073 | 0.085 |
| hardrockbet | 2624 | 0.073 |
| betonlineag | 1543 | 0.043 |


## 8. Independence / effective sample size

All graded rows: 39,458 rows over 5,534 player-games on 55 nights (mean 7.13 rows per player-game; props per player-game are up to 8 and four of them are sums of the others: pra = pts+reb+ast, pr, ra, pa).

### 8a. Per night (first/last 8 nights shown; full table in script output)

| night | rows | player_games | picks | rows_per_player_game |
|---|---|---|---|---|
| 2026-10-20 | 225 | 35 | 54 | 6.429 |
| 2026-10-21 | 654 | 90 | 160 | 7.267 |
| 2026-10-22 | 738 | 98 | 227 | 7.531 |
| 2026-10-23 | 762 | 107 | 199 | 7.121 |
| 2026-10-24 | 847 | 116 | 157 | 7.302 |
| 2026-10-25 | 1048 | 152 | 0 | 6.895 |
| 2026-10-26 | 479 | 68 | 0 | 7.044 |
| 2026-10-27 | 568 | 78 | 0 | 7.282 |
| 2026-12-08 | 440 | 62 | 67 | 7.097 |
| 2026-12-09 | 245 | 31 | 69 | 7.903 |
| 2026-12-11 | 1395 | 191 | 273 | 7.304 |
| 2026-12-12 | 225 | 31 | 38 | 7.258 |
| 2026-12-13 | 1176 | 161 | 276 | 7.304 |
| 2026-12-14 | 209 | 32 | 27 | 6.531 |
| 2026-12-15 | 1189 | 162 | 185 | 7.340 |
| 2026-12-16 | 229 | 31 | 60 | 7.387 |

Picks since Nov 1: 5,025 picks on 1,238 player-games across 43 nights; mean 4.06 picks per player-game; distribution of picks per player-game: {1: 223, 2: 184, 3: 141, 4: 191, 5: 116, 6: 118, 7: 161, 8: 104}.

Intra-cluster correlation of pick outcomes within a player-game (ANOVA estimator): ICC = **0.487**; design effect = 2.49; effective sample size = **2,020** picks (vs 5,025 nominal). Standard error of the hit rate: naive 0.0071, cluster-adjusted 0.0111; 95% CI for 49.85%: naive 0.485-0.512, cluster-adjusted 0.477-0.520.

Collapsing to one observation per player-game (mean hit within the cluster): mean = 0.5101 over 1,238 player-games; clusters fully won 418, fully lost 375, mixed 445.

Night-level: 43 nights, mean nightly hit rate 0.4986, sd 0.1287; nights >50%: 20, <50%: 23. Binomial sd expected if independent at nightly n: 0.0603.

### 8b. Most common prop combinations picked on one player-game (since Nov 1)

| prop_type | player_games |
|---|---|
| pa+points+pr+pra | 124 |
| assists+pa+points+pr+pra+ra+rebounds | 120 |
| assists+pa+points+pr+pra+ra+rebounds+threes | 104 |
| pra | 97 |
| pr+pra | 72 |
| pa+points+pr+pra+ra+rebounds | 56 |
| pa+pr+pra | 46 |
| pa+points+pr+pra+ra | 44 |
| pr | 24 |
| points | 22 |
| rebounds | 22 |
| pa+pra | 21 |


## 9. actual_value == 0 (DNP / scratch / zero stat)

Graded rows with actual_value == 0: 2,087 of 39,458 (0.0529). Under rate on them: 1.000; under rate on the rest: 0.4943; all rows: 0.5210.

### 9a. Zero rows by prop type

| prop_type | rows | zero_rows | zero_share | under_rate_all | under_rate_ex_zero |
|---|---|---|---|---|---|
| assists | 4543 | 469 | 0.103 | 0.517 | 0.461 |
| pa | 4454 | 25 | 0.006 | 0.525 | 0.522 |
| points | 5471 | 168 | 0.031 | 0.524 | 0.509 |
| pr | 5130 | 23 | 0.004 | 0.521 | 0.519 |
| pra | 5355 | 12 | 0.002 | 0.525 | 0.524 |
| ra | 4523 | 36 | 0.008 | 0.507 | 0.503 |
| rebounds | 5311 | 186 | 0.035 | 0.519 | 0.501 |
| threes | 4671 | 1168 | 0.250 | 0.531 | 0.374 |

Player-games where EVERY graded prop is 0 (treated as DNP/scratch): 27 player-games, 106 rows (0.0027 of rows). Under rate excluding those rows: 0.5197.

UNDER picks since Nov 1: 73 of 5,025 picks (0.0145) landed on actual_value == 0 (automatic wins); 6 on DNP player-games. Pick hit rate excluding actual==0 rows: **0.4911** (n=4,952); excluding DNP player-games: 0.4979.

### 9b. Zero / DNP share by week

| week | rows | zero_share | dnp_share |
|---|---|---|---|
| 10-19 | 4274 | 0.047 | 0.001 |
| 10-26 | 4613 | 0.055 | 0.003 |
| 11-02 | 4954 | 0.057 | 0.003 |
| 11-09 | 5540 | 0.056 | 0.005 |
| 11-16 | 5162 | 0.051 | 0.005 |
| 11-23 | 5365 | 0.051 | 0.001 |
| 11-30 | 4134 | 0.051 | 0.001 |
| 12-07 | 3789 | 0.053 | 0.001 |
| 12-14 | 1627 | 0.060 | 0.005 |

Non-zero rows with actual < 25% of the line (early exit / blowout proxy): 711 (0.0180).
## 10. Actionable checks: prices, ROI by strategy, stability, adverse selection

### 10a. What the sides actually cost (implied probability incl. vig = break-even hit rate)

| price | n | mean_implied_prob (=break-even hit rate) | equiv_american | median_american |
|---|---|---|---|---|
| pick-time stored book, under | 35237 | 0.5377 | -116.2926 | -114 |
| pick-time stored book, over | 35237 | 0.5302 | -112.8568 | -115 |
| closing consensus, under | 36147 | 0.5402 | -117.4898 | -116 |
| closing consensus, over | 36147 | 0.5282 | -111.9488 | -113 |
| closing best, under | 36147 | 0.5250 | -110.5344 | -110 |
| closing best, over | 36199 | 0.5123 | -105.0517 | -105 |

Pick-time no-vig P(over) mean 0.4965 (so no-vig P(under) 0.5035); closing same-line no-vig P(over) mean 0.4950. Realized over rate on those rows 0.4787.

### 10b. ROI at the STORED book's own pick-time odds (flat 1u), by strategy. Everything here was knowable at pick time.

| strategy | n_bets | hit_rate | break_even_at_price | units | roi_pct |
|---|---|---|---|---|---|
| model picks (recommendation), all | 5291 | 0.5027 | 0.5390 | -353.6737 | -6.6844 |
| model picks since Nov 1 | 4598 | 0.4972 | 0.5392 | -357.3469 | -7.7718 |
| UNDER on every row | 35237 | 0.5213 | 0.5377 | -1007.1781 | -2.8583 |
| OVER on every row | 35237 | 0.4787 | 0.5302 | -3373.7100 | -9.5743 |
| market no-vig favorite side (stored book) | 34292 | 0.5252 | 0.5714 | -2770.4169 | -8.0789 |
| market no-vig favorite, |p-0.5|>=0.05 | 8193 | 0.5766 | 0.6263 | -651.5633 | -7.9527 |
| toward pick-time consensus, |gap|>=0.5 | 8757 | 0.5082 | 0.5668 | -909.1520 | -10.3820 |
| toward pick-time consensus, |gap|>=1.0 | 1414 | 0.5064 | 0.5556 | -124.8099 | -8.8267 |
| toward pick-time consensus, |rel gap|>=8% | 3369 | 0.5500 | 0.6076 | -320.2899 | -9.5070 |
| toward pick-time consensus, |rel gap|>=15% | 1274 | 0.5754 | 0.6397 | -128.5769 | -10.0924 |
| toward pick-time consensus, UNDER side only, gap<=-0.5 | 2321 | 0.5334 | 0.5806 | -189.8641 | -8.1803 |
| toward pick-time consensus, OVER side only, gap>=0.5 | 6436 | 0.4991 | 0.5619 | -719.2879 | -11.1760 |
| toward pick-time Pinnacle, |gap|>=0.5 | 3471 | 0.5154 | 0.5637 | -292.0611 | -8.4143 |
| toward pick-time Pinnacle, UNDER side only | 1307 | 0.5448 | 0.5673 | -49.5768 | -3.7932 |
| model UNDER picks, Pinnacle(pick-time) agrees (<=-0.5) | 347 | 0.5101 | 0.5585 | -28.9133 | -8.3324 |
| model UNDER picks, Pinnacle(pick-time) disagrees (>=+0.5) | 409 | 0.4719 | 0.5151 | -35.9321 | -8.7854 |
| model UNDER picks where market no-vig also <0.5 | 2390 | 0.5272 | 0.5629 | -148.6851 | -6.2211 |
| model UNDER picks where market no-vig >=0.5 (market disagrees) | 2380 | 0.4798 | 0.5151 | -162.9148 | -6.8452 |

### 10c. PICK-TIME relative gap (market.line_mean - betting_line)/betting_line: hit toward consensus vs the stored book's price

| rb | n | realized_over | hit_toward_consensus | break_even_at_stored_price | roi_pct | mkt_novig_over |
|---|---|---|---|---|---|---|
| (-9.0, -0.15] | 465 | 0.372 | 0.628 | 0.666 | -5.534 | 0.376 |
| (-0.15, -0.08] | 557 | 0.443 | 0.557 | 0.614 | -9.363 | 0.425 |
| (-0.08, -0.04] | 1188 | 0.461 | 0.539 | 0.579 | -6.840 | 0.458 |
| (-0.04, -0.0001] | 4147 | 0.476 | 0.524 | 0.558 | -6.158 | 0.477 |
| (-0.0001, 0.0001] | 15042 | 0.473 |  |  |  | 0.490 |
| (0.0001, 0.04] | 8146 | 0.478 | 0.478 | 0.542 | -11.699 | 0.507 |
| (0.04, 0.08] | 3369 | 0.499 | 0.499 | 0.560 | -10.915 | 0.524 |
| (0.08, 0.15] | 1518 | 0.528 | 0.528 | 0.579 | -8.826 | 0.543 |
| (0.15, 9.0] | 805 | 0.545 | 0.545 | 0.625 | -12.708 | 0.586 |

### 10d. CLOSING relative gap: is the stale line still priced at close, and has its price already adjusted? (edge_vs_fair > ~0.035 needed to beat the vig)

| rb | n | realized_over | hit_toward_consensus | closing_novig_for_that_side_at_stale_line | books_still_pricing_stale_line | edge_vs_fair |
|---|---|---|---|---|---|---|
| (-9.0, -0.15] | 451 | 0.341 | 0.659 | 0.629 | 3.639 | 0.029 |
| (-0.15, -0.08] | 544 | 0.461 | 0.539 | 0.581 | 4.382 | -0.043 |
| (-0.08, -0.04] | 1231 | 0.438 | 0.562 | 0.550 | 4.741 | 0.012 |
| (-0.04, -0.0001] | 6065 | 0.460 | 0.540 | 0.522 | 6.762 | 0.017 |
| (-0.0001, 0.0001] | 16209 | 0.476 |  |  | 7.538 |  |
| (0.0001, 0.04] | 7724 | 0.492 | 0.492 | 0.513 | 6.262 | -0.020 |
| (0.04, 0.08] | 1960 | 0.535 | 0.535 | 0.537 | 4.194 | -0.002 |
| (0.08, 0.15] | 864 | 0.557 | 0.557 | 0.557 | 4.006 | -0.001 |
| (0.15, 9.0] | 611 | 0.573 | 0.573 | 0.599 | 3.962 | -0.026 |

### 10e. Stability: first half vs second half of the season to date

| signal | period | n | hit | ci_lo | ci_hi |
|---|---|---|---|---|---|
| model picks | Oct 20-Nov 15 | 1940 | 0.507 | 0.485 | 0.529 |
| model picks | Nov 16-Dec 16 | 3882 | 0.501 | 0.485 | 0.517 |
| toward pick-time consensus |gap|>=0.5 | Oct 20-Nov 15 | 4454 | 0.504 | 0.489 | 0.518 |
| toward pick-time consensus |gap|>=0.5 | Nov 16-Dec 16 | 4303 | 0.513 | 0.498 | 0.528 |
| toward pick-time consensus |rel gap|>=8% | Oct 20-Nov 15 | 1730 | 0.543 | 0.519 | 0.566 |
| toward pick-time consensus |rel gap|>=8% | Nov 16-Dec 16 | 1639 | 0.558 | 0.534 | 0.582 |
| toward pick-time consensus |rel gap|>=15% | Oct 20-Nov 15 | 667 | 0.580 | 0.542 | 0.617 |
| toward pick-time consensus |rel gap|>=15% | Nov 16-Dec 16 | 607 | 0.570 | 0.530 | 0.609 |
| toward pick-time Pinnacle |gap|>=0.5 | Oct 20-Nov 15 | 1846 | 0.505 | 0.482 | 0.528 |
| toward pick-time Pinnacle |gap|>=0.5 | Nov 16-Dec 16 | 1625 | 0.527 | 0.503 | 0.552 |
| toward closing consensus |rel gap|>=8% | Oct 20-Nov 15 | 1289 | 0.575 | 0.548 | 0.602 |
| toward closing consensus |rel gap|>=8% | Nov 16-Dec 16 | 1193 | 0.578 | 0.549 | 0.605 |
| toward closing consensus |rel gap|>=15% | Oct 20-Nov 15 | 543 | 0.591 | 0.549 | 0.632 |
| toward closing consensus |rel gap|>=15% | Nov 16-Dec 16 | 521 | 0.626 | 0.583 | 0.666 |
| bet at FIRST line with first->close move (CLV, not actionable) | Oct 20-Nov 15 | 6680 | 0.579 | 0.567 | 0.591 |
| bet at FIRST line with first->close move (CLV, not actionable) | Nov 16-Dec 16 | 6881 | 0.568 | 0.557 | 0.580 |
| market no-vig favorite side (stored book) | Oct 20-Nov 15 | 16906 | 0.523 | 0.515 | 0.530 |
| market no-vig favorite side (stored book) | Nov 16-Dec 16 | 17386 | 0.527 | 0.520 | 0.535 |

### 10f. Does the model's number follow the line? (revised rows, n=24,477)

OLS slope of (predicted_value change) on (line change between first and stored): computed as NaN in this pass because `fp_predicted_value` is null on 14,988 revised rows; the corrected figure on rows with both values (12a) is **0.825** (corr 0.910; 1.0 = the prediction moves one-for-one with the line; 0 = independent of it). Mean |line change| = 0.850 over all revised rows.

Regression predicted_value ~ betting_line + model_value (n=39,355): intercept 0.342, coef_line **0.886**, coef_model_value **0.106**, R^2 0.9894. corr(predicted_value, line) = 0.9944; corr(model_value, line) = 0.9753.

pre_anchor_value present on 39,451 rows; mean(pre_anchor_value - line) = -0.076; mean(predicted_value - line) on the same rows = +0.268; corr(pre_anchor_value - line, actual - line) = 0.0048; corr(model_value - line, actual - line) all rows = 0.0298; anchor_weight non-null 0.

### 10g. Per-prop XGBoost model_value vs line (relative) vs realized over rate

| mvb | n | realized_over | mean_diff |
|---|---|---|---|
| (-9.0, -0.3] | 1242 | 0.404 | -0.301 |
| (-0.3, -0.15] | 3671 | 0.461 | 0.093 |
| (-0.15, -0.05] | 7008 | 0.456 | -0.093 |
| (-0.05, 0.05] | 9961 | 0.469 | -0.001 |
| (0.05, 0.15] | 8004 | 0.481 | 0.073 |
| (0.15, 0.3] | 5509 | 0.503 | 0.408 |
| (0.3, 9.0] | 4056 | 0.545 | 0.513 |

### 10h. Naive signal: (season/overall average - line)/line vs realized over rate (n=39,451)

| b | n | realized_over | mean_diff | model_p_over |
|---|---|---|---|---|
| (-9.0, -0.3] | 2490 | 0.426 | -0.155 | 0.479 |
| (-0.3, -0.15] | 4567 | 0.470 | 0.153 | 0.478 |
| (-0.15, -0.05] | 5837 | 0.476 | 0.069 | 0.475 |
| (-0.05, 0.05] | 8522 | 0.469 | 0.043 | 0.475 |
| (0.05, 0.15] | 7082 | 0.476 | -0.008 | 0.483 |
| (0.15, 0.3] | 5716 | 0.488 | 0.199 | 0.491 |
| (0.3, 9.0] | 5237 | 0.525 | 0.393 | 0.497 |

### 10h. Naive signal: (last-5 average - line)/line vs realized over rate (n=39,451)

| b | n | realized_over | mean_diff | model_p_over |
|---|---|---|---|---|
| (-9.0, -0.3] | 3736 | 0.440 | 0.050 | 0.487 |
| (-0.3, -0.15] | 5359 | 0.472 | 0.126 | 0.483 |
| (-0.15, -0.05] | 6394 | 0.482 | 0.191 | 0.480 |
| (-0.05, 0.05] | 7137 | 0.474 | -0.038 | 0.477 |
| (0.05, 0.15] | 5998 | 0.473 | -0.025 | 0.477 |
| (0.15, 0.3] | 5453 | 0.476 | 0.083 | 0.482 |
| (0.3, 9.0] | 5374 | 0.527 | 0.391 | 0.494 |

### 10i. Adverse selection at revision: first-prediction picks by line move (first->stored) and what the model did

| mv_dir | status | n | first_pick_hit_at_first_line | final_pick_hit_at_stored_line |
|---|---|---|---|---|
| line moved AGAINST first pick | dropped | 103 | 0.408 |  |
| line moved AGAINST first pick | flipped | 10 | 0.400 | 0.500 |
| line moved AGAINST first pick | kept | 976 | 0.431 | 0.518 |
| line moved WITH first pick | dropped | 616 | 0.610 |  |
| line moved WITH first pick | flipped | 14 | 0.643 | 0.500 |
| line moved WITH first pick | kept | 1113 | 0.563 | 0.489 |
| line unchanged | dropped | 143 | 0.462 |  |
| line unchanged | flipped | 11 | 0.364 | 0.636 |
| line unchanged | kept | 1233 | 0.483 | 0.483 |

### 10j. Concentration

Player-games with 7-8 UNDER picks since Nov 1: 265, carrying 1,959 picks (0.390 of all) with hit rate 0.4906.
## 11. Follow-ups: per-prop model and naive signals vs the market; does the model anticipate line moves?

### 11a. The model's number follows the line

(The slope computed in this pass came out NaN because `fp_predicted_value` is null on 14,988 revised rows and `predicted_value` on 96; the corrected computation, restricted to rows with both values, is in 12a: slope 0.825, corr 0.910. The residual statistics below are unaffected.) First residual (fp_predicted_value - fp_betting_line) mean +0.240, final residual on the same rows +0.264; corr(first residual, final residual) = 0.853.

corr(edge_residual, model_value - line) = 0.237; corr(edge_residual, overall_avg - line) = 0.246; corr(edge_residual, recent_5_avg - line) = 0.093.

### 11b. Per-prop XGBoost model_value vs line: realized over, market no-vig, and ROI betting toward the model_value side at the stored price (n=35,237)

| b | n | realized_over | market_novig_over | model_p_over | hit_toward_signal | break_even_at_price | roi_pct | realized_minus_market |
|---|---|---|---|---|---|---|---|---|
| (-9.0, -0.3] | 1062 | 0.399 | 0.449 | 0.484 | 0.601 | 0.587 | 3.089 | -0.050 |
| (-0.3, -0.15] | 3301 | 0.458 | 0.470 | 0.482 | 0.542 | 0.566 | -4.068 | -0.012 |
| (-0.15, -0.05] | 6391 | 0.455 | 0.482 | 0.476 | 0.545 | 0.553 | -1.216 | -0.027 |
| (-0.05, 0.05] | 9065 | 0.466 | 0.493 | 0.476 | 0.505 | 0.537 | -5.813 | -0.027 |
| (0.05, 0.15] | 7171 | 0.479 | 0.500 | 0.482 | 0.479 | 0.534 | -10.008 | -0.020 |
| (0.15, 0.3] | 4758 | 0.510 | 0.510 | 0.489 | 0.510 | 0.545 | -6.073 | -0.000 |
| (0.3, 9.0] | 3489 | 0.554 | 0.545 | 0.498 | 0.554 | 0.581 | -4.230 | 0.010 |

### 11c. Naive (overall average - line)/line (n=35,237)

| b | n | realized_over | market_novig_over | model_p_over | hit_toward_signal | break_even_at_price | roi_pct | realized_minus_market |
|---|---|---|---|---|---|---|---|---|
| (-9.0, -0.3] | 2170 | 0.422 | 0.460 | 0.480 | 0.578 | 0.576 | 0.799 | -0.038 |
| (-0.3, -0.15] | 4091 | 0.471 | 0.477 | 0.478 | 0.529 | 0.558 | -4.952 | -0.007 |
| (-0.15, -0.05] | 5293 | 0.473 | 0.486 | 0.475 | 0.527 | 0.549 | -4.065 | -0.013 |
| (-0.05, 0.05] | 7765 | 0.468 | 0.493 | 0.474 | 0.496 | 0.536 | -7.347 | -0.024 |
| (0.05, 0.15] | 6387 | 0.474 | 0.499 | 0.483 | 0.474 | 0.533 | -11.082 | -0.026 |
| (0.15, 0.3] | 5054 | 0.491 | 0.510 | 0.491 | 0.491 | 0.544 | -9.486 | -0.019 |
| (0.3, 9.0] | 4477 | 0.532 | 0.532 | 0.496 | 0.532 | 0.568 | -6.321 | -0.001 |

### 11d. Naive (last-5 average - line)/line (n=35,237)

| b | n | realized_over | market_novig_over | model_p_over | hit_toward_signal | break_even_at_price | roi_pct | realized_minus_market |
|---|---|---|---|---|---|---|---|---|
| (-9.0, -0.3] | 3293 | 0.434 | 0.464 | 0.487 | 0.566 | 0.572 | -0.645 | -0.030 |
| (-0.3, -0.15] | 4775 | 0.466 | 0.484 | 0.483 | 0.534 | 0.551 | -2.809 | -0.019 |
| (-0.15, -0.05] | 5825 | 0.480 | 0.493 | 0.480 | 0.520 | 0.541 | -3.765 | -0.013 |
| (-0.05, 0.05] | 6465 | 0.475 | 0.497 | 0.476 | 0.500 | 0.535 | -6.463 | -0.022 |
| (0.05, 0.15] | 5427 | 0.473 | 0.500 | 0.477 | 0.473 | 0.533 | -11.193 | -0.026 |
| (0.15, 0.3] | 4804 | 0.476 | 0.504 | 0.481 | 0.476 | 0.538 | -11.134 | -0.028 |
| (0.3, 9.0] | 4648 | 0.535 | 0.524 | 0.493 | 0.535 | 0.560 | -4.218 | 0.011 |

### 11e. Incremental information beyond the market price (logistic regression on realized over; n=33,341)

| model | n | in_sample_logloss | coef[lg_mkt] | coef[rel_edge] | coef[lg_model] | coef[rel_mv] | coef[rel_avg] | coef[rel_r5] | coef[lg_close] |
|---|---|---|---|---|---|---|---|---|---|
| market only | 33341 | 0.68902 | +0.828 (se 0.057, z +14.6) |  |  |  |  |  |  |
| market + edge residual/line | 33341 | 0.68902 | +0.827 (se 0.057, z +14.4) | +0.012 (se 0.064, z +0.2) |  |  |  |  |  |
| market + model P(over) logit | 33341 | 0.68899 | +0.832 (se 0.057, z +14.6) |  | -0.125 (se 0.085, z -1.5) |  |  |  |  |
| market + model_value rel | 33341 | 0.68857 | +0.666 (se 0.064, z +10.4) |  |  | +0.317 (se 0.058, z +5.5) |  |  |  |
| market + overall_avg rel | 33341 | 0.68891 | +0.758 (se 0.062, z +12.2) |  |  |  | +0.130 (se 0.047, z +2.7) |  |  |
| market + last5 rel | 33341 | 0.68881 | +0.751 (se 0.060, z +12.4) |  |  |  |  | +0.159 (se 0.042, z +3.8) |  |
| market + all three | 33341 | 0.68854 | +0.668 (se 0.065, z +10.3) |  |  | +0.331 (se 0.090, z +3.7) | -0.057 (se 0.065, z -0.9) | +0.044 (se 0.050, z +0.9) |  |
| closing(same line) + model_value rel | 33341 | 0.68754 |  |  |  | +0.240 (se 0.058, z +4.2) |  |  | +0.880 (se 0.067, z +13.2) |
| closing(same line) + all three | 33341 | 0.68751 |  |  |  | +0.289 (se 0.090, z +3.2) | -0.083 (se 0.065, z -1.3) | +0.024 (se 0.050, z +0.5) | +0.888 (se 0.068, z +13.1) |

### 11f. Does the FIRST prediction anticipate where the line goes? (revised rows n=24,477; baseline share moved down 0.325, up 0.310)

| fp_band | n | share_line_moved_down_first_to_stored | share_moved_up | mean_move_first_to_stored | mean_move_first_to_close | realized_over_at_first_line |
|---|---|---|---|---|---|---|
| (0, 40] | 825 | 0.432 | 0.246 | -0.245 | -0.222 | 0.482 |
| (40, 44] | 1617 | 0.413 | 0.268 | -0.195 | -0.130 | 0.489 |
| (44, 46] | 2308 | 0.368 | 0.247 | -0.112 | -0.049 | 0.477 |
| (46, 50] | 15093 | 0.325 | 0.312 | 0.053 | 0.097 | 0.478 |
| (50, 54] | 3818 | 0.254 | 0.356 | 0.211 | 0.254 | 0.491 |
| (54, 56] | 255 | 0.204 | 0.380 | 0.222 | 0.248 | 0.475 |
| (56, 60] | 294 | 0.313 | 0.374 | 0.143 | 0.167 | 0.497 |
| (60, 100] | 267 | 0.240 | 0.386 | 0.358 | 0.403 | 0.442 |

corr(first relative residual, relative line move first->close) = 0.303 (n=22,902); corr(first relative residual, relative move first->stored) = 0.325 (rows with both values; see 12a).

For comparison, corr((overall_avg - first line)/first line, relative move first->close) = 0.370; corr((model_value - first line)/first line, move) = 0.450. Note overall_avg/model_value are the STORED (latest) values, not the first-prediction values.

### 11g. "UNDER on every row" at the stored book's pick-time under price, by prop

| prop_type | n | under_rate | break_even_stored_under | roi_pct_stored |
|---|---|---|---|---|
| assists | 4106 | 0.516 | 0.539 | -4.140 |
| pa | 4313 | 0.525 | 0.534 | -1.524 |
| points | 5092 | 0.520 | 0.533 | -2.422 |
| pr | 5027 | 0.521 | 0.533 | -2.263 |
| pra | 4243 | 0.526 | 0.533 | -1.353 |
| ra | 3894 | 0.506 | 0.531 | -4.577 |
| rebounds | 4514 | 0.524 | 0.541 | -2.740 |
| threes | 4048 | 0.533 | 0.559 | -4.326 |

- UNDER on every same-line closing row at closing consensus under odds: n=30,547, under rate 0.5191, break-even 0.5406, ROI -4.04%
- UNDER on every same-line closing row at closing BEST under odds: n=30,547, under rate 0.5191, break-even 0.5253, ROI -1.21%
- Model UNDER picks since Nov 1 at closing BEST under odds (same line): n=3,821, hit 0.4834, break-even 0.5261, ROI -8.29%

### 11h. Price of the side the model picked: picks vs non-picks

| is_pick | n | mean_under_implied | mean_over_implied | mean_novig_over | realized_over |
|---|---|---|---|---|---|
| False | 29946 | 0.538 | 0.530 | 0.497 | 0.476 |
| True | 5291 | 0.538 | 0.530 | 0.496 | 0.496 |
## 12. Final checks: NaN sources, the model_value extreme bucket, and an out-of-sample combined test

### 12a. The model's number follows the line (fixed)

Revised rows with a line change and both predictions present (n=15,528): OLS slope of (predicted_value change) on (line change) = **0.825**, corr = 0.910. Mean |line change| 1.34, mean |prediction change| 1.12. corr(first relative residual, relative move first->stored) = 0.325. Rows with predicted_value null: 96.

### 12b. model_value <= 30% below the line (n=1,062): composition

| prop_type | n | under_rate | zero_share | break_even | roi_pct | mean_line |
|---|---|---|---|---|---|---|
| assists | 157 | 0.662 | 0.185 | 0.593 | 12.441 | 3.354 |
| pa | 104 | 0.529 | 0.000 | 0.541 | -1.730 | 15.779 |
| points | 117 | 0.598 | 0.043 | 0.547 | 9.165 | 11.509 |
| pr | 111 | 0.613 | 0.009 | 0.536 | 13.885 | 16.041 |
| pra | 81 | 0.580 | 0.000 | 0.541 | 7.314 | 19.932 |
| ra | 70 | 0.557 | 0.000 | 0.548 | 2.789 | 8.329 |
| rebounds | 102 | 0.500 | 0.029 | 0.560 | -10.345 | 5.108 |
| threes | 320 | 0.637 | 0.350 | 0.661 | -2.622 | 1.794 |

By line size:

| line_bucket | n | under_rate | zero_share | roi_pct |
|---|---|---|---|---|
| 0.5-2.5 | 389 | 0.671 | 0.352 | 4.695 |
| 3-5.5 | 164 | 0.500 | 0.043 | -12.540 |
| 6-10.5 | 184 | 0.625 | 0.027 | 15.847 |
| 11-15.5 | 150 | 0.580 | 0.007 | 6.408 |
| 16-20.5 | 103 | 0.524 | 0.000 | -3.646 |
| 21-30.5 | 64 | 0.531 | 0.000 | -2.042 |
| 31+ | 8 | 0.625 | 0.000 | 17.445 |

Time split:

| period | n | under_rate | ci_lo | ci_hi | break_even | roi_pct | roi_ex_zero_rows | n_ex_zero |
|---|---|---|---|---|---|---|---|---|
| Oct 20-Nov 15 | 647 | 0.594 | 0.555 | 0.631 | 0.585 | 1.377 | -6.082 | 564 |
| Nov 16-Dec 16 | 415 | 0.612 | 0.564 | 0.658 | 0.592 | 5.757 | -3.471 | 348 |

Excluding actual==0 rows: n=912, under rate 0.5351, ROI -5.09%. Picks the edge model made in this bucket: 102 (0.096).

Same bucket at closing BEST under odds (same line, n=799): hit 0.5770, break-even 0.5733, ROI +0.80%.

### 12c. Mirror: model_value >= 30% ABOVE the line, bet OVER at stored price

| period | n | over_rate | break_even | roi_pct |
|---|---|---|---|---|
| all | 3489 | 0.554 | 0.581 | -4.230 |
| Oct 20-Nov 15 | 1768 | 0.550 | 0.579 | -4.577 |
| Nov 16-Dec 16 | 1721 | 0.559 | 0.584 | -3.874 |

### 12d. Out-of-sample: fit logit(over) ~ logit(market pick-time) + (model_value-line)/line on Oct 20-Nov 15 (n=17,358); apply to Nov 16-Dec 16 (n=17,879)

Fitted coefficients: intercept -0.133, market +0.605, rel_mv +0.327.

Bets placed on the held-out half when the fitted probability beats the stored book's price by at least the threshold:

| min_edge_vs_price | n_bets | n_over | hit | ci_lo | ci_hi | break_even | roi_pct | units |
|---|---|---|---|---|---|---|---|---|
| 0.000 | 7243 | 169 | 0.498 | 0.486 | 0.510 | 0.505 | -1.265 | -91.636 |
| 0.010 | 3382 | 75.000 | 0.491 | 0.474 | 0.508 | 0.492 | 0.032 | 1.097 |
| 0.020 | 1264 | 37.000 | 0.506 | 0.478 | 0.533 | 0.478 | 6.594 | 83.346 |
| 0.030 | 428 | 17.000 | 0.523 | 0.476 | 0.570 | 0.460 | 15.996 | 68.465 |
| 0.050 | 46.000 | 6.000 | 0.587 | 0.443 | 0.717 | 0.428 | 38.173 | 17.560 |

Held-out log loss: market pick-time 0.68949; combined (market + model_value) 0.68948; edge model over_probability 0.69459; constant 0.5 0.69315.

- Simple rule on held-out half, |rel_mv|>=0.2: n=4,466, hit 0.5497, break-even 0.5730, ROI -3.64%; UNDER side only n=1,235, hit 0.5644, ROI -2.65%
- Simple rule on held-out half, |rel_mv|>=0.3: n=2,136, hit 0.5693, break-even 0.5857, ROI -2.00%; UNDER side only n=415, hit 0.6120, ROI +5.76%
- Simple rule on held-out half, |rel_mv|>=0.4: n=1,259, hit 0.5846, break-even 0.5985, ROI -1.40%; UNDER side only n=149, hit 0.6443, ROI +8.84%

### 12e. Pick record at actual prices

Model UNDER picks since Nov 1 with stored odds: n=4,598, hit 0.4972, mean break-even 0.5392, ROI -7.77%. To break even at that price the model would need ~53.9% unders; it is 4.2 points short, and with a cluster-adjusted SE of 1.1 points that gap is about 3.8 standard errors.


---

## Open questions

- `closing.line` has no `bookmaker_key`; it behaves as the most-priced line across books. If it is instead a specific book, 3b should be re-read as that book vs the stored book.
- `market.over_prob_novig` is missing on 4,221 rows (DFS books such as PrizePicks/Underdog have no two-way prices); those rows are excluded from the price-based tables, which may understate DFS-specific behaviour.
- First-prediction odds are not stored, so the ROI of acting at the first line (section 4, 11f) cannot be computed; only hit rates are.
- Whether `model_value` at the stored revision equals `model_value` at the first look is unknown; 11f compares first-line moves to stored `model_value`, which may leak later information into that correlation (0.45).
- The export has no feature vectors, so nothing here speaks to which features the edge model uses or why its residual is noise; that is for the model-audit reports.
