# Candidate tournament: six market-anchored models against the sportsbook price

Written 2026-12-16 from the six candidates' final result files (`ml/research/results/*_final.json`,
each scored once on the locked block, see `results/LOCKED_RUNS.log`). The agents that built the candidates
ran out of usage credits before writing their own reports and before the judge phase started, so this
report is the judge's read of their saved outputs.

## Setup

- Dataset `data/research/dataset_plus.pkl` (69,155 rows; 39,458 live this season), harness
  `ml/research/harness.py`, expanding-window weekly folds from 2026-11-05.
- Development block: 27 nights 2026-11-05 to 2026-12-02 (21,158 live rows, 19,015 priced).
  Locked block: 13 nights 2026-12-03 to 2026-12-15 (7,777 rows), scored once per candidate at the end.
- Pick rule: bet over when `p_hat − price_over ≥ k`, under when `(1 − p_hat) − price_under ≥ k`, where the
  prices are the posted odds' implied probabilities (vig included). ROI at the stored odds with
  cluster-robust standard errors (cluster = player-game). CLV = closing no-vig probability of the side
  taken minus the pick-time no-vig probability.
- Every candidate's inputs are pre-tip columns only; the harness refuses outcome and `cl_*` columns at
  load time and only passes declared FEATURES to the modules.

Selection bias warning: the agents iterated on the development block (ridge ~28 variants, XGBoost ~34,
distributional ~18, availability ~25, market-structure 7, line-move 5), so development numbers for the
chosen variants are optimistic. The locked block is unbiased but small (7–15 bets a night).

## Results

Log loss on priced rows (lower is better; raw market 0.68965 dev / 0.69090 locked), `dLL z` is the
cluster-robust z of (candidate − market); negative favours the candidate.

| candidate | dev LL | dev z | locked LL | locked z | calib. slope dev/locked |
|---|---|---|---|---|---|
| anchored_xgb | 0.68962 | −0.05 | 0.69007 | −0.95 | 0.78 / 0.74 |
| line_move | 0.69013 | +0.51 | 0.68990 | −1.05 | 0.82 / 0.85 |
| distributional | 0.69016 | +0.56 | 0.69028 | −0.66 | 0.82 / 0.83 |
| market_strategies | 0.68996 | +0.37 | 0.69059 | −0.34 | 0.94 / 0.82 |
| anchored_ridge | 0.69069 | +1.07 | 0.69083 | −0.07 | 0.68 / 0.66 |
| availability | 0.69108 | +1.41 | 0.69042 | −0.49 | 0.60 / 0.71 |
| avg10_anchored (reference) | 0.69014 | +0.50 | — | — | 0.84 |
| market_only (reference) | 0.68991 | +0.31 | — | — | 0.97 |

No candidate beats the raw no-vig price on the development block. Three are within noise of it on the
locked block (xgb, line_move, distributional), none significantly.

Bets at k = 0.02, both blocks pooled (40 nights), from the saved out-of-sample predictions:

| candidate | bets | /night | over | hit | break-even | ROI | ±se | z | CLV |
|---|---|---|---|---|---|---|---|---|---|
| anchored_xgb | 1,652 | 41 | 0 | 54.6% | 52.8% | +3.7% | 3.4 | 1.11 | +0.49% |
| distributional | 2,030 | 51 | 42 | 50.2% | 50.5% | +0.5% | 3.3 | 0.14 | +0.97% |
| market_strategies | 1,054 | 26 | 2 | 45.8% | 45.8% | +0.4% | 3.7 | 0.11 | +1.21% |
| anchored_ridge | 2,289 | 57 | 108 | 52.4% | 52.6% | +0.1% | 2.9 | 0.02 | +0.24% |
| line_move | 2,499 | 62 | 69 | 49.9% | 50.4% | −0.3% | 2.9 | −0.10 | +0.77% |
| availability | 2,160 | 54 | 253 | 52.7% | 53.4% | −1.2% | 3.5 | −0.33 | +0.17% |
| avg10_anchored | 2,513 | 93 | 37 | 50.3% | 50.6% | −0.6% | 2.9 | −0.20 | +0.88% |

At k = 0.03 the same ordering holds (xgb +5.2% ±4.9 on 757 bets; market_strategies +8.6% ±5.9 on 413;
distributional +4.0% ±4.8 on 984). Every positive ROI above is within two standard errors of zero.

### anchored_xgb, the winner

XGBoost with the market logit as base margin (zero trees = the no-vig price), depth 2, eta 0.03,
min_child_weight 100, lambda 10, 150 rounds, monotone-positive constraints on gap_avg10 / gap_season /
gap_model, trained on live plus last season's archive rows. Features: the (value − line)/line gaps for the
3/5/10-game, season and current-season averages, the per-prop regressor and the minutes-rate projection;
zero_heavy; season_games_played; pinnacle_gap; share_cur_season_10; days_since_last_played;
games_missed_since_last_played; returner_flag; mkt_gap_mean; first_gap; line; logit(p_mkt); prop one-hots.
Gain importance is flat (gap_season, mkt_gap_mean, days_since_last_played, gap_minutes_rate, gap_avg5,
gap_avg10 all 11–13), so no single feature carries it.

Incremental-to-market test (logit of outcome on logit p_mkt and logit p_hat, cluster-robust): p_hat
z = 1.82 on dev, 2.22 on locked. It is the only candidate whose log loss is at or below the market on
both blocks and whose ROI is positive on both (dev +3.3% ±3.6 on 1,513 bets, locked +8.5% ±9.2 on 139).

Weaknesses the judge found:

- It shifts every row toward the under (mean p_hat − p_mkt = −2.1 points; only 10% of rows above the
  market), so it never bets an over. Unders this season hit 51.5% at an average break-even near 53.7%,
  so a blanket under loses; its edge is in choosing which unders (hit 54.6% at break-even 52.8%).
- Volume collapsed as live data accumulated: 108 and 87 bets a night in the first two folds (ROI +3.1%
  and −2.6%, i.e. noise), then 10–13 a night in the last four folds (hit 65%, 71%, 59%, 62%; pooled ROI
  about +18% ±7 on 291 bets). The early folds are dominated by last season's archive rows in training.
  Expected live volume at k = 0.02 is therefore about 10–15 picks a night, not 40.
- The inner validation wanted 4–140 trees per fold and the module forces at least 150; the model is
  more aggressive than its own early stopping asked for.
- CLV is positive on dev (+0.5%) and flat on locked (−0.2%); the market does not clearly move toward
  its picks.

An equal-weight logit ensemble with line_move was tested and is worse (pooled +0.7% ±3.7).

## Verdict

1. The market price is calibrated and nothing here beats it with statistical significance. The honest
   expectation for the best candidate is a small positive return (roughly +2% to +5% at k = 0.02) at
   10–15 picks a night, with a real chance the true edge is zero.
2. Ship anchored_xgb as the probability source with the price-relative pick rule at k = 0.02, show the
   market's own probability beside the model's, and label everything else "no edge" rather than a lean.
   The old edge model (ROI −3.6% ±1.5, z −2.5 at k = 0.01 on 8,213 bets) is strictly worse and is retired.
3. The weekly retrain gate becomes: held-out log loss not worse than the raw market, incremental z > 0,
   ROI at price with its standard error, and a volume check; a candidate that fails stays unshipped.
4. Re-judge in four weeks with the then-locked nights; the locked block here is too small to settle it.
