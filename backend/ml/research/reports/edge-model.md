# Edge model audit — end to end

Auditor: edge-model subsystem (read-only). Date: 2026-12-16. Repo at `main` 7e2d2fd; production `/api/health` reports commit `f1f2549`, process started 2026-11-11.

Data used (all read-only):
- `/Applications/Project/backend/data/predictions_export_fv.json` — fresh pull, `exported_at` 2026-12-16T23:58:54Z, 69,155 graded rows with feature vectors: 29,697 archive rows (`model_variant` null, created 2026-03-11..2026-06-13) + 39,458 live rows (`model_variant` "edge", created 2026-10-18..2026-12-16).
- `/private/tmp/claude-501/s/358675841971/scratchpad/export_dec16.json` — 39,458 live graded rows without feature vectors (same rows).
- `backend/data/team_game_stats.json` (refreshed locally 2026-12-17T00:02Z: 2026-27 has 383 games) and `backend/data/backfill_gamelogs.json` (422 players, games 2025-10-21..2026-12-16).
- The seven `origin/model/edge-retrain-<run_id>` branches pushed by the weekly workflow.
- Scratch scripts and raw outputs: `/private/tmp/claude-501/s/358675841971/scratchpad/edge-auditor/` (`map_thresholds.py`, `analyze_dec16.py`, `analyze_fv.py`, `leak_checks.py`, `rest_skew.py`, `train_vs_serve.py`, `opp_diff.py`, `dup_check.py`, `monthly.py`).

"Observed" below means I read it in code or computed it from the exports; "suspected" means an inference I could not fully test.

---

## Summary

1. The live edge model (`edge_xgb_metadata.json`: trained 2026-10-19 on 29,697 rows dated 2026-03-11..2026-06-13, i.e. the END of last season plus the playoffs) has never been replaced in production. Nothing on the server retrains it; the only retrain path is the weekly GitHub workflow `.github/workflows/model-grading.yml`, and all 8 scheduled runs (2026-10-26 .. 2026-12-15) ended in failure at the final step: `GitHub Actions is not permitted to create or approve pull requests` (repo Actions setting). Branches with the promoted candidates exist (`origin/model/edge-retrain-*`) but no PR was ever opened or merged.
2. Even if the workflow had delivered, the retrained candidates are at chance. The 2026-12-15 candidate (this season only, 39,222 rows, families opponent+season) scores held-out sign accuracy 50.2% (n=8,441 from 2026-12-01), 50.4% at |residual|>=1 (n=1,237), and MAE 3.816 vs 3.763 for "predict the line" (worse than the line). Its fitted residual->P(over) map is flat (coef_residual 0.029). It "passed" the promotion gate only because the gate is relative and the incumbent scored 48.9% / 49.6% on the same rows. The gate has no absolute floor (`train_edge_model.py:543-544`).
3. On this season's 39,458 graded rows the live booster's residual sign agrees with the outcome 49.5% of the time (49.7% at |r|>=0.5, 49.7% at |r|>=1.0, 50.4% at |r|>=2.0), and the agreement declines by month: Oct 50.6%, Nov 49.3%, Dec 48.8%. In-sample on its own training rows it is 67.9% / 84.7% at |r|>=1 / 93.9% at |r|>=2: a heavily fitted model with no transferable signal. The realised over rate is 47.9%; the model's raw residual is positive on 65.3% of live rows (it leans over, the market leans under).
4. The live probability map (`edge_probability_map.json`, fitted 2026-10-31 on 8,023 rows from 2026-10-20..10-31) encodes an early-season under edge that no longer exists: in Oct 20-31 rows with a negative residual went under 55.6% (62.4% at r<=-1); Nov 1-15: 51.5%; Nov 16-30: 52.0%; Dec 1-16: 49.9%. UNDER picks: 67.6% (n=176) in Oct 20-31, then 49.0%, 51.9%, 48.2%. The weekly refits of the map (on the un-merged branches) flatten accordingly (coef_neg 0.163 -> 0.085 -> 0.058 -> 0.056 -> 0.029).
5. With the live map and the 15% cap, an OVER pick is mathematically impossible for any line below ~41 (P(over) at +cap: 49.2% at line 4.5, 49.7% at 10.5, 51.7% at 20.5, 53.3% at 28.5, 55.7% at 40.5; 56 is never reached). An UNDER pick needs only a residual of -0.28..-0.34 (lines >= 4.5), which is deep inside the noise band. All 621 historical OVER picks came from the legacy map in October (version null); zero since 2026-10-31.
6. Train/serve skew exists but is not what is breaking accuracy: (a) the archive training rows carry the pre-Oct-19 feature builder's rest semantics (`days_rest` = rest before the LAST logged game in 99.3% of archive rows vs rest before the UPCOMING game in 82.9% of live rows); `is_back_to_back` (the model's top feature by gain) is 18.0% in training vs 9.0% live vs 15.6% recomputed from the schedule — the live computation under-detects back-to-backs, consistent with a UTC-vs-local date offset in `buildMLFeatures`; `games_in_last_week` 3.77 vs 2.14. Re-scoring the live booster on live rows with old-semantics rest features changes 0.9% of signs and leaves sign accuracy at 49.7%. (b) `opp_games_n` is 63..104 in training vs 0..27 live (7.4 SD shift; every live row falls in the model's leftmost bin). (c) Production's team-stats file lags: `/api/health` shows 311 games for 2026-27 vs 383 in a fresh refresh; 87.8% of live rows' stored opponent features differ from a recompute on the complete file (opp_games_n off by 1-5 games in 16.6% of rows; opp_pts_allowed_rel off by >0.5 in 8.9%).
7. No material leakage: no feature vector contains the target game (0 of 39,458 rows have a history entry newer than the game date; 74 same-day); 38 rows (0.155%) were revised up to 36 minutes after tip; 2 rows were created after tip; 21 same-game duplicates in the archive (0.07%); none in live rows. The archive's held-out slice (2026-04-26..06-13) is in-season with 140 of its 143 players also in training and consists of late-April/playoff games; the 59.7%-at-|r|>=1 that justified shipping did not transfer to a new season.
8. The per-prop `model_value` does not feed the edge model (`mlPredictionService.js:501-546`, `unifiedPredictionService.js:981-986`); when the edge path is used the projection is `line + capped residual` and the per-prop value is display only.
9. `test_edge_lockstep.mjs` passes ("features identical in JS and Python: 37 checked", residual 0.104, OK). It verifies derived/context feature parity on a synthetic fixture and that the saved model scores the row; it does not verify base-feature semantics against the training rows, the cap, the map, or the live `edge_context` against what training reconstructs.
10. Design flaw in the workflow: `recalibrate_probability_map.py` fits the map on the INCUMBENT's stored `edge_residual`, yet the PR would ship it next to a NEW candidate model; the server prefers the map file over the candidate's own map (`mlPredictionService.js:403-406`).

---

## Q1. Features the live model uses, and the families it lacks

Observed from `backend/ml/models/edge_xgb_metadata.json:10-97` (86 features; `context_families: ["opponent"]`, line 117-119):

- Base per-stat features (from `buildMLFeatures`, `mlPredictionService.js:103-264`), 61 after exclusions:
  pts: `pts_avg_3/5/10/season`, `pts_std_10`, `pts_volatility`, `pts_hot_streak`, `pts_momentum`, `pts_over_streak`, `pts_hit_rate`, `pts_per_min_10`;
  reb: `reb_avg_3/5/10/season`, `reb_std_10`, `reb_volatility`, `reb_hot_streak`, `reb_momentum`, `reb_hit_rate`, `reb_per_min_10`;
  ast: `ast_avg_3/5/10/season`, `ast_std_10`, `ast_volatility`, `ast_hot_streak`, `ast_momentum`;
  threes: `threes_avg_3/5/10/season`, `threes_std_10`, `threes_volatility`, `threes_hot_streak`;
  combos: `pra_avg_3/5/10`, `pr_avg_3/5/10`, `pa_avg_3/5/10`, `ra_avg_3/5/10`;
  minutes/usage/shooting: `min_avg_3/5/10`, `min_std_10`, `min_trend`, `usage`, `fga_avg_10`, `fg3a_avg_10`, `fga_trend`, `ft_rate_avg_10`;
  schedule: `days_rest`, `is_back_to_back`, `games_in_last_week`.
- Line-relative derived features (`edge_features.py:174-194` / `buildEdgeRow` `mlPredictionService.js:465-488`), 9: `line`, `stat_avg_3`, `stat_avg_5`, `stat_avg_10`, `stat_avg_season`, `line_minus_avg10`, `line_minus_avg5`, `line_minus_season`, `line_over_avg10`.
- Prop one-hots, 8: `prop_points`, `prop_rebounds`, `prop_assists`, `prop_threes`, `prop_pra`, `prop_pr`, `prop_pa`, `prop_ra`.
- Opponent family, 8: `opp_pts_allowed_rel`, `opp_reb_allowed_rel`, `opp_ast_allowed_rel`, `opp_fg3m_allowed_rel`, `opp_pace_rel`, `opp_def_rating_rel`, `opp_games_n`, `opp_stat_allowed_rel`.

NOT in the model:
- `market` family (`edge_features.py:31`): `mkt_over_prob`, `mkt_line_spread`, `mkt_n_books`, `mkt_pinnacle_minus_line`, `mkt_line_minus_mean`. These are computed at serve time (`marketFeatures`, `mlPredictionService.js:426-437`) and stored (`market` on 39,454 of 39,458 live rows; `over_prob_novig` non-null on 89.3%, `pinnacle_line` on 15.1%) but dropped from the training matrix by `load_rows` (`train_edge_model.py:238-240`) because `DEFAULT_FAMILIES = 'opponent'` (line 107; comment at 103-106 says market and risk showed no gain on 2026-10-25).
- `risk` family (`edge_features.py:34,40`): `game_spread_abs`, `teammates_out_key`, `teammates_out_impact`, `opp_out_impact`, `min_under25_share_10`. Also recorded on every live row (`edge_context`, 100% non-null) but unused.
- `season` family (`edge_features.py:37-39`): `cur_season_games`, `cur_season_share_10`, `cur_season_pts_avg`, `cur_season_reb_avg`, `cur_season_ast_avg`, `cur_season_threes_avg`, `cur_season_min_avg`, `prev_season_min_avg`, `min_delta_season`, `cur_season_stat_avg`, `cur_season_stat_minus_line`. Recorded on live rows since 2026-10-25; absent from all archive rows; joins only once training is this-season-only (`train_edge_model.py:429-436`).
- Excluded base features (`train_edge_model.py:92-93`, metadata `excluded_features`): `is_home`, `fg_pct_avg_10`, `fg_pct_trend`, `win_streak`, `loss_streak`, `recent_win_pct`, `plus_minus_avg_10`. Verified: all seven are constant 0 in every archive row; `plus_minus_avg_10` is also constant 0 in live rows (38,252 of 38,252 non-null) — the ESPN logs do not carry it.

## Q2. Training data, and what retrains the model

Observed:
- `trained_at` 2026-10-19; 29,697 rows; `date_range` 2026-03-11..2026-06-13; one model for all 8 props; XGBoost `reg:squarederror`, depth 4, eta 0.03, 400 rounds, min_child_weight 20, lambda 5 (`metadata:131-141`, `train_edge_model.py:95-99`). Target `actual - line` (`load_rows`, line 273). Pushes dropped (line 251); `expired`/`dnp` dropped.
- The training rows are the OLD pipeline's stored predictions (`model_variant` null; feature vectors with 68 keys, no `min_under25_share_10`/`cur_season_*`). Game date minus created date for these rows: 0 days 9,845; 1 day 13,175; 2 days 4,388; 3+ days 2,287; so two-thirds of training targets were measured against a line captured one or more days before the game (the old pipeline did not revise rows). Live rows are revised until tip (`storePrediction`, `predictionTrackingService.js:409-530`; 24,482 of 39,458 live rows revised, up to 11 times), so live picks are judged against a near-closing line. Suspected: part of the archive's held-out edge was stale-line value that cannot exist at serve time.
- Held-out slice used to ship the model: `test_from` 2026-04-26, 6,229 rows (Apr 26-30: 1,502; May: 4,185; Jun: 542), 40 distinct game dates, 143 players of whom 140 are also in the training slice. Reported: sign accuracy 53.8%, 59.7% at |r|>=1 (n=1,921), 64.0% at |r|>=2. These are late-regular-season/playoff rows from the same season as training.
- In production the model is whatever is committed: `predict_xgboost.py:70-85` loads `models/edge_xgb_model.json`; no server code writes it. `server.js:145-190` `runRetrain` (weekly) runs `scripts/retrainFromTracking.js --incremental`, which retrains the PER-PROP XGBoost models (`train_xgboost.py`) inside the running container — not the edge model, and not persisted across deploys ("Restart the backend to use updated models", `retrainFromTracking.js:191`). Grep for `--candidate`/`--promote`/`train_edge_model`/`recalibrate_probability_map` finds no caller outside the workflow and the scripts' own docstrings.
- `/api/health` (read-only GET, 2026-12-16): `commit: f1f2549`, `startedAt 2026-11-11T21:01:18Z`, team stats 2026-27 = 311 games. `f1f2549` is one commit behind local main and contains the 2026-10-19 model files, so production runs the Oct 19 model and the Oct 31 map.
- The weekly workflow `.github/workflows/model-grading.yml` (cron Monday 13:00 UTC): pulls the export, backfills context, grades, runs `train_edge_model.py --candidate --promote --live-weight 3` (line 60), refits the map (line 65), then opens a PR with `peter-evans/create-pull-request` (lines 121-135). `gh run list --workflow=model-grading.yml`: 8 runs, all `failure`: 2026-10-26, 11-02, 11-09, 11-16, 11-24, 12-01, 12-08, 12-15. Every step up to "Write the pull request body" succeeded; "Open a pull request with the promoted model" failed with `GitHub Actions is not permitted to create or approve pull requests` (run 49521382821 log). No PR with label `model` exists (`gh pr list --state all --label model`: empty). Seven branches were pushed: `origin/model/edge-retrain-{41535628002,42716270039,43973595220,45299239436,46570608753,47974385140,49521382821}`.

Candidate history read from those branches (`backend/ml/models/edge_xgb_metadata.json` on each; "fresh" = held-out rows newer than the incumbent's training data, the basis the gate uses):

| run date | candidate rows / dates / families | held-out from (n) | cand sign acc / @|r|>=1 (n) | incumbent sign acc / @|r|>=1 | cand log loss vs inc | MAE line vs model | promoted |
|---|---|---|---|---|---|---|---|
| 11-02 | not promoted (map refit only) | — | — | — | — | — | no |
| 11-09 | not promoted (map refit only) | — | — | — | — | — | no |
| 11-16 | 19,671 / 10-18..11-16 / opponent+season | 11-11 (3,958) | 0.503 / 0.525 (1,145) | 0.472 / 0.450 | 0.6929 vs 0.7053 | 3.773 vs 3.838 | yes |
| 11-24 | 25,044 / 10-18..11-23 / opponent+season | 11-16 (5,405) | 0.489 / 0.494 (1,045) | 0.501 / 0.473 | 0.6925 vs 0.7004 | 3.850 vs 3.928 | yes |
| 12-01 | not promoted (map refit only) | — | — | — | — | — | no |
| 12-08 | not promoted (map refit only) | — | — | — | — | — | no |
| 12-15 | 39,222 / 10-18..12-15 / opponent+season | 12-01 (8,441) | 0.502 / 0.504 (1,237) | 0.489 / 0.496 | 0.6929 vs 0.7011 | 3.763 vs 3.816 | yes |

Every candidate's MAE is worse than predicting the line; every candidate's held-out sign accuracy is 49-50%; the candidates' own fitted maps are near-flat (12-15: intercept -0.044, coef_residual 0.029, coef_residual_over_line -0.026; prob bins only 45-50 and 50-55). The gate (`promote()`, `train_edge_model.py:543-544`: `sign_ok = cand_sa >= inc_sa - tolerance`, `ll_ok = cand_ll <= inc_ll`) is purely relative; a 49.4% candidate was "promoted" over a 47.3% incumbent on 2026-11-24.

Map refits on the branches (`edge_probability_map.json`, fitted on all live rows to date; validation = last ~30% of nights):

| fitted | rows | coef_pos / coef_neg | validation under picks hit (n) | in-sample under picks hit (n) |
|---|---|---|---|---|
| 10-31 (LIVE in prod) | 8,023 (10-20..10-31) | 0.053 / 0.159 | 0.677 (158) | 0.618 (714) |
| 11-02 | 9,068 | 0.027 / 0.163 | 0.658 (117) | 0.611 (1,069) |
| 11-09 | 14,328 | 0.051 / 0.085 | 0.555 (472) | 0.590 (1,601) |
| 12-01 | 30,105 | -0.018 / 0.058 | 0.520 (223) | 0.526 (268) |
| 12-08 | 34,343 | -0.014 / 0.056 | 0.564 (179) | 0.587 (230) |
| 12-15 | 39,222 | -0.029 / 0.029 | 0.480 (50) | 0.565 (62) |

(`recalibrate_probability_map.py:71` still scores picks at 56/44, while the live under bar is 46 — `config/pickThresholds.js:29`.)

## Q3. Does training row construction match live row construction?

Observed, by component:

Base features. For live rows, training reads the stored `feature_vector` the server built, so by construction they match. For the 29,697 archive rows that the LIVE model was trained on, the vectors came from the pre-2026-10-19 feature builder (commit 831c8a7 "Prediction pipeline phase 1" changed rest features to describe the upcoming game, `mlPredictionService.js:65-76,182-191`). Measured against the players' real schedules (`rest_skew.py`, backfill game logs):
- archive rows (n=29,487): `days_rest` equals the rest before the LAST logged game in 99.3% and the rest before the UPCOMING game in 28.3%;
- live rows (n=39,098): `days_rest` equals the rest before the UPCOMING game in 82.9%, the LAST-game rest in 30.5%, neither in 11.6% (mismatches are +1 day, e.g. VJ Edgecombe 2026-10-22: true gap 2, stored 3), consistent with `nextGameDate` being the UTC `commence_time` while game-log dates are local calendar days;
- `is_back_to_back`: 18.0% of training rows, 9.0% of live rows, 15.6% when recomputed from the schedule. This is the model's top feature by gain (`metadata:252-256`, 959.56). `games_in_last_week`: training mean 3.77, live 2.14 (1.6 SD), old-semantics recompute on live rows 3.54.
- Diagnostic (no training): re-scoring the live booster on live rows with old-semantics rest features moves the residual by 0.023 on average, flips 0.9% of signs, and leaves sign accuracy at 49.7% (|r|>=1). The skew is real but is not the cause of the 50% record.
- Other base features: no zero-share differences >0.2 between archive and live rows; moderate level shifts only (scoring averages ~1 point lower this season).

Derived features. `derived_features` (`edge_features.py:174-194`) and `buildEdgeRow` (`mlPredictionService.js:465-488`) are line-for-line twins (stat sums with `|| 0` / `or 0`, `max(stat_avg_10, 0.5)`, prop one-hots, null-preserving `cur_season_*`); the lockstep test confirms parity on a fixture. Null handling is consistent: unknown context -> null in JS -> `NaN` in `predict_xgboost.py:102` and `NaN` in the training frame; base NaN -> 0 in both eras (`mlPredictionService.js:266-271`).

Opponent features (the only context family in the model):
- Semantics match (`opponent_context` `edge_features.py:117-146` vs `teamContextService.js:opponentContext`, both filter `g.d < date`, shrink to last season with `SHRINK_GAMES = 20`, league baseline from >=100 current rows).
- Range skew: `opp_games_n` is 63..104 (mean 77.5) in training and 0..27 (mean 12.5) live — a 7.4 SD shift; the model has never seen an opponent with fewer than 63 games, so the blended-with-last-season regime live rows sit in was never in training. Related level shifts: `opp_def_rating_rel` mean -0.95 training vs +0.63 live, `opp_pts_allowed_rel` -1.10 vs +0.48.
- Data-freshness skew: training reconstructs opponent context from the complete team file; serving reads whatever is on the volume, refreshed at most every 12 h in the background (`unifiedPredictionService.js:723-724`). Production health shows 311 games for 2026-27 while a fresh refresh has 383 (updated minutes apart), i.e. the production file is missing ~19% of this season's games. Comparing the `edge_context` stored on each live row with a recompute on the complete file (`opp_diff.py`): 87.8% of rows differ in at least one opponent feature; `opp_games_n` is lower than it should be by 1-5 games on 16.6% of rows; `opp_pts_allowed_rel` differs by >0.5 points on 8.9%, `opp_def_rating_rel` on 6.9% (mean |diff| 0.13 and 0.11; p99 1.4 and 1.0).

Line: training uses the final stored `betting_line`; serving uses the consensus line passed in. Same quantity, but the archive lines are 0-8 days old (see Q2) while live lines are revised to near tip.

## Q4. Leakage in training

Observed (`leak_checks.py`, `dup_check.py`, `opp_diff.py`):
- Target game in features: 0 of 39,458 live rows have a `game_history_hash` entry dated after the game; 74 (0.19%) have an entry on the same calendar day (date-offset artefacts, not the target game). Opponent context excludes the game date (`g['d'] < date`; the lockstep fixture asserts the same-day game is ignored, `test_edge_lockstep.mjs:62,83`).
- Line taken after the game: `updated_at` is after `commence_time` on 38 of 24,482 revised rows (0.155%), all within 36 minutes of tip; 4 of those changed the recommendation. `created_at` after tip: 2 rows. Records are frozen once graded (`predictionTrackingService.js:421-423`); grading waits 4 h after tip (`GRADE_AFTER_TIP_HOURS`, line 649).
- Duplicates: live rows — 39,458 rows over 39,458 (player, prop, game) keys, 0 duplicates. Archive — 21 extra rows under normalized dates (0.07%), 19 with identical line and actual. Not material.
- Correlated rows: 39,458 live rows cover only 5,534 player-games (3,817 player-games have all 8 props; combos are sums of components). A held-out slice of 8,441 rows is ~1,100 player-games; gate precision is far weaker than n suggests.
- Time split: by `created_at` date (`load_rows` line 272, `time_split` 280-283), last 20% of rows held out, then the final model is refit on everything (line 462) and shipped with the map fitted on the 80% model's held-out residuals. Not leakage, but the held-out slice is same-season, same-players (140/143), and for the live model it was the late-April/playoff window. Suspected: the model learned same-season player/line idiosyncrasies (which transfer to the next 7 weeks of the same season but not to a new season); consistent with in-sample 67.9% / 84.7% at |r|>=1 vs live 49.5% / 49.7%.
- `Backfill.game_for` (`train_edge_model.py:153-178`) uses `actual_value` to confirm the matched game (stat within 0.5); this only decides whether opponent context is available for the row, it does not enter a feature. 550 mismatches, 616 misses, 67,982 hits on the current export.

Net: no leakage that would inflate the live record; the problem is the opposite — the honest out-of-season signal is nil.

## Q5. The residual cap and the probability map

Code: cap `max(1, 0.15 * line)` applied to the residual before the map (`probabilityMap.js:56-59`; the projection uses the same cap, `unifiedPredictionService.js:981-983`); live map `z = intercept + coef_pos*max(r,0) + coef_neg*min(r,0) + coef_rel_pos*max(r/line,0) + coef_rel_neg*min(r/line,0)` (`probabilityMap.js:67-69`); shrink 1.0 (`calibration.json:_edge_prob_shrink`); clamp to 38..62 (`probabilityMap.js:53-54,75`); picks at >=56 / <=46 (`pickThresholds.js:28-29,39-44`).

Computed with the live coefficients (intercept -0.1164, coef_pos 0.0533, coef_neg 0.1587, coef_rel_pos 0.1423, coef_rel_neg -0.1279; `map_thresholds.py`):

- P(over) at residual 0 = 47.09% (the map's default is "under").
- Positive-side slope per residual point = coef_pos + coef_rel_pos/line: 0.085 (line 4.5), 0.067 (10.5), 0.060 (20.5). Negative-side slope = coef_neg + coef_rel_neg/line: 0.130 (4.5), 0.147 (10.5), 0.152 (20.5): unders move the probability 2-2.5x faster than overs.

| line | cap | P(over) at +cap | residual needed for 56 | P(over) at -cap | residual needed for 46 |
|---|---|---|---|---|---|
| 1.5 | 1.00 | 50.8 | +2.41 | 45.3 | -0.60 |
| 4.5 | 1.00 | 49.2 | +4.21 | 43.9 | -0.34 |
| 10.5 | 1.57 | 49.7 | +5.35 | 41.4 | -0.30 |
| 20.5 | 3.07 | 51.7 | +5.94 | 35.8 -> clamp 38 | -0.29 |
| 28.5 | 4.27 | 53.3 | +6.14 | 31.5 -> 38 | -0.28 |
| 40.5 | 6.08 | 55.7 | +6.30 | 25.7 -> 38 | -0.28 |

Why overs can never be picks: 56 requires a positive residual of +4.2..+6.3 (1.4-4x the cap) for every real prop line; at the cap the map tops out at 49.2-55.7%. The clamp at 62 is never the binding constraint. Why unders are picks so easily: -0.3 reaches 46 for every line >= 4.5. The map was fitted (2026-10-31) on rows where overs the old map liked hit 44% (8/18) and unders at 40-44% hit far above base rate, so the fit gave the positive side almost no slope and a negative intercept (base over rate 47.9%).

Consequence in the data (version `2026-11-09-clamp1`, 25,124 graded rows): 4,659 picks, all UNDER, 2,310 hits (49.6%); hit rate by stated P(over): 38-40: 52.6% (n=551), 40-42: 48.2% (452), 42-44: 51.1% (987), 44-46: 49.3% (2,547), exactly 46: 34.4% (122) — no monotonic relation between stated probability and outcome. Since Nov 1, all versions: 2,505 W / 2,520 L (49.85%), matching the task's figure; 0 pushes counted. The 621 OVER picks in the export are all version null, October, legacy map (metadata map: P(over) at +cap = 65.9% on a 20.5 line).

Alt lines: each book line gets its own `buildEdgeRow` with that line (`mlPredictionService.js:513-523`), scored in the same Python call; `scoreBookEdges` (`bestBetService.js:84-150`) maps each residual through the same capped/clamped map and requires model probability >= 0.524 and EV > 0. Nothing enforces that residuals be consistent across lines of one prop (the booster is not monotone in `line`), and alt-line residuals are not stored, so they cannot be graded.

## Q6. Does the per-prop model_value feed the edge model?

No. `predictProps` (`mlPredictionService.js:501-546`) builds edge rows from `buildMLFeatures` output + prop + line + context; the per-prop predictions (`result.predictions`) are not part of the rows. In `finalizePrediction` the recent-form blend, matchup adjustment and learned bias are applied to `rawPrediction` (lines 927-956) and then discarded when `useEdge` (line 965): `finalPredictedValue = features.vegasLine + edgeResidual` (983), and the probability comes from the map (986). `rawPrediction` survives only as `model_value` / `pre_anchor_value` (1050-1051) and as an input to `buildPickFactors` (display). Hence the weekly per-prop retrain on the server cannot change a single pick.

## Q7. What test_edge_lockstep.mjs verifies, and does it pass

Ran `node backend/ml/test_edge_lockstep.mjs` (read-only; it writes only a temp case file): output "features identical in JS and Python: 37 checked", "edge model (86 features, families ["opponent"]) scored the row: residual 0.104", "OK", exit 0.

It verifies, on a synthetic 14-game fixture (`test_edge_lockstep.mjs:26-72`): `buildEdgeRow` returns a row whose 37 derived/context features equal `edge_features.derived_features` recomputed in Python from the same inputs (`edge_features.py:_check`, 197-218); `opponentContext` counts 6 opponent games before the date and ignores the same-day game; `min_under25_share_10` = 0.2; `summarizeMarket` fields (n_books 4, priced 2, pinnacle 25.5); `teammates_out_key` = 1; every row value is finite or null; `predict_xgboost.py` scores the row without a missing-feature error and every `feature_names` entry is present in the JS row.

It does not verify: the base features against the training rows' semantics (Python receives the JS `feature_vector` as given, line 95-96), so the rest-feature skew above is invisible to it; the cap, the map, the clamp or the pick thresholds; that live `edge_context`/`market` stored on rows equals what `Backfill`/`load_rows` reconstruct; or anything about model quality.

## Live record this season (context for the above)

39,458 graded edge rows (Oct 20 - Dec 16); realised over rate 47.9%; mean(actual - line) +0.11; mean stored (capped) residual +0.27; stored residual negative on 34.5% of rows; 8.3% of rows sit at the cap.

Sign agreement of the stored residual with the outcome by |r|: [0,0.5) 49.2% (n=17,529); [0.5,1) 49.6% (11,245); [1,1.5) 49.9% (6,198); [1.5,2) 47.1% (2,533); [2,3) 50.2% (1,562); >=3 53.9% (384; r>0 hit 47.0%, r<0 hit 57.5%).

By period (game date):

| period | n | over rate | r<0: under hit | r<=-1: under hit | r>0: over hit | UNDER picks: hit (n) |
|---|---|---|---|---|---|---|
| Oct 20-31 | 8,308 | 0.468 | 0.556 | 0.624 | 0.480 | 0.676 (176) |
| Nov 1-15 | 11,069 | 0.469 | 0.515 | 0.519 | 0.461 | 0.490 (1,143) |
| Nov 16-30 | 10,728 | 0.490 | 0.520 | 0.502 | 0.496 | 0.519 (2,027) |
| Dec 1-16 | 9,346 | 0.487 | 0.499 | 0.514 | 0.480 | 0.482 (1,855) |

UNDER picks by prop (clamp1): assists 52.9% (378), threes 53.1% (213), pra 49.8% (900), pa 49.2% (687), ra 49.2% (530), points 48.7% (661), rebounds 48.7% (517), pr 48.6% (773).

---

## Findings (most severe first)

1. [critical, observed] The edge retrain loop has never delivered: all 8 weekly `model-grading.yml` runs failed at PR creation ("GitHub Actions is not permitted to create or approve pull requests"); production runs the 2026-10-19 model trained on last season's final three months (commit f1f2549 per `/api/health`).
2. [critical, observed] The feature set carries no transferable signal: live sign accuracy 49.5% (49.7% at |r|>=1) on 39,458 rows, declining by month; every this-season candidate on the retrain branches is 49-50% held-out with MAE worse than the line and a flat residual->probability map. More data has not helped (19.7k -> 25.0k -> 39.2k rows: 52.5% -> 49.4% -> 50.4% at |r|>=1).
3. [high, observed] The live probability map is frozen on an early-season regime (fitted Oct 20-31, when negative residuals went under 55.6-62.4%) that disappeared by November (49.9-52.0%). Combined with the 46 threshold it turns residuals of -0.3 into picks and produces a 49.6% record on 4,659 picks.
4. [high, observed] Overs are structurally impossible: with the live coefficients and the 15% cap, P(over) at +cap is 49.2-55.7% for lines 4.5-40.5; 56 would need +4.2..+6.3. Every pick the site has issued since 2026-10-31 is an UNDER by construction, not by evidence.
5. [high, observed] The promotion gate is relative only (`train_edge_model.py:543-544`); candidates at 49.4% and 50.4% held-out sign accuracy were "promoted" because the incumbent was lower. Nothing requires beating 52.4% (break-even) or the always-under base rate (52.1%).
6. [medium, observed] Train/serve skew on the live model's inputs: (a) rest features changed meaning between the archive training rows and serving (`days_rest`/`is_back_to_back`/`games_in_last_week`); live `is_back_to_back` under-detects back-to-backs by ~40% (9.0% vs 15.6%), plausibly a UTC `commence_time` vs local game-log date offset in `buildMLFeatures` (`mlPredictionService.js:65-76`); (b) `opp_games_n` range 63-104 in training vs 0-27 live; (c) production's team-stats file lags (311 vs 383 games this season), so 87.8% of live rows' opponent features differ from a full recompute. Re-scoring with corrected rest features does not change accuracy (49.7%), so these are hygiene, not the root cause.
7. [medium, observed] The weekly workflow would ship a map fitted on the incumbent's stored residuals (`recalibrate_probability_map.py:99-106`) alongside a different candidate model, and the server prefers that file over the candidate's own map (`mlPredictionService.js:403-406`).
8. [medium, observed] The validation that justified shipping (59.7% at |r|>=1) was same-season, same-players (140/143), late-April/playoff rows; the training targets were measured against lines 0-8 days old (two-thirds >= 1 day) whereas live picks face near-closing lines. [suspected] Both inflate the apparent edge and explain the non-transfer.
9. [low, observed] No leakage of consequence: 0 rows with the target game in the feature window; 38 rows (0.155%) revised <=36 min after tip; 21 archive duplicates (0.07%); none live.
10. [low, observed] `recalibrate_probability_map.py` grades picks at 56/44 while the live under threshold is 46; `plus_minus_avg_10` is constant 0 at serve time (harmless, excluded).
11. [info, observed] `test_edge_lockstep.mjs` passes and checks derived/context parity only; it cannot catch base-feature semantic drift or map/cap behaviour.

## Recommendations (for the team; this audit changed nothing)

1. Unblock or replace the delivery path: enable "Allow GitHub Actions to create and approve pull requests" in repo Settings -> Actions, or have the workflow push the branch and notify instead. Do NOT merge the existing `model/edge-retrain-*` branches as-is: their candidates are at chance.
2. Add an absolute floor to `promote()`: require held-out sign accuracy at |r|>=1 above break-even (>=0.524, ideally with a confidence bound) AND log loss below the constant-base-rate model (0.6922 for a 47.9% over rate). Without a floor the gate certifies coin flips.
3. Stop issuing picks from the frozen Oct-31 map. Either refit the map weekly on a trailing window and apply the same floor (the 12-15 refit yields essentially no picks, which is the honest answer), or raise the under threshold until picks are supported by trailing data.
4. Treat the current feature set as exhausted: 39k this-season rows with opponent+season context still give 50%. The information that could beat a near-closing line is not in rolling box-score averages. Candidates worth testing with the data already stored on every row: the market family (`over_prob_novig`, `line_minus_mean`, `pinnacle_minus_line`, line movement from `first_prediction` to `closing`), minutes/injury risk, and a target defined against the closing line (36,202 rows have `closing`). Evaluate against CLV, not only hit rate.
5. Make the validation honest for the question being asked: hold out by player-game (all 8 props together), by week, and report the always-under baseline (52.1%) next to the model; never ship on a same-season playoff slice again.
6. Fix the hygiene items so they stop confounding future experiments: rest features (use the local game date, not UTC `commence_time`, for day arithmetic), `opp_games_n` scaling or dropping, and the production team-stats refresh (311 of ~385 games present); make the map refit use the candidate's residuals when a candidate is promoted.
7. Extend the lockstep test to score a real stored row end-to-end (features -> residual -> capped -> map -> pick) and to compare `is_back_to_back`/`days_rest` against the schedule for a fixture with a late tip.

## Open questions

- Why does production's team-stats refresh stop at 311 games for 2026-27 while a local refresh reaches 383 minutes later (ESPN schedule fetch failures per team? volume write issue?). `/api/health` only reports counts.
- How much of the archive's held-out edge was stale-line value: measure line movement between `created_at` and tip for archive rows (needs historical odds; the `odds_history` cache in the interesting-nobel worktree may cover it).
- Did the Oct 20-31 under edge come from the model or from the market's early-season mispricing (would an "always under" rule have hit the same 55.6%)? The realised over rate was 46.8% in that window, so the all-under baseline alone was 53.2%.
- Why do candidates trained only on this season (with opponent+season context) still land at 50%: is the target simply unpredictable at this horizon with these features, or is the per-row noise (8 correlated props, pooled model) hiding a prop-specific signal? A per-prop ablation on the 39k live rows with a player-game-grouped split would answer this.
