# Grading, evaluation and tracking audit

Auditor: grading subsystem. Date: 2026-12-16. Read-only; nothing in the repository was changed except this report.

Scope: `backend/services/predictionEvaluationService.js`, `predictionTrackingService.js`, `edgeGradingService.js`, `closingLineService.js`, `batchPredictionCron.js`, `lineMoveQueue.js`, `predictionCron.js`, `backend/scripts/evaluatePredictions.js`, `gradeEdgeModel.mjs`, `checkEdgeGrading.mjs`, plus the parts of `nbaApiService.js`, `oddsEventCache.js`, `routes/playerRoutes.js` and `server.js` that the grading path depends on.

Data used:
- `/private/tmp/claude-501/s/358675841971/scratchpad/export_dec16.json` (exported 2026-12-16T23:53Z): 39,458 rows. Every row is `evaluated=true, dnp=false, expired=false` with a non-null `actual_value`, because the export endpoint defaults to `evaluated=1`, which applies `p.evaluated && !p.expired && !p.dnp && p.actual_value != null` (`predictionTrackingService.js:375-384`, `routes/performanceRoutes.js:90`). DNP and expired rows are therefore **absent from both exports** (the fresh feature-vector export at `backend/data/predictions_export_fv.json` has 0 `"dnp":true` rows for the same reason).
- Two read-only production probes: `GET /api/performance/export?limit=1&evaluated=0` (total 42,815 live rows) and `GET /api/performance/edge` (summary cached 2026-12-17T00:11Z).
- ESPN public endpoints (read-only): scoreboards for every US date 2026-10-19..2026-12-16, 8 box scores, 2 athlete game logs, 1 roster.
- The repo's own verifier `scripts/checkEdgeGrading.mjs --in <export> --date ...` run on six game dates (6,457 graded rows re-derived from ESPN box scores).

Scratch scripts and raw outputs: `/private/tmp/claude-501/s/358675841971/scratchpad/grading-auditor/` (`measure.py`, `measure2.py`, `measure3.py`, `collisions.py`, `collisions2.py`, `classify_check.py`, `*_out.txt`, `check/check_dates_full.txt`, `espn/`).

---

## 0. Short answers

1. **actual_value** comes from the ESPN athlete game log, matched by **player name string → ESPN roster search (substring match, first result)** and the **UTC calendar date of tip-off**; no event id is used. Both the store and ESPN date games in UTC, so the ordinary ET/UTC boundary is handled (81% of games have a UTC date different from the US date and grade correctly). The one real wrong-game mechanism is a **back-to-back whose two games fall on the same UTC date** (late tip, then a matinee the next US day). Four team-dates had that in 58 days; it produced 12 rows graded against the wrong game, a race that graded 4 rows 14 hours *before* their game, and the second game of each pair being mostly **never predicted** (0 of 11 DET players on 10-28, 1 of 10 MIA on 10-24). Separately, grading at tip+4..10h reads provisional box scores: ~0.9% of rows differ by ±1 from the final box score, flipping the result on ~0.2%.
2. **DNPs are voided, not zeroed.** When a player's game log has no entry for the date, the row is skipped until 3 days after the game date, then marked `dnp=true, actual_value=null, evaluated=true` and excluded from grading. ESPN's game log omits games the player did not appear in (verified: Kyrie Irving's log has no row for the game he sat), so the DNP-as-0 bias does not exist in the record. Measured: 2,087 graded rows (5.29%) have `actual_value=0`; only 58 have a line ≥ 10; 1,978 of the 2,087 have another prop of the same player-game with a non-zero actual (a real zero in threes/assists/rebounds), and 0 of 6,457 rows re-checked against box scores were "graded but did not play". Removing every zero row moves the UNDER-pick hit rate since Nov 1 from 49.85% (2,505/5,025) to 49.11% (2,432/4,952); removing only zeros with line ≥ 10 gives 49.74%. About 1,850 rows (4.3% of the live store) are DNP/expired voids, estimated from totals.
3. **The record is graded at its LAST revision** (`storePrediction` overwrites line, projection, probability and recommendation in place; `first_prediction` keeps only the first). 24,482 of 39,458 rows (62%) were revised; the line moved between first and last on 15,545; the recommendation changed on 1,867. First-shown picks hit 50.9% (4,871 rows, live summary) vs 49.85% for the graded (final) picks. The stored `betting_line` is always the line of one book at the time of the last revision (`market.line == betting_line` on 39,454/39,454 rows), so it was available somewhere, but on 12.3% of rows that book is a DFS app (PrizePicks 3,459, Underdog 1,396). The closing consensus line differs from the stored line on 15.5% of rows (5,611/36,202), almost always by exactly 1.0.
4. A **pick** is any eligible row whose final `recommendation` is OVER/UNDER. **Units** use `best_bet.odds` only when `best_bet.side` equals the recommendation, otherwise **−110**: that applies to 5,800 of 5,822 picks (best_bet is non-null on 37 rows, 35 of them from October), so the reported ROI (−4.83%, −242.68 u on 5,025 picks since Nov 1) is a flat −110 figure. At the consensus price of the picked side (median −115; 66% of picks were priced worse than −110) the same picks return **−7.8%**. **CLV**: the closing line moved toward the pick on 22.0%, stayed on 59.2%, moved against on 18.8% (measured from the first-shown line, the service's method); from the graded line it is 9.7% / 80.6% / 9.7%. The **closing no-vig probability of the picked side averages 0.5045** (0.500–0.507 every week); at pick time it was 0.5048. The market priced these picks as coin flips before and after; break-even at −110 needs 0.524.
5. The batch does **not** create duplicate rows: `storePrediction` upserts on (player name, case-insensitive, prop, UTC game date), the startup `dedupeGamePredictions` collapses legacy date spellings, and `eligibleRows` dedupes again. The export has 0 duplicate (player, prop, date) keys and 0 duplicate ids. The only duplicates are **different spellings of one name across books** ("Jabari Smith Jr" / "Jabari Smith Jr.", "R.J. Barrett" / "RJ Barrett"): 16 player-prop-games graded twice, all in October.

Bottom line for the 49.9%: the grading is **honest to within about 1%**. Wrong-game rows (12 found on 4 team-dates), stat corrections (~0.2% flips), zero-actuals (a 0.7-point lift on the under hit rate) and name duplicates together cannot move a 5,000-pick record by more than ~1 point in either direction. The record says what it says: the picks have no edge and no closing line value, and the stated probabilities (mean 56.6% on UNDER picks) are worse than a coin flip (log loss 0.7030 vs 0.6931).

---

## 1. How actual_value is obtained, and whether it can be the wrong game

### 1.1 Code path (observed)

1. `server.js:98-135`: `runEvaluation` runs 30 s after start and every 6 h and calls `evaluatePendingPredictions()`.
2. `predictionEvaluationService.js:75`: `getPendingEvaluations({ now })` is computed **once** at the start of the run. `predictionTrackingService.js:662-703`: a row is pending when `!evaluated` and `now - commence_time >= GRADE_AFTER_TIP_HOURS (4h)` (`:649`, `:690-692`); without a tip time, when the game date is more than a day old (`:693-695`); rows whose game date is older than 30 days are auto-marked `expired` with `actual_value=null` (`:677-688`).
3. For each pending row the player's stats are fetched by **name** with `getPlayerStats(prediction.player_name)` (`predictionEvaluationService.js:129`; `nbaApiService.js:470-477`, ESPN first, NBA.com fallback), cached per lowercase name for the run (`:114-141`).
   - `searchPlayersESPN` (`nbaApiService.js:28-218`) downloads all 30 rosters, normalises diacritics/punctuation, strips Jr/Sr/II/III/IV (`:49-53`), and keeps athletes whose full/display/short name **contains** the search string or contains every token (`:138-148`); results are sorted with "starts with" first, then alphabetically (`:206-215`), and **the first result is used** (`:245`).
   - `getPlayerStatsFromESPN` (`:231-340`) requests the game log three times (current season id, default, previous season; `:264-276`), parses `eventMeta.gameDate.split('T')[0]` as the date (`:385-387`, a UTC timestamp such as `2026-11-15T00:30:00.000+00:00`), then **keeps one game per date** ("a player can't play twice in a day", `:291-300`) and sorts newest first.
4. `findGameForPrediction` (`predictionEvaluationService.js:26-42`): exact match on the normalised stored date (`:30-32`) **without an opponent check**; only the fallbacks (UTC date of `commence_time`, and 12 h earlier) check the opponent (`:34-41`).
5. `actualForProp` (`:44-61`) extracts the stat (`g.pts ?? g.points ?? 0`; combos summed) and `updatePredictionOutcome` (`predictionTrackingService.js:554-592`) writes `actual_value`, `evaluated=true`, `evaluated_at`, and the accuracy fields.
6. No event id is stored or used: `next_game` carries `date, opponent, is_home, team, commence_time` (`predictionTrackingService.js:469-475`); the player route has `gameInfo.event_id` (`routes/playerRoutes.js:278`) but it is not passed into `nextGameInfo` (`:282-288`, `:585-591`).

Timezone: the batch stores `date = event.commence_time.split('T')[0]` (`batchPredictionCron.js:85`), i.e. the **UTC** date of the Odds API tip time, and ESPN's game log is also UTC-dated. 321 of 396 regular-season games this season (81.1%) have a UTC date different from the US date; they grade on the exact-date match. The player page stores `toLocaleDateString('en-US', …)` (`routes/playerRoutes.js:275, 513`) which `normalizeGameDate` (`predictionTrackingService.js:399-407`) converts in the server's local time (UTC on Railway), so it also yields the UTC date; the export has 0 rows whose `next_game.date` differs from the UTC date of `commence_time`.

Grading lag (observed): `evaluated_at − commence_time` median 7.9 h, p10 5.3 h, p90 9.1 h, max 10.1 h.

### 1.2 Wrong game: the same-UTC-date back-to-back (observed, confirmed against ESPN)

When a team plays a late game (≥ 7:00 pm ET in EST, so ≥ 00:00Z) and a matinee the next US day (< 7 pm ET, so < 00:00Z), **both games share one UTC date**. ESPN scoreboards for 2026-10-19..12-16 show four such team-dates among 396 regular-season games:

| team | UTC date | game 1 | game 2 |
|---|---|---|---|
| MIA | 2026-10-24 | 00:00Z DET@MIA | 22:00Z MIA@CHA |
| DET | 2026-10-28 | 00:00Z DET@NYK | 23:00Z CHA@DET |
| DAL | 2026-11-15 | 00:30Z DAL@CLE | 23:00Z DAL@BOS |
| BKN | 2026-11-28 | 00:30Z BKN@TOR | 23:00Z BKN@CHA |

P.J. Washington's ESPN game log (fetched 2026-12-16) has two entries dated 2026-11-15 (BOS 23:00Z and CLE 00:30Z, newest first), so `nbaApiService.js:291-300` **drops the CLE game** from his log entirely; Kyrie Irving's log has only the CLE entry (he sat the BOS game) and no 0-minute row.

What the code does with such a pair:
- The store key is (player, prop, UTC date), so game 2 can never have its own record. `fetchPlayersWithLines` keys its `seen` map on `player|prop` (`batchPredictionCron.js:49, 74-94`): while both games are in the 36 h slate window (`oddsEventCache.js:109-112`), game 2's books are **merged into game 1's market summary** and game 2 is not predicted. Once game 1 tips it leaves `upcomingUnstartedEvents` (`oddsEventCache.js:402-408`), and the next batch stores game 2's prediction into game 1's record as a *revision* (`predictionTrackingService.js:485-523`), overwriting line, projection, recommendation and `next_game` (opponent, commence_time) — unless game 1 has already been graded, in which case the record is frozen (`:421-423`) and **game 2's prediction is silently dropped**.
- Grading then matches by date only: a record now labelled game 2 but graded before game 2 is scored against game 1; a record of a player who only played game 1 but is labelled game 2 is scored against game 1 (that is Kyrie's 8 rows: labelled DAL@BOS, actuals 34/6/5/7 are his CLE line).

Measured on the export (238 rows on those four team-dates, each row compared with both box scores):

| team-date | rows | point at G1 / G2 | correct | ambiguous (same value both games) | wrong game |
|---|---|---|---|---|---|
| MIA 10-24 | 66 | 65 / 1 | 61 | 5 | 0 |
| DET 10-28 | 56 | 56 / 0 | 49 | 7 | 0 |
| DAL 11-15 | 60 | 15 / 45 | 45 | 4 | 11 (Kyrie Irving ×8, P.J. Washington pra/ra, Zaccharie Risacher pra) |
| BKN 11-28 | 56 | 28 / 28 | 52 | 3 | 1 (Danny Wolf pra) |

Second games not predicted at all: MIA 10-24 only 1 of the 10 Heat who played game 2 has any record pointing at it; DET 10-28 0 of 11; DAL 11-15 7 of 12; BKN 11-28 4 of 9. Two of the "ambiguous" DAL rows (P.J. Washington pra 15, ra 5) match neither final box score: they were graded against game 1's provisional numbers (14, 4) *and* labelled game 2 (17, 9).

### 1.3 Race between the batch and the evaluator (observed)

Four rows in the export were graded **before their game tipped**: P.J. Washington pra and ra and Zaccharie Risacher pra (DAL@BOS 23:10Z Nov 15; `updated_at` 09:03Z, `evaluated_at` 09:06-09:08Z the same morning) and Danny Wolf pra (BKN@CHA 23:10Z Nov 28; updated 09:02Z, evaluated 09:11Z). Mechanism: `evaluatePendingPredictions` builds the pending list once (`predictionEvaluationService.js:75`) and then walks it with 1–2 s sleeps per player (`:120, :200`), while a concurrent batch run (`server.js:248` fires `ensureSlatePredicted` 20 s after start, `runEvaluation` 30 s after start; the 2 h batch and 30 s-debounced line-move runs can also overlap) mutates the same record objects in place via `Object.assign(existing, …)` (`predictionTrackingService.js:500`). The evaluator grades the revised record against the game it found for the old one and freezes it. The count is small (4 rows in 39,458), but it only shows up on collision dates because elsewhere a revision does not change the game.

### 1.4 Provisional box scores (observed)

`checkEdgeGrading.mjs --in … --date` on 2026-10-24, 10-30, 11-14, 11-15, 11-19, 11-28 (6,457 graded rows): 6,257 agree with ESPN's final box score (96.9%). The 200 flagged rows split into:
- 127 "player not in box score" that are **checker artifacts** (its `normName` keeps suffixes; "Paul Reed Jr" vs ESPN "Paul Reed", "Herb Jones" vs "Herbert Jones", "Derrick Jones" vs "Derrick Jones Jr.", "Robert Williams" vs "Robert Williams III", "Ron Holland" vs "Ronald Holland II"). Spot check: Paul Reed Jr 2026-10-24 stored points 19 / rebounds 11 = ESPN 19 / 11. The production grader's suffix-stripping substring search resolved these correctly.
- 61 rows (0.94%) that differ by exactly ±1 (27 at −1, 34 at +1) in rebounds/assists and their combos — **stat corrections** applied after the tip+4..10 h grading window (Kevin Durant assists 6→5, Deni Avdija rebounds 6→7, Trae Young rebounds 7→6, …). 11 of the 61 flip the over/under result (7 stored-under→correct-over, 4 the other way), 1 of them a pick.
- 12 collision wrong-game rows (section 1.2).
- 0 rows "graded but did not play".

### 1.5 Other wrong-game/wrong-player risks (suspected, not observed)

- Name search is substring/any-token with the first result taken (`nbaApiService.js:138-148, 206-218`); a sportsbook nickname that is a substring of two active players would grade the alphabetically first. No instance was found in the box-score sample; the export's player→team mapping is consistent (only Dejounte Murray and Jalen Green appear under two teams, a trade).
- A postponed game leaves no game-log entry on the stored date, so the row becomes a DNP void after 3 days; it is not graded against another game unless the make-up date shares a UTC date with another game.
- `predictionCron.js:72-80` (the Firestore user-pick resolver, separate from the model record) compares `new Date(pred.gameDate)` with the ESPN UTC date using local `getFullYear/getMonth/getDate`; correct on a UTC server when `gameDate` is ISO, timezone-dependent otherwise. Not measured.

---

## 2. DNP handling

Code path (observed): if the player's log has no games at all, or no game matches the date, the row is **skipped** (`skipped++`, nothing written) until `daysSinceGame >= DNP_AFTER_DAYS (3)` (`predictionEvaluationService.js:5, 144-171`), then `markPredictionDNP` sets `evaluated=true, actual_value=null, actual_points=null, accuracy=null, dnp=true` (`predictionTrackingService.js:598-613`). `eligibleRows` drops `dnp`/`expired` rows and rows without an actual (`edgeGradingService.js:96-97`); the export endpoint drops them too. The `?? 0` defaults in `STAT_EXTRACTORS` (`predictionEvaluationService.js:44-55`) only apply to a game-log row that exists but lacks the stat key, which ESPN rows never do (`parseEspnGamelog` skips rows with fewer than 14 stats, `nbaApiService.js:363`). ESPN's athlete game log does not list games the player did not appear in (Kyrie Irving's log, section 1.2), so a scratch/rest never becomes a 0. The repo's unit check covers this (`checkEdgeGrading.mjs:123, 129`).

Measured on the export (39,458 graded rows):
- `actual_value == 0`: **2,087 rows (5.29%)**: threes 1,168, assists 469, rebounds 186, points 168, ra 36, pa 25, pr 23, pra 12. Lines: 1,844 below 5, 185 at 5–9.5, 55 at 10–14.5, 2 at 15–19.5, 1 at 20.5.
- `actual_value == 0` and line ≥ 10: **58 rows** (points 22, pr 14, pa 12, pra 10); 11 of them were UNDER picks, 47 leans.
- 1,978 of the 2,087 zero rows have a sibling prop (same player, same game) with a non-zero actual, i.e. the player certainly played. The remaining 109 rows belong to 30 player-games where every prop is 0 (25 of them with a points-like line ≥ 5, e.g. Landry Shamet 2026-10-30, A.J. Green 2026-11-11, Ousmane Dieng 2026-11-14). Four of those dates were in the box-score check and none was flagged as not having played: these are short appearances with no counting stats, not DNPs.
- Zero rows that were picks: 73 UNDER, 1 OVER.

Under hit rates with and without zero rows:

| slice | rows | realised actual<line | picks | pick hit | UNDER n / hit | OVER n / hit |
|---|---|---|---|---|---|---|
| all graded rows | 39,458 | 52.10% | 5,822 | 50.31% | 5,201 / 50.45% | 621 / 49.11% |
| minus actual=0 | 37,371 | 49.43% | 5,748 | 49.69% | 5,128 / 49.75% | 620 / 49.19% |
| minus (actual=0 & line≥10) | 39,400 | 52.03% | 5,811 | 50.22% | 5,190 / 50.35% | 621 / 49.11% |
| game date ≥ Nov 1 (= live record) | 31,149 | 51.82% | 5,025 | 49.85% | 5,025 / 49.85% | 0 |
| ≥ Nov 1 minus actual=0 | 29,474 | 49.08% | 4,952 | 49.11% | 4,952 / 49.11% | 0 |
| ≥ Nov 1 minus (actual=0 & line≥10) | 31,101 | 51.74% | 5,014 | 49.74% | 5,014 / 49.74% | 0 |

The zeros are real outcomes, and they are 0.7 points of the UNDER pick hit rate and 2.7 points of the all-row under base rate (relevant to anyone fitting the residual→probability map on "actual < line" outcomes, because 0 on a 0.5 threes line and 0 on a 7.5 points line are both unders).

Volume of voided rows (estimated from read-only totals): live store 42,815 rows; 39,458 graded with an actual; 1,505 pending for the current versions (live summary); so **≈1,850 rows (4.3%) are DNP or expired voids**. They are not in any export (`evaluated=1` default), so nobody has checked whether "DNP" rows include players who did play under a name ESPN spells differently; `checkEdgeGrading.mjs` has the "marked DNP but played" check (`:270-274`) but it can only run on an `--all` pull (`pullPredictions.mjs --all`).

---

## 3. Revisions

Code (observed): `storePrediction` (`predictionTrackingService.js:409-532`) finds the row by (player name, prop, UTC date) through `idsForGame` (`:107`, `player_name COLLATE NOCASE`, `:64`). If any match is already evaluated it returns without writing (`:421-423`). Otherwise, if any of model_version / predicted_value / betting_line / over_probability / recommendation changed (`:486-490`), it **replaces the record's fields in place**, keeps id/created_at/actual/evaluated, merges `next_game`, increments `revisions`, sets `updated_at`, and stores a `first_prediction` {predicted_value, betting_line, over_probability, recommendation, market, best_bet, at} only the first time (`:498-516`). Intermediate revisions are lost. Revisions come from the 2 h batch when a stored row is older than 3 h or its line moved (`batchPredictionCron.js:115, 131-136, 184`) and from line-move repredictions within 6 h of tip (`:296-351`; `oddsEventCache.js:105, 476`).

Which prediction is graded: **the last one**. `eligibleRows` uses `p.betting_line`, `p.recommendation`, `p.over_probability` (`edgeGradingService.js:100-101, 125-126`); the `first_pick` block grades `first_prediction` against its own line (`:144-158, :315-326`); CLV uses the first line only when the first recommendation equals the final one (`:218-221`).

Measured:
- 24,482 of 39,458 rows (62%) have `first_prediction`; revisions: 1 on 8,700 rows, 2 on 5,989, 3 on 3,844, 4 on 2,422, 5 on 1,531, 6+ on 1,996 (max 17).
- Line moved between first and last on 15,545 revised rows (63.5%). Recommendation changed on 1,867: lean→UNDER 775, UNDER→lean 743, lean→OVER 195, OVER→lean 119, UNDER→OVER 30, OVER→UNDER 5.
- Picks as graded (final): 49.9% on revised rows (n=4,327), 51.4% on never-revised rows (n=1,495). Picks that were the same side first and last: 49.5% (n=3,322). Picks that only became picks in a later revision: 51.2% (n=1,005). First-shown picks that were later withdrawn to a lean would have hit **56.2% at their first line** (n=862). Live summary `first_pick`: 2,479/4,871 = 50.9% vs 49.85% final.
- UNDER picks (current versions) that were revised: 3,668; final line − first line averages **+0.21**; the line fell (worse for an under) on 1,094 (hit 47.9%), unchanged 1,197 (48.0%), rose 1,377 (51.9%).
- Timing of the last revision before tip: >24 h 2,181 rows; 6–24 h 17,604; 2–6 h 6,216; 30 m–2 h 7,496; 0–30 m 5,921 (15%); **after tip 40 rows (13 picks)**; created after tip 2. Pick hit by last-revision timing: 0–30 m 51.5% (n=974), 30 m–2 h 46.1% (1,083), 2–6 h 48.1% (1,021), 6–24 h 52.4% (2,347), >24 h 52.3% (384).

Was the graded line available? `betting_line` equals `market.line` on 39,454/39,454 rows and sits inside `[market.line_min, line_max]` on all of them, so one book posted it at revision time. But the line is **the first bookmaker in the Odds API response** (`batchPredictionCron.js:77-81`), which is FanDuel on 22,089 rows, DraftKings 7,903, **PrizePicks 3,459, Underdog 1,396** (DFS apps, 12.3% of rows, whose lines are not bettable at sportsbook prices and are excluded from the closing consensus by `closingLineService.js:103-111`), BetOnline 1,542, ESPN Bet 961, others < 500 each. For picks since Nov 1 with a closing snapshot (4,734): the stored line equals the closing consensus on 3,823, is 1.0 lower on 457, 1.0 higher on 416; it lies inside the closing `[line_min, line_max]` on 4,624 (97.7%). Over all rows with a closing snapshot, 5,611 of 36,202 (15.5%) have a different closing line, 5,322 of them by exactly 1.0.

---

## 4. What the grading counts, units/ROI, CLV

Definitions (observed, `edgeGradingService.js`):
- Eligible row (`:91-142`): evaluated, not expired/dnp, `actual_value != null`, `betting_line > 0`, `model_variant === 'edge'`, version filter (`'current'` = `2026-11-09-clamp1` + `2026-10-31-livemap1`, `config/modelVersion.js:19, 28-29`); deduped on `lowercase name|prop|ISO date`, newest `updated_at` wins (`:104-111`).
- Pick: `recommendation` is OVER/UNDER (`:125`). Hit: side matches `actual > line`; `actual == line` is a push, excluded from hit rate but counted as a bet (`:305-313, :186-190`).
- Units (`:177-190`): win pays `odds/100` or `100/−odds`, loss −1, push 0; `odds` = `best_bet.odds` only when `best_bet.side` equals the recommendation, else **−110** (`:130-131`). ROI = units / bets.
- CLV (`:212-259`): `pickLine` = `first_prediction.betting_line` when the first recommendation equals the final one, else `betting_line`; `clv_line = close − pick` for OVER, `pick − close` for UNDER (`:232`); `clv_points` = (closing no-vig at the pick line − pick-time no-vig at the pick line) × 100 for the side (`:235-238`, using `closing.lines[]` from `closingLineService.js:126-145`); `beat_close` = closing no-vig of the side at the odds' line > implied probability of the price shown (`:242-250`). Snapshots are taken 20 min before tip (grace 20 min after), never overwritten (`closingLineService.js:42-48`, `predictionTrackingService.js:539-547`).

Measured on the export (picks with a closing snapshot: 5,428 of 5,822; 4,734 of 5,025 since Nov 1):

| method | toward | unchanged | against | mean clv_line | closing no-vig of picked side |
|---|---|---|---|---|---|
| from first-shown line (service) | 1,194 (22.0%) | 3,215 (59.2%) | 1,019 (18.8%) | +0.013 | 0.5045 at the closing line (n=5,425); 0.5057 at the pick line (n=5,000) |
| from graded (final) line | 528 (9.7%) | 4,376 (80.6%) | 524 (9.7%) | +0.007 | 0.5045 / 0.5055 |

UNDER picks: toward 22.3%, against 18.7%, mean +0.014, closing side probability 0.5050, hit 50.1% (n=4,890). OVER (October only): 19.3% / 19.5%, 0.4996, hit 49.8% (n=538). Hit rate by line move (first-line method): toward 50.1% (n=1,194), unchanged 49.1% (3,215), against 52.9% (1,019) — no sign that the market confirms the picks it moves toward.

By ISO week of game date (first-line method; closing side prob = mean closing no-vig probability of the picked side):

| week | picks w/ closing | toward | against | mean clv_line | closing side prob | pick hit |
|---|---|---|---|---|---|---|
| 2026-W43 | 694 | 19.7% | 19.6% | +0.006 | 0.5000 | 53.8% |
| 2026-W44 | 12 | 8.3% | 33.3% | −0.208 | 0.5059 | 66.7% |
| 2026-W45 | 331 | 31.1% | 19.9% | +0.148 | 0.5029 | 51.7% |
| 2026-W46 | 756 | 17.3% | 18.4% | −0.037 | 0.5042 | 46.8% |
| 2026-W47 | 915 | 26.2% | 20.3% | +0.011 | 0.5042 | 53.4% |
| 2026-W48 | 959 | 26.7% | 14.6% | +0.099 | 0.5055 | 50.2% |
| 2026-W49 | 826 | 20.9% | 18.5% | +0.000 | 0.5056 | 48.8% |
| 2026-W50 | 698 | 16.6% | 16.6% | +0.006 | 0.5070 | 46.9% |
| 2026-W51 | 237 | 15.6% | 33.3% | −0.257 | 0.5065 | 46.8% |

Pick-time market view: mean no-vig probability of the picked side at the stored line 0.5048 (50.2% of picks had the market slightly on their side). Picks the market favoured hit 52.3% (n=2,307); picks it did not hit 47.1% (n=2,170). Live summary (`/api/performance/edge`, version=current): CLV picks n=4,802, mean_line +0.015, mean_points −0.01, beat_close 11.55% of 3,326 priced.

Odds and ROI (picks since Nov 1 with a consensus price at the stored line, 4,598 of 5,025): picked-side consensus odds median **−115**; 3,040 (66.1%) worse than −110, 168 at −110, 1,390 better. Mean payout on a win 0.855 u vs 0.909 at −110. Same picks: **−357 u (ROI −7.8%) at consensus odds vs −234 u (−5.1%) at flat −110**; live summary −242.68 u (−4.83%) on all 5,025. The grader's best-book path is effectively dead: `best_bet` is non-null on 37 of 39,458 rows (35 created in October, 2 in November), so 5,800 of 5,822 picks are scored at −110.

Calibration (current versions, 30,764 decided rows): UNDER picks' mean stated P(under) 0.5664 vs realised 0.4985; picks' log loss **0.7030** and Brier 0.2548 (coin flip: 0.6931 / 0.25); all rows log loss 0.6942 vs 0.6931 for a constant 50% and 0.6926 for the constant base rate; calibration slope 0.292 (live summary 0.2919). Realised under rate by stated P(over) bucket since Nov 1: 38–40 → 53.0% (n=592), 40–42 → 48.5% (548), 42–44 → 52.0% (1,182), 44–46 → 51.3% (3,236), 46–48 → 51.4% (10,423), 48–50 → 52.6% (13,068), 50–52 → 50.2% (1,848). Picks at exactly P(over)=46 (the threshold) hit 34.4% (n=122).

Per prop, UNDER picks since Nov 1: points 718 / 49.0%, rebounds 531 / 48.8%, assists 385 / 53.5%, threes 214 / 52.8%, pra 995 / 50.1%, pr 860 / 49.3%, pa 762 / 49.1%, ra 560 / 49.8%. By week (all versions, game date): W43 797 picks 53.2% (176 UNDER 67.6%, 621 OVER 49.1%); W44 12; W45 347 / 52.5%; W46 784 / 47.2%; W47 963 / 53.9%; W48 1,019 / 50.4%; W49 847 / 48.5%; W50 781 / 47.4%; W51 272 / 48.2%.

A reporting artifact (observed): the live summary shows leans with mean line CLV **+0.346** and beat_close 19.8%. `closingLineValue` decides a lean's side from the **final** projection against the **first** line (`edgeGradingService.js:223-224` with `pickLine` from `:218-221`); the final projection follows the moved line (it is line + capped residual), so a line that moved up reads as an "OVER lean that the market moved toward". Recomputed: +0.340 with the service's rule, **+0.037** when the side is taken against the final line, +0.181 when the first projection is used with the first line. The pick figure (+0.015) is unaffected because picks use the first line only when the side did not change.

---

## 5. Duplicates from the 2-hourly batch

Observed: `runBatchPredictions` shares one in-flight run (`batchPredictionCron.js:152-160`), skips combos whose stored row is < 3 h old at the same line and model version (`:115-136, :184`), and stores through `storePrediction`'s upsert; `dedupeGamePredictions` runs at startup (`server.js:129`; `predictionTrackingService.js:714-747`) and `eligibleRows` dedupes once more (`edgeGradingService.js:104-111`). Export: 0 duplicate (lowercase name, prop, date) keys, 0 duplicate ids, 0 pairs sharing (name, prop, commence_time), 0 non-ISO dates. The only duplicates are name spellings that differ between books and therefore between `outcome.description` strings: "Jabari Smith Jr" and "Jabari Smith Jr." (8 props, 2026-10-22) and "R.J. Barrett" / "RJ Barrett" (7 props, 2026-10-25), 16 player-prop-games graded twice (both resolve to the same ESPN player, so both have real actuals). Grading's dedupe key is the raw lowercase name, so it does not catch these.

The one structural duplication problem is the opposite one described in section 1.2: a player with two games in the 36 h slate gets **one** entry per prop (`seen` keyed on `player|prop`, `batchPredictionCron.js:49`), his second game's books pollute the first game's `market` summary (`:94, :101`), and the second game is either never predicted or overwrites the first.

---

## 6. Other observations

- Thresholds and versions: picks at `over_probability >= 56` or `<= 46` (`config/pickThresholds.js:28-29`; under bar moved from 44 to 46 on 2026-11-11, `:14-19`); no OVER has qualified since the unversioned opening week (621 OVER picks, all 2026-10-20..24, 49.1%). The site grades `current` = clamp1 + livemap1 = exactly the 5,025 picks since Nov 1; my recount matches the live summary to the row (5,025 / 2,505 / −242.68 u).
- `checkEdgeGrading.mjs` exists and is the right tool, but (a) its name normaliser is stricter than the grader's so it reports ~2% false disagreements, (b) its export check is only meaningful on an `--all` pull (DNP rows), and (c) its API-agreement check compares the export's all-version recount with the API's `version=current` default, so it always fails on a full export (it did here: 5,822 vs 5,025).
- `getAccuracyStats` (`predictionTrackingService.js:618-646`) counts DNP/expired rows as evaluated and drives the weekly retrain trigger (`server.js:149-165`); harmless but misleading.
- `predictionCron.js` is the Firestore user-pick resolver (every 15 min, `server.js:141-143`), unrelated to the model record; it has its own `?? 0` stat map and local-date matching (`:9-26, :72-80`).

---

## 7. What this means for the 49.9%

What grading *does* contribute (all small, observed): +0.7 points on the under hit rate from legitimate zero actuals; ~0.2% of rows flipped by stat corrections, direction-neutral; 12 wrong-game rows and 16 name duplicates in 39,458; ROI overstated by ~3 points because 99.6% of picks are priced at −110 instead of the −115 median the picked side actually cost.

What grading rules *out*: DNP-as-0 (voided, verified), timezone mis-grading of ordinary games (both sides UTC; 96.9% box-score agreement before removing checker artifacts, ~98.9% after), duplicate rows, grading of the first-shown rather than the final pick (final is graded; the first-shown is 1 point better, not worse).

What the record actually shows (observed): closing no-vig probability of the picked side 0.5045 overall and 0.500–0.507 in every week; pick-time no-vig 0.5048; line moved toward the pick 22% and against 19% (first line), 9.7% each way from the final line; stated P(under) 56.6% vs realised 49.85%; log loss above a coin flip. The picks are market-neutral coin flips priced at −115, and the probabilities attached to them are overconfident by ~7 points. That is a model/feature result, not a grading one.

---

## 8. Recommendations (for the fixing team; not applied)

1. Store the Odds API `event.id` (and ESPN event id once graded) on `next_game` and grade by **(player, event)**: match the game-log entry by `eventId`/tip time ± 3 h and opponent, not by date alone. Stop deduping the ESPN game log to one game per date (`nbaApiService.js:291-300`); dedupe on `eventId` instead (this also restores the dropped game to the feature history).
2. Key the store and the batch's `seen` map on (player, prop, **event**) so a same-UTC-date back-to-back gets two records and the second game's books stop polluting the first game's market summary.
3. Make the evaluator immune to concurrent revisions: snapshot each pending row's (line, recommendation, projection, commence_time) when the pending list is built and grade that snapshot, or have `storePrediction` refuse to revise a row whose tip-off has passed (`commence_time < now`).
4. Re-grade rows once more ~36 h after tip (or on a nightly pass) to pick up stat corrections; ~0.9% of rows change by ±1 and ~0.2% flip.
5. Price picks at the consensus odds of the picked side stored in `market` (or repair `best_bet`, which has been null since late October) so units/ROI reflect reality (−7.8%, not −4.8%).
6. Fix the lean CLV side rule (`edgeGradingService.js:223-224`) to use the first projection with the first line.
7. Pull with `pullPredictions.mjs --all` and run the DNP check: ~1,850 voided rows have never been verified against box scores; a name ESPN spells differently would currently be voided silently after 3 days.
8. Normalise `player_name` (diacritics, punctuation, suffixes) at store time and in `eligibleRows`'s key so book spellings cannot create two records.
9. Prefer a sportsbook over PrizePicks/Underdog when choosing the line a pick is made and graded at (12.3% of rows take a DFS line today), or grade against the closing consensus line explicitly.
