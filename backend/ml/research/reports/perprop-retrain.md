# Per-prop models and the retrain loop — audit (2026-12-16)

Scope: `backend/ml/train_xgboost.py`, `build_training_set.py`, `predict_xgboost.py`, `featureEngineering.js`, `dataCollector.js`, `mlPredictionService.js`, `scripts/retrainFromTracking.js`, the retrain cron in `server.js`, the per-prop `*_xgb_metadata.json`, the retrain CSVs, and the legacy PyTorch files. Read-only; scratch work in `/private/tmp/claude-501/s/358675841971/scratchpad/perprop-auditor/` (regenerated `training_features_regen.csv`, patched copy of `featureEngineering.js`).

Data used: the committed models, `ml/data/combined_training_data.csv` (39,444 NBA.com game-log rows), `ml/data/final_training_dataset_clean.csv` (576,130 rows), and the fresh feature-vector export `backend/data/predictions_export_fv.json` (exported_at 2026-12-16T23:58:54Z, 69,155 evaluated rows, every one with a `feature_vector`; 38,252 of them created on or after 2026-10-20).

"Observed" below means read from code/data or computed; "suspected" means inferred.

---

## TL;DR

1. **The per-prop XGBoost models decide nothing on the live site.** Every one of the 38,252 graded rows this season has `model_variant: "edge"`. On that path `predicted_value = line + clamp(edge_residual)`, and `over_probability`/`recommendation` come from the edge probability map (`unifiedPredictionService.js:970-991`). `model_value` / `pre_anchor_value` are stored and shown as a subtitle ("model 24.1 · +0.6 vs line") on the player page; that is all.
2. **The live per-prop models were trained on 34,411 rows of NBA.com logs from 2024-11-09 to 2026-02-10** (two seasons, nothing after Feb 10 2026, nothing from 2026-27). Test MAE barely beats a 10-game average (PTS 4.652 vs 4.663). This season, against the stored actuals, `model_value` is 4.9% worse than the market line (MAE 3.932 vs 3.749) and the "blended" `pre_anchor_value` is 13.6% worse (4.260).
3. **The retrain loop has never retrained anything with feedback data and cannot run on Railway.** The image has no training CSVs (`.railwayignore` excludes `ml/data/`), so `train_xgboost.py` exits early every week; its output would land on the ephemeral container disk anyway. Locally, `training_features.csv` is a 0-byte file (pandas `EmptyDataError`), and the `--retrain-data` merge path crashes with a `TypeError` at the sort because the base CSV's dates are integers and the retrain CSV's are ISO strings (verified).
4. **The "time-based split" is not what it says.** `featureEngineering.js` writes unquoted dates like `Nov 13, 2024` into a comma-joined CSV, so pandas shifts the columns and `game_date` holds only the year. The split is by year with an unstable sort inside each year: TEST happens to be clean (Jan 1–Feb 10 2026), VAL (used for early stopping) is a random sample of 2025 interleaved with TRAIN. Fixing the CSV without fixing the sort would make it far worse (alphabetical by month name).
5. **PyTorch is dead code** (not installed in the Docker image; nothing imports it) but 1.6 MB of `.pth/.pkl` files ride along in every image and `requirements.txt` still lists torch.
6. **Retraining on the 576k-row dataset is feasible and cheap** (every raw input of `buildMLFeatures` exists in it; call the exported JS function instead of porting it), but expect a projection that lands near the 10-game average, not above the market line. Its value is as an input/prior for the edge model, not as a pick-maker.

---

## 1. What the per-prop models influence in a live prediction

### Trace (observed)

- `unifiedPredictionService.predictPropsFromGames` (`services/unifiedPredictionService.js:700-795`) builds one feature vector and makes one Python spawn for all props: `mlPredictProps(games, formatted, modelContext, lines, {...})` at line 754-755. `mlPredictionService.predictProps` (`ml/mlPredictionService.js:501-546`) calls `predict_xgboost.py` once with the feature dict, the prop list and the edge rows; `result.predictions[PROP]` are the per-prop booster outputs (clamped at 0, line 528) and `result.edge[i]` the pooled edge residuals.
- `rawPrediction = rawPredictions[propTypeFormatted]` (line 760) is passed to `finalizePrediction` (line 784-789).
- In `finalizePrediction` (`unifiedPredictionService.js:903-1075`):
  - `finalPredictedValue = rawPrediction` (935) → recent-form blend (938-946) → matchup adjustment (949-952) → learned player/prop bias (955-964) → `preAnchorValue` (967).
  - `useEdge = hasLine && edge && isFinite(edge.residual) && edge.probabilityMap` (970).
  - **Edge path (982-991):** `edgeResidual = clamp(edge.residual, ±max(1, 0.15·line))`; `finalPredictedValue = line + edgeResidual`; `ouResult = edgeOverUnder(overProbabilityFromMap(map, edge.residual, line))`. Neither `rawPrediction` nor `preAnchorValue` appears in these lines. `predicted_value`, `over_probability`, `recommendation`, `edge_strength`, Best Bets ranking and grading are therefore independent of the per-prop models.
  - **Fallback path (992-1001):** only when there is no line or the edge row could not be scored. `predicted = line + sign(dev)·min(|dev|·anchor_weight, 0.10·line)` with `anchor_weight = 0.05` for every prop (`ml/calibration.json`), so even here the model moves the projection by at most 5% of its deviation; probability from `calculateEnhancedOverUnder(..., prob_shrink=0.2)`.
  - Output (1046-1052): `model_value = round(rawPrediction,1)`, `pre_anchor_value`, `anchor_weight: useEdge ? null : ...`, `model_variant: useEdge ? 'edge' : 'anchored'`.
- Where `model_value` goes after that (all display/telemetry): stored on the record (`predictionTrackingService.js:446-448`), Best Bets card field (`bestBetsService.js:208`), compare and player routes (`compareService.js:95,171`; `routes/playerRoutes.js:330,618,723,765`), performance export (`performanceTrackingService.js:31-32`). Frontend: `PlayerDetail.jsx:956-959` computes `modelValue` and `modelEdge = modelValue - line`, and line 1123 renders them as the Projection card subtitle. In `pickFactorsService.js:64-66` the "Model vs line" factor uses the **edge residual** whenever it is present, so on the edge path `model_value` is not even the factor shown.
- The per-prop **feature code** does matter: `buildEdgeRow` (`mlPredictionService.js:465-488`) spreads the `buildMLFeatures` output into the edge row, so a feature bug there reaches the edge model. The per-prop **boosters** do not.

### How often each path runs (observed, export)

Rows created ≥ 2026-10-20: 38,252; `model_variant`: edge 38,252, anchored 0. Recommendations: UNDER 5,114, OVER 364, none (lean) 32,774.

### What the per-prop number is worth this season (computed from the export)

Rows with a line, an actual, `model_value` and `predicted_value` (n = 38,156; 96 rows lack `predicted_value`). `avg10` = the stored `*_avg_10` feature(s) summed for the prop. Sign = share of rows (excluding pushes) where the number sits on the same side of the line as the actual.

| prop | n | MAE line | MAE model_value | MAE pre_anchor | MAE avg10 | MAE predicted (edge) | sign model | sign pre_anchor | sign predicted |
|---|---|---|---|---|---|---|---|---|---|
| assists | 4,408 | 1.576 | 1.592 | 1.736 | 1.613 | 1.610 | 0.549 | 0.538 | 0.505 |
| pa | 4,309 | 5.396 | 5.701 | 6.157 | 5.751 | 5.506 | 0.504 | 0.508 | 0.489 |
| points | 5,302 | 4.816 | 5.066 | 5.522 | 5.126 | 4.903 | 0.500 | 0.499 | 0.487 |
| pr | 4,968 | 5.690 | 6.014 | 6.486 | 6.028 | 5.797 | 0.508 | 0.500 | 0.485 |
| pra | 5,187 | 6.078 | 6.451 | 6.946 | 6.511 | 6.187 | 0.510 | 0.504 | 0.484 |
| ra | 4,383 | 2.783 | 2.890 | 3.167 | 2.923 | 2.820 | 0.509 | 0.505 | 0.509 |
| rebounds | 5,150 | 1.988 | 2.044 | 2.235 | 2.059 | 2.020 | 0.518 | 0.522 | 0.503 |
| threes | 4,449 | 1.141 | 1.133 | 1.226 | 1.144 | 1.186 | 0.552 | 0.553 | 0.494 |
| **all** | **38,156** | **3.749** | **3.932** | **4.260** | **3.965** | **3.820** | **0.517** (18,973/36,665) | **0.515** | **0.494** (17,914/36,265) |

Readings:
- `model_value` is 0.8% better than the 10-game average and 4.9% worse than the line. The post-model layers (form blend, matchup, learned bias → `pre_anchor_value`) make it **worse** by another 8% (4.260) — they add noise.
- Bias: `model_value − line` averages +0.15 (assists) to +0.40 (points); `model_value` sits above the line on 59.6% of rows. "Model says UNDER" rows (n = 15,452) hit 54.3%; "model says OVER" rows (n = 21,302) hit 49.9%.
- By distance from the line, `model_value` sign accuracy: <2% 0.507 (n 2,674), 2–5% 0.504 (5,564), 5–10% 0.507 (8,327), 10–15% 0.515 (6,281), ≥15% 0.532 (13,819). The edge projection's sign accuracy by the same buckets: 0.493, 0.490, 0.494, 0.485, 0.507. (Cross-cutting note for the edge auditor: on the all-rows population the edge projection calls the side **wrong** more often than right, 49.4%, while the raw per-prop number it replaced is 51.7%. Picks are a filtered subset, so this is not the pick record, but it is the right direction of concern.)

---

## 2. What trained the live per-prop models; what the retrain adds; persistence

### Training data (observed)

- Metadata, every `ml/models/*_xgb_metadata.json`: `train_samples 24087, val_samples 5162, test_samples 5162` (= 34,411), `retrain_rows 0`, `training_mode "full"`, `promotion_reason "no_existing_model"`, `current_test_mae null`; **no dates are recorded**. Files dated 2026-10-19 12:09, committed in `831c8a7` (2026-10-19, "plus/minus ... dropped from the schema; all eight models retrained; test error unchanged (PTS 4.65 vs 4.62)"). `git status` shows them unmodified, so the Railway image serves exactly these files.
- Source: `ml/data/combined_training_data.csv` (gitignored; mtime 2026-02-11): 39,444 NBA.com `playergamelog` rows, 504 players, `season` 2024-25 (22,654 rows) and 2025-26 (16,790), game dates **2024-10-22 .. 2026-02-10**. `featureEngineering.js` skips each player's first 10 games and DNPs (`featureEngineering.js:164-181`) → 34,411 feature rows. I regenerated it with a path-patched copy (1.8 s) and reproduced the shipped PTS metadata exactly (test MAE 4.6522, val RMSE 6.3127), so the regenerated file is the training set.
- Consequence: the per-prop models have never seen the end of 2025-26 (Feb 11–Jun 2026) nor any 2026-27 game. Live features come from ESPN logs (`services/nbaApiService.js:251-305`, regular season + playoffs of this and last season), while training used NBA.com regular-season logs — the field mapping was fixed in `831c8a7`, but the `*_avg_season`, `*_hot_streak`, `pts_over_streak`, `*_hit_rate` features still use a different window: live = last ≤50 games (`mlPredictionService.js:42`), training = all prior games in the two-season file (median 49, p90 96, max 134 prior games per row).

| prop | features | test MAE (meta) | trees saved | best_iteration |
|---|---|---|---|---|
| PTS | 29 | 4.652 | 60 | 39 |
| REB | 22 | 1.939 | 49 | 28 |
| AST | 23 | 1.366 | 52 | 31 |
| 3PM | 20 | 0.933 | 67 | 46 |
| PRA | 26 | 6.088 | 72 | 51 |
| PR | 23 | 5.582 | 60 | 39 |
| PA | 23 | 5.091 | 58 | 37 |
| RA | 22 | 2.653 | 55 | 34 |

Naive baselines on the same PTS test split: `pts_avg_10` MAE 4.663, `pts_avg_season` 4.878. The model's edge over a 10-game average is 0.011 points.

### What the incremental retrain does (observed, code)

- `server.js:145-190`: 2 minutes after every start and then weekly, if `stats.evaluated − log.lastEvaluatedCount ≥ 20`, run `node scripts/retrainFromTracking.js --incremental` (10-minute timeout). It reads/writes the log at `path.join(__dirname,'data','retrain_log.json')` — **not** `DATA_DIR` — while `retrainFromTracking.js:25-26` writes `$DATA_DIR/retrain_log.json`. On Railway these are two different files (image copy vs volume).
- `retrainFromTracking.js`: step 1 `build_training_set.py` (SQLite → `ml/data/retrain_<prop>.csv`), step 2 `featureEngineering.js` (`combined_training_data.csv` → `training_features.csv`; failure is caught and ignored, lines 107-116), step 3 `train_xgboost.py --incremental [--retrain-data]` (lines 123-146). If training produces no `__RESULT_JSON__` the script still writes the log (`lastResult: null`) and exits 0 unless the process itself exits non-zero.
- `train_xgboost.py --incremental`: 50 more boosting rounds at `learning_rate 0.05`, `xgb_model=existing_model` (lines 183-224), on the same 34,411 rows plus any merged retrain rows; promoted only if test MAE ≤ current + 0.05 (lines 245-263). Without retrain rows "incremental" just adds trees to the same stale data.
- History: `data/retrain_log.json` records 3 runs (2026-02-18 incremental, 2026-02-23 incremental, 2026-03-05 full), each `retrainRows: 0` — feedback data has never been in a completed run. The only uncommitted change in the repo is `lastEvaluatedCount: 304 → 592` (mtime 2026-10-30 09:27), i.e. `server.js` wrote the count after a pipeline run that did not update `lastRetrain` — a run whose training step failed.

### Persistence on Railway (observed config; runtime behaviour suspected)

- `backend/Dockerfile`: `python:3.11-slim` + Node 20, `pip install numpy pandas scikit-learn xgboost`, `COPY . .`, `CMD node server.js`. `backend/.railwayignore` excludes `ml/data/` and `ml/data/*.csv`; the repo `.gitignore` excludes `backend/ml/data/*.csv`. So the image has **no** `combined_training_data.csv` and **no** `training_features.csv`.
- Therefore on every Railway run: step 1 succeeds (reads `$DATA_DIR/predictions.sqlite`; writes CSVs into the container's `/app/ml/data/`), step 2 fails (ENOENT, swallowed), step 3 hits `train_xgboost.py:337-341` ("Training data not found") and returns without a result → `lastResult: null` written to the volume log; `server.js` then bumps the image-copy log. **No model has ever been retrained on Railway**, and `/api/health` shows the live process (commit `f1f2549`) has been up since 2026-11-11T21:01Z, so the cron has fired at least six times for nothing (each time loading ~42.8k JSON rows from SQLite into a Python process).
- Even a successful run would write to `/app/ml/models/` (container disk, `train_xgboost.py:33,269`), not the volume, and be lost at the next deploy. (Side note: `predict_xgboost.py` loads model files on every spawn, so a new file would take effect immediately — the "Restart the backend" message at `retrainFromTracking.js:191` is wrong in both directions.)
- Locally: `ml/data/training_features.csv` is **0 bytes** (mtime 2026-10-31 18:01:23, same minute as the retrain CSVs and commit `2e94f24`). `pd.read_csv` on it raises `EmptyDataError: No columns to parse from file`, which `train_xgboost_model` does not catch → the script dies → no retrain is possible on this machine until the file is regenerated (which works and takes 1.8 s).
- The only working retrain path in the project is the weekly GitHub Action `.github/workflows/model-grading.yml`, and it retrains the **edge** model and opens a PR; there is no equivalent for the per-prop models.

---

## 3. Are the retrain CSVs built correctly?

`build_training_set.py` (observed):
- Reads the SQLite store (`DATA_DIR/predictions.sqlite`, lines 55-62) or `predictions.json`; keeps rows that are `evaluated`, have an actual, have a `feature_vector`, match the prop (lines 91-123), dedups on `(player, next_game.date, prop)` keeping the first stored row (126-133), and pulls features **in schema order from the stored live feature vector** (135-147). Missing feature → row skipped.
- Lines 149-160 are a no-op: every branch sets `target_val = actual`. That is still correct, because the grader stores the combined stat for combos: `predictionEvaluationService.js:44-62` `STAT_EXTRACTORS` sum pts/reb/ast for `pra/pr/pa/ra`. Cross-check on the written CSVs vs the export: Jayson Tatum 2026-10-20 pts 13 / reb 4 / ast 11 → `retrain_pra.csv` target 28, `pr` 17, `pa` 24, `ra` 15; Paul George 38/5/3 → 46/43/41/8; Payton Pritchard 17/4/1 → 22/21/18/5. All match.
- DNP rows: `markPredictionDNP` sets `actual_value = null` (`predictionTrackingService.js:605-609`), so they fall out via the `no_actual` check even though the script has no `dnp`/`expired` filter. Real zeros (3PM, assists) are kept, which is right.
- What is on disk: 8 CSVs of 65–88 rows each, games 2026-10-20..22, written 2026-10-31 18:01 from the (partial) local store. The production store would yield roughly 8–9k rows per prop today (the export has 69,155 evaluated rows with vectors).
- Two real problems:
  1. **The merge cannot run.** `train_xgboost.py:93-109` concatenates `df[required]` (whose `game_date` column is `int64` years — see §4) with the retrain frame (`game_date` ISO strings). `sort_values('game_date')` on the mixed column raises `TypeError: '<' not supported between instances of 'str' and 'int'` — reproduced with the real files. So `--retrain-data` has never worked and the feedback loop is broken at the join.
  2. **Semantics differ between the two sources being merged.** Retrain rows carry live `buildMLFeatures` values (ESPN logs, ≤50-game window, regular season + playoffs, rest features relative to the upcoming game); base rows carry `featureEngineering.js` values (NBA.com, all prior games across two seasons, regular season only). Same column names, different definitions for the `_season`-based features. The right fix is one feature function for both (see §6).
- Minor: the retrain CSV header has 80 named columns and properly quoted ISO dates (csv module), so it does not suffer the shift described in §4; it is the base CSV that is malformed.

---

## 4. Does the split leak?

### What the code intends (observed)
`train_xgboost.py:131-139`: sort by `game_date`, 70/15/15 by position; early stopping on `val` (`evals` at line 215), `test` kept separate; promotion gate compares old and new model on the same `test` (164-169, 245-263). Test is **not** the early-stopping set, and the metadata reports val and test separately.

### What actually happens (observed, reproduced)
- `featureEngineering.js:496-511` joins values with `,` and never quotes; `game_date` is `Nov 13, 2024` (quoted in the source CSV, unquoted on output). Header: 80 fields; data rows: 81 fields. `pd.read_csv` then treats the first field as the index and shifts every column one to the left: `df['player_name']` holds game ids, `df['game_id']` holds `"Nov 13"`, **`df['game_date']` holds `2024`/`2025`/`2026` as `int64`**, and `pts_avg_3` onward line up correctly (which is why the models still train). Reproduced: `sorted(df['game_date'].unique()) == [2024, 2025, 2026]`; and with this exact parse I reproduced the shipped PTS metadata (test MAE 4.6522, val RMSE 6.3127) to four decimals.
- So the sort key is the **year**, and within a year the order is whatever pandas' unstable quicksort leaves of the player-grouped file order. Result for PTS (identical row counts for every prop):
  - TRAIN 24,087: all 2024 rows + most 2025 rows; real dates 2024-11-09..2025-12-31, every month Nov 2024–Dec 2025.
  - VAL 5,162: 4,027 leftover 2025 rows from **every** month (Jan–Apr and Oct–Dec 2025) + 1,135 rows from Jan–Feb 2026.
  - TEST 5,162: 2026-01-01..2026-02-10 only.
  - A correct chronological split would be train ≤ 2025-11-30, val ≤ 2026-01-07, test to 2026-02-10.
- Leakage assessment: TEST is clean by luck of year granularity — 0 of 5,162 test rows have a later TRAIN row for the same player. VAL is not: it is a random sample of 2025 interleaved with TRAIN (113 val rows, 2.2%, have a later TRAIN row for the same player, and every 2025 val row's target sits inside the rolling features of adjacent TRAIN rows). Early stopping therefore runs on partly in-sample data; the reported `val_mae` is optimistic and `best_iteration` is slightly too late. The reported test numbers are trustworthy for Jan–Feb 2026.
- Trees used: `model.predict()` with no `iteration_range` (`train_xgboost.py:227-229`, `predict_xgboost.py:63`) uses all saved trees (60 for PTS) instead of `best_iteration+1` (40). Effect is tiny (test MAE 4.6522 vs 4.6471; val RMSE 6.3127 vs the booster's `best_score` 6.2975) but it means the metrics and live scores both come from the over-fit tail.
- Fragility warning: if someone fixes the CSV quoting **without** parsing dates, `game_date` becomes strings like `Apr 01, 2025` and the sort turns alphabetical by month name (`Apr < Dec < Feb < Jan < Mar < Nov < Oct`): test = October/November games, train = April/December/January of the same seasons — genuine training-on-the-future. Parse to datetime before sorting.

---

## 5. The PyTorch files: dead or live?

Dead in production (observed):
- `Dockerfile:8` installs only numpy/pandas/scikit-learn/xgboost ("no PyTorch to keep image small").
- `mlPredictionService.js:15` spawns only `predict_xgboost.py`. `ml/predict.py` and `ml/train.py` are referenced only by `ml/train_pipeline.sh:74,94` and `ml/test_prediction.js:88`. `areModelsAvailable()` (`mlPredictionService.js:575-586`) checks for `<prop>_model.pth` files but its only caller is `ml/test_prediction.js:80`. `backend/model/predict.py` + `hoopforecast_model.pth` are referenced by nothing.
- Tracked and shipped in every image via `COPY . .`: `ml/best_model.pth`, `ml/model.pth`, `ml/tree_model.pkl` (875 KB), `ml/meta_model.pkl`, `ml/scaler.pkl`, `ml/models/<prop>_model.pth` and `<prop>_scaler.pkl` (×8), `ml/models/<prop>_metadata.json` (×8, torch metadata), `model/hoopforecast_model.pth` (229 KB), `model/scaler.pkl` — 1.6 MB. `ml/requirements.txt` still lists `torch>=2.0.0`; `ml/feature_list.json` is a 6-feature relic. `train_pipeline.sh` still ends in `python3 train.py`.
- Recommendation: delete all of it (and `areModelsAvailable`), or move to an `archive/` folder outside the image.

---

## 6. Retraining the per-prop models on `final_training_dataset_clean.csv`

### The dataset (observed)
- 576,130 rows, 2,537 players, `season` 2010.0–2026.0 (end-year; 2026.0 = 2025-10-02..2025-12-03), `gameDateTimeEst` 2009-10-01..2025-12-03. `gameType`: Regular Season 484,751; Preseason 42,540; Playoffs 35,262; blank 9,224; NBA Cup / in-season / play-in ≈ 4,200.
- 106,773 rows (18.5%) have `numMinutes 0` (DNP rows). ESPN live logs never contain such games, so drop them from both the history window and the targets.
- `numMinutes` is decimal minutes, `fieldGoalsPercentage` is 0–1 (same scale `buildMLFeatures` expects), `home`/`win` are 0/1, `days_rest` is precomputed (blank on a player's first game).
- Regular-season player-seasons: 8,302; with ≥11 games: 7,687; target rows beyond each player-season's 10th game ≈ 404,626 (more if windows roll across seasons as the live path does).
- It stops at 2025-12-03. The newer material is `combined_training_data.csv` (NBA.com, to 2026-02-10) and `data/backfill_gamelogs.json` (ESPN, 422 players, 32,093 games, 2025-10-21..2026-12-16 — but only `d,e,o,h,min,pts,reb,ast,fg3m`, so it cannot feed `fga/fg3a/fta/fg_pct/plus_minus/result` features without a re-pull).

### Field mapping to what `buildMLFeatures` reads (`mlPredictionService.js:45-78`)
`pts←points`, `reb←reboundsTotal`, `ast←assists`, `fg3m←threePointersMade`, `minutes←numMinutes`, `fga←fieldGoalsAttempted`, `fg3a←threePointersAttempted`, `fg_pct←fieldGoalsPercentage` (or `fgm/fga`), `wl←win` ('W'/'L'), `date←gameDateTimeEst`, `fta←freeThrowsAttempted`, `plus_minus←plusMinusPoints`; per target game `context.isHome←home`, `context.nextGameDate←gameDateTimeEst`; season label falls out of `seasonLabelOf(date)`. Every input exists; nothing has to be approximated.

### What it would take
1. **Build the training set with the live function, not a port.** `buildMLFeatures` is exported (`mlPredictionService.js:596`). A Node script: group by `personId`, drop 0-minute rows, sort by date, and for each target game *i* ≥ 10 call `buildMLFeatures(games.slice(max(0,i-50), i), 'PTS', { isHome: home_i, nextGameDate: date_i })`; write the ~70 features + the eight targets (`points`, `reboundsTotal`, `assists`, `threePointersMade`, and the sums) + `player_id`, ISO `game_date`, `season`, `gameType`. Quote fields (or write JSON lines / parquet). This guarantees the training definitions equal the serving definitions (window, rest-relative-to-next-game, season features) — the mismatch that `831c8a7` found costing more than the model's whole edge. Cost: ~400–450k calls on ≤50-game windows; minutes on a laptop.
2. **Decide the population once and apply it to both sides.** `parseEspnGamelog` skips preseason but keeps playoffs (`nbaApiService.js:351-354`), so train on regular season + playoffs, drop preseason/Cup, and let windows roll across seasons (the live path passes two seasons of logs). Keep the "≥10 prior games" rule (live requires 10).
3. **Fix `train_xgboost.py`:** parse `game_date` to datetime before sorting; split by **date** (e.g. train ≤ 2023-06, val 2023-24, test 2024-25 + 2025-26) rather than by row position; predict with `iteration_range=(0, best_iteration+1)`; record date ranges and row counts in the metadata; stop using the base-CSV + retrain-CSV merge (one dataset built by one function); raise `num_boost_round` (≥1,000 at eta 0.03–0.05) and `min_child_weight` (≥20) for the larger set.
4. **Bring the data to the present**: either re-pull ESPN logs with full box stats for 2025-26 and 2026-27 (the backfill script already has the player/ESPN-id list) or extend the NBA.com collector; the 576k set alone ends a year before today.
5. **Acceptance test that matters:** score this season's 38k stored feature vectors with the candidate (they are exactly the live inputs) and compare with the table in §1: line MAE 3.749, current `model_value` 3.932, `avg10` 3.965; sign-vs-line 51.7%.
6. **Deploy like the edge model does:** train offline (laptop or the grading Action), commit the model JSON + metadata; disable or no-op the Railway cron (`server.js:188-190`), which can never succeed in the image.

### What to expect (suspected)
A game-log-only regressor trained on 400k+ rows with these features should improve on the current models (more data, fixed split, no train/serve drift) but will most likely land between the 10-game average and the line — I would expect MAE ≈ 3.80–3.90 on the §1 population, still above the line's 3.749. The line is a consensus of 15 books that already prices minutes, injuries and role changes, none of which is in a box-score history. "Model_value as a strong independent projection that beats the line" is not the realistic goal; "a clean, present-day projection whose `model − line` residual is a feature for the edge model, replacing the current drifting one" is. The pieces of real information this dataset adds that the line may not fully price are the team-box fields (pace proxies via `fieldGoalsAttempted_team`, `turnovers_team`, score margins → blowout/minutes risk), which the current features ignore.

---

## Appendix — evidence pointers

- Export profile: 69,155 rows, created 2026-03-11..2026-12-16, 78 feature keys on recent rows (69 on March rows; the 9 `cur_season_*`/`prev_season_*`/`min_delta_season` keys were added later), `method` always `xgboost_model`, `model_version` null for 32,693 rows (pre-Oct-21), then `2026-10-21-guard2` 690, `2026-10-25-calib1` 5,003, `2026-10-31-livemap1` 5,645, `2026-11-09-clamp1` 25,124.
- `/api/health` (GET, 2026-12-16): `commit f1f2549`, `startedAt 2026-11-11T21:01:18Z`, store rows 42,813, teamStats seasons 2024-25/2025-26/2026-27.
- Scratch outputs: `/private/tmp/claude-501/s/358675841971/scratchpad/perprop-auditor/training_features_regen.csv` (34,411 rows, 80 header fields / 81 data fields), `/private/tmp/claude-501/s/358675841971/scratchpad/perprop-auditor/fe/featureEngineering.js` (path-patched copy).
