# Feature engineering audit: the live feature vector

Auditor: features subsystem. Date: 2026-12-16. Read-only audit; nothing was trained or changed.

Scope: `backend/ml/featureEngineering.js`, `backend/ml/mlPredictionService.js` (buildMLFeatures, seasonFeatures, buildEdgeRow, marketFeatures, opponentFeatures, riskFeatures), `backend/services/nbaApiService.js` (game-log fetch), `backend/services/teamContextService.js`, `backend/ml/feature_schema.json`, `backend/ml/feature_list.json`, plus the callers that assemble context (`services/unifiedPredictionService.js`, `services/batchPredictionCron.js`, `services/predictionTrackingService.js`) and the trainers that consume stored vectors (`ml/train_edge_model.py`, `ml/edge_features.py`, `ml/build_training_set.py`, `ml/train_xgboost.py`).

Data: the fresh export with feature vectors, `backend/data/predictions_export_fv.json` (`exported_at` 2026-12-16T23:58:54Z, 69,155 rows, all with `feature_vector`; 38,252 created on/after 2026-10-20, all graded, all `model_variant: "edge"`; 30,903 rows from 2026-03-11..2026-10-19), the ESPN backfill logs `backend/data/backfill_gamelogs.json` (422 players, 32,093 games, 2025-10-21..2026-12-16) and `backend/data/team_game_stats.json`. Scratch scripts and outputs: `/private/tmp/claude-501/s/358675841971/scratchpad/features/` (`analyze1.py` .. `analyze8.py`, `luka.py`).

"Observed" below means read in code or computed from the export; "suspected" is flagged as such.

---

## Summary (ranked)

1. **The edge model's rest features changed meaning between training and serving, and rest is its #1 feature.** The 29,697 training rows (stored vectors from Mar-Oct 2026) were built by the old `buildMLFeatures`, where `days_rest`, `is_back_to_back` and `games_in_last_week` described the gap *before the player's last game* (old code `dd67e82`, lines 153-178: `lastGame - prevGame`). Since commit `831c8a7` (2026-10-19) they describe the gap *before the upcoming game* (`mlPredictionService.js:65-76, 183-191`). The model was never retrained after the change (`edge_xgb_metadata.json` `trained_at` 2026-10-19, rows dated 2026-03-11..2026-06-13), and `is_back_to_back` is its top feature by gain (959.56, `edge_xgb_metadata.json` top_features). Observed effect this season: the model's mean capped residual rises with rest (days_rest 1: +0.118, n=3,561; 7: +0.489, n=998) while actual results go the other way (under rate 49.9% at days_rest 1 vs 57.7% at days_rest 7, 59.2% at 6, 56.8% at 5). 83 of the season's 364 OVER picks (22.8%) are players returning after 15+ days (days_rest capped at 7); they hit 44.6% (mean stated P(over) 62.5) versus 52.0% for the other 281 OVER picks. Picks at days_rest 7 overall: 151, hit 43.7%.

2. **"Season" means the last 50 played games, across seasons, including last season's playoffs.** `pts_avg_season` = mean of `sortedGames.slice(-50)` (`mlPredictionService.js:42,108`). Verified: stored `pts_avg_season` equals the mean of the last 50 ESPN games before the game date in 335/400 sampled this-season rows (the rest are players with <50 games, where it equals the mean of all games). The maximum `cur_season_games` in the export is 27, so **100% of this season's rows through Dec 16 still carry last-season games in the "season" window**; 1,839 play-in/playoff games (224 players, 2026-04-15..06-30) sit in those windows. `pts_hot_streak`, `pts_over_streak`, `pts_hit_rate` are all anchored on that blended mean. The 10-game windows mixed seasons in 100% of rows in late October, 69% in the first half of November, 5% in late November.

3. **The feature vector carries no information a sportsbook prices in beyond the player's own box-score history and a team-level opponent allowance.** Not present as model inputs: the player's own injury status (only out/doubtful suppresses the prediction, `unifiedPredictionService.js:147-149, 913`), teammates out (computed into `edge_context`, not a model feature: `context_families` is `["opponent"]`), starter flag, projected minutes, game total, spread (recorded as `game_spread_abs`, unused), own-team pace, opponent positional defense, opponent rest, blowout risk, home/away (`is_home` is computed correctly now but is in the edge model's `excluded_features`). The only line-aware inputs are `line`, `line_minus_avg10/5/season`, `line_over_avg10` (`mlPredictionService.js:473-477`).

4. **Several features are bogus, duplicated or mislabeled.** `usage` = `pts_avg_10 / min_avg_10 * 2.5` (`mlPredictionService.js:318-322`), i.e. exactly 2.5 x `pts_per_min_10` in 38,252/38,252 rows (Luka: 2.62 where real USG% is ~35); both are edge-model features. `plus_minus_avg_10` = 0 in 100% of rows in both eras (ESPN logs have no plus/minus; `nbaApiService.js:392-430` never sets it). `ft_rate_avg_10` is mean FTA, not a rate. `pts_momentum` is `(last - third-last) / 3`. `pts_volatility` is a coefficient of variation in percent that reaches 211 for low-mean stats. `pts_hit_rate` is the share of the last 10 games within +/-20% of the 50-game mean (not against the line); `pts_over_streak` counts consecutive games above the 50-game mean, capped at 5, and never changes with the line.

5. **DNPs are invisible, not zero.** ESPN game logs list only games with a stat line (`nbaApiService.js:363` also drops events with <14 stats); 11 of 32,093 backfilled games have 0 minutes. So every average is per game played, the rest features are measured from the last game *played*, and a return from a three-week injury looks identical to the All-Star break (`days_rest` capped at 7, `games_in_last_week` 0). Rows with 8+ days since the last played game: 882 this season, actual under rate 58.2%, model mean capped residual +0.553 (its most over-leaning slice).

6. **No look-ahead in the stored vectors.** 0 of 38,252 this-season rows have a game dated after the game date in `game_history_hash`; 0 rows have a played game missing between the last history date and the game date (ESPN logs were current at prediction time). 74 rows have a history game on the same UTC date as the game: all are Saturday-night/Sunday back-to-backs that share a UTC date (e.g. DAL 2026-11-15), not leakage. 26 rows had their last revision stored after `commence_time` (opening night 2026-10-20 and 2026-10-23 within seconds of tip).

7. **ESPN dates are UTC days and the fetch dedupes by date, so one game of every same-UTC-date back-to-back is dropped from the player's log.** `nbaApiService.js:293-300` keeps one game per `date`; `parseEspnGamelog` takes `gameDate.split('T')[0]` of a UTC timestamp (lines 383-385). Team box scores show 13 of 2,630 team-games in 2024-25, 13 of 2,616 in 2025-26 and 4 of 766 so far in 2026-27 (about 0.5%) share a UTC date with another game of the same team. `backfillGameLogs.mjs:90` dedupes the same way, so training cannot see them either. The same UTC-date convention makes `days_rest` off by one for matinee/night combinations (suspected, small).

8. **The per-prop models and the stored vectors come from different feature code, and the per-prop retrain path is broken locally.** The deployed per-prop XGBoost models (`*_xgb_metadata.json`, 2026-10-19 12:09, `retrain_rows: 0`) were trained by `train_xgboost.py` on `training_features.csv` built by `featureEngineering.js` from NBA.com regular-season logs (`combined_training_data.csv`: 39,444 rows, 504 players, Oct 2024..Feb 2026). That code defines "season" as *all prior games in the two-season file* (`featureEngineering.js:169,188`), computes `plus_minus_avg_10`, `fg_pct` and `wl` from NBA.com fields, and excludes playoffs. The retrain path (`build_training_set.py`) instead reads stored `feature_vector`s (serve-time definitions) and `train_xgboost.py:93-107` concatenates both definitions into one training frame. `ml/data/training_features.csv` is 0 bytes (2026-10-31), `ml/data/*.csv` is gitignored (`.gitignore:64`), and `server.js:150-190` still schedules `retrainFromTracking.js --incremental` weekly. The per-prop models do not drive picks (the edge model does: `unifiedPredictionService.js:966-985`), so this matters for `model_value` display and for any future per-prop retrain, not for the 49.9%.

---

## 0. How a live feature vector is produced (observed data flow)

1. **Game logs.** `batchPredictionCron.predictPlayer` (`services/batchPredictionCron.js:228-297`) calls `getPlayerStats(name)` (`services/nbaApiService.js:470-479`): ESPN first, NBA.com fallback. `getPlayerStatsFromESPN` (lines 231-341) fires three ESPN gamelog requests (explicit current season id, default, explicit previous season; lines 263-273), parses them with `parseEspnGamelog` (lines 346-444: skips preseason only, so play-in and playoffs are included; drops events with <14 stats, line 363), merges them, **dedupes by date** (lines 293-300), sorts most-recent-first and caches for 30 minutes (line 15). Each game carries `date` (UTC day), `pts/reb/ast/tpm/minutes/fga/fg3a/fgm/fta/result/home/opponent/season`; `season` is derived from the game's own date (line 429). No plus/minus, no team, no starter flag, no DNP rows.
2. **Gate.** Players with fewer than 10 games across the two seasons are skipped entirely (`batchPredictionCron.js:235-237`; `buildMLFeatures` throws under 10, `mlPredictionService.js:30-32`).
3. **Context.** `predictPropsFromGames` (`unifiedPredictionService.js:700-795`) derives `gameDate` (UTC day of `commence_time`, `isoGameDate` lines 678-685, used at 722), opponent allowances `opponentContext(opponent, gameDate)` (`teamContextService.js:255-283`), injury-derived `risk` (lines 726-741) and `modelContext = { isHome, nextGameDate: commence_time }` (lines 749-752).
4. **Base vector.** `buildMLFeatures(games, prop, modelContext)` (`mlPredictionService.js:29-274`) builds one 78-key vector per player (identical for every prop of that player/game: 5,365 multi-prop groups this season, 89 differ only because props were re-predicted at different times).
5. **Edge rows.** `buildEdgeRow` (lines 465-488) copies the base vector, adds `stat_avg_{3,5,10,season}` for the prop's parts, `line`, `line_minus_avg10/avg5/season`, `line_over_avg10`, a prop one-hot, `cur_season_stat_avg`, `cur_season_stat_minus_line`, then market, opponent and risk blocks. `predict_xgboost.py:88-107` scores only the 86 `feature_names` in `edge_xgb_metadata.json`; everything else in the row is ignored.
6. **Storage.** `storePrediction` (`predictionTrackingService.js:409-530`) saves `feature_vector` (the base vector only, not the edge row), `game_history_hash` (date-stat of every game passed, line 434-435), `edge_context`, `market`. A later prediction for the same player/prop/game **replaces** the vector and counters a revision (lines 490-526); `created_at` stays the first time. 23,288 of 38,252 this-season rows were revised; the final revision landed within 3 hours of tip for 14,595 rows (38%), 12-24 hours before for 13,348.

---

## 1. Every feature: formula, window, source

Notation: arrays are the last 50 played games, oldest first (`recentGames = sortedGames.slice(-50)`, `mlPredictionService.js:42`); `avg(x, n)` = mean of the last n (fewer if fewer exist); `std` is population std; "the game" = the upcoming game. The upcoming game is **never** in any array (ESPN only has finished games; verified: 0 look-ahead rows).

| Feature | Formula (serve, `mlPredictionService.js`) | Window / notes |
|---|---|---|
| `{pts,reb,ast,threes}_avg_3/5/10` | `avg(stat, n)` (105-134) | last 3/5/10 played games, any season |
| `{stat}_avg_season` | `avg(stat, stat.length)` (108,116,124,132) | **last 50 played games**, spanning seasons and playoffs |
| `{stat}_std_10` | population std of last 10 (86-92) | |
| `{stat}_volatility` | `std/mean*100` of last 10 (94-100) | CV%; 0 if mean 0; max 210.95 this season |
| `min_avg_3/5/10` | `avg(minutes, n)` (137-139) | ESPN integer minutes |
| `usage` | `pts_avg_10 / min_avg_10 * 2.5`, clipped 0-100 (140, 318-322) | **not usage**; = 2.5 x `pts_per_min_10` in every row |
| `fga_avg_10`, `fg3a_avg_10` | `avg(fga,10)`, `avg(fg3a,10)` (143-144) | |
| `pra/pr/pa/ra_avg_3/5/10` | sums of the component averages (147-158) | |
| `{stat}_hot_streak` | `avg(stat,3) - avg(stat, 50)` (161-164) | recent 3 vs the 50-game mean |
| `{stat}_momentum` | `(stat[last] - stat[last-2]) / 3` (167-169) | two games, divided by 3 |
| `pts_over_streak` | consecutive most-recent games with `pts > avg(pts,50)`, max 5 (172-180) | against the 50-game mean, **not the line** |
| `days_rest` | `round((nextGameDate - lastGameDate)/1d)` clipped 0..7 (65-76, 183) | upcoming game vs last **played** game; UTC calendar days; falls back to the gap before the last game when no date is passed |
| `is_back_to_back` | `restDays === 1` (184) | same basis |
| `games_in_last_week` | games with `nextGameDate-7d <= date < nextGameDate` (185-191) | |
| `win_streak`, `loss_streak` | consecutive W / L over last 10 from ESPN `result` (61-64, 194-210) | real values since 2026-10-19 (mean win pct 0.48) |
| `recent_win_pct` | wins / decided games in last 10 (212-216) | |
| `fg_pct_avg_10` | mean of per-game `fgm/fga` (0 when fga=0) over 10 (53-59, 219) | NBA.com-style per-game percentage, not pooled |
| `fg_pct_trend` | `avg(fgPct,3) - avg(fgPct,10)` (220) | |
| `ft_rate_avg_10` | `avg(fta,10)` (221) | mislabeled: free-throw **attempts**, not a rate |
| `min_std_10`, `min_trend` | std of last 10 minutes; `avg(min,3)-avg(min,10)` (224-225) | |
| `min_under25_share_10` | share of last 10 games under 25 minutes (227-230) | stored; **not an edge-model feature** |
| `plus_minus_avg_10` | `avg(plusMinus,10)` (233) | **always 0**: ESPN logs carry no plus/minus (`nbaApiService.js:392-430`) |
| `pts_per_min_10`, `reb_per_min_10` | `avg(stat,10)/avg(min,10)` (236-238) | |
| `fga_trend` | `avg(fga,3) - avg(fga,10)` (237) | |
| `pts_hit_rate` | share of last 10 with `abs(pts - avg(pts,50)) <= 0.2*avg(pts,50)` (241-247) | consistency vs the 50-game mean; 0.5 when mean is 0 |
| `reb_hit_rate` | same with tolerance `max(0.25*mean, 1.5)` (248-254) | |
| `is_home` | `context.isHome` (257) | from Odds API home/away team vs ESPN player team (`batchPredictionCron.js:247-254`); 50.2% home this season; **excluded from the edge model** |
| `cur_season_games`, `cur_season_share_10`, `cur_season_{pts,reb,ast,threes,min}_avg`, `prev_season_min_avg`, `min_delta_season` | `seasonFeatures` (291-313): games in the window whose `season` label equals the upcoming game's season (and the previous season) | null when unknown; present on 92.5% of this-season rows (added 2026-10-25); **not edge-model features** |

Edge-row additions (`buildEdgeRow`, 465-488): `stat_avg_{3,5,10,season}`, `line`, `line_minus_avg10`, `line_minus_avg5`, `line_minus_season`, `line_over_avg10 = line / max(stat_avg_10, 0.5)`, `prop_*` one-hot, `cur_season_stat_avg`, `cur_season_stat_minus_line`, market block (`mkt_over_prob`, `mkt_line_spread`, `mkt_n_books`, `mkt_pinnacle_minus_line`, `mkt_line_minus_mean`; 426-437), opponent block (`opp_{pts,reb,ast,fg3m}_allowed_rel`, `opp_pace_rel`, `opp_def_rating_rel`, `opp_games_n`, `opp_stat_allowed_rel`; 440-446), risk block (`game_spread_abs`, `teammates_out_key`, `teammates_out_impact`, `opp_out_impact`; 449-454).

Of these the saved edge model uses 86 features (`edge_xgb_metadata.json` `feature_names`): all base features except the 7 excluded (`is_home`, `fg_pct_avg_10`, `fg_pct_trend`, `win_streak`, `loss_streak`, `recent_win_pct`, `plus_minus_avg_10`), plus `stat_avg_*`, `line*`, `prop_*` and the 8 opponent features. Market, risk, season and `min_under25_share_10` are **computed and stored but not scored** (`context_families: ["opponent"]`; `train_edge_model.py:107`).

Opponent block (`teamContextService.js:255-283`): opponent's mean allowed pts/reb/ast/3PM, pace (possessions) and defensive rating over its games this season strictly before the game date (`g.d < date`, line 264), blended toward last season with weight `n/20` (`SHRINK_GAMES`, line 37), minus the league mean (this season once 100+ rows exist, else last season; lines 270-271). Mirrored in `edge_features.py:117-146`. Coverage in training: 99.1%.

Verification on the sample row (Luka Doncic, points, game 2026-11-07, line 35.5, actual 53, stored residual -4.75, P(over) 29.9, UNDER): every stored value reproduces from the last 50 ESPN games before 2026-11-07 (window 2025-12-31..2026-11-05: 42 last-season games including the 2026 playoffs, 8 current): `pts_avg_3` 42.33, `pts_avg_5` 41.0, `pts_avg_10` 36.2 (8 current + 2 last-season games), `pts_avg_season` 33.56, `min_avg_10` 34.5, `pts_per_min_10` 1.049, `usage` 2.623 = 2.5 x 1.049, `cur_season_games` 8, `cur_season_pts_avg` 38.5, `cur_season_min_avg` 35.625, `prev_season_min_avg` 34.83, `min_delta_season` 0.79, `pts_hot_streak` 8.77 = 42.33 - 33.56, `pts_momentum` -1.67 = (40-45)/3, `pts_over_streak` 5, `pts_hit_rate` 0.3, `days_rest` 2, `plus_minus_avg_10` 0 (`luka.py`).

---

## 2. Broken, constant, mislabeled or bogus features

Observed in code and in the export (this season, 38,252 rows unless noted):

- **`usage`**: `(pts_avg_10 / min_avg_10) * 2.5` (`mlPredictionService.js:318-322`; same in `featureEngineering.js:54-58`). It is points per minute scaled, not possessions used; equals `2.5 * pts_per_min_10` in 38,252/38,252 rows. Both are in the edge model's 86 features and in the per-prop PTS/AST/3PM/PRA/PR/PA schemas (`feature_schema.json`), so the model carries a perfectly collinear pair labeled as two concepts.
- **`plus_minus_avg_10`**: 0 in 100% of rows this season and 100% of the 30,903 training-era rows. Excluded from the edge model and absent from every per-prop schema; harmless but dead.
- **`is_home`**: 0 in 30,257/30,903 training-era rows (old builder defaulted to 0, `dd67e82` line 239). Correct now (19,206 home / 19,046 away) and consistent with `next_game.is_home` in every row, but excluded from the edge model, so the live pick model has no home/away input.
- **`fg_pct_avg_10` / `fg_pct_trend` / `win_streak` / `loss_streak` / `recent_win_pct`**: 0 in ~96% of training-era rows (old builder read NBA.com field names `fg_pct`, `wl` that ESPN logs do not have); real now; excluded from the edge model. In the per-prop schemas they are live inputs trained on NBA.com values, which now line up definitionally.
- **`days_rest` / `is_back_to_back` / `games_in_last_week`**: semantic change between training rows and serving (see Summary 1). Training-era distribution: days_rest 2: 14,344, 3: 6,172, 1: 5,353, 7: 2,422, 0: 223; games_in_last_week mode 4 (13,425) and 5 (6,505). This season: days_rest 2: 18,609, 3: 9,867, 1: 3,562, 4: 3,718, 7: 998; games_in_last_week mode 2 (16,119) and 3 (14,846). The old `games_in_last_week` included the last game itself (`gDate <= lastGame`), the new one excludes the upcoming game, so values shifted down by about one on top of the meaning change.
- **`ft_rate_avg_10`**: mean FTA over 10 games; the name says rate. It is the edge model's #4 feature by gain (858.29).
- **`{stat}_momentum`**: `(last - third-last)/3`; a two-game difference presented as a trend.
- **`{stat}_volatility`**: CV in percent; for rebounds/threes of low-volume players the mean is small and the value explodes (pts_volatility max 210.95; `reb_volatility` and `threes_volatility` are the edge model's #2 and #3 features by gain, 862.52 and 861.03).
- **`pts_hit_rate`**: measured against the 50-game mean with a +/-20% band, not against the line or the current role. 0.5 is returned when the mean is 0.
- **`pts_over_streak`**: measured against the 50-game mean, capped at 5. It does not change when the line changes; the only line-relative inputs are `line`, `line_minus_avg10/avg5/season`, `line_over_avg10`.
- **`{stat}_avg_season`, `{stat}_hot_streak`**: "season" is the last 50 played games across seasons (Section 4).
- **`min_under25_share_10`, `cur_season_*`, `mkt_*`, risk block**: computed on every row, never scored by the saved model.
- **Clipping**: `days_rest` clipped at 7; `usage` 0-100; NaN/Infinity in any base feature becomes 0 (`mlPredictionService.js:267-271`), while nulls in `cur_season_*` survive as nulls.

Not broken but worth knowing: ESPN `minutes` is an integer string ("30"); `fg_pct` per game is 0 when FGA is 0 and is averaged per game rather than pooled, matching the NBA.com `FG_PCT` definition the per-prop models were trained on.

---

## 3. DNPs, injuries and zero-minute games

- **DNPs are absent from the logs, not zeros.** ESPN's gamelog lists only games with a stat line, and `parseEspnGamelog` additionally drops any event with fewer than 14 stats (`nbaApiService.js:364`). Observed: 11 of 32,093 backfilled games have `min = 0` (garbage-time appearances such as Mikal Bridges 2026-04-12, LJ Cryer 2026-10-31); those 11 count as 0-stat games in every average. Everything else is per game played. NBA.com `playergamelog` behaves the same way, so `featureEngineering.js:180-182` (skip the current game if 0 minutes) rarely triggers; its training file has 125 zero-minute rows out of 39,444 that do enter prior-game averages as zeros.
- **Consequence for rest features.** `days_rest`, `is_back_to_back`, `games_in_last_week` are measured from the last game *played*. A player back from a 20-day injury gets `days_rest = 7` (cap), `games_in_last_week = 0`, and a 10-game window of pre-injury form, indistinguishable from the All-Star break. Observed this season: 882 graded rows with 8+ days since the last played game (622 with 15+). Actual under rate 58.2% (books already shade these), while the model's mean capped residual on them is +0.553, its most over-leaning slice. Picks on them: 83 OVER at 44.6% (mean stated P(over) 62.5), 37 UNDER at 27.0%.
- **The player's own status.** `getPlayerInjuryStatus` (`unifiedPredictionService.js:127-172`) matches the player by last-name substring against the team's RapidAPI injury list; `out`/`doubtful` makes `finalizePrediction` return `method: 'player_out'` with no recommendation (lines 913-930); `questionable`/`probable`/`limited` compute a `minutesReduction` that is **returned and never used** (grep: the only reference is its own return at line 172). No injury status of the player enters the feature vector.
- **Teammates and opponents out.** `teamOut`/`oppOut` are `structuredStatus === 'out'` players from the matchup injury report fetched once per matchup per batch run (`batchPredictionCron.js:257-278`); `teammates_out_key` (# out with impact >= 80), `teammates_out_impact` and `opp_out_impact` (sum of `max(0, impact-50)/10`) are stored in `edge_context` (`unifiedPredictionService.js:726-745`) but the risk family is not in the model. Questionable/doubtful teammates count as present.
- **Minutes restriction / role change**: nothing. `min_trend` and `min_std_10` are the only signals and are trailing.

---

## 4. "Season" averages and October

- **Which season?** None. `pts_avg_season` is the mean of the last 50 played games in the ESPN log, which holds the current season plus all of last season including play-in and playoffs (`nbaApiService.js:353-354` skips preseason only; 1,839 playoff games from Apr 15-Jun 30 2026 across 224 players are in the backfill logs). Verified against the ESPN logs: exact 50-game mean in 335/400 sampled this-season points rows; in the 400 sampled training-era rows, 367 match the 50-game window (the rest had fewer than 50 games). The same definition held when the edge model's rows were produced (the `slice(-50)` dates from commit `69bbb6f`, 2026-02-27), so for the edge model "season" is at least consistent between training and serving; for the per-prop models it is not (Section 7).
- **October.** With 0 current-season games the whole vector is last season's regular season + playoffs; `cur_season_*` are null (and unused). With 1-5 games, `avg_3/5` are current-season but `avg_10` and `avg_season` are mostly last season. The guard in `applyEarlySeasonGuard` (`unifiedPredictionService.js:845-886`) shrinks the stated probability by 0.5 when the player has no game this season and withholds picks (lean only) below `EARLY_SEASON_MIN_GAMES = 5` (`config/pickThresholds.js:36`); rows before the guard (model_version null, 1,790 rows; `2026-10-21-guard2`, 690 rows) were graded as picks.
- **How long it lasts.** Because the window is 50 games, every row this season (max `cur_season_games` 27) still averages in last season; the 10-game windows crossed seasons in 100% of rows in late October, 68.7% in Nov 1-15, 5.2% in Nov 16-30 and 3.4% in Dec 1-15.
- **Pick results by current-season depth** (hit rate of graded picks): `cur_season_games` 5-9: 53.9% (n=622); 10-14: 46.2% (n=1,581; 44.9%/47.1%/45.1% across the three half-months it spans); 15-19: 51.8% (n=1,662); 20+: 49.9% (n=1,160); rows without the feature (before 2026-10-25): 53.9% (n=453). By `cur_season_share_10`: 1.0: 49.3% (n=4,403); 0.5-0.9: 45.5%-57.1% in small buckets. Picks by half-month of game date: Oct 16-31 53.9% (453), Nov 1-15 49.0% (1,143), Nov 16-30 51.9% (2,027), Dec 1-15 48.2% (1,795).
- **Trainer twin.** `train_edge_model.py` `Backfill.season_fields` (lines 196-217) rebuilds `cur_season_*` for stored rows from the backfill logs and the "season" family is enabled automatically once training is this-season-only (lines 429-437). The saved model predates all of this.

---

## 5. Minutes and role

Only trailing averages: `min_avg_3/5/10`, `min_std_10`, `min_trend`, and `min_under25_share_10` (stored, unused). There is no projection of tonight's minutes, no starter/bench flag, no lineup or rotation information, no use of the injury report for the player's own minutes (the computed `minutesReduction` is dropped), no team-context minutes redistribution when teammates are out (the impact sums are stored, unused). `cur_season_min_avg`, `prev_season_min_avg`, `min_delta_season` describe role change across seasons but are not scored. The edge model's `min_avg_10` is its #5 feature by gain (848.54), i.e. the model leans on a 10-game trailing minutes mean as its only notion of playing time.

---

## 6. Information a sportsbook uses that is absent from the model

| Information | Status |
|---|---|
| Player's own injury/availability status (Q/D/P, minutes restriction) | Not a feature. out/doubtful suppresses the prediction; questionable is ignored; `minutesReduction` unused |
| Teammates out (usage/minutes redistribution) | Computed (`teammates_out_key/impact`), stored in `edge_context`, **not scored** |
| Opponent players out | Computed (`opp_out_impact`), stored, **not scored** |
| Starter flag / rotation role | Absent |
| Projected minutes | Absent (trailing only) |
| Vegas game total | Fetched by `oddsService.getGameOdds` (totals) but not passed to prediction, not recorded |
| Vegas spread / blowout risk | Fetched (`getGameSpread`, `oddsService.js:567-585`), recorded as `game_spread_abs`, **not scored** |
| Pace | Opponent pace relative to league (`opp_pace_rel`) is scored; own-team pace absent |
| Opponent defense | Team-level allowed pts/reb/ast/3PM, def rating, relative to league, shrunk toward last season: scored. Positional/matchup defense: absent |
| Opponent rest / back-to-back | Absent |
| Home/away | Computed correctly, **excluded** from the edge model |
| Travel, altitude, time zone | Absent |
| Market signals (no-vig price, line spread, Pinnacle) | Computed (`mkt_*`), stored, **not scored** |
| Season-to-date role vs last season | Computed (`cur_season_*`), stored, **not scored** |

What the model does see: the player's own 3/5/10/50-game box-score history, trailing minutes, rest (with changed semantics), the line and its distance from those averages, a prop one-hot, and the opponent team allowance block.

---

## 7. Training rows vs stored feature vectors

**Per-prop models (`pts_xgb_model.json` etc., `model_value`).** Trained 2026-10-19 12:09 (`pts_xgb_metadata.json`: 24,087/5,162/5,162 rows, `retrain_rows: 0`, `training_mode: full`) by `train_xgboost.py` from `ml/data/training_features.csv`, which `featureEngineering.js` builds from `combined_training_data.csv` (NBA.com `playergamelog`, `SeasonType=Regular Season`, 39,444 rows, 504 players, games Oct 2024-Feb 2026, `dataCollector.js:67-68`). Differences from the serve-time builder:

- "season" = all prior games of the player in the two-season file (`featureEngineering.js:169,188`), median 85 games per player, versus last 50 at serve.
- `days_rest` etc. use NBA.com local dates (`featureEngineering.js:273-286`); serve uses UTC days.
- `is_home` from the NBA.com matchup string (line 244); `wl`, `fg_pct`, `plus_minus` from NBA.com columns (307-323); serve maps ESPN `result` and `fgm/fga`, and plus/minus is always 0.
- No playoff games; serve windows include them.
- The per-prop models never see the line; they are not the pick model.

**Per-prop retrain path.** `build_training_set.py:79-169` reads stored `feature_vector`s (serve-time definitions) for evaluated rows and writes `retrain_<prop>.csv`; `train_xgboost.py:93-107` concatenates them with `training_features.csv` (featureEngineering definitions), mixing two definitions of `*_avg_season`, `*_hot_streak`, `*_over_streak`, `*_hit_rate` and the rest features in one frame. State on disk: `ml/data/training_features.csv` is **0 bytes** (2026-10-31 18:01), `retrain_*.csv` are 14-28 KB from the local store (592 evaluated rows), `ml/data/*.csv` is gitignored (`../.gitignore:64`); `server.js:150-190` still runs `retrainFromTracking.js --incremental` weekly after 20 new evaluations (the uncommitted `retrain_log.json` change is `lastEvaluatedCount` 304 -> 592). Suspected: in production the pipeline cannot run (no `combined_training_data.csv` in the image, `featureEngineering.js` fails, `train_xgboost.py` reads a missing/empty file); not verified on Railway.

**Edge model (the pick model).** Trained by `train_edge_model.py` on the **stored feature vectors** of evaluated predictions (`load_rows`, lines 233-277), so base features match serve-time code *as it was when each row was stored*. All 29,697 training rows (2026-03-11..2026-06-13) were stored by the pre-October builder, so: the 7 constant features are excluded (`EXCLUDE`, lines 92-93); opponent context is reconstructed from backfill logs and team box scores (`Backfill.context`, lines 219-230); but the rest features are taken as stored, with the old "before the last game" meaning (Summary 1), and `is_home` is dropped rather than backfilled into the model. The held-out slice (6,229 rows from 2026-04-26) is entirely play-in/playoff games. The model has not been retrained since (metadata `trained_at` 2026-10-19 unchanged; the live probability map was refit 2026-10-31 on 8,023 rows, `edge_probability_map.json`). `test_edge_lockstep.mjs` checks that JS and Python build identical context features but has no check for the rest-feature semantics.

---

## 8. Other quantified observations (this season, graded rows)

- Picks: 5,478 graded (364 OVER at 50.3%, 5,114 UNDER at 50.2%). Mean stated P(over) over all rows 48.1; mean capped residual +0.264 while actual mean(actual - line) is +0.10 and the actual under rate is 52.0%.
- Hit rate is flat (48-53%) across `is_home`, `min_avg_10`, `min_under25_share_10`, `pts_volatility`, prop type, `teammates_out_impact` and `game_spread_abs` buckets; the only slices clearly off are the rest/return slices in Summary 1 and 3 (`analyze3.py`, `analyze7.py`).
- `is_back_to_back = 1` rows (3,562): actual under rate 49.9% (lowest of any rest bucket) but the model's mean residual there is +0.118 (lowest), i.e. the model leans most *under* on second nights, where unders hit least; 586 UNDER picks there hit 51.4%.
- UTC-date collisions in team box scores: 2024-25 13/2,630, 2025-26 13/2,616, 2026-27 4/766 team-games.
- Revision timing: final vector stored <3h before tip in 14,595 rows, 3-6h 4,584, 6-12h 3,868, 12-24h 13,348, 24h+ 1,831, after tip 26.

---

## 9. Open questions (for other auditors)

1. Grading matches a prediction to a game by date; with two games on one UTC date (0.5% of team-games) which stat line is used, and is the Saturday prediction graded with Sunday's box score? (`predictionTrackingService`/evaluation subsystem.)
2. Does the weekly `.github/workflows/model-grading.yml` candidate retrain run, and why has no candidate been promoted since 2026-10-19? With 38k live rows the trainer would switch to this-season-only rows and add the season family (`train_edge_model.py:429-437`), which would also fix the rest-feature semantics.
3. Does the per-prop retrain (`server.js` weekly) run on Railway at all, given `ml/data/*.csv` is gitignored and `training_features.csv` is empty locally?
4. The positive mean residual (+0.26) against a 93%-UNDER pick mix is a property of the live probability map (asymmetric slopes, `edge_probability_map.json`), not of the features; the calibration auditor should reconcile.

---

## Appendix: how the numbers were produced

- `/private/tmp/claude-501/s/358675841971/scratchpad/features/load_export.py`: loads the 382 MB export, writes `export_slim.pkl`.
- `analyze1.py`: key coverage and distributions this season. `analyze2.py`: look-ahead, staleness, per-prop vector identity, revision counts. `analyze3.py`: same-day rows, usage identity, is_home consistency, pick hit rate by feature bucket. `analyze4.py`: revision timestamps vs tip. `analyze5.py`: training-era vector constants and the 50-game window check against ESPN logs. `analyze6.py`: rest features vs target, old vs new rows. `analyze7.py`: returning-player and long-rest slices by pick side. `analyze8.py`: hit rate by half-month and season-mixing shares. `luka.py`: the sample row.
