# Extra features: definitions, coverage, look-ahead check, sanity tables

Built by `backend/ml/research/extra_features.py` on 2026-12-16 from `dataset.pkl` (69,155 rows), `backfill_gamelogs.json` (413 players after merging duplicate spellings) and `team_game_stats.json`. Output `backend/data/research/dataset_plus.pkl` (same rows and order, 40 new columns), coverage in `backend/ml/research/results/extra_features_coverage.json`.

All tables below use **dev rows only** (nights <= 2026-12-02). No outcome of the locked test block (nights >= 2026-12-03) was read; only the coverage counts include it.

## 1. Definitions

Every column is pre-tip: fv_*/mkt_*/first_*/model_value from the stored row, plus game-log and team windows that end strictly before `night`. Forbidden inputs (actual, over, push, resid, pick_hit, evaluated_at, updated_at, cl_*) are not read.

| column | definition |
|---|---|
| stat_avg_3 / stat_avg_5 / stat_avg_10 | sum over the prop's parts of fv_{part}_avg_k (last k played games, any season; combos sum pts/reb/ast parts) |
| stat_avg_season | sum of fv_{part}_avg_season = the last 50 played games (spans seasons and playoffs; see features.md) |
| stat_std_10 | fv_{part}_std_10 for single stats; combos: sqrt(sum of squared part stds) (independence approximation, understates if parts co-move) |
| cur_season_stat_avg | sum of fv_cur_season_{part}_avg (this season's games only; stored since 2026-10-25, live rows only) |
| stat_per_min_10 | stat_avg_10 / fv_min_avg_10 (equals fv_pts_per_min_10 / fv_reb_per_min_10 for points / rebounds) |
| proj_minutes_rate | fv_min_avg_3 * stat_per_min_10: the 10-game per-minute rate applied to the last-3-game minutes (fv_min_avg_10 * rate reproduces stat_avg_10 exactly, so recent minutes are used) |
| gap_avg3 / gap_avg5 / gap_avg10 / gap_season / gap_cur_season / gap_model / gap_minutes_rate | (value - line) / line for the value named; gap_model uses the per-prop model_value (live rows only) |
| days_since_last_played | uncapped days from night to the player's last ESPN game with min > 0 dated strictly before night (backfill_gamelogs.json, names normalised, duplicate spellings merged) |
| last_game_minutes | minutes in that last played game |
| games_last_7d / games_last_14d | player games with min > 0 dated in [night-7, night) / [night-14, night) |
| team_resolved | row `team` when stored (live rows), else the team of the player's last logged game before night (ESPN event id + opponent matched to team_game_stats.json) |
| team_games_last_7d / team_games_last_14d | team_resolved's games in the same windows (team_game_stats.json, all three seasons) |
| team_days_since_last_game | days from night to the team's last game before night |
| games_missed_7d / games_missed_14d | max(0, team games - player games) in the window |
| games_missed_since_last_played | team games dated strictly between the player's last played game and night (0 = he played the team's last game) |
| returner_flag | 1 when days_since_last_played >= 8 or games_missed_14d >= 2 (contract definition; note it is 1 for everyone in the opening week and after the All-Star break, use games_missed_since_last_played to separate) |
| season_games_played | the player's logged games (any minutes) in the night's season (Jul-Jun) dated before night |
| share_cur_season_10 | share of the last 10 logged games before night that fall in the night's season |
| mkt_gap_mean | (line - mkt_line_mean) / line: the stored book's line vs the pick-time consensus mean |
| pinnacle_gap / has_pinnacle | (mkt_pinnacle_line - line) / line; has_pinnacle = 1 when a Pinnacle line was stored |
| is_dfs_book | 1 when mkt_bookmaker_key is prizepicks / underdog / pick6 or the row has no two-way odds; NaN when no market block at all |
| first_line / first_gap / first_p | first_betting_line; (first_line - line) / line (how the line moved between the first look and the stored prediction); first_over_probability / 100. Present only on revised live rows |
| hours_first_to_tip | hours from the first prediction (first_at, else created_at, identical on every row) to commence_time; live rows only |
| hours_first_to_stored | NOT COMPUTED (all NaN): hours from first look to the stored revision would need updated_at, which the rules list as forbidden. Use hours_first_to_tip |
| zero_heavy | 1 when prop_type in (threes, assists, rebounds) and line <= 2.5 |
| line_bucket | string bucket of line: <=2.5, 3-5.5, 6-9.5, 10-14.5, 15-19.5, 20-24.5, 25-29.5, 30+ |

Name matching mirrors `scripts/joinHistoricalOdds.mjs normalizeName` (lowercase, accents and punctuation stripped, Jr/Sr/II/III/IV/V dropped). Duplicate spellings merged in the game-log cache: 5 players (R.J. Barrett / RJ Barrett; Jabari Smith Jr / Jabari Smith Jr.; Tim Hardaway Jr / Tim Hardaway Jr.; Kelly Oubre Jr / Kelly Oubre Jr.; Michael Porter Jr / Michael Porter Jr.).

Combo consistency: max |fv_{combo}_avg_10 - sum of parts| = pra 0.00e+00, pr 0.00e+00, pa 0.00e+00, ra 0.00e+00.

## 2. Coverage (share of rows non-NaN)

| column | live dev | live test | archive | all |
|---|---|---|---|---|
| stat_avg_3 | 1.000 | 1.000 | 1.000 | 1.000 |
| stat_avg_5 | 1.000 | 1.000 | 1.000 | 1.000 |
| stat_avg_10 | 1.000 | 1.000 | 1.000 | 1.000 |
| stat_avg_season | 1.000 | 1.000 | 1.000 | 1.000 |
| stat_std_10 | 1.000 | 1.000 | 1.000 | 1.000 |
| cur_season_stat_avg | 0.870 | 0.999 | 0.000 | 0.511 |
| stat_per_min_10 | 1.000 | 1.000 | 1.000 | 1.000 |
| proj_minutes_rate | 1.000 | 1.000 | 1.000 | 1.000 |
| gap_avg3 | 1.000 | 1.000 | 1.000 | 1.000 |
| gap_avg5 | 1.000 | 1.000 | 1.000 | 1.000 |
| gap_avg10 | 1.000 | 1.000 | 1.000 | 1.000 |
| gap_season | 1.000 | 1.000 | 1.000 | 1.000 |
| gap_cur_season | 0.870 | 0.999 | 0.000 | 0.511 |
| gap_model | 1.000 | 1.000 | 0.000 | 0.571 |
| gap_minutes_rate | 1.000 | 1.000 | 1.000 | 1.000 |
| days_since_last_played | 0.990 | 0.994 | 0.993 | 0.992 |
| last_game_minutes | 0.990 | 0.994 | 0.993 | 0.992 |
| games_last_7d | 0.991 | 0.994 | 0.993 | 0.992 |
| games_last_14d | 0.991 | 0.994 | 0.993 | 0.992 |
| team_resolved | 1.000 | 1.000 | 0.953 | 0.980 |
| team_games_last_7d | 1.000 | 1.000 | 0.953 | 0.980 |
| team_games_last_14d | 1.000 | 1.000 | 0.953 | 0.980 |
| team_days_since_last_game | 1.000 | 1.000 | 0.953 | 0.980 |
| games_missed_7d | 0.991 | 0.994 | 0.953 | 0.975 |
| games_missed_14d | 0.991 | 0.994 | 0.953 | 0.975 |
| games_missed_since_last_played | 0.990 | 0.994 | 0.953 | 0.975 |
| returner_flag | 0.991 | 0.994 | 0.993 | 0.992 |
| season_games_played | 0.991 | 0.994 | 0.993 | 0.992 |
| share_cur_season_10 | 0.990 | 0.994 | 0.993 | 0.992 |
| mkt_gap_mean | 1.000 | 1.000 | 0.992 | 0.997 |
| pinnacle_gap | 0.160 | 0.114 | 0.028 | 0.098 |
| has_pinnacle | 1.000 | 1.000 | 1.000 | 1.000 |
| is_dfs_book | 1.000 | 1.000 | 0.992 | 0.997 |
| first_line | 0.647 | 0.510 | 0.000 | 0.354 |
| first_gap | 0.647 | 0.510 | 0.000 | 0.354 |
| first_p | 0.647 | 0.510 | 0.000 | 0.354 |
| hours_first_to_tip | 1.000 | 1.000 | 0.000 | 0.571 |
| hours_first_to_stored | 0.000 | 0.000 | 0.000 | 0.000 |
| zero_heavy | 1.000 | 1.000 | 1.000 | 1.000 |
| line_bucket | 1.000 | 1.000 | 1.000 | 1.000 |

## 3. Look-ahead validation

- Rows: 69,155; players missing from the game-log cache: 527.
- Rows whose player log has a game dated ON `night`: **68,605** (live 39,115, archive 29,490). That game is the graded game itself (grading voids DNPs, so nearly every graded row has one). It is excluded from every window: all windows are built with `searchsorted(night, side="left")`, i.e. dates < night.
- Assertion: rows using a player game dated on/after night = **0**; rows using a team game dated on/after night = **0**. passed: every player and team window ends strictly before night.
- Alignment with the stored vectors: the cache window "last 10 logged games before night" reproduces `fv_pts_avg_10` exactly on 99.8% of 39,106 live rows (`fv_min_avg_10`: 99.3%); a further 0.0% match the window shifted one game back, i.e. the stored vector was built before the player's most recent game (prediction stored before the previous night's game finished). Archive: 92.5% exact, 0.3% one game back, of 29,487.
- Team: row `team` and the inferred team (last logged game, event id + opponent) agree on 99.37% of 38,791 live rows with both; 28,286 rows (archive) take the inferred team; 67,761 of 69,155 rows have a team.

## 4. Sanity tables (live dev rows, nights 2026-10-20..2026-12-02)

`under%` = realised under rate (pushes excluded); `cl.SE%` = cluster-robust SE with cluster = player + night; `n_eff` = effective n implied by that SE; `mkt P(under)%` = mean pick-time no-vig P(under) on priced rows; `under - mkt` = realised under rate on priced rows minus the market's, in points (what the market did not price); `old model P(under)%` = 1 - over_probability/100; `model_value gap%` = mean gap_model x 100.

### 4a. By returner_flag

| bucket | n | clusters | under% | cl.SE% | n_eff | priced n | under% (priced) | mkt P(under)% | under - mkt (pts) | old model P(under)% | model_value gap% |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 0.0 | 26647 | 3724 | 52.107 | 0.576 | 7519.908 | 23903 | 52.115 | 50.374 | 1.741 | 51.725 | 6.108 |
| 1.0 | 4755 | 690 | 53.523 | 1.342 | 1381.955 | 4211 | 53.716 | 50.302 | 3.415 | 50.567 | 4.561 |
| NaN | 272 | 44 | 51.838 | 4.835 | 106.796 | 241 | 51.867 | 51.274 | 0.593 | 51.025 | -0.906 |

### 4b. By returner kind (team break vs games actually missed)

| bucket | n | clusters | under% | cl.SE% | n_eff | priced n | under% (priced) | mkt P(under)% | under - mkt (pts) | old model P(under)% | model_value gap% |
|---|---|---|---|---|---|---|---|---|---|---|---|
| not returner | 26647 | 3724 | 52.107 | 0.576 | 7519.908 | 23903 | 52.115 | 50.374 | 1.741 | 51.725 | 6.108 |
| returner: team break (no games missed) | 3389 | 486 | 52.729 | 1.618 | 952.400 | 2996 | 53.238 | 50.398 | 2.840 | 50.939 | 4.631 |
| returner: missed team games | 1366 | 204 | 55.490 | 2.385 | 434.202 | 1215 | 54.897 | 50.065 | 4.832 | 49.642 | 4.388 |
| NaN | 272 | 44 | 51.838 | 4.835 | 106.796 | 241 | 51.867 | 51.274 | 0.593 | 51.025 | -0.906 |

### 4c. By days_since_last_played bucket

| bucket | n | clusters | under% | cl.SE% | n_eff | priced n | under% (priced) | mkt P(under)% | under - mkt (pts) | old model P(under)% | model_value gap% |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 5452 | 766 | 51.394 | 1.291 | 1497.867 | 4927 | 51.918 | 50.485 | 1.433 | 51.788 | 3.832 |
| 2 | 15457 | 2172 | 52.054 | 0.753 | 4405.761 | 13792 | 52.016 | 50.390 | 1.625 | 51.657 | 6.859 |
| 3 | 6710 | 940 | 51.699 | 1.161 | 1853.878 | 6056 | 51.750 | 50.292 | 1.459 | 51.971 | 5.881 |
| 4-5 | 1595 | 225 | 54.734 | 2.269 | 481.086 | 1383 | 54.158 | 50.224 | 3.934 | 51.808 | 6.540 |
| 6-7 | 268 | 40 | 59.328 | 5.079 | 93.555 | 235 | 59.149 | 50.093 | 9.056 | 52.609 | 4.539 |
| 8-14 | 189 | 29 | 60.317 | 6.591 | 55.097 | 169 | 62.130 | 49.567 | 12.563 | 51.754 | 4.899 |
| 15-30 | 62 | 9 | 56.452 | 13.102 | 14.321 | 57 | 56.140 | 50.585 | 5.555 | 51.335 | 17.527 |
| 31+ | 1637 | 229 | 55.956 | 2.206 | 506.374 | 1463 | 55.502 | 50.252 | 5.250 | 47.723 | 2.834 |
| NaN | 304 | 48 | 51.645 | 4.641 | 115.932 | 273 | 51.648 | 51.180 | 0.468 | 50.253 | -1.485 |

### 4d. By games_missed_since_last_played

| bucket | n | clusters | under% | cl.SE% | n_eff | priced n | under% (priced) | mkt P(under)% | under - mkt (pts) | old model P(under)% | model_value gap% |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 0 | 29391 | 4123 | 52.087 | 0.549 | 8291.466 | 26300 | 52.152 | 50.387 | 1.765 | 51.631 | 6.011 |
| 1 | 970 | 132 | 55.052 | 2.846 | 305.521 | 885 | 54.350 | 49.915 | 4.435 | 51.752 | 3.047 |
| 2 | 252 | 42 | 57.540 | 5.796 | 72.717 | 219 | 53.881 | 49.706 | 4.176 | 50.970 | 4.902 |
| 3-5 | 334 | 50 | 56.886 | 4.912 | 101.641 | 303 | 57.426 | 49.969 | 7.457 | 49.725 | 4.922 |
| 6+ | 423 | 63 | 55.792 | 4.453 | 124.375 | 375 | 57.067 | 50.485 | 6.582 | 47.773 | 5.134 |
| NaN | 304 | 48 | 51.645 | 4.641 | 115.932 | 273 | 51.648 | 51.180 | 0.468 | 50.253 | -1.485 |

### 4e. By games_missed_14d

| bucket | n | clusters | under% | cl.SE% | n_eff | priced n | under% (priced) | mkt P(under)% | under - mkt (pts) | old model P(under)% | model_value gap% |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 0 | 23699 | 3304 | 52.521 | 0.609 | 6728.066 | 21260 | 52.573 | 50.405 | 2.168 | 51.342 | 5.844 |
| 1 | 4535 | 639 | 51.334 | 1.397 | 1279.371 | 4064 | 50.935 | 50.167 | 0.768 | 52.290 | 6.006 |
| 2 | 1762 | 252 | 50.454 | 2.226 | 504.419 | 1568 | 50.319 | 50.300 | 0.019 | 52.230 | 4.372 |
| 3+ | 1406 | 219 | 54.481 | 2.519 | 390.974 | 1222 | 55.892 | 50.373 | 5.519 | 51.792 | 7.844 |
| NaN | 272 | 44 | 51.838 | 4.835 | 106.796 | 241 | 51.867 | 51.274 | 0.593 | 51.025 | -0.906 |

### 4f. Archive rows (Mar-Jun 2026), by days_since_last_played bucket

| bucket | n | clusters | under% | cl.SE% | n_eff | priced n | under% (priced) | mkt P(under)% | under - mkt (pts) | old model P(under)% | model_value gap% |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | 5014 | 730 | 51.795 | 1.332 | 1407.115 | 4887 | 51.811 | 50.429 | 1.382 | 48.640 |  |
| 2 | 14322 | 2090 | 52.311 | 0.792 | 3972.060 | 14085 | 52.183 | 50.502 | 1.681 | 47.680 |  |
| 3 | 6672 | 959 | 51.739 | 1.158 | 1861.965 | 6633 | 51.726 | 50.491 | 1.235 | 47.788 |  |
| 4-5 | 2023 | 291 | 52.743 | 2.051 | 592.422 | 2003 | 52.671 | 50.478 | 2.193 | 48.094 |  |
| 6-7 | 604 | 88 | 52.318 | 3.392 | 216.852 | 592 | 51.689 | 50.517 | 1.172 | 45.671 |  |
| 8-14 | 709 | 102 | 56.841 | 3.267 | 229.796 | 657 | 56.469 | 50.485 | 5.984 | 47.074 |  |
| 15-30 | 102 | 15 | 43.137 | 9.937 | 24.840 | 101 | 43.564 | 50.399 | -6.834 | 40.024 |  |
| 31+ | 41 | 7 | 46.341 | 13.559 | 13.525 | 41 | 46.341 | 50.388 | -4.046 | 32.039 |  |
| NaN | 210 | 35 | 62.381 | 5.876 | 67.970 | 198 | 63.636 | 50.197 | 13.439 | 51.373 |  |

### 4g. By is_dfs_book and zero_heavy (live dev)

| bucket | n | clusters | under% | cl.SE% | n_eff | priced n | under% (priced) | mkt P(under)% | under - mkt (pts) | old model P(under)% | model_value gap% |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 0.0 | 27768 | 4304 | 52.319 | 0.550 | 8237.565 | 27768 | 52.319 | 50.380 | 1.939 | 51.605 | 5.401 |
| 1.0 | 3902 | 2034 | 52.281 | 1.012 | 2435.325 | 587 | 53.833 | 49.961 | 3.872 | 51.116 | 8.767 |
| NaN | 4 | 2 | 75.000 | 8.839 | 24.000 | 0 |  |  |  | 52.175 | 6.222 |

| bucket | n | clusters | under% | cl.SE% | n_eff | priced n | under% (priced) | mkt P(under)% | under - mkt (pts) | old model P(under)% | model_value gap% |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 0.0 | 25268 | 4445 | 52.454 | 0.575 | 7532.163 | 22781 | 52.482 | 50.165 | 2.317 | 51.669 | 2.661 |
| 1.0 | 6406 | 3985 | 51.780 | 0.651 | 5897.558 | 5574 | 51.812 | 51.212 | 0.600 | 51.053 | 18.260 |

## 5. Which new columns look informative on dev (conditional on the market)

Live dev rows with a two-way price and no push. Each row fits `logit P(over) = a + b*logit(mkt no-vig over) + c*z(column)` with a cluster-robust sandwich (cluster = player + night); `coef per SD` is c for a one-SD move of the column (positive = more OVER than the price implies), `cluster z` its z-score. A screen, not a model: 20+ columns are tested, so |z| < 2.5 is noise-compatible, and several columns are near-copies of one another.

| column | n | coef per SD | cluster z | market slope | note |
|---|---|---|---|---|---|
| gap_model | 28355 | 0.079 | 4.012 | 0.672 |  |
| gap_avg10 | 28355 | 0.070 | 3.455 | 0.706 |  |
| gap_minutes_rate | 28355 | 0.070 | 3.436 | 0.711 |  |
| gap_avg5 | 28355 | 0.050 | 2.636 | 0.765 |  |
| gap_cur_season | 24778 | 0.054 | 2.614 | 0.738 |  |
| gap_avg3 | 28355 | 0.048 | 2.584 | 0.782 |  |
| gap_season | 28355 | 0.052 | 2.397 | 0.742 |  |
| zero_heavy | 28355 | 0.025 | 2.164 | 0.862 |  |
| season_games_played | 28114 | 0.038 | 1.733 | 0.837 |  |
| pinnacle_gap | 5057 | -0.057 | -1.608 | 0.831 |  |
| share_cur_season_10 | 28082 | 0.035 | 1.572 | 0.838 |  |
| days_since_last_played | 28082 | -0.031 | -1.449 | 0.842 |  |
| team_days_since_last_game | 28355 | -0.031 | -1.447 | 0.853 |  |
| first_p | 19571 | -0.035 | -1.405 | 0.797 |  |
| stat_std_10 | 28355 | -0.020 | -1.234 | 0.862 |  |
| first_line | 19571 | -0.025 | -1.233 | 0.810 |  |
| stat_avg_5 | 28355 | -0.020 | -1.184 | 0.861 |  |
| stat_avg_3 | 28355 | -0.019 | -1.125 | 0.861 |  |
| returner_flag | 28114 | -0.024 | -1.088 | 0.842 |  |
| mkt_gap_mean | 28355 | 0.015 | 1.043 | 0.891 |  |
| games_last_14d | 28114 | 0.020 | 0.915 | 0.840 |  |
| stat_per_min_10 | 28355 | -0.013 | -0.882 | 0.859 |  |
| stat_avg_season | 28355 | -0.014 | -0.851 | 0.858 |  |
| team_games_last_14d | 28355 | 0.017 | 0.784 | 0.851 |  |
| cur_season_stat_avg | 24778 | -0.014 | -0.770 | 0.857 |  |
| proj_minutes_rate | 28355 | -0.013 | -0.758 | 0.858 |  |
| is_dfs_book | 28355 | -0.011 | -0.753 | 0.853 |  |
| stat_avg_10 | 28355 | -0.011 | -0.644 | 0.857 |  |
| team_games_last_7d | 28355 | 0.011 | 0.503 | 0.852 |  |
| hours_first_to_tip | 28355 | -0.009 | -0.426 | 0.853 |  |
| games_missed_14d | 28114 | -0.009 | -0.416 | 0.842 |  |
| has_pinnacle | 28355 | 0.005 | 0.413 | 0.851 |  |
| last_game_minutes | 28082 | 0.008 | 0.387 | 0.841 |  |
| games_last_7d | 28114 | 0.008 | 0.357 | 0.841 |  |
| games_missed_since_last_played | 28082 | -0.004 | -0.196 | 0.841 |  |
| games_missed_7d | 28114 | 0.003 | 0.143 | 0.841 |  |
| first_gap | 19571 | 0.000 | 0.005 | 0.801 |  |
| (market only) | 28355 |  |  | 0.852 | market logit slope 0.852 (z 13.1) |

### 5b. Quintile tables for the leading columns (live dev)

**gap_avg10**

| bucket | n | clusters | under% | cl.SE% | n_eff | priced n | under% (priced) | mkt P(under)% | under - mkt (pts) | old model P(under)% | model_value gap% |
|---|---|---|---|---|---|---|---|---|---|---|---|
| (-1.001, -0.153] | 6334 | 2286 | 54.926 | 1.001 | 2469.348 | 5608 | 55.189 | 52.885 | 2.304 | 51.368 | -12.749 |
| (-0.153, -0.0419] | 6342 | 2546 | 53.974 | 0.939 | 2818.439 | 5833 | 54.003 | 51.035 | 2.968 | 52.042 | -2.462 |
| (-0.0419, 0.0462] | 6349 | 2712 | 52.418 | 0.935 | 2853.250 | 5805 | 52.713 | 50.366 | 2.347 | 52.234 | 3.019 |
| (0.0462, 0.171] | 6319 | 2692 | 52.856 | 0.926 | 2906.146 | 5662 | 52.985 | 49.802 | 3.183 | 51.889 | 8.864 |
| (0.171, 2.8] | 6330 | 2567 | 47.409 | 0.973 | 2635.134 | 5447 | 46.613 | 47.670 | -1.057 | 50.189 | 32.448 |

**gap_model**

| bucket | n | clusters | under% | cl.SE% | n_eff | priced n | under% (priced) | mkt P(under)% | under - mkt (pts) | old model P(under)% | model_value gap% |
|---|---|---|---|---|---|---|---|---|---|---|---|
| (-1.001, -0.102] | 6336 | 2352 | 55.508 | 0.973 | 2610.328 | 5710 | 55.622 | 52.906 | 2.716 | 51.736 | -20.823 |
| (-0.102, -0.0093] | 6337 | 2778 | 53.827 | 0.879 | 3217.345 | 5850 | 53.983 | 51.159 | 2.824 | 52.214 | -5.318 |
| (-0.0093, 0.0667] | 6459 | 3020 | 53.213 | 0.839 | 3536.655 | 5867 | 53.741 | 50.643 | 3.098 | 51.963 | 2.844 |
| (0.0667, 0.186] | 6211 | 2873 | 51.811 | 0.878 | 3238.660 | 5503 | 51.572 | 49.702 | 1.870 | 51.473 | 11.986 |
| (0.186, 4.4] | 6331 | 2700 | 47.196 | 0.915 | 2975.860 | 5425 | 46.433 | 47.238 | -0.805 | 50.327 | 40.599 |

**gap_season**

| bucket | n | clusters | under% | cl.SE% | n_eff | priced n | under% (priced) | mkt P(under)% | under - mkt (pts) | old model P(under)% | model_value gap% |
|---|---|---|---|---|---|---|---|---|---|---|---|
| (-1.001, -0.124] | 6333 | 1938 | 55.029 | 1.045 | 2267.605 | 5670 | 55.044 | 52.902 | 2.142 | 52.001 | -12.459 |
| (-0.124, -0.0157] | 6337 | 2366 | 52.785 | 0.981 | 2590.595 | 5792 | 53.194 | 51.143 | 2.051 | 52.573 | -2.864 |
| (-0.0157, 0.0708] | 6339 | 2465 | 51.854 | 0.935 | 2853.057 | 5777 | 51.809 | 50.506 | 1.302 | 52.171 | 1.833 |
| (0.0708, 0.2] | 6329 | 2533 | 53.231 | 0.942 | 2803.311 | 5663 | 53.611 | 49.693 | 3.918 | 50.925 | 9.263 |
| (0.2, 3.76] | 6336 | 2280 | 48.690 | 1.016 | 2420.564 | 5453 | 47.919 | 47.481 | 0.438 | 50.052 | 33.304 |

**gap_minutes_rate**

| bucket | n | clusters | under% | cl.SE% | n_eff | priced n | under% (priced) | mkt P(under)% | under - mkt (pts) | old model P(under)% | model_value gap% |
|---|---|---|---|---|---|---|---|---|---|---|---|
| (-1.001, -0.148] | 6335 | 2260 | 55.501 | 1.011 | 2415.890 | 5688 | 56.013 | 52.803 | 3.210 | 51.280 | -11.970 |
| (-0.148, -0.0356] | 6336 | 2544 | 52.415 | 0.945 | 2792.649 | 5795 | 52.442 | 51.000 | 1.441 | 51.872 | -1.326 |
| (-0.0356, 0.0588] | 6334 | 2697 | 53.300 | 0.914 | 2978.313 | 5703 | 53.551 | 50.423 | 3.128 | 52.120 | 3.208 |
| (0.0588, 0.188] | 6334 | 2658 | 52.510 | 0.937 | 2839.117 | 5693 | 52.644 | 49.795 | 2.849 | 51.915 | 8.597 |
| (0.188, 3.204] | 6335 | 2567 | 47.861 | 0.980 | 2597.941 | 5476 | 46.896 | 47.725 | -0.829 | 50.537 | 30.572 |

**mkt_gap_mean**

| bucket | n | clusters | under% | cl.SE% | n_eff | priced n | under% (priced) | mkt P(under)% | under - mkt (pts) | old model P(under)% | model_value gap% |
|---|---|---|---|---|---|---|---|---|---|---|---|
| (-1.835, -0.0286] | 6354 | 2882 | 49.433 | 0.869 | 3309.950 | 6288 | 49.475 | 46.803 | 2.672 | 51.297 | 12.965 |
| (-0.0286, 0.0] | 20046 | 4439 | 52.609 | 0.565 | 7813.593 | 16834 | 52.691 | 50.627 | 2.064 | 51.518 | 6.368 |
| (0.0, 0.6] | 5270 | 2499 | 54.668 | 0.968 | 2642.079 | 5233 | 54.710 | 53.835 | 0.876 | 51.943 | -4.906 |

**first_gap**

| bucket | n | clusters | under% | cl.SE% | n_eff | priced n | under% (priced) | mkt P(under)% | under - mkt (pts) | old model P(under)% | model_value gap% |
|---|---|---|---|---|---|---|---|---|---|---|---|
| (-0.668, -0.069] | 4183 | 1871 | 54.937 | 1.131 | 1936.363 | 3982 | 54.872 | 53.013 | 1.859 | 51.761 | -6.593 |
| (-0.069, 0.0] | 9894 | 3244 | 52.365 | 0.769 | 4217.299 | 9483 | 52.104 | 50.366 | 1.738 | 51.707 | 3.469 |
| (0.0, 0.069] | 2354 | 1284 | 52.251 | 1.489 | 1124.672 | 2271 | 52.268 | 49.129 | 3.138 | 52.366 | 2.180 |
| (0.069, 4.0] | 4077 | 1930 | 49.742 | 1.129 | 1962.366 | 3835 | 49.570 | 47.177 | 2.393 | 51.021 | 16.515 |

**pinnacle_gap**

| bucket | n | clusters | under% | cl.SE% | n_eff | priced n | under% (priced) | mkt P(under)% | under - mkt (pts) | old model P(under)% | model_value gap% |
|---|---|---|---|---|---|---|---|---|---|---|---|
| (-0.668, -0.029] | 1021 | 771 | 56.513 | 1.714 | 836.430 | 1020 | 56.569 | 53.299 | 3.270 | 52.194 | -6.334 |
| (-0.029, 0.0] | 2236 | 1387 | 50.268 | 1.183 | 1785.713 | 2236 | 50.268 | 50.753 | -0.485 | 51.977 | 1.621 |
| (0.0, 0.0755] | 801 | 637 | 51.061 | 2.034 | 604.031 | 801 | 51.061 | 48.904 | 2.157 | 52.977 | 0.961 |
| (0.0755, 2.0] | 1004 | 840 | 51.195 | 1.646 | 922.069 | 1000 | 51.200 | 46.282 | 4.918 | 51.275 | 14.796 |

**days_since_last_played**

| bucket | n | clusters | under% | cl.SE% | n_eff | priced n | under% (priced) | mkt P(under)% | under - mkt (pts) | old model P(under)% | model_value gap% |
|---|---|---|---|---|---|---|---|---|---|---|---|
| (0.999, 2.0] | 20909 | 2938 | 51.882 | 0.650 | 5902.281 | 18719 | 51.990 | 50.415 | 1.575 | 51.691 | 6.069 |
| (2.0, 3.0] | 6710 | 940 | 51.699 | 1.161 | 1853.878 | 6056 | 51.750 | 50.292 | 1.459 | 51.971 | 5.881 |
| (3.0, 319.0] | 3751 | 532 | 55.905 | 1.467 | 1145.132 | 3307 | 55.549 | 50.200 | 5.349 | 50.072 | 4.878 |

**games_missed_since_last_played**

| bucket | n | clusters | under% | cl.SE% | n_eff | priced n | under% (priced) | mkt P(under)% | under - mkt (pts) | old model P(under)% | model_value gap% |
|---|---|---|---|---|---|---|---|---|---|---|---|
| (-0.001, 58.0] | 31370 | 4410 | 52.324 | 0.530 | 8889.478 | 28082 | 52.357 | 50.363 | 1.994 | 51.557 | 5.887 |

**stat_per_min_10**

| bucket | n | clusters | under% | cl.SE% | n_eff | priced n | under% (priced) | mkt P(under)% | under - mkt (pts) | old model P(under)% | model_value gap% |
|---|---|---|---|---|---|---|---|---|---|---|---|
| (-0.001, 0.112] | 6339 | 3936 | 52.548 | 0.653 | 5844.508 | 5600 | 52.661 | 51.763 | 0.898 | 51.150 | 15.301 |
| (0.112, 0.27] | 6329 | 3732 | 51.588 | 0.726 | 4744.633 | 5561 | 51.861 | 50.328 | 1.533 | 51.607 | 4.754 |
| (0.27, 0.48] | 6334 | 3552 | 52.858 | 0.795 | 3943.216 | 5600 | 52.821 | 49.906 | 2.916 | 51.476 | 3.600 |
| (0.48, 0.68] | 6341 | 3634 | 52.452 | 0.851 | 3440.596 | 5778 | 52.388 | 49.958 | 2.430 | 51.281 | 3.790 |
| (0.68, 1.666] | 6331 | 2884 | 52.140 | 0.962 | 2694.838 | 5816 | 52.029 | 49.931 | 2.098 | 52.210 | 1.626 |

**hours_first_to_tip**

| bucket | n | clusters | under% | cl.SE% | n_eff | priced n | under% (priced) | mkt P(under)% | under - mkt (pts) | old model P(under)% | model_value gap% |
|---|---|---|---|---|---|---|---|---|---|---|---|
| (-0.599, 14.098] | 6334 | 1653 | 53.047 | 1.049 | 2264.597 | 5317 | 53.207 | 50.693 | 2.514 | 51.169 | 7.950 |
| (14.098, 18.132] | 6335 | 1478 | 51.318 | 1.089 | 2106.904 | 5927 | 51.443 | 50.522 | 0.920 | 51.698 | 6.052 |
| (18.132, 21.086] | 6336 | 1319 | 51.957 | 1.101 | 2060.321 | 5830 | 51.938 | 50.231 | 1.708 | 51.651 | 5.616 |
| (21.086, 23.102] | 6335 | 1243 | 51.413 | 1.083 | 2128.673 | 5576 | 51.704 | 50.336 | 1.368 | 52.008 | 4.773 |
| (23.102, 94.813] | 6334 | 1047 | 53.852 | 1.117 | 1991.861 | 5705 | 53.550 | 50.092 | 3.457 | 51.197 | 4.689 |

