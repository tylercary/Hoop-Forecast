"""Candidate ANCHORED_RIDGE: market-anchored L2 logistic model.

    logit P(over) = c0 + a * logit(p_mkt) + f(x),   f(x) = w . x_std   (ridge on w only)

x is a fixed list of pre-tip columns (projection gaps, availability, market structure, prop one-hots and
gap_avg10 interactions; see FEATURE_GROUPS). Pre-processing, all fitted on the training fold only:
  * gap_* columns clipped to [-1, 2]; days_since_last_played -> log1p; games_missed_since_last_played capped at 10
  * NaN -> training median, plus a 0/1 missing flag for every column that had a NaN in training
  * standardised to zero mean / unit sd on the training rows (binary flags included)
  * prop one-hots and gap_avg10 x prop interactions use `points` as the reference level (7 + 7 columns)
The intercept and a (coefficient of logit(p_mkt)) are NOT penalised; rows without a two-way price get
logit(p_mkt) = 0 and a p_mkt_missing flag (in f).  With ANCHOR='offset' a is fixed at 1 and only f is fitted.

The solver is a damped Newton-Raphson on the penalised log loss (penalty 0.5/C * ||w||^2, the sklearn C
convention) so that the anchor can be left unpenalised while f is shrunk; k ~ 50 columns, fits in well under a
second. Variants are selected with environment variables so the harness CLI can run every ablation from this
one module (module defaults = the chosen variant):
    ANCHORED_RIDGE_C      ridge C (default 0.001 = chosen variant v21)
    ANCHORED_RIDGE_ANCHOR free | offset (default offset)
    ANCHORED_RIDGE_DROP   comma list of feature groups to drop: gaps, availability, market, interactions (default availability)
    ANCHORED_RIDGE_DROP_COLS  comma list of individual numeric columns to drop (finer ablation)
"""
import os

import numpy as np

import harness

C_DEFAULT = 0.001
ANCHOR_DEFAULT = 'offset'
DROP_DEFAULT = 'availability'

C = float(os.environ.get('ANCHORED_RIDGE_C', C_DEFAULT))
ANCHOR = os.environ.get('ANCHORED_RIDGE_ANCHOR', ANCHOR_DEFAULT)
DROP = {g for g in os.environ.get('ANCHORED_RIDGE_DROP', DROP_DEFAULT).split(',') if g}
DROP_COLS_DEFAULT = ''
DROP_COLS = {c for c in os.environ.get('ANCHORED_RIDGE_DROP_COLS', DROP_COLS_DEFAULT).split(',') if c}

PROPS = ['points', 'rebounds', 'assists', 'threes', 'pra', 'pr', 'pa', 'ra']
PROP_REF = 'points'
GAP_CLIP = (-1.0, 2.0)
MISSED_CAP = 10.0

FEATURE_GROUPS = {
    'gaps': ['gap_avg3', 'gap_avg5', 'gap_avg10', 'gap_season', 'gap_cur_season', 'gap_model', 'gap_minutes_rate'],
    'availability': ['fv_days_rest', 'returner_flag', 'days_since_last_played', 'games_missed_since_last_played',
                     'share_cur_season_10', 'season_games_played', 'fv_min_trend', 'fv_min_std_10', 'fv_is_home'],
    'market': ['mkt_gap_mean', 'pinnacle_gap', 'has_pinnacle', 'mkt_line_spread', 'mkt_n_books'],
}
BASE_COLS = ['zero_heavy']

FEATURES = ['p_mkt', 'prop_type', 'zero_heavy', 'gap_avg10'] + [c for g in FEATURE_GROUPS.values() for c in g]
FEATURES = list(dict.fromkeys(FEATURES))


def _active_numeric():
    cols = list(BASE_COLS)
    for g, cs in FEATURE_GROUPS.items():
        if g not in DROP:
            cols += cs
    return [c for c in cols if c not in DROP_COLS]


def _raw_matrix(df):
    """Un-standardised numeric design (before imputation): returns (names, matrix with NaNs)."""
    names, cols = [], []
    for c in _active_numeric():
        v = df[c].to_numpy(float)
        if c.startswith('gap_'):
            v = np.clip(v, *GAP_CLIP)
        elif c == 'days_since_last_played':
            v = np.log1p(np.clip(v, 0, None))
        elif c == 'games_missed_since_last_played':
            v = np.clip(v, 0, MISSED_CAP)
        names.append(c)
        cols.append(v)
    prop = df['prop_type'].to_numpy()
    for p in PROPS:
        if p == PROP_REF:
            continue
        names.append(f'prop_{p}')
        cols.append((prop == p).astype(float))
    if 'interactions' not in DROP:
        g10 = np.clip(df['gap_avg10'].to_numpy(float), *GAP_CLIP)
        g10 = np.where(np.isfinite(g10), g10, 0.0)
        for p in PROPS:
            if p == PROP_REF:
                continue
            names.append(f'gap_avg10_x_{p}')
            cols.append(g10 * (prop == p))
        zh = df['zero_heavy'].to_numpy(float)
        names.append('gap_avg10_x_zero_heavy')
        cols.append(g10 * np.where(np.isfinite(zh), zh, 0.0))
    return names, np.column_stack(cols)


def _market_cols(df):
    pm = df['p_mkt'].to_numpy(float)
    missing = ~np.isfinite(pm)
    lm = np.where(missing, 0.0, harness.logit(np.where(missing, 0.5, pm)))
    return lm, missing.astype(float)


def _preprocess_fit(df):
    names, X = _raw_matrix(df)
    medians = np.nanmedian(X, axis=0)
    medians = np.where(np.isfinite(medians), medians, 0.0)
    nan_any = np.isnan(X).any(axis=0)
    flag_idx = [i for i in range(X.shape[1]) if nan_any[i]]
    Xf = np.where(np.isnan(X), medians, X)
    flags = np.isnan(X[:, flag_idx]).astype(float)
    lm, pm_missing = _market_cols(df)
    full = np.column_stack([Xf, flags, pm_missing]) if len(flag_idx) else np.column_stack([Xf, pm_missing])
    fnames = names + [f'{names[i]}_missing' for i in flag_idx] + ['p_mkt_missing']
    mu = full.mean(axis=0)
    sd = full.std(axis=0)
    sd = np.where(sd > 1e-12, sd, 1.0)
    pre = {'names': fnames, 'medians': medians, 'flag_idx': flag_idx, 'mu': mu, 'sd': sd}
    return pre, (full - mu) / sd, lm


def _preprocess_apply(pre, df):
    names, X = _raw_matrix(df)
    Xf = np.where(np.isnan(X), pre['medians'], X)
    flags = np.isnan(X[:, pre['flag_idx']]).astype(float)
    lm, pm_missing = _market_cols(df)
    full = np.column_stack([Xf, flags, pm_missing]) if len(pre['flag_idx']) else np.column_stack([Xf, pm_missing])
    return (full - pre['mu']) / pre['sd'], lm


def design(df, pre=None):
    """Public helper for reporting: standardised f-design (names, Z) and logit(p_mkt)."""
    if pre is None:
        pre, Z, lm = _preprocess_fit(df)
        return pre, Z, lm
    Z, lm = _preprocess_apply(pre, df)
    return pre, Z, lm


def ridge_logit(y, Z, lm, C, anchor='free', max_iter=100):
    """Penalised logistic fit. Columns: [1, lm, Z] (free) or [1, Z] with offset lm (offset).
    Ridge 1/C on the Z coefficients only."""
    n = len(y)
    if anchor == 'free':
        X = np.column_stack([np.ones(n), lm, Z])
        offset = np.zeros(n)
        n_free = 2
    else:
        X = np.column_stack([np.ones(n), Z])
        offset = lm
        n_free = 1
    k = X.shape[1]
    lam = np.full(k, 1.0 / C)
    lam[:n_free] = 0.0
    R = np.diag(lam)
    b = np.zeros(k)

    def pen_ll(bb):
        p = harness.expit(offset + X @ bb)
        p = np.clip(p, harness.EPS, 1 - harness.EPS)
        return -np.sum(y * np.log(p) + (1 - y) * np.log(1 - p)) + 0.5 * bb @ R @ bb

    ll = pen_ll(b)
    converged = False
    for _ in range(max_iter):
        p = harness.expit(offset + X @ b)
        w = p * (1 - p)
        H = (X * w[:, None]).T @ X + R
        g = X.T @ (y - p) - R @ b
        step = np.linalg.solve(H, g)
        t = 1.0
        while t > 1e-4:
            b_new = b + t * step
            ll_new = pen_ll(b_new)
            if ll_new <= ll + 1e-10:
                break
            t /= 2
        b = b_new
        if np.max(np.abs(t * step)) < 1e-8 or abs(ll - ll_new) < 1e-10:
            converged = True
            ll = ll_new
            break
        ll = ll_new
    return b, converged, X.shape[1]


def fit(train_df):
    y = train_df['over'].to_numpy(float)
    m = np.isfinite(y)
    pre, Z, lm = _preprocess_fit(train_df[m])
    b, converged, k = ridge_logit(y[m], Z, lm, C, ANCHOR)
    if ANCHOR == 'free':
        coef = {'intercept': b[0], 'logit_p_mkt': b[1]}
        w = b[2:]
    else:
        coef = {'intercept': b[0], 'logit_p_mkt': 1.0}
        w = b[1:]
    coef.update(dict(zip(pre['names'], w)))
    return {'pre': pre, 'b': b, 'anchor': ANCHOR, 'C': C, 'drop': sorted(DROP), 'drop_cols': sorted(DROP_COLS), 'converged': bool(converged),
            'n_train': int(m.sum()), 'coef': {kk: round(float(v), 4) for kk, v in coef.items()}}


def predict(model, df):
    Z, lm = _preprocess_apply(model['pre'], df)
    b = model['b']
    if model['anchor'] == 'free':
        z = b[0] + b[1] * lm + Z @ b[2:]
    else:
        z = b[0] + lm + Z @ b[1:]
    return harness.expit(z)
