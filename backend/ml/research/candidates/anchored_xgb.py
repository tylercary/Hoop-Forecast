"""Candidate ANCHORED_XGB: XGBoost that learns only the deviation from the sportsbook price.

    P(over) = expit( logit(p_mkt) + f(x) )            f = sum of shallow trees, binary:logistic with base_margin

The market logit is passed as the DMatrix base_margin, so with zero trees the model IS the no-vig price; every
tree is a correction to it. Rows without a two-way price (DFS books) get base_margin 0 and an is_unpriced flag.
Regularisation is deliberately heavy (depth 2-3, eta 0.03, min_child_weight 100, subsample 0.8, colsample 0.7,
lambda 10). The number of rounds is chosen INSIDE fit() by a time-ordered inner split: the last ~15% of the
training nights are held out, boosting runs to max_rounds with early stopping on their log loss, the best
iteration is clamped to [min_rounds, max_rounds], and the model is refitted on the whole training window with
that many rounds (so no fold being predicted ever informs the round count).

Feature sets (AXGB_VARIANT):
  A  compact: the market-anchored ridge list - gap_* (value - line)/line for avg3/avg5/avg10/season/cur_season/
     model/minutes_rate, zero_heavy, season_games_played, pinnacle_gap, share_cur_season_10,
     days_since_last_played, games_missed_since_last_played, returner_flag, mkt_gap_mean, first_gap, line,
     logit(p_mkt) (also as a feature, so trees may re-weight the market), is_unpriced, prop one-hots.
  B  broad: every fv_* column, the stat_*/gap_*/availability extras, the pre-tip market columns
     (line spread, book counts, pinnacle gap, DFS flag), ctx_* opponent/lineup numerics, first_* revision
     columns, hours_first_to_tip, line, logit(p_mkt), is_unpriced, prop one-hots.
  C  compact (A) plus monotone constraints: gap_avg10 +, gap_season +, gap_model +.

CHOSEN VARIANT (module defaults): C, depth 2, eta 0.03, min_child_weight 100, lambda 10, rounds clamped to
[150, 600], trained with `--scope all` (last season's archive rows in the training window; without them the
inner validation picks 0-1 trees in the later folds and the forced 150 rounds over-fit). Run it as
    python3 harness.py run --candidate anchored_xgb --scope all

Configuration is read from environment variables so the harness CLI can run variants without editing the file
(defaults below are the chosen variant):
  AXGB_VARIANT A|B|C   AXGB_COMPACT own|ridge (which compact list A/C use; 'ridge' = anchored_ridge.py's full list)
  AXGB_DEPTH   AXGB_ETA   AXGB_MCW   AXGB_LAMBDA   AXGB_SUBSAMPLE   AXGB_COLSAMPLE
  AXGB_MIN_ROUNDS  AXGB_MAX_ROUNDS  AXGB_FIXED_ROUNDS (skip the inner split, use exactly this many rounds)
  AXGB_USE_LM 1|0 (logit(p_mkt) as a feature in addition to the margin)   AXGB_VAL_FRAC (default 0.15)
  AXGB_DIAG <name>  -> results/<name>_diag.json collects per-fold best iteration, validation curve, gain importance
"""
import json
import math
import os

import numpy as np
import xgboost as xgb

import harness

PROPS = ['points', 'rebounds', 'assists', 'threes', 'pra', 'pr', 'pa', 'ra']

COMPACT = ['gap_avg3', 'gap_avg5', 'gap_avg10', 'gap_season', 'gap_cur_season', 'gap_model', 'gap_minutes_rate',
           'zero_heavy', 'season_games_played', 'pinnacle_gap', 'share_cur_season_10', 'days_since_last_played',
           'games_missed_since_last_played', 'returner_flag', 'mkt_gap_mean', 'first_gap']

# anchored_ridge.py's full list (gaps + availability + market + zero_heavy), for the like-for-like ablation
RIDGE_LIST = ['gap_avg3', 'gap_avg5', 'gap_avg10', 'gap_season', 'gap_cur_season', 'gap_model', 'gap_minutes_rate',
              'fv_days_rest', 'returner_flag', 'days_since_last_played', 'games_missed_since_last_played',
              'share_cur_season_10', 'season_games_played', 'fv_min_trend', 'fv_min_std_10', 'fv_is_home',
              'mkt_gap_mean', 'pinnacle_gap', 'has_pinnacle', 'mkt_line_spread', 'mkt_n_books', 'zero_heavy']

_ALL_COLS = harness.dataset_columns()
FV_COLS = [c for c in _ALL_COLS if c.startswith('fv_')]
EXTRA_COLS = ['stat_avg_3', 'stat_avg_5', 'stat_avg_10', 'stat_avg_season', 'stat_std_10', 'cur_season_stat_avg',
              'stat_per_min_10', 'proj_minutes_rate', 'gap_avg3', 'gap_avg5', 'gap_avg10', 'gap_season',
              'gap_cur_season', 'gap_model', 'gap_minutes_rate', 'days_since_last_played', 'last_game_minutes',
              'games_last_7d', 'games_last_14d', 'team_games_last_7d', 'team_games_last_14d',
              'team_days_since_last_game', 'games_missed_7d', 'games_missed_14d', 'games_missed_since_last_played',
              'returner_flag', 'season_games_played', 'share_cur_season_10', 'zero_heavy']
MARKET_COLS = ['mkt_gap_mean', 'pinnacle_gap', 'has_pinnacle', 'is_dfs_book', 'mkt_line_spread', 'mkt_n_books',
               'mkt_n_books_priced']
CTX_COLS = ['ctx_is_home', 'ctx_opp_pts_allowed_rel', 'ctx_opp_reb_allowed_rel', 'ctx_opp_ast_allowed_rel',
            'ctx_opp_fg3m_allowed_rel', 'ctx_opp_pace_rel', 'ctx_opp_def_rating_rel', 'ctx_opp_games_n',
            'ctx_game_spread_abs', 'ctx_teammates_out_key', 'ctx_teammates_out_impact', 'ctx_opp_out_impact']
FIRST_COLS = ['first_gap', 'first_p', 'hours_first_to_tip']
BROAD = list(dict.fromkeys(FV_COLS + EXTRA_COLS + MARKET_COLS + CTX_COLS + FIRST_COLS))
MONOTONE_POS = ['gap_avg10', 'gap_season', 'gap_model']


def _env(name, default, cast):
    v = os.environ.get(name)
    if v is None or v == '':
        return default
    return cast(v)


CONFIG = {
    'variant': _env('AXGB_VARIANT', 'C', str).upper(),
    'compact': _env('AXGB_COMPACT', 'own', str).lower(),
    'max_depth': _env('AXGB_DEPTH', 2, int),
    'eta': _env('AXGB_ETA', 0.03, float),
    'min_child_weight': _env('AXGB_MCW', 100.0, float),
    'reg_lambda': _env('AXGB_LAMBDA', 10.0, float),
    'subsample': _env('AXGB_SUBSAMPLE', 0.8, float),
    'colsample_bytree': _env('AXGB_COLSAMPLE', 0.7, float),
    'min_rounds': _env('AXGB_MIN_ROUNDS', 150, int),
    'max_rounds': _env('AXGB_MAX_ROUNDS', 600, int),
    'fixed_rounds': _env('AXGB_FIXED_ROUNDS', 0, int),
    'use_lm': bool(_env('AXGB_USE_LM', 1, int)),
    'val_frac': _env('AXGB_VAL_FRAC', 0.15, float),
    'early_stopping_rounds': 75,
    'nthread': 2,
    'seed': 7,
    'diag': _env('AXGB_DIAG', '', str),
}

_COMPACT = RIDGE_LIST if CONFIG['compact'] == 'ridge' else COMPACT
NUMERIC = {'A': _COMPACT, 'B': BROAD, 'C': _COMPACT}[CONFIG['variant']]
NUMERIC = [c for c in NUMERIC if c in _ALL_COLS]
FEATURES = ['p_mkt', 'prop_type'] + NUMERIC
FEATURE_NAMES = (['logit_p_mkt'] if CONFIG['use_lm'] else []) + ['is_unpriced', 'line'] + NUMERIC + [f'prop_{p}' for p in PROPS]


def _design(df):
    """Feature matrix (NaN kept for xgboost) and the base margin logit(p_mkt) (0 when unpriced)."""
    pm = df['p_mkt'].to_numpy(float)
    unpriced = ~np.isfinite(pm)
    lm = np.where(unpriced, 0.0, harness.logit(np.where(unpriced, 0.5, pm)))
    cols = []
    if CONFIG['use_lm']:
        cols.append(lm)
    cols.append(unpriced.astype(float))
    cols.append(df['line'].to_numpy(float))
    for c in NUMERIC:
        cols.append(df[c].to_numpy(float) if c in df.columns else np.full(len(df), np.nan))
    prop = df['prop_type'].to_numpy()
    for p in PROPS:
        cols.append((prop == p).astype(float))
    X = np.column_stack(cols)
    return X, lm


def _params():
    p = {'objective': 'binary:logistic', 'eval_metric': 'logloss', 'tree_method': 'hist',
         'max_depth': CONFIG['max_depth'], 'eta': CONFIG['eta'], 'min_child_weight': CONFIG['min_child_weight'],
         'subsample': CONFIG['subsample'], 'colsample_bytree': CONFIG['colsample_bytree'],
         'reg_lambda': CONFIG['reg_lambda'], 'nthread': CONFIG['nthread'], 'seed': CONFIG['seed'], 'verbosity': 0}
    if CONFIG['variant'] == 'C':
        mono = tuple(1 if f in MONOTONE_POS else 0 for f in FEATURE_NAMES)
        p['monotone_constraints'] = '(' + ','.join(str(m) for m in mono) + ')'
    return p


def _dmatrix(X, margin, y=None):
    d = xgb.DMatrix(X, label=y, missing=np.nan, feature_names=FEATURE_NAMES, nthread=CONFIG['nthread'])
    d.set_base_margin(margin)
    return d


def fit(train_df):
    y = train_df['over'].to_numpy(float)
    keep = np.isfinite(y)                       # drop pushes
    df = train_df[keep]
    y = y[keep]
    X, lm = _design(df)
    params = _params()
    nights = np.sort(np.unique(df['night'].to_numpy().astype(str)))
    diag = {'n_train': int(len(df)), 'n_nights': int(len(nights)), 'config': {k: v for k, v in CONFIG.items() if k != 'diag'}}
    if CONFIG['fixed_rounds'] > 0:
        rounds = CONFIG['fixed_rounds']
        diag.update({'rounds': rounds, 'best_iteration': None, 'val_curve': None})
    else:
        n_val = max(1, int(math.ceil(CONFIG['val_frac'] * len(nights))))
        val_nights = set(nights[-n_val:])
        is_val = np.array([n in val_nights for n in df['night'].to_numpy().astype(str)])
        dtr = _dmatrix(X[~is_val], lm[~is_val], y[~is_val])
        dva = _dmatrix(X[is_val], lm[is_val], y[is_val])
        hist = {}
        bst = xgb.train(params, dtr, num_boost_round=CONFIG['max_rounds'], evals=[(dva, 'val')],
                        early_stopping_rounds=CONFIG['early_stopping_rounds'], evals_result=hist, verbose_eval=False)
        curve = [float(v) for v in hist['val']['logloss']]
        best_it = int(bst.best_iteration)          # 0-based index of the best round
        # log loss of the margin alone (zero trees) on the inner validation rows, for the curve's reference point
        yv = y[is_val]
        pv = harness.expit(lm[is_val])
        ll0 = harness.log_loss(yv, pv)
        rounds = int(min(max(best_it + 1, CONFIG['min_rounds']), CONFIG['max_rounds']))
        diag.update({'rounds': rounds, 'best_iteration': best_it, 'best_val_logloss': curve[best_it],
                     'val_logloss_margin_only': ll0, 'n_val_rows': int(is_val.sum()), 'n_val_nights': n_val,
                     'val_nights': sorted(val_nights), 'val_curve': curve,
                     'val_curve_at': {str(r): curve[r - 1] for r in (50, 100, 150, 200, 300, 400, 500, 600) if r <= len(curve)}})
    dall = _dmatrix(X, lm, y)
    model = xgb.train(params, dall, num_boost_round=rounds, verbose_eval=False)
    gain = model.get_score(importance_type='gain')
    weight = model.get_score(importance_type='weight')
    diag['gain'] = dict(sorted(((k, round(float(v), 4)) for k, v in gain.items()), key=lambda kv: -kv[1]))
    diag['split_count'] = {k: int(v) for k, v in weight.items()}
    diag['last_train_night'] = str(nights[-1])
    if CONFIG['diag']:
        path = os.path.join(harness.RESULTS_DIR, f"{CONFIG['diag']}_diag.json")
        try:
            with open(path) as f:
                allf = json.load(f)
        except (FileNotFoundError, json.JSONDecodeError):
            allf = []
        allf.append(diag)
        with open(path, 'w') as f:
            json.dump(allf, f, indent=1)
    return {'bst': model, 'rounds': rounds, 'diag': diag}


def predict(model, df):
    X, lm = _design(df)
    p = model['bst'].predict(_dmatrix(X, lm))
    return np.clip(np.asarray(p, float), harness.EPS, 1 - harness.EPS)
