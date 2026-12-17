"""Candidate AVAILABILITY: market-anchored logistic on who-plays / how-much features.

    logit P(over) = a + b*logit(p_mkt) + c*gap_avg10 + prop one-hots + sum_j w_j * z(availability_j)

Availability block (all pre-tip, from the stored row / game-log windows that end before `night`):
  returner group   log1p(days_since_last_played), day buckets (4-7, 8-30, 31+), returner_flag,
                   log1p(games_missed_since_last_played clipped at 10), games_missed_7d, games_missed_14d,
                   season_games_played, share_cur_season_10
  minutes group    last_game_minutes, minutes trend (fv_min_avg_3 - fv_min_avg_10), fv_min_under25_share_10,
                   fv_min_std_10, fv_min_avg_10
  context group    ctx_teammates_out_key, ctx_teammates_out_impact, ctx_opp_out_impact, ctx_game_spread_abs,
                   fv_is_back_to_back, fv_games_in_last_week, team_games_last_7d
Continuous columns are standardised with the TRAINING fold's mean/sd, NaN -> 0 after standardising plus one
missing indicator per group (ctx_* are absent in the archive, p_mkt is absent on DFS rows). The fit is an L2
logistic (sklearn, C from the variant). Variant 'xgb' instead fits a depth-2 XGBoost on the availability block
with base_margin = the anchored-logistic logit (so the trees only learn a residual), nthread 2.

Variants are selected with the environment variable AVAILABILITY_VARIANT (default = the chosen one, see
reports/cand-availability.md):
  full        anchor + gap_avg10 + all three groups, C=1          (v1)
  full_c05    same, C=0.05                                        (v2)
  returner    anchor + gap_avg10 + returner group                 (v3)
  minutes     anchor + gap_avg10 + minutes group                  (v4)
  context     anchor + gap_avg10 + context group                  (v5)
  nogap_full  anchor + all three groups, no gap_avg10             (v6)
  xgb         anchored logistic (full) + depth-2 XGB residual     (v7)
v1-v7 turned out to extrapolate along calendar clocks (season_games_played, share_cur_season_10, games in the
last week, and days_since_last_played / returner_flag, which are large for EVERYONE in the opening week): the
test week is always ~2 SD away from the training window on those. The stationary variants drop them and
measure absence relative to the team's own break:
  returner2 group  log1p(excess_days) with excess_days = days_since_last_played - team_days_since_last_game
                   clipped to [0, 30], log1p(games_missed_since_last_played clipped at 10), indicators
                   missed 1-2 / 3+, games_missed_7d, games_missed_14d
  context2 group   ctx_teammates_out_key, ctx_teammates_out_impact, ctx_opp_out_impact, ctx_game_spread_abs,
                   fv_is_back_to_back
  s_full      anchor + gap_avg10 + returner2 + minutes + context2, C=0.05   (v8)
  s_returner  anchor + gap_avg10 + returner2                                (v9)
  s_context   anchor + gap_avg10 + context2                                 (v10)
  s_full_ix   s_full + (missed>=1) x min_trend and (missed>=1) x last_game_minutes interactions (v11)
  s_xgb       s_full logistic + depth-2 XGB residual on the stationary block (v12)
  s_full_c1   s_full with C=1                                               (v13)
Offset variants keep the market fixed: logit P(over) = logit(p_mkt) + c + w . z(block), fitted by a ridge
Newton logistic written here (sklearn has no offset); lam is the L2 weight on w (intercept c unpenalised):
  o_full_l10 / o_full_l100 / o_full_l1000   gap_avg10 + returner2 + minutes + context2, lam 10/100/1000 (v14-16)
  o_returner_l100                           gap_avg10 + returner2, lam 100                             (v17)
  o_avail_l100                              returner2 + minutes + context2 (no gap), lam 100            (v18)
  o_minutes_l100                            gap_avg10 + minutes, lam 100                                (v19)
  o_full_l1e4 / o_full_l1e5                 as o_full with lam 1e4 / 1e5 (near-market limit)             (v20-21)
"""
import os
import numpy as np
from sklearn.linear_model import LogisticRegression

import harness

VARIANT = os.environ.get('AVAILABILITY_VARIANT', 'o_returner_l100')

PROPS = ['points', 'rebounds', 'assists', 'threes', 'pra', 'pr', 'pa', 'ra']
GAP_CLIP = (-1.0, 2.0)

RETURNER_COLS = ['days_since_last_played', 'returner_flag', 'games_missed_since_last_played', 'games_missed_7d',
                 'games_missed_14d', 'season_games_played', 'share_cur_season_10']
MINUTES_COLS = ['last_game_minutes', 'fv_min_avg_3', 'fv_min_avg_10', 'fv_min_under25_share_10', 'fv_min_std_10']
CONTEXT_COLS = ['ctx_teammates_out_key', 'ctx_teammates_out_impact', 'ctx_opp_out_impact', 'ctx_game_spread_abs',
                'fv_is_back_to_back', 'fv_games_in_last_week', 'team_games_last_7d']

FEATURES = ['p_mkt', 'gap_avg10', 'prop_type'] + RETURNER_COLS + MINUTES_COLS + CONTEXT_COLS + ['team_days_since_last_game']

GROUPS = {
    'full': ['returner', 'minutes', 'context'], 'full_c05': ['returner', 'minutes', 'context'],
    'returner': ['returner'], 'minutes': ['minutes'], 'context': ['context'],
    'nogap_full': ['returner', 'minutes', 'context'], 'xgb': ['returner', 'minutes', 'context'],
    's_full': ['returner2', 'minutes', 'context2'], 's_returner': ['returner2'], 's_context': ['context2'],
    's_full_ix': ['returner2', 'minutes', 'context2', 'interact'], 's_xgb': ['returner2', 'minutes', 'context2'],
    's_full_c1': ['returner2', 'minutes', 'context2'],
    'o_full_l10': ['returner2', 'minutes', 'context2'], 'o_full_l100': ['returner2', 'minutes', 'context2'],
    'o_full_l1000': ['returner2', 'minutes', 'context2'], 'o_returner_l100': ['returner2'],
    'o_avail_l100': ['returner2', 'minutes', 'context2'], 'o_minutes_l100': ['minutes'],
    'o_full_l1e4': ['returner2', 'minutes', 'context2'], 'o_full_l1e5': ['returner2', 'minutes', 'context2'],
}
OFFSET_LAMBDA = {'o_full_l10': 10.0, 'o_full_l100': 100.0, 'o_full_l1000': 1000.0, 'o_returner_l100': 100.0,
                 'o_avail_l100': 100.0, 'o_minutes_l100': 100.0, 'o_full_l1e4': 1e4, 'o_full_l1e5': 1e5}
IS_OFFSET = VARIANT in OFFSET_LAMBDA
C_BY_VARIANT = {'full': 1.0, 'full_c05': 0.05, 'returner': 0.05, 'minutes': 0.05, 'context': 0.05,
                'nogap_full': 0.05, 'xgb': 0.05, 's_full': 0.05, 's_returner': 0.05, 's_context': 0.05,
                's_full_ix': 0.05, 's_xgb': 0.05, 's_full_c1': 1.0}
XGB_VARIANTS = ('xgb', 's_xgb')
USE_GAP = VARIANT not in ('nogap_full', 'o_avail_l100')


def _col(df, name):
    return df[name].to_numpy(float) if name in df.columns else np.full(len(df), np.nan)


def _anchor_block(df):
    pm = _col(df, 'p_mkt')
    missing = ~np.isfinite(pm)
    lm = np.where(missing, 0.0, harness.logit(np.where(missing, 0.5, pm)))
    prop = df['prop_type'].to_numpy()
    onehots = np.column_stack([(prop == p).astype(float) for p in PROPS])
    cols = [lm, missing.astype(float)]
    names = ['logit_p_mkt', 'p_mkt_missing']
    if USE_GAP:
        g = np.clip(_col(df, 'gap_avg10'), *GAP_CLIP)
        gm = ~np.isfinite(g)
        cols += [np.where(gm, 0.0, g), gm.astype(float)]
        names += ['gap_avg10', 'gap_missing']
    return np.column_stack(cols + [onehots]), names + PROPS


def _raw_groups(df):
    """Raw (unstandardised) availability columns by group; NaN kept."""
    out = {}
    d = _col(df, 'days_since_last_played')
    gm = _col(df, 'games_missed_since_last_played')
    out['returner'] = (np.column_stack([
        np.log1p(d),
        ((d >= 4) & (d <= 7)).astype(float), ((d >= 8) & (d <= 30)).astype(float), (d >= 31).astype(float),
        _col(df, 'returner_flag'),
        np.log1p(np.clip(gm, 0, 10)),
        _col(df, 'games_missed_7d'), _col(df, 'games_missed_14d'),
        _col(df, 'season_games_played'), _col(df, 'share_cur_season_10'),
    ]), ['log1p_days', 'days_4_7', 'days_8_30', 'days_31p', 'returner_flag', 'log1p_games_missed_slp',
         'games_missed_7d', 'games_missed_14d', 'season_games_played', 'share_cur_season_10'])
    m3, m10 = _col(df, 'fv_min_avg_3'), _col(df, 'fv_min_avg_10')
    out['minutes'] = (np.column_stack([
        _col(df, 'last_game_minutes'), m3 - m10, m10, _col(df, 'fv_min_under25_share_10'), _col(df, 'fv_min_std_10'),
    ]), ['last_game_minutes', 'min_trend_3v10', 'min_avg_10', 'min_under25_share_10', 'min_std_10'])
    out['context'] = (np.column_stack([
        _col(df, 'ctx_teammates_out_key'), _col(df, 'ctx_teammates_out_impact'), _col(df, 'ctx_opp_out_impact'),
        _col(df, 'ctx_game_spread_abs'), _col(df, 'fv_is_back_to_back'), _col(df, 'fv_games_in_last_week'),
        _col(df, 'team_games_last_7d'),
    ]), ['teammates_out_key', 'teammates_out_impact', 'opp_out_impact', 'spread_abs', 'b2b', 'games_last_week',
         'team_games_7d'])
    td = _col(df, 'team_days_since_last_game')
    excess = np.clip(d - td, 0, 30)
    excess = np.where(np.isfinite(d) & ~np.isfinite(td), np.clip(d - 2, 0, 30), excess)  # no team date: assume 2
    gmc = np.clip(gm, 0, 10)
    out['returner2'] = (np.column_stack([
        np.log1p(excess), np.log1p(gmc), ((gm >= 1) & (gm <= 2)).astype(float), (gm >= 3).astype(float),
        _col(df, 'games_missed_7d'), _col(df, 'games_missed_14d'),
    ]), ['log1p_excess_days', 'log1p_games_missed_slp', 'missed_1_2', 'missed_3p', 'games_missed_7d',
         'games_missed_14d'])
    out['context2'] = (np.column_stack([
        _col(df, 'ctx_teammates_out_key'), _col(df, 'ctx_teammates_out_impact'), _col(df, 'ctx_opp_out_impact'),
        _col(df, 'ctx_game_spread_abs'), _col(df, 'fv_is_back_to_back'),
    ]), ['teammates_out_key', 'teammates_out_impact', 'opp_out_impact', 'spread_abs', 'b2b'])
    missed_any = (gm >= 1).astype(float)
    lgm = _col(df, 'last_game_minutes')
    out['interact'] = (np.column_stack([
        missed_any * (m3 - m10), missed_any * (lgm - 25.0),
    ]), ['missed_x_min_trend', 'missed_x_last_game_min'])
    return out


def _avail_design(df, stats=None):
    """Standardised availability block + one missing flag per group. stats=None -> compute from df (training)."""
    raw = _raw_groups(df)
    blocks, names = [], []
    new_stats = {}
    for g in GROUPS[VARIANT]:
        X, nm = raw[g]
        if stats is None:
            mu = np.nanmean(X, axis=0)
            sd = np.nanstd(X, axis=0)
            sd = np.where(sd > 1e-9, sd, 1.0)
            mu = np.where(np.isfinite(mu), mu, 0.0)
            new_stats[g] = (mu, sd)
        else:
            mu, sd = stats[g]
        Z = (X - mu) / sd
        miss_any = ~np.isfinite(Z).all(axis=1)
        Z = np.where(np.isfinite(Z), Z, 0.0)
        blocks += [Z, miss_any.astype(float)[:, None]]
        names += [f'{g}:{n}' for n in nm] + [f'{g}:missing']
    return np.column_stack(blocks), names, (new_stats if stats is None else stats)


def _design(df, stats=None):
    A, an = _anchor_block(df)
    B, bn, stats = _avail_design(df, stats)
    return np.column_stack([A, B]), an + bn, stats, A.shape[1]


def _ridge_logit_offset(y, X, offset, lam, max_iter=100):
    """Newton ridge logistic with a fixed offset; column 0 of X is the intercept (unpenalised)."""
    n, k = X.shape
    b = np.zeros(k)
    R = lam * np.eye(k)
    R[0, 0] = 0.0
    for _ in range(max_iter):
        p = harness.expit(offset + X @ b)
        g = X.T @ (y - p) - R @ b
        H = (X * (p * (1 - p))[:, None]).T @ X + R
        step = np.linalg.solve(H, g)
        b = b + step
        if np.max(np.abs(step)) < 1e-8:
            break
    return b


def _offset_design(df, stats=None):
    """[1, gap_avg10 (if used), gap_missing, p_mkt_missing, availability block] and the offset logit(p_mkt)."""
    pm = _col(df, 'p_mkt')
    missing = ~np.isfinite(pm)
    offset = np.where(missing, 0.0, harness.logit(np.where(missing, 0.5, pm)))
    cols, names = [np.ones(len(df)), missing.astype(float)], ['intercept', 'p_mkt_missing']
    if USE_GAP:
        g = np.clip(_col(df, 'gap_avg10'), *GAP_CLIP)
        gm = ~np.isfinite(g)
        cols += [np.where(gm, 0.0, g), gm.astype(float)]
        names += ['gap_avg10', 'gap_missing']
    B, bn, stats = _avail_design(df, stats)
    return np.column_stack(cols + [B]), names + bn, stats, offset


def fit(train_df):
    y = train_df['over'].to_numpy(float)
    m = np.isfinite(y)
    if IS_OFFSET:
        X, names, stats, offset = _offset_design(train_df[m])
        b = _ridge_logit_offset(y[m], X, offset, OFFSET_LAMBDA[VARIANT])
        return {'b': b, 'stats': stats, 'names': names, 'n_train': int(m.sum()), 'variant': VARIANT,
                'coef': dict(zip(names, b.round(4).tolist()))}
    X, names, stats, n_anchor = _design(train_df[m])
    clf = LogisticRegression(C=C_BY_VARIANT[VARIANT], solver='lbfgs', max_iter=2000)
    clf.fit(X, y[m])
    model = {'clf': clf, 'stats': stats, 'names': names, 'n_train': int(m.sum()), 'variant': VARIANT,
             'coef': dict(zip(names, clf.coef_[0].round(4).tolist()))}
    if VARIANT in XGB_VARIANTS:
        import xgboost as xgb
        margin = clf.decision_function(X)
        Xa = X[:, n_anchor:]
        d = xgb.DMatrix(Xa, label=y[m], base_margin=margin, nthread=2)
        params = {'objective': 'binary:logistic', 'max_depth': 2, 'eta': 0.03, 'subsample': 0.8,
                  'colsample_bytree': 0.8, 'min_child_weight': 200, 'reg_lambda': 10.0, 'nthread': 2,
                  'verbosity': 0}
        model['booster'] = xgb.train(params, d, num_boost_round=150)
        model['n_anchor'] = n_anchor
    return model


def predict(model, df):
    if 'b' in model:
        X, _, _, offset = _offset_design(df, model['stats'])
        return np.clip(harness.expit(offset + X @ model['b']), harness.EPS, 1 - harness.EPS)
    X, _, _, n_anchor = _design(df, model['stats'])
    if model.get('booster') is None:
        return model['clf'].predict_proba(X)[:, 1]
    import xgboost as xgb
    margin = model['clf'].decision_function(X)
    d = xgb.DMatrix(X[:, n_anchor:], base_margin=margin, nthread=2)
    return np.clip(model['booster'].predict(d), harness.EPS, 1 - harness.EPS)
