# How people actually beat (or fail to beat) NBA player-prop markets — and what is plausible here

Research-scout report, 2026-12-16. Read-only audit; nothing in the pipeline was changed.
Scratch scripts and raw outputs: `/private/tmp/claude-501/s/358675841971/scratchpad/research-scout/`
(`power.py`, `scan_export.py`, `market_checks.py`, `more_checks.py`, `market_vs_model.py`, extracted paper texts under `pdftext/`).

Conventions: **observed** = computed by me from the repo or from `export_dec16.json` (39,458 graded rows,
2026-10-18 .. 2026-12-16) or read in a primary source; **suspected** = inference. "Stored line" = `betting_line`
on the row, which is the *last revision's* line, not the opening line (24,482 rows were revised; the line changed
on 15,545 of them). "Closing" = the `closing` summary, captured a median 18 minutes before tip (p10 16, p90 19).

---

## 0. The one-paragraph verdict

The live edge model is not a weak signal that needs more data; this season it is **no signal at all once the market
price is known**. Its residual sign is right 48.8–50.4% of the time in every |residual| bucket (n=39,293), its picks
have zero closing-line value (UNDER picks: line moved *for* the pick 467 times, *against* 484), and in a time-split
logistic regression of outcome on [market no-vig logit, model stated logit] the model's coefficient is **0.021**
versus **0.769** for the market (train < Dec 1, n=26,934; test Dec 1–16, n=8,303). The market's own no-vig price,
by contrast, is well calibrated (closing-price logit coefficient 1.009 on 36,150 rows) and the side it favours by
≥2 points wins 54.3% at prediction time and 56.8% at close — information the live model was explicitly trained
without (`context_families: ["opponent"]`, `edge_xgb_metadata.json`). Nobody in the literature beats a liquid
market with a better box-score projection; the people who win do it by (a) anchoring to the market and modelling
its *error* with heavy shrinkage, (b) acting on availability/minutes news faster than most books, (c) shopping
off-consensus prices across books, and (d) betting rarely. The owner's premise — "there shouldn't need to be leans
with this much data" — is backwards: against a calibrated market, *most props must be no-bets*; only ~18% of rows
even have a market-favoured side at ≥56%, and those are priced at roughly −127 or worse.

---

## 1. What the live pipeline does (brief, with references)

- **Target and model.** One pooled XGBoost regressor predicts `actual − line` for all eight props
  (`backend/ml/train_edge_model.py:27`, `:273` `row['_target'] = float(actual) - float(line)`; params at `:96-99`:
  `reg:squarederror`, depth 4, eta 0.03, 400 rounds). Trained 2026-10-19 on 29,697 rows dated 2026-03-11..2026-06-13
  (`backend/ml/models/edge_xgb_metadata.json` `trained_at`, `rows`, `date_range`).
- **Features.** Rolling averages/volatility/minutes/usage/rest plus line-relative deltas
  (`backend/ml/edge_features.py:174-194`). Three optional context families exist — `market` (no-vig price,
  line spread, n_books, Pinnacle−line, line−consensus mean; `:31`, `:61-73`), `risk` (spread, teammates out;
  `:34`, `:159-161`) and `season` — but the live model used only `opponent` (`train_edge_model.py:101-106`:
  "market and risk tested 2026-10-25: no gain on live rows", i.e. tested on **three nights** of data).
  The serve path still computes market/risk rows (`backend/ml/mlPredictionService.js:426`, `:449`, `:465-486`),
  so the plumbing is there and unused.
- **Residual → probability.** Residual capped at 15% of the line, then a 5-coefficient piecewise logistic fitted on
  8,023 live rows from Oct 20–31 (`backend/ml/probabilityMap.js:56-76`; `models/edge_probability_map.json`
  `coef_pos 0.053`, `coef_neg 0.159`), clamped to 38–62 (`probabilityMap.js:53-54`).
- **Picks.** OVER at ≥56, UNDER at ≤46 (`backend/config/pickThresholds.js:28-29`); five games this season
  before picks (`:36`). The under bar was moved from 44 to 46 on 2026-11-11 because *larger* residuals hit less
  often (`:14-19`).
- **Validation and promotion gate.** Last 20% of dates; gate = sign accuracy at |residual| ≥ 1 and log loss of the
  probability map (`train_edge_model.py:38-50`). Neither metric is measured against the market.
- **No-vig.** `over_prob_novig = p_over/(p_over+p_under)` (`backend/services/marketFeatureService.js:85`),
  i.e. basic normalisation. For a two-way market this is equivalent to Shin's method in practice
  (Štrumbelj 2014 finds Shin > normalisation mainly in multi-outcome markets).

Last season's held-out numbers that justified shipping (sign accuracy 53.8% overall, 59.7% at |residual| ≥ 1,
n=1,921; `edge_xgb_metadata.json` `metrics`) did **not** transfer: this season's live rows run 49% at every
residual size (Section 2.2). Suspected reasons: the training rows were last season's stored predictions (their own
distribution of lines/books), roles changed, and — most importantly — the features contain nothing the books do not
already have.

---

## 2. Grounding numbers from this season's export (observed)

### 2.1 Base rates and the market
| Quantity | Value | n |
|---|---|---|
| Under share vs stored line (ex 7 pushes) | **52.1%** (threes 53.1%, points 52.4%, ra 50.7%) | 39,451 |
| ROI of "always UNDER" at the stored book's under price | **−2.86%** (every prop negative, −1.4% to −4.6%) | 35,237 |
| Rows with Pinnacle line at prediction time / at close | 15.1% / 35.7% | 39,454 / 36,202 |
| Market no-vig (prediction time): bet the side favoured by ≥2 pts | **54.3%** hit | 18,930 |
| Market no-vig at close vs closing line: same rule | **56.8%** hit | 16,439 |
| Closing no-vig logit → outcome, logistic slope | **1.009** (1.0 = perfectly calibrated), LL 0.6874 | 36,150 |
| Prediction-time no-vig logit → outcome, slope (time-split test) | 0.769 | 26,934 / 8,303 |

Reading: the under lean exists (52.1%) **and is already priced** (always-under loses 2.9%). This is exactly the
"profit–bias identity" of arXiv 2609.06739: a public lean is worthless to the bettor unless the book fails to shade
for it, and books do shade. The market price carries 4–7 points of real information; betting the favoured side at
the quoted price has ~0 EV *because the price is the juice*, but any model that ignores the price is throwing away
the strongest predictor in the data.

### 2.2 The model
| Quantity | Value | n |
|---|---|---|
| Residual sign accuracy, |residual|/line <2% / 2–5% / 5–10% / 10–15% / ≥15% (cap) | 49.0 / 49.0 / 49.3 / 48.8 / **50.4%** | 6,217 / 8,604 / 10,031 / 6,114 / 8,327 |
| UNDER picks hit (ex push) | **50.45%** (2,624/5,201) | 5,201 |
| OVER picks hit | 49.1% (305/621) | 621 |
| Picks by version: `2026-11-09-clamp1` / `2026-10-31-livemap1` / none | 49.6% / 53.3% / 53.2% | 4,659 / 366 / 797 |
| Model says over & market leans under → actual over | 45.1% | 5,927 |
| Model says under & market leans under → actual over | 45.7% | 2,999 |
| Model says over & market leans over → actual over | 50.3% | 7,518 |
| Model says under & market leans over → actual over | 49.3% | 2,644 |
| UNDER picks when market also leans under / when it leans over | 52.7% / **47.9%** | 2,390 / 2,254 |
| CLV of UNDER picks: close moved for / against / unchanged | 467 / 484 / 3,939 | 4,890 |
| Mean no-vig shift toward the pick when the line did not move | +0.18 pts (UNDER), −0.28 pts (OVER) | 3,649 / 400 |

Time-split logistic regression (train < 2026-12-01, test Dec 1–16), test log loss:
constant 0.69292 · **market price only 0.69021** · market + line-vs-consensus 0.69022 · **model residual only
0.69321 (worse than constant)** · market + model residual 0.69053. Outcome ~ market logit + model *stated* logit:
coefficients 0.769 and **0.021**. The model's stated logit alone has slope 0.053, i.e. its stated distance from 50%
should be multiplied by ~0.05 to be honest — the 38–62 clamp is still ~20x overconfident.

Reading: conditional on the market lean, the model's sign adds nothing (45.1 vs 45.7; 50.3 vs 49.3). The
pick-selection step is *negatively* informative relative to the 52.1% base rate (50.45% on UNDER picks), because the
model picks hardest against the market when the market is right.

### 2.3 Where information actually lives
| Quantity | Value | n |
|---|---|---|
| Rows whose line moved between stored line and close | 15.5% | 36,202 |
| "Bet the direction the line will move" vs stored line: all / move ≤5% / 5–10% / 10–20% / **>20% of line** | 52.6 / 48.5 / 52.0 / 54.1 / **60.6%** | 5,608 / 1,617 / 2,152 / 1,040 / 799 |
| Stored line above consensus mean (>0 to +0.5 / >+0.5) → under share | 53.8% / 53.1% | 4,421 / 1,722 |
| Stored line below consensus mean by >0.5 → under share | 50.2% | 5,469 |
| Pinnacle line below the stored line → under share | **54.4%** | 1,309 |
| Pinnacle line above the stored line → under share | 50.2% | 2,170 |
| Close: best cross-book price with +EV vs consensus no-vig — share of rows | 5.9% (median best-over EV −3.7%) | 36,150 |
| Close: take any +EV best price → hit / ROI | 46.8% / −0.2% | 3,715 |
| Close: EV > 3% only → ROI | +7.8% (SE ≈ ±4%, not significant) | 636 |

Reading: the only large, reliable directional signal in this dataset is *news that moves the line a lot* — and it is
only knowable after the move unless you ingest the news yourself. Off-consensus and off-Pinnacle lines carry a real
but small signal (+1 to +2 pts around the base rate vs consensus; +4 pts vs Pinnacle on a small sample).
Cross-book price shopping at close is thin here because few books price each line (`n_books_priced` is typically 2–4)
and Pinnacle is absent on two-thirds of rows.

### 2.4 Distribution shape (for the distributional-model question)
Within one-unit line buckets (n ≥ 200): variance/mean **points 2.84, PRA 3.00, rebounds 1.38, assists 1.26,
threes 1.28**; coefficient of variation points 0.45, rebounds 0.53, assists 0.58, threes 1.04. Standardised
residual `(actual − line)/sigma`: mean +0.04, sd 1.005, **p05 −1.41, p95 +1.80** (n=39,458). So: everything is
over-dispersed relative to Poisson (points badly — they are not unit counts), the stored `sigma` is correctly
scaled, and the distribution is right-skewed. A symmetric point-estimate + logistic map understates over-tails
for high lines and overstates them for low lines; this matters for alt lines and combos, not for the main-line sign.

---

## 3. Ranked approaches

Scoring: *edge* = realistic sustained hit-rate uplift on **selected** picks at −110-ish prices (break-even 52.38%);
*evidence* = quality of support; *fit* = effort/data here. Ranks reflect edge × evidence × fit.

### #1 Market-anchored modelling: predict the market's error, shrink hard toward the price
- **Mechanism.** Use the no-vig price (and consensus/Pinnacle deviations) as the baseline, and let the model
  learn only the *residual* information: `logit P(over) = logit(p_mkt) + f(x)` with `f` strongly regularised toward
  0 (an offset/partial-pooling logistic, or XGBoost with `base_margin = logit(p_mkt)` and small learning rate).
  This is the formal version of "shrink toward the line": the data decide the weight, and in this export the weight
  on the current model is 0.02.
- **How much to shrink.** Observed here: 100% as currently built (coefficient 0.021 on the model's stated logit, test
  log loss worsens when the residual is added to the market). Literature: Hubáček, Šourek & Železný 2019 (NBA
  2007–14) only reached positive cumulative profit when they trained to *decorrelate* from the bookmaker; Hubáček &
  Šír (arXiv 2010.12508; IJF 2023) on 9,093 NBA games 2006–14 report bookmaker accuracy 69 ± 2.5% vs model
  61–69% (Pearson correlation with the book 0.87 without odds as a feature, 0.95 with), and the decorrelated
  model's Sharpe-strategy profit rose from +0.38 ± 0.10 (γ=0) to **+1.74 ± 0.14** at the decorrelation sweet spot
  while *accuracy fell* (67.6% → 67.2%); a naive uniform-stake strategy stayed negative at every γ. Their theory:
  you profit from the market maker's error, not from being more accurate, and only where your error is not
  correlated with theirs.
- **Edge.** On its own ≈ 0 (the market is calibrated). Its value is that it (i) stops the current negative edge —
  UNDER picks that agree with the market lean ran 52.7% vs 47.9% when they disagreed — and (ii) is the only honest
  base on which #2 and #6 can be measured.
- **Evidence.** Strong (own data; two peer-reviewed NBA papers; Walsh & Joshi 2024 on calibration; Wilkens 2021:
  ML models showed "no significant performance advantage over bookmaker-implied" probabilities).
- **Data needed.** Already stored on every row (`market.over_prob_novig`, `line_mean`, `pinnacle_line`, `n_books`).
- **Fit.** High. Features exist (`edge_features.py:31,61-73`) and were excluded on a three-night test. Retraining on
  this season's 39k rows with `--families market,opponent,risk` is a one-line change *to the experiment*; the real
  change is the target/objective (Section 4).
- **Blunt.** This will cut pick volume by an order of magnitude. That is the correct outcome.

### #2 Minutes, role and availability projection, with lineup/injury news ingested before the books reprice
- **How pros do it.** Minutes first, then per-minute rates (Stokastic; RotoGrinders). Baseline
  `0.75 × season minutes + 0.25 × last-5` (RotoGrinders), rolling 10-game window weighted to the last 5
  (LandYourBets); blowout haircut from the spread (RotoGrinders: −1.5% minutes per point of spread above 7;
  BettingPros flags "high" blowout risk at ≥10); back-to-back/rest flags; redistribute an OUT player's minutes to
  active teammates with extra share to the same position, team total capped at 240 (csorcic backtest, GitHub);
  **scenario-weight** minutes (close / moderate blowout / severe) rather than one number (The Wager Theorem).
  Academic minutes models: a 2012–18 NBA model reached test MSE 38.2 (RMSE ≈ 6.2 min), R² 0.65, vs a 5-game
  rolling mean at MSE 50.2 (RMSE ≈ 7.1), R² 0.55 (UBC-MDS project) — i.e. even good models miss by ~6 minutes RMS,
  which at 0.6–0.8 pts/min is 4–5 points of scoring; this is *why* the market is noisy and why availability
  dominates everything else.
- **Availability as a mixture, not a point.** Questionable players play **48–56%** of the time (isheplayingtonight:
  660/1,367 = 48.3%, Jan–Oct 2026; mysports.ai: ~56% of 20+-minute players listed Q two hours before tip, 47% when
  first flagged <12 h out), doubtful ~4%, probable ~87%. A projection must be
  `P(plays) × E[stat | plays] + (1−P(plays)) × void/zero` with the book's void rule in mind.
- **Latency reality (SmartStake, 188 NBA news events, Nov 2026).** Market direction set a median **31 s** after
  news (8 s for a star ruled out); half the books had moved by ~2.5 min; DK/FD moved first on 37% of lines and the
  rest followed 81% of the time; Pinnacle moved first on only 7% and prices <1/3 of NBA prop lines; **~7 in 10 books
  pricing a moved line had still not followed at 15 min**; teammates' lines moved toward the over 86–88% of the
  time after a star was ruled out (43–47% for bench players). Our export agrees in kind: when the line eventually
  moved >20%, the move's direction won 60.6% (n=799).
- **Edge.** Large *on the affected subset* (plausibly 55–60% on repriced teammates while a book is stale), but the
  subset is a few percent of rows and the window is minutes. Zero on the 85% of rows where nothing moves.
- **Evidence.** Moderate: vendor measurements plus our own line-move numbers; no peer-reviewed prop study.
- **Data needed.** Official NBA injury report (published 1:30 pm/5 pm ET and then hourly; the site already has
  `injuryService.js`), starting lineups (~30 min pre-tip), game spread/total (already captured as
  `edge_context.game_spread_abs`), odds polled at ≤1-minute cadence with per-book timestamps and stale-book detection.
- **Fit.** Medium. `RISK_KEYS` exist (`edge_features.py:34`) but are untrained; the closing capture at ~18 min
  pre-tip is too early to see the last lineup confirmations. This is as much an infrastructure project as a model.

### #3 Distributional model instead of point residual + logistic map
- **Options.** Negative binomial per prop (fits rebounds/assists/threes with VMR 1.3; wrong for points with VMR 2.8
  unless you use NB on a scaled scale or a two-part model), gamma/log-normal for points/PRA, or **quantile boosting**
  (XGBoost `reg:quantileerror` at 9–19 quantiles, LightGBM `quantile`) which is distribution-free and handles
  the right skew observed (p95 +1.80σ vs p05 −1.41σ). Binomial Basketball and several GitHub projects use NB with a
  per-player dispersion; one backtest found NB put 4–6 pts too little on the over for *points* and switched points to
  a logistic model (MJACode PR #1146) — consistent with the VMR numbers above.
- **Edge.** ≈ 0 on main-line sign vs the market. Real value: correct P(over) for alt lines and combos (both needed
  for Best Bets), honest tails, and an uncertainty estimate for abstention/Kelly. Note the copula paper (arXiv
  2611.10152, ~22k player-games): **empirical per-player marginals** plus a Gaussian copula were well calibrated;
  independence under-predicted joint exceedance by 2–8% log loss at high thresholds.
- **Evidence.** Good statistical reasoning; no evidence it beats the market by itself.
- **Fit.** Medium: `sigma` is already stored and well scaled (sd of standardised residual 1.005), so even
  "line − model mean, divided by sigma, through a skewed CDF" is a cheap first step.

### #4 Direct classification of over/under (line and price as features) vs residual regression
- **Trade-off.** The regression target `actual − line` is ~95% noise (its sd equals the stat's own sigma, 5–9 points
  on points/PRA) and the sign is what gets paid; squared error spends capacity on the magnitude of outliers.
  Classification optimises the decision directly and calibrates naturally, but discards magnitude and needs more
  rows per unit of signal. With the market logit as an **offset** (`base_margin`), both reduce to "learn the
  market's error", and the feature set matters far more than the loss. Walsh & Joshi (arXiv 2303.06021; NBA
  2014–19, test season 2018–19): the calibration-selected SVM (classwise-ECE 3.23%, accuracy 66.55%) returned
  **+32.45%** vs **+5.56%** for the accuracy-selected one under flat stakes — one season, so treat the magnitude as
  anecdotal, but the direction (select on calibration, not accuracy) is the point.
- **Recommendation.** Offset logistic/GBM classifier with monotone constraint on the market logit, trained
  walk-forward on this season; keep the regression only as a feature (its residual) if it earns a coefficient.
- **Edge.** Small; mostly a calibration/decision improvement. **Fit.** High (same rows).

### #5 Calibration and abstention: Platt/isotonic, uncertainty-aware thresholds, "when not to bet"
- **Facts.** The stated probability is ~20x overconfident (slope 0.053). Platt (2-parameter logistic) is right
  for samples of a few thousand; isotonic needs ≥ several thousand points per curve and will simply flatten
  everything to ~50% here — which is the *correct* answer, not a failure. Recalibrate on a rolling window; the
  Oct 20–31 fit on 8,023 rows (`edge_probability_map.json`) was stale within weeks (validation under-hit 67.7% on
  158 picks, then 50.45% on 5,201).
- **When not to bet.** Bet only when the *calibrated* edge over the book's actual price exceeds a margin for
  estimation error — e.g. the lower confidence bound of the edge (the horse-race Kelly paper, arXiv 1701.02814,
  found betting on lower-bound probabilities cut volume while keeping profit) — and size with ≤¼ Kelly.
  A practical rule: with calibrated P and price q (no-vig implied), require `P − q ≥ 2 × SE(P)` and `P − q ≥` hold.
- **Edge.** None created; negative edge removed. **Evidence.** Strong (own data; Walsh & Joshi; Niculescu-Mizil &
  Caruana-style general results on Platt vs isotonic). **Fit.** High — the thresholds file already centralises this
  (`pickThresholds.js`).

### #6 Consensus vs off-market lines; Pinnacle as truth; cross-book price shopping
- **Literature.** Kaunitz, Zhong & Kreiner 2017 (football, 479,440 games): bet when one book's odds deviate from
  the *mean* odds across books. Closing-odds simulation **56,435 bets, +3.5% return** (random strategy −3.3%);
  minute-to-minute odds **6,994 bets, +9.9%**; paper trading 407 bets +5.5%; **real money 265 bets, +8.5%
  ($957.50)** — then "bookmakers limited our accounts, which forced us to stop". Wheatcroft 2020 (football O/U
  2.5): ~0.8% per bet over 12 years using *maximum* odds across books. Moskowitz 2021 (JF): momentum/value exist
  in betting prices but "fail to overcome transactions costs".
- **Pinnacle on props.** Pinnacle's close is the standard CLV yardstick for sides/totals, but for NBA props it
  prices <1/3 of lines, moves first only 7% of the time, opens at ~$250 limits (vendor reports), and one
  sharpness study ranks it below the market on props. In our export Pinnacle is present on 15% of rows at
  prediction time and 36% at close; where it exists, "Pinnacle below the book line → under" ran 54.4% (n=1,309).
  Use Pinnacle as *one* strong vote, not as truth; a volume-weighted consensus of DK/FD/MGM/Caesars/ESPN plus
  Pinnacle is the better anchor for NBA props.
- **Edge here.** Small and thin: line-above-consensus gives +1–2 pts over base; best-price-vs-consensus at close
  is +EV on only 5.9% of rows and that subset realised −0.2% ROI (n=3,715). It becomes real only with more books,
  live timestamps and fast execution — and it is an execution edge the books punish with limits.
- **Fit.** Medium-high for features (already stored); low for execution (no live multi-book bet placement).

### #7 CLV as the objective (an instrument, not an approach — adopt immediately)
- **Why.** Hit rate needs thousands of bets to say anything (Section 5); CLV against the closing no-vig price is
  available on every graded row (36,202 have a close) and is the market's own verdict on whether the pick carried
  information. A model that beats the close on 55%+ of picks by a meaningful margin will profit; one at 50% will
  not, whatever its last-500 record says. Practitioner CLV benchmarks for props are +1.5–5% (vendors; low
  reliability), and several practitioners warn prop CLV is noisier than sides because limits are low.
- **Caveats here.** The stored "closing" is ~18 min pre-tip, before final lineup confirmations; Pinnacle close is
  missing on 64% of rows; use the consensus no-vig at the stored line (or the `closing.lines[]` ladder) as the
  reference. The current promotion gate (sign accuracy at |residual| ≥ 1 and log loss of the map,
  `train_edge_model.py:38-50`) measures neither CLV nor improvement over a market-only baseline.
- **Current status (observed).** UNDER picks: close moved for 467 / against 484 / unchanged 3,939; mean price
  drift +0.18 pts. CLV ≈ 0. This is the single most diagnostic number in this report.

### #8 Per-player hierarchical shrinkage and combo-prop correlation
- **Correlation.** Within-player pts/reb/ast correlations are "mild but positive" (arXiv 2611.10152); PRA/PR/PA/RA
  on one player's game are near-duplicates of the component reads, not independent evidence. Independence
  under-prices joint tails (2–8% log loss at Q75 thresholds). Same-game-parlay guides put pts–ast at +0.1–0.2 and
  reb–ast (guards) at ~0; Kalshi parlays are priced above the product of leg prices even when legs are calibrated
  (arXiv 2607.14430).
- **Use.** Exposure control and Best Bets concentration (already partly addressed, commit 268a45e), and correct
  pricing of combos from component distributions via an empirical copula. Hierarchical player effects (partial
  pooling of per-minute rates toward position/role means) improve the *projection* modestly — but the projection is
  not where the edge is.
- **Edge.** ≈ 0 on hit rate; reduces variance and false confidence. **Fit.** Medium.

### #9 Line-movement momentum / steam following
- **Facts.** Direction of a large eventual move wins 60.6% (n=799) — but the move is the news; following it works
  only between the first mover and the stale books (SmartStake: 7 in 10 stale at 15 min). Pure momentum without
  news content (Moskowitz) is too small to cover the vig.
- **Edge.** Real but entirely latency/execution; needs ≤1-min odds polling, per-book timestamps and the ability to
  bet the stale book within minutes. **Fit.** Low today (odds cadence and no execution path).

### #10 Better box-score projection (more/better features, more rounds, weekly retrains)
- This is what the pipeline does now. **Edge ≈ 0 and currently negative.** Hubáček & Šír: adding the odds as a
  feature raised accuracy (67.6 → 68.8%) and *lowered* profit; models without the odds were still 0.87 correlated
  with the book. Maymin 2017 (cited in Hubáček 2019): box-score deep-learning models "terminated with significant
  loss". Our data: sign accuracy 49% at every residual size this season; last season's 53.8% held-out did not
  transfer. The market already prices minutes, usage, opponent, pace and rest; a model of the same inputs is a
  noisier copy of the line.

---

## 4. What is unlikely to work here (blunt)

1. **Retraining the same target on more of the same features.** Sample size is not the constraint — information is.
   A 39k-row model of public box-score features will converge to the line, with noise. Expect 50% ± noise.
2. **"Stronger" picks via bigger residuals or tighter thresholds.** Already falsified twice: `pickThresholds.js:14-19`
   (62%+ unders hit 41%) and Section 2.2 (48.8% at 10–15% residual). The biggest disagreements with the book are the
   book being right.
3. **Always-under / under-biased maps.** The 52.1% under rate is priced (−2.9% ROI). The live map's asymmetry
   (`coef_pos 0.053` vs `coef_neg 0.159`) manufactures UNDER picks from the base rate, not from information.
4. **Beating the consensus close with any pre-tip stat model.** Closing-price slope 1.009 — there is nothing left
   to learn from box scores at close. Edges must come earlier (news latency) or sideways (off-consensus books).
5. **Removing leans.** Only ~18% of rows have even a market-favoured side at ≥56%, and those are priced accordingly.
   "No leans" means betting coin flips at −110.
6. **Calibration alone producing picks.** Isotonic/Platt on the current residual will correctly flatten everything to
   ~50% and the pick count will go to ~0. That is the honest state, not a bug.
7. **Deep nets / LLM "sentiment" / exotic features.** No credible evidence; the published positive results are
   single-season or self-reported (GitHub projects at 53–54% pick accuracy are the believable ceiling).

---

## 5. Sample sizes: telling 52% from 55% (computed, `power.py`)

Break-even: −110 → 52.38%; −115 → 53.49%; −120 → 54.55%; −105 → 51.22%.
ROI at −110: 52.4% → 0; 53% → +1.2%; 54% → +3.1%; 55% → +5.0%; 56% → +6.9%; 58% → +10.7%.

One-sided test, α = 0.05, power 0.80, number of bets needed:
| H0 vs H1 | n |
|---|---|
| 50.0% vs 52.4% | 2,682 |
| 50.0% vs 55.0% | 617 |
| 50.0% vs 60.0% | 153 |
| **52.4% vs 55.0%** (break-even vs good) | **2,276** (two-sided 2,890) |
| 52.4% vs 54.0% | 6,016 |
| 52.4% vs 53.0% | 42,817 |

95% CI half-width of an observed hit rate near 52%: n=250 ±6.2 pts; 500 ±4.4; 1,000 ±3.1; 2,000 ±2.2;
**5,025 ±1.4**; 10,000 ±1.0; 39,458 ±0.5.

Observed record 2,505/5,025 = 49.85%, 95% CI [48.5%, 51.2%]; z = −0.21 vs 50%, **z = −3.59 vs break-even**.
The model is not "unlucky"; it is significantly below break-even. Conversely, nothing observable in a week of
picks (≈250–400) can distinguish a 55% model from a 50% one — which is why CLV (#7) has to be the gate.

---

## 6. Typical reported out-of-sample results (what "good" looks like)

| Source | Setting | Result |
|---|---|---|
| Hubáček, Šourek, Železný 2019, IJF 35(2) | NBA 2007–14 sides, CNN + decorrelation + MPT staking | Positive cumulative profit only with decorrelation; alternatives did not |
| Hubáček & Šír, arXiv 2010.12508 / IJF 2023 | NBA 2006–14, 9,093 games, Pinnacle closes 2010–14 | Bookmaker accuracy 69 ± 2.5%; models 61–69%; best Sharpe profit +1.74 ± 0.14 at reduced accuracy; uniform staking negative throughout |
| Walsh & Joshi, arXiv 2303.06021 / MLwA 2024 | NBA, test season 2018–19 | Calibration-selected SVM ROI +32.45% vs accuracy-selected +5.56% (flat stakes; one season) |
| Kaunitz, Zhong, Kreiner 2017, arXiv 1710.02824 | Football, 479,440 games; bet odds that deviate from the cross-book mean | +3.5% over 56,435 bets (closing); +9.9% over 6,994 (live); +8.5% real money over 265 bets; then limited |
| Wheatcroft 2020, IJF 36(3) | Football O/U 2.5, 10 leagues, 12 years, max odds | ≈ +0.8% per bet |
| Moskowitz 2021, J. Finance 76(6) | >100k contracts, 4 sports | Momentum/value predictability present but does not cover transaction costs |
| Wilkens 2021 (via arXiv 2410.21484 review) | Tennis 2010–19 | ML "no significant performance advantage over bookmaker-implied" probabilities |
| arXiv 2609.06739 (2026) | MLB, 1,139 games | No detectable price shading; margin indistinguishable from hold; "a lean is worthless without shading" |
| arXiv 2612.08019 (2026) | Polymarket tennis, 5,498 obs, prospective | Models added ~nothing beyond the price 6 h out; "an edge against a market price is not evidence that the price is wrong" |
| GitHub prop models (self-reported) | NBA props, walk-forward | 53–54% pick accuracy, Brier ≈ 0.24 (ayushbhatta1); grading schemes treat ≥56% as "A+" |
| Vendor (PropsBot, self-reported) | MLB props, 101,881 | Model Brier 0.1903 vs closing line 0.1947 |

Realistic sustained ceiling for a pre-tip NBA prop model **without exclusive information**: 52.5–54% on selected
picks at −110 to −115, i.e. +0.5% to +3% ROI, provable only over 2,000–6,000 picks. Claims of 58–60% long-run are
noise, survivorship, or limits-bound.

---

## 7. What is plausible here, in order

1. **Change the yardstick first** (#7, #5): add market-only log loss and CLV vs consensus close to
   `train_edge_model.py`'s metrics and to the promotion gate; report both on a walk-forward split by date.
   Any candidate must beat *market-only* log loss out of sample and show CLV > 0 with a CI, or it is not promoted.
2. **Rebuild the model around the market** (#1, #4): offset classifier on this season's rows with
   `families = market, opponent, risk`; strong regularisation; Platt-recalibrate monthly; stated probabilities
   inside the market's own range. Expect pick volume to fall from ~90/day to a handful; expect those to run
   ~52–54% and CLV slightly positive if anything is there.
3. **Buy information, not fit** (#2, #9): injury report + lineups + spread into `riskFeatures`, odds polling at
   ≤1 min with per-book timestamps, and a "stale book" detector. This is the only route to 55%+ on a subset.
4. **Distributional plumbing** (#3, #8) for alt lines, combos and exposure — after 1–3, not before.
5. Stop (#10) treating the per-prop stat regressors as a pick source; keep them for display and as one feature.

---

## 8. Sources

Primary / peer-reviewed
- Hubáček, Šourek, Železný (2019). Exploiting sports-betting market using machine learning. *Int. J. Forecasting*
  35(2) 783–796. https://ida.fel.cvut.cz/papers/hubacek2019exploiting.html ; abstract via
  https://api.semanticscholar.org/graph/v1/paper/DOI:10.1016/j.ijforecast.2019.01.001
- Hubáček & Šír (2020/2023). Beating the market with a bad predictive model. https://arxiv.org/abs/2010.12508
  (IJF, doi:10.1016/j.ijforecast.2022.02.001). Table 3 and §5.5 read from the PDF.
- Walsh & Joshi (2023/2024). Machine learning for sports betting: should model selection be based on accuracy or
  calibration? https://arxiv.org/abs/2303.06021 (Tables 2–3, §8 read from the PDF).
- Kaunitz, Zhong, Kreiner (2017). Beating the bookies with their own numbers. https://arxiv.org/abs/1710.02824
  (results and Table 1 read from the PDF).
- Wheatcroft (2020). A profitable model for predicting the over/under market in football. *IJF* 36(3) 916–932.
  https://www.sciencedirect.com/science/article/abs/pii/S0169207019302559
- Štrumbelj (2014). On determining probability forecasts from betting odds. *IJF* 30(4) 934–943.
- Moskowitz (2021). Asset Pricing and Sports Betting. *J. Finance* 76(6) 3153–3209.
  https://econpapers.repec.org/RePEc:bla:jfinan:v:76:y:2021:i:6:p:3153-3209
- Clegg & Cartlidge (2023). Not feeling the buzz: correction study. https://arxiv.org/abs/2306.01740
- The profit–bias identity in sports betting (2026). https://arxiv.org/abs/2609.06739
- Prices, Probabilities, and Parlays: systematic bias in sports prediction markets (2026). https://arxiv.org/abs/2607.14430
- Model edge or model miscalibration? A prospective test on Polymarket tennis (2026). https://arxiv.org/abs/2612.08019
- Modeling the joint distribution of box score statistics: a Gaussian copula approach (2026). https://arxiv.org/abs/2611.10152
- A systematic review of machine learning in sports betting (2024). https://arxiv.org/abs/2410.21484
- Kelly betting on horse races with uncertainty in probability estimates. https://arxiv.org/abs/1701.02814
- Levitt (2004) as discussed in the above; Maymin (2017) as cited in Hubáček et al. 2019.

Practitioner / vendor (lower reliability; numbers are self-reported)
- SmartStake, NBA injury news: how fast sportsbooks actually react (Nov 2026). https://www.smartstake.app/learn/nba-injury-news-line-movement
- SmartStake, sharpest sportsbooks for MLB player props. https://www.smartstake.app/learn/sharpest-sportsbooks-mlb-player-props
- PropLine sportsbook accuracy report. https://prop-line.com/sportsbook-accuracy
- RotoGrinders, Accurately predicting minutes in NBA DFS. https://rotogrinders.com/fantasy/lessons/accurately-predicting-minutes-nba-dfs
- LandYourBets, How to make NBA minutes projections. https://landyourbets.com/how-to-make-nba-minutes-projections
- BettingPros projected minutes. https://www.bettingpros.com/nba/projected-minutes/
- The Wager Theorem, garbage-time minutes risk. https://thewagertheorem.com/nba-player-props-garbage-time/
- Stokastic, how to use NBA DFS projections. https://www.stokastic.com/articles/nba-dfs/how-to-use-nba-dfs-projections
- isheplayingtonight.com, questionable play rate. https://isheplayingtonight.com/nba-injuries/questionable-play-rate
- mysports.ai, NBA questionable players: do they play? https://mysports.ai/en/research/nba-questionable-players/
- UBC-MDS NBA minutes predictor. https://github.com/UBC-MDS/NBA-Minutes-Predictor
- csorcic nba_dfs_optimizer PR #3 (minutes redistribution backtest). https://github.com/csorcic/nba_dfs_optimizer/pull/3
- MJACode betting-model PR #1146 (NB vs logistic for points). https://github.com/MJACode/betting-model/pull/1146
- ayushbhatta1 NBA-PLAYER-PREDICTION (walk-forward 53.7%). https://github.com/ayushbhatta1/NBA-PLAYER-PREDICTION
- SidSub1041 NBA-Player-Prop-Model (walk-forward vs de-vigged price). https://github.com/SidSub1041/NBA-Player-Prop-Model
- Binomial Basketball, NBA player consistency modeling. https://medium.com/@BinomialBasketball/nba-player-consistency-modeling-3262206b81b3
- PropsBot Brier/closing-line page. https://propsbot.ai/brier-score/
- Pinnacle prop limits / CLV commentary (vendor): https://agentbets.ai/offshore-sportsbooks/pinnacle/ ;
  https://howprosbet.com/what-is-closing-line-value/ ; https://picksoffice.com/blog/closing-line-value
- Pinnacle Odds Dropper CLV note. https://www.pinnacleoddsdropper.com/blog/closing-line-value

Repository files read
- backend/ml/train_edge_model.py (docstring 1–62; 96–106; 273; 586–590), backend/ml/edge_features.py,
  backend/ml/probabilityMap.js, backend/config/pickThresholds.js, backend/ml/models/edge_xgb_metadata.json,
  backend/ml/models/edge_probability_map.json, backend/ml/calibration.json,
  backend/services/marketFeatureService.js:85, backend/ml/mlPredictionService.js:426–486.
