#!/usr/bin/env python3
"""
HoopForecast pick-model research harness.

Every candidate model is a module in ./candidates/ exposing

    FEATURES: list[str]                       # dataset columns it reads (no outcome / closing columns)
    fit(train_df) -> model                    # train_df = IDENTITY_COLS + FEATURES + LABEL_COLS
    predict(model, df) -> np.ndarray          # df = IDENTITY_COLS + FEATURES; returns P(over) in (0,1)

and is run walk-forward (expanding window, weekly folds) on this season's rows:

    python3 harness.py run --candidate market_only [--scope live|all] [--start 2026-11-05] [--step 7] [--locked]
    python3 harness.py baselines [--locked]
    python3 harness.py compare market_only avg10_anchored

Outputs go to ./results/<name>.json and ./results/<name>_preds.pkl.

Rules enforced here
  * Training uses only rows with night < fold_start; predictions are for live nights in [fold_start, fold_start + step).
  * FEATURES may not contain outcome or post-decision columns (actual, over, push, resid, pick_hit, evaluated_at,
    updated_at, any cl_*). Only IDENTITY_COLS + FEATURES (+ LABEL_COLS for fit) are passed to the candidate.
  * Nights >= 2026-12-03 are the locked test. Without --locked no fold touches them and nothing about them is reported.

Statistics: everything that is a mean over rows carries a cluster-robust standard error with cluster = player_name|night
(a player-game), computed with a numpy sandwich estimator (no statsmodels dependency).
"""
from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import importlib
import importlib.util
import json
import math
import os
import sys
import time
import warnings
from types import ModuleType
from typing import Iterable, Sequence

import numpy as np
import pandas as pd

HARNESS_VERSION = '1.0.0'
HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
BACKEND = os.path.abspath(os.path.join(HERE, '..', '..'))
DATA_DIR = os.path.join(BACKEND, 'data', 'research')
DATASET_PLUS = os.path.join(DATA_DIR, 'dataset_plus.pkl')
DATASET_BASE = os.path.join(DATA_DIR, 'dataset.pkl')
CANDIDATES_DIR = os.path.join(HERE, 'candidates')
RESULTS_DIR = os.path.join(HERE, 'results')

LOCK_DATE = os.environ.get('HARNESS_LOCK_DATE', '2026-12-03')  # nights >= LOCK_DATE are the locked test block (env override for weekly refits)
DEFAULT_START = '2026-11-05'
DEFAULT_STEP_DAYS = 7
DEFAULT_K = (0.01, 0.02, 0.03, 0.05)
LEAN_THRESHOLD = 0.06             # |p_hat - 0.5| >= 0.06 mirrors the old 56/44 pick thresholds
MARKET_LEAN_K = (0.03, 0.06, 0.08, 0.10)
EPS = 1e-6

IDENTITY_COLS = ['id', 'source', 'night', 'player_name', 'prop_type', 'line', 'cluster']
LABEL_COLS = ['over', 'actual', 'push']    # passed to fit() only, never to predict()
FORBIDDEN_EXACT = {'actual', 'over', 'push', 'resid', 'pick_hit', 'evaluated_at', 'updated_at'}
FORBIDDEN_PREFIXES = ('cl_',)
PRED_COLS = ['id', 'night', 'cluster', 'prop_type', 'line', 'p_hat', 'p_mkt', 'p_close', 'over', 'push',
             'price_over', 'price_under', 'odds_over', 'odds_under', 'fold_start', 'is_locked']


# --------------------------------------------------------------------------------------------
# small numerics
# --------------------------------------------------------------------------------------------
def american_to_prob(odds) -> np.ndarray:
    """Implied probability WITH vig of American odds. NaN stays NaN."""
    o = np.asarray(odds, dtype=float)
    with np.errstate(divide='ignore', invalid='ignore'):
        p = np.where(o < 0, -o / (-o + 100.0), 100.0 / (o + 100.0))
    p = np.where(np.isfinite(o) & (o != 0), p, np.nan)
    return p


def american_profit(odds) -> np.ndarray:
    """Profit on a 1-unit winning stake at American odds."""
    o = np.asarray(odds, dtype=float)
    with np.errstate(divide='ignore', invalid='ignore'):
        pr = np.where(o < 0, 100.0 / -o, o / 100.0)
    return np.where(np.isfinite(o) & (o != 0), pr, np.nan)


def logit(p) -> np.ndarray:
    p = np.clip(np.asarray(p, dtype=float), EPS, 1 - EPS)
    return np.log(p / (1 - p))


def expit(z) -> np.ndarray:
    z = np.asarray(z, dtype=float)
    return 1.0 / (1.0 + np.exp(-z))


def log_loss(y, p) -> float:
    y = np.asarray(y, float)
    p = np.clip(np.asarray(p, float), EPS, 1 - EPS)
    m = np.isfinite(y) & np.isfinite(p)
    if m.sum() == 0:
        return float('nan')
    return float(-np.mean(y[m] * np.log(p[m]) + (1 - y[m]) * np.log(1 - p[m])))


def brier(y, p) -> float:
    y = np.asarray(y, float)
    p = np.asarray(p, float)
    m = np.isfinite(y) & np.isfinite(p)
    if m.sum() == 0:
        return float('nan')
    return float(np.mean((p[m] - y[m]) ** 2))


def _f(x):
    """JSON-safe float."""
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    return None if not math.isfinite(x) else x


def _shift_date(day: str, days: int) -> str:
    return (_dt.date.fromisoformat(day) + _dt.timedelta(days=days)).isoformat()


# --------------------------------------------------------------------------------------------
# cluster-robust inference (numpy sandwich estimators)
# --------------------------------------------------------------------------------------------
def cluster_se(values, clusters) -> dict:
    """Mean of `values` with a cluster-robust SE.

    se^2 = G/(G-1) * sum_g (sum_{i in g} (v_i - mean))^2 / n^2   (Liang-Zeger sandwich for a mean, with the
    usual G/(G-1) small-sample factor). Also returns the naive SE, the ANOVA intra-cluster correlation, the
    design effect and the effective n = var(values) / se^2 (the independent sample size that would give the
    same SE). NaN values are dropped.
    """
    v = np.asarray(values, dtype=float)
    c = np.asarray(clusters).astype(str)
    m = np.isfinite(v)
    v, c = v[m], c[m]
    n = int(len(v))
    out = {'n': n, 'n_clusters': 0, 'mean': None, 'se': None, 'se_naive': None, 'icc': None,
           'design_effect': None, 'n_eff': None}
    if n == 0:
        return out
    mean = float(v.mean())
    out['mean'] = mean
    codes, inv = np.unique(c, return_inverse=True)
    G = int(len(codes))
    out['n_clusters'] = G
    if n < 2:
        return out
    r = v - mean
    s_g = np.bincount(inv, weights=r, minlength=G)
    var_naive = float(v.var(ddof=1))
    se_naive = math.sqrt(var_naive / n)
    if G > 1:
        var_cl = float((s_g ** 2).sum()) / n ** 2 * G / (G - 1)
    else:
        var_cl = var_naive / n
    se = math.sqrt(var_cl)
    out['se'] = se
    out['se_naive'] = se_naive
    # ANOVA ICC
    sizes = np.bincount(inv, minlength=G).astype(float)
    sums = np.bincount(inv, weights=v, minlength=G)
    gmeans = sums / sizes
    ssb = float((sizes * (gmeans - mean) ** 2).sum())
    ssw = float(((v - gmeans[inv]) ** 2).sum())
    if G > 1 and n > G and ssw > 0:
        msb = ssb / (G - 1)
        msw = ssw / (n - G)
        n0 = (n - (sizes ** 2).sum() / n) / (G - 1)
        icc = (msb - msw) / (msb + (n0 - 1) * msw) if (msb + (n0 - 1) * msw) > 0 else 0.0
        icc = float(min(max(icc, -1.0), 1.0))
        out['icc'] = icc
        mbar = n / G
        out['design_effect'] = float(1 + (mbar - 1) * max(icc, 0.0))
    if var_cl > 0 and var_naive > 0:
        out['n_eff'] = float(var_naive / var_cl)
    return out


def cluster_logit(y, X, clusters, add_intercept: bool = True, l2: float = 1e-8, max_iter: int = 100) -> dict:
    """Logistic regression by Newton-Raphson with cluster-robust (sandwich) standard errors.

    X: (n,) or (n,k) design without intercept unless add_intercept=False. Returns coef, se (cluster), se_naive,
    z, log loss, n, n_clusters, converged. A tiny ridge (l2) keeps the Hessian invertible under separation.
    Rows with non-finite y or X are dropped.
    """
    y = np.asarray(y, dtype=float)
    X = np.asarray(X, dtype=float)
    if X.ndim == 1:
        X = X[:, None]
    c = np.asarray(clusters).astype(str)
    m = np.isfinite(y) & np.isfinite(X).all(axis=1)
    y, X, c = y[m], X[m], c[m]
    n = len(y)
    if add_intercept:
        X = np.column_stack([np.ones(n), X])
    k = X.shape[1]
    out = {'coef': [None] * k, 'se': [None] * k, 'se_naive': [None] * k, 'z': [None] * k, 'logloss': None,
           'n': int(n), 'n_clusters': 0, 'converged': False}
    if n < k + 1 or len(np.unique(y)) < 2:
        return out
    b = np.zeros(k)
    ridge = l2 * np.eye(k)
    if add_intercept:
        ridge[0, 0] = 0.0
    converged = False
    ll_old = np.inf
    for _ in range(max_iter):
        z = X @ b
        p = expit(z)
        w = p * (1 - p)
        H = (X * w[:, None]).T @ X + ridge
        g = X.T @ (y - p) - ridge @ b
        try:
            step = np.linalg.solve(H, g)
        except np.linalg.LinAlgError:
            step = np.linalg.lstsq(H, g, rcond=None)[0]
        # step halving on the penalised log loss
        t = 1.0
        ll_cur = -np.sum(y * np.log(np.clip(p, EPS, 1)) + (1 - y) * np.log(np.clip(1 - p, EPS, 1))) + 0.5 * b @ ridge @ b
        while t > 1e-4:
            b_new = b + t * step
            p_new = expit(X @ b_new)
            ll_new = -np.sum(y * np.log(np.clip(p_new, EPS, 1)) + (1 - y) * np.log(np.clip(1 - p_new, EPS, 1))) + 0.5 * b_new @ ridge @ b_new
            if ll_new <= ll_cur + 1e-10:
                break
            t /= 2
        b = b_new
        if np.max(np.abs(t * step)) < 1e-9 or abs(ll_old - ll_new) < 1e-12:
            converged = True
            break
        ll_old = ll_new
    p = expit(X @ b)
    w = p * (1 - p)
    H = (X * w[:, None]).T @ X + ridge
    try:
        cov = np.linalg.inv(H)
    except np.linalg.LinAlgError:
        cov = np.linalg.pinv(H)
    codes, inv = np.unique(c, return_inverse=True)
    G = len(codes)
    S = np.zeros((G, k))
    np.add.at(S, inv, (y - p)[:, None] * X)
    meat = S.T @ S
    if G > 1:
        meat *= G / (G - 1) * (n - 1) / max(n - k, 1)
    cov_cl = cov @ meat @ cov
    se_cl = np.sqrt(np.clip(np.diag(cov_cl), 0, None))
    se_nv = np.sqrt(np.clip(np.diag(cov), 0, None))
    out.update({
        'coef': [float(v) for v in b],
        'se': [float(v) for v in se_cl],
        'se_naive': [float(v) for v in se_nv],
        'z': [float(bi / si) if si > 0 else None for bi, si in zip(b, se_cl)],
        'logloss': log_loss(y, p),
        'n_clusters': int(G),
        'converged': bool(converged),
    })
    return out


# --------------------------------------------------------------------------------------------
# data
# --------------------------------------------------------------------------------------------
def dataset_path() -> str:
    return DATASET_PLUS if os.path.exists(DATASET_PLUS) else DATASET_BASE


def dataset_columns() -> list[str]:
    """Column names of the dataset file load_rows() would read (dataset_plus.pkl when present)."""
    return list(pd.read_pickle(dataset_path()).columns)


def load_rows(scope: str = 'live') -> pd.DataFrame:
    """Load the research table and add the harness columns.

    Filters: actual present, line > 0. scope='live' keeps this season's rows; scope='all' adds last season's
    archive rows (training only; evaluation is always on live nights). Adds p_mkt, priced, price_over,
    price_under, odds_over, odds_under, p_close, cluster, is_locked, dev.
    """
    if scope not in ('live', 'all'):
        raise ValueError("scope must be 'live' or 'all'")
    path = dataset_path()
    df = pd.read_pickle(path)
    df = df[df['actual'].notna() & (df['line'] > 0)].copy()
    if scope == 'live':
        df = df[df['source'] == 'live'].copy()
    df['night'] = df['night'].astype(str)
    df['player_name'] = df['player_name'].astype(str)
    df['prop_type'] = df['prop_type'].astype(str)
    df['p_mkt'] = df['mkt_over_prob_novig'].astype(float)
    df['odds_over'] = df['mkt_over_odds'].astype(float)
    df['odds_under'] = df['mkt_under_odds'].astype(float)
    df['price_over'] = american_to_prob(df['odds_over'].to_numpy())
    df['price_under'] = american_to_prob(df['odds_under'].to_numpy())
    df['priced'] = df['p_mkt'].notna() & df['odds_over'].notna() & df['odds_under'].notna()
    df['p_close'] = df['cl_over_prob_at_line'].astype(float)
    df['cluster'] = df['player_name'] + '|' + df['night']
    df['is_locked'] = df['night'] >= LOCK_DATE
    df['dev'] = (df['source'] == 'live') & ~df['is_locked']
    df.attrs['dataset_path'] = path
    df.attrs['dataset_mtime'] = _dt.datetime.fromtimestamp(os.path.getmtime(path)).isoformat(timespec='seconds')
    df.attrs['dataset_bytes'] = os.path.getsize(path)
    df.attrs['scope'] = scope
    return df.reset_index(drop=True)


def check_features(features: Sequence[str], columns: Iterable[str] | None = None) -> list[str]:
    """Raise if any declared feature is an outcome / post-decision column. Returns the declared list."""
    if not isinstance(features, (list, tuple)) or not all(isinstance(f, str) for f in features):
        raise TypeError('FEATURES must be a list of column-name strings')
    bad = [f for f in features if f in FORBIDDEN_EXACT or f.startswith(FORBIDDEN_PREFIXES)]
    if bad:
        raise ValueError(f'forbidden feature(s) declared: {bad}. Outcome and closing (cl_*) columns may not be inputs.')
    if columns is not None:
        cols = set(columns)
        missing = [f for f in features if f not in cols]
        if missing:
            warnings.warn(f'declared features missing from the dataset and dropped: {missing}')
    return list(features)


def load_candidate(name: str) -> ModuleType:
    """Import candidates/<name>.py (or a path to a module file)."""
    if name.endswith('.py') or os.sep in name:
        path = os.path.abspath(name)
        modname = os.path.splitext(os.path.basename(path))[0]
    else:
        path = os.path.join(CANDIDATES_DIR, f'{name}.py')
        modname = name
    if not os.path.exists(path):
        raise FileNotFoundError(f'candidate module not found: {path}')
    spec = importlib.util.spec_from_file_location(f'candidates.{modname}', path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    for attr in ('FEATURES', 'fit', 'predict'):
        if not hasattr(mod, attr):
            raise AttributeError(f'candidate {name} lacks {attr}')
    mod.__harness_path__ = path
    return mod


def fold_schedule(start: str, step_days: int, last_night: str) -> list[tuple[str, str]]:
    """[(fold_start, fold_end), ...] with fold_end exclusive, covering start..last_night."""
    folds = []
    s = start
    while s <= last_night:
        e = _shift_date(s, step_days)
        folds.append((s, e))
        s = e
    return folds


def assign_folds(df: pd.DataFrame, start: str = DEFAULT_START, step_days: int = DEFAULT_STEP_DAYS) -> pd.Series:
    """fold_start for every row with night >= start (NaN before start)."""
    nights = df['night'].astype(str)
    out = pd.Series([None] * len(df), index=df.index, dtype=object)
    if len(df) == 0:
        return out
    for s, e in fold_schedule(start, step_days, nights.max()):
        m = (nights >= s) & (nights < e)
        out[m] = s
    return out


# --------------------------------------------------------------------------------------------
# walk-forward
# --------------------------------------------------------------------------------------------
def _select(df: pd.DataFrame, features: Sequence[str], labels: bool) -> pd.DataFrame:
    cols = list(dict.fromkeys(IDENTITY_COLS + [f for f in features if f in df.columns] + (LABEL_COLS if labels else [])))
    return df[cols].copy()


def walk_forward(df: pd.DataFrame, candidate: ModuleType, start: str = DEFAULT_START, step_days: int = DEFAULT_STEP_DAYS,
                 scope: str = 'live', locked: bool = False, verbose: bool = True) -> pd.DataFrame:
    """Expanding-window walk-forward: for each fold train on night < fold_start (archive rows included when
    scope='all'; they all predate this season), predict live nights in [fold_start, fold_start + step_days).

    Without locked=True folds stop before LOCK_DATE and no locked night is ever scored. Returns the OOS rows
    with p_hat, fold_start and the columns in PRED_COLS; the fold log is in result.attrs['folds'].
    """
    features = check_features(list(candidate.FEATURES), df.columns)
    live = df[df['source'] == 'live']
    if len(live) == 0:
        raise ValueError('no live rows to predict')
    last_night = str(live['night'].max()) if locked else str(live.loc[~live['is_locked'], 'night'].max())
    if start > last_night:
        raise ValueError(f'start {start} is after the last night to predict ({last_night})')
    folds = fold_schedule(start, step_days, last_night)
    outs = []
    fold_log = []
    train_scope = df if scope == 'all' else live
    for fs, fe in folds:
        t0 = time.time()
        train = train_scope[(train_scope['night'] < fs) & train_scope['over'].notna()]
        test = live[(live['night'] >= fs) & (live['night'] < fe)]
        if not locked:
            test = test[~test['is_locked']]
        if len(test) == 0:
            continue
        if len(train) == 0:
            raise ValueError(f'fold {fs}: no training rows before fold start')
        model = candidate.fit(_select(train, features, labels=True))
        t1 = time.time()
        p = np.asarray(candidate.predict(model, _select(test, features, labels=False)), dtype=float).reshape(-1)
        t2 = time.time()
        if len(p) != len(test):
            raise ValueError(f'fold {fs}: predict returned {len(p)} values for {len(test)} rows')
        if not np.isfinite(p).all():
            raise ValueError(f'fold {fs}: predict returned {int((~np.isfinite(p)).sum())} non-finite probabilities')
        if (p <= 0).any() or (p >= 1).any():
            warnings.warn(f'fold {fs}: {int(((p <= 0) | (p >= 1)).sum())} probabilities outside (0,1) were clipped')
            p = np.clip(p, EPS, 1 - EPS)
        o = test.copy()
        o['p_hat'] = p
        o['fold_start'] = fs
        outs.append(o)
        fold_log.append({'fold_start': fs, 'fold_end': fe, 'n_train': int(len(train)),
                         'n_train_live': int((train['source'] == 'live').sum()), 'n_test': int(len(test)),
                         'fit_seconds': round(t1 - t0, 3), 'predict_seconds': round(t2 - t1, 3)})
        if verbose:
            print(f'  fold {fs}..{fe}: train {len(train):>6} rows, test {len(test):>5} rows, '
                  f'fit {t1 - t0:5.1f}s, predict {t2 - t1:4.1f}s, mean p_hat {p.mean():.3f}', file=sys.stderr)
    if not outs:
        raise ValueError('no folds produced predictions')
    oos = pd.concat(outs, ignore_index=True)
    oos.attrs['folds'] = fold_log
    oos.attrs['features'] = features
    oos.attrs['scope'] = scope
    oos.attrs['start'] = start
    oos.attrs['step_days'] = step_days
    oos.attrs['locked'] = locked
    for k, v in df.attrs.items():
        oos.attrs.setdefault(k, v)
    return oos


# --------------------------------------------------------------------------------------------
# evaluation
# --------------------------------------------------------------------------------------------
def market_refit_walk_forward(oos: pd.DataFrame, rows: pd.DataFrame, refit_scope: str = 'live') -> np.ndarray:
    """Market-only logistic refit, logit(p_mkt) -> over, fitted per fold on rows with night < fold_start
    (priced, non-push, live unless refit_scope='all'). Returns P(over) aligned to oos (NaN where unpriced)."""
    out = np.full(len(oos), np.nan)
    train_pool = rows if refit_scope == 'all' else rows[rows['source'] == 'live']
    train_pool = train_pool[train_pool['priced'] & train_pool['over'].notna()]
    fs_col = oos['fold_start'].astype(str).to_numpy()
    for fs in np.unique(fs_col):
        tr = train_pool[train_pool['night'] < fs]
        if len(tr) < 50:
            continue
        fit = cluster_logit(tr['over'].to_numpy(), logit(tr['p_mkt'].to_numpy()), tr['cluster'].to_numpy())
        if fit['coef'][0] is None:
            continue
        a, b = fit['coef']
        m = (fs_col == fs) & oos['priced'].to_numpy()
        out[m] = expit(a + b * logit(oos.loc[m, 'p_mkt'].to_numpy()))
    return out


def pick_rule(p_hat, price_over, price_under, k: float):
    """side: +1 bet over, -1 bet under, 0 abstain. Bet over if p_hat - price_over >= k, under if
    (1 - p_hat) - price_under >= k (the larger edge wins if both qualify, which needs a negative-vig book)."""
    p = np.asarray(p_hat, float)
    eo = p - np.asarray(price_over, float)
    eu = (1 - p) - np.asarray(price_under, float)
    side = np.zeros(len(p), dtype=int)
    ok = np.isfinite(eo) & np.isfinite(eu) & np.isfinite(p)
    over = ok & (eo >= k) & (eo >= eu)
    under = ok & (eu >= k) & (eu > eo)
    side[over] = 1
    side[under] = -1
    return side


def bet_stats(block: pd.DataFrame, side: np.ndarray, n_nights: int) -> dict:
    """Metrics of a set of bets (side != 0) on `block`: hit rate (pushes excluded), ROI at stored odds with a
    cluster-robust SE, ROI at the best closing price when the best-price line equals the stored line, mean CLV
    (p_close_side - p_mkt_side) and share positive, distinct player-games, bets per night."""
    side = np.asarray(side)
    m = side != 0
    n = int(m.sum())
    res = {'n_bets': n, 'n_over': int((side == 1).sum()), 'n_under': int((side == -1).sum()),
           'bets_per_night': round(n / n_nights, 3) if n_nights else None,
           'share_nights_with_bet': None, 'n_player_games': 0, 'n_eff': None, 'icc': None,
           'hit_rate': None, 'n_decided': 0, 'n_push': 0, 'break_even': None,
           'roi': None, 'roi_se': None, 'roi_z': None, 'units': None,
           'roi_over': None, 'roi_under': None,
           'roi_best_close': None, 'n_best_close': 0,
           'clv_mean': None, 'clv_se': None, 'clv_share_pos': None, 'n_clv': 0}
    if n == 0:
        return res
    b = block[m]
    s = side[m]
    over = b['over'].to_numpy(float)
    push = b['push'].to_numpy(float) == 1
    won = np.where(s == 1, over == 1, over == 0) & ~push
    odds = np.where(s == 1, b['odds_over'].to_numpy(float), b['odds_under'].to_numpy(float))
    price = np.where(s == 1, b['price_over'].to_numpy(float), b['price_under'].to_numpy(float))
    profit = np.where(push, 0.0, np.where(won, american_profit(odds), -1.0))
    cl = b['cluster'].to_numpy()
    cs = cluster_se(profit, cl)
    decided = ~push
    res.update({
        'share_nights_with_bet': round(b['night'].nunique() / n_nights, 3) if n_nights else None,
        'n_player_games': int(b['cluster'].nunique()),
        'n_eff': _f(cs['n_eff']), 'icc': _f(cs['icc']),
        'hit_rate': _f(won[decided].mean()) if decided.any() else None,
        'n_decided': int(decided.sum()), 'n_push': int(push.sum()),
        'break_even': _f(np.nanmean(price)),
        'roi': _f(cs['mean']), 'roi_se': _f(cs['se']),
        'roi_z': _f(cs['mean'] / cs['se']) if cs['se'] else None,
        'units': _f(profit.sum()),
    })
    for lab, sd in (('roi_over', 1), ('roi_under', -1)):
        mm = s == sd
        res[lab] = _f(profit[mm].mean()) if mm.any() else None
    # best closing price, only when the best-price line equals the stored line
    bo_line = b['cl_best_over_line'].to_numpy(float) if 'cl_best_over_line' in b else np.full(n, np.nan)
    bu_line = b['cl_best_under_line'].to_numpy(float) if 'cl_best_under_line' in b else np.full(n, np.nan)
    bo = b['cl_best_over_odds'].to_numpy(float) if 'cl_best_over_odds' in b else np.full(n, np.nan)
    bu = b['cl_best_under_odds'].to_numpy(float) if 'cl_best_under_odds' in b else np.full(n, np.nan)
    line = b['line'].to_numpy(float)
    best_odds = np.where(s == 1, bo, bu)
    best_line = np.where(s == 1, bo_line, bu_line)
    mb = np.isfinite(best_odds) & np.isfinite(best_line) & (np.abs(best_line - line) < 0.01)
    if mb.any():
        pb = np.where(push[mb], 0.0, np.where(won[mb], american_profit(best_odds[mb]), -1.0))
        res['roi_best_close'] = _f(pb.mean())
        res['n_best_close'] = int(mb.sum())
    # CLV
    pc = b['p_close'].to_numpy(float)
    pm = b['p_mkt'].to_numpy(float)
    clv = np.where(s == 1, pc - pm, pm - pc)
    mc = np.isfinite(clv)
    if mc.any():
        cc = cluster_se(clv[mc], cl[mc])
        res.update({'clv_mean': _f(cc['mean']), 'clv_se': _f(cc['se']),
                    'clv_share_pos': _f((clv[mc] > 0).mean()), 'n_clv': int(mc.sum())})
    return res


def _rule_table(block: pd.DataFrame, p_hat: np.ndarray, k_list: Sequence[float], n_nights: int,
                lean: float | None = None) -> dict:
    out = {}
    po = block['price_over'].to_numpy(float)
    pu = block['price_under'].to_numpy(float)
    for k in k_list:
        side = pick_rule(p_hat, po, pu, k)
        if lean is not None:
            side = np.where(np.abs(p_hat - 0.5) >= lean, side, 0)
        out[f'k={k:g}'] = bet_stats(block, side, n_nights)
    return out


def _lean_table(block: pd.DataFrame, p: np.ndarray, k_list: Sequence[float], n_nights: int) -> dict:
    """Follow the favoured side when |p - 0.5| >= k (a lean rule, not an edge-vs-price rule)."""
    out = {}
    for k in k_list:
        side = np.where(p - 0.5 >= k, 1, np.where(0.5 - p >= k, -1, 0))
        side = np.where(block['priced'].to_numpy() & np.isfinite(p), side, 0)
        out[f'lean>={k:g}'] = bet_stats(block, side, n_nights)
    return out


def _block_metrics(block: pd.DataFrame, k_list: Sequence[float], lean: float, p_refit: np.ndarray,
                   with_candidate: bool = True) -> dict:
    y = block['over'].to_numpy(float)                 # NaN on pushes
    priced = block['priced'].to_numpy()
    pm = block['p_mkt'].to_numpy(float)
    n_nights = int(block['night'].nunique())
    const = np.full(len(block), 0.5)
    res = {
        'n_rows': int(len(block)), 'n_push': int(block['push'].sum()), 'n_priced': int(priced.sum()),
        'n_nights': n_nights, 'n_player_games': int(block['cluster'].nunique()),
        'nights': [str(block['night'].min()), str(block['night'].max())],
    }
    # effective n of the outcome itself (how clustered the rows are)
    cs = cluster_se(y, block['cluster'].to_numpy())
    res['outcome_cluster'] = {'over_rate': _f(cs['mean']), 'se': _f(cs['se']), 'icc': _f(cs['icc']),
                              'design_effect': _f(cs['design_effect']), 'n_eff': _f(cs['n_eff'])}
    ll = {'priced': {}, 'all_rows': {}}
    br = {'priced': {}, 'all_rows': {}}
    ll['priced']['p_mkt'] = _f(log_loss(y[priced], pm[priced]))
    ll['priced']['const_0.5'] = _f(log_loss(y[priced], const[priced]))
    ll['priced']['market_refit'] = _f(log_loss(y[priced], p_refit[priced]))
    br['priced']['p_mkt'] = _f(brier(y[priced], pm[priced]))
    br['priced']['const_0.5'] = _f(brier(y[priced], const[priced]))
    br['priced']['market_refit'] = _f(brier(y[priced], p_refit[priced]))
    ll['all_rows']['const_0.5'] = _f(log_loss(y, const))
    br['all_rows']['const_0.5'] = _f(brier(y, const))
    old = block['over_probability'].to_numpy(float) / 100.0 if 'over_probability' in block else np.full(len(block), np.nan)
    ll['priced']['old_edge_model'] = _f(log_loss(y[priced], old[priced]))
    br['priced']['old_edge_model'] = _f(brier(y[priced], old[priced]))
    if with_candidate:
        ph = block['p_hat'].to_numpy(float)
        ll['priced']['p_hat'] = _f(log_loss(y[priced], ph[priced]))
        ll['all_rows']['p_hat'] = _f(log_loss(y, ph))
        br['priced']['p_hat'] = _f(brier(y[priced], ph[priced]))
        br['all_rows']['p_hat'] = _f(brier(y, ph))
        ll['priced']['p_hat_minus_p_mkt'] = _f(ll['priced']['p_hat'] - ll['priced']['p_mkt']) if ll['priced']['p_hat'] is not None and ll['priced']['p_mkt'] is not None else None
        # per-row log-loss difference vs the raw price, with a cluster SE (paired comparison)
        yy, pp, mm = y[priced], ph[priced], pm[priced]
        ok = np.isfinite(yy)
        d = (-(yy * np.log(np.clip(pp, EPS, 1)) + (1 - yy) * np.log(np.clip(1 - pp, EPS, 1)))
             + (yy * np.log(np.clip(mm, EPS, 1)) + (1 - yy) * np.log(np.clip(1 - mm, EPS, 1))))
        dcs = cluster_se(d[ok], block['cluster'].to_numpy()[priced][ok])
        res['logloss_diff_vs_market'] = {'mean': _f(dcs['mean']), 'se': _f(dcs['se']),
                                         'z': _f(dcs['mean'] / dcs['se']) if dcs['se'] else None, 'n': dcs['n']}
        cal = cluster_logit(y, logit(ph), block['cluster'].to_numpy())
        res['calibration'] = {'intercept': cal['coef'][0], 'intercept_se': cal['se'][0],
                              'slope': cal['coef'][1], 'slope_se': cal['se'][1], 'slope_z': cal['z'][1],
                              'n': cal['n'], 'n_clusters': cal['n_clusters'], 'converged': cal['converged'],
                              'mean_p_hat': _f(np.nanmean(ph)), 'sd_p_hat': _f(np.nanstd(ph)),
                              'share_p_hat_over_0.5': _f(np.nanmean(ph > 0.5))}
        # p_hat vs market, incremental: over ~ logit(p_mkt) + logit(p_hat) on priced rows
        inc = cluster_logit(y[priced], np.column_stack([logit(pm[priced]), logit(ph[priced])]),
                            block['cluster'].to_numpy()[priced])
        res['incremental_to_market'] = {'coef_logit_p_mkt': inc['coef'][1], 'coef_logit_p_hat': inc['coef'][2],
                                        'se_logit_p_hat': inc['se'][2], 'z_logit_p_hat': inc['z'][2], 'n': inc['n']}
        res['picks'] = _rule_table(block, ph, k_list, n_nights)
        res[f'picks_lean{lean:g}'] = _rule_table(block, ph, k_list, n_nights, lean=lean)
    res['logloss'] = ll
    res['brier'] = br
    # baselines under the same rules
    base = {}
    base['raw_market'] = _rule_table(block, pm, k_list, n_nights)
    base[f'raw_market_lean{lean:g}'] = _rule_table(block, pm, k_list, n_nights, lean=lean)
    base['market_refit'] = _rule_table(block, p_refit, k_list, n_nights)
    base[f'market_refit_lean{lean:g}'] = _rule_table(block, p_refit, k_list, n_nights, lean=lean)
    base['market_lean'] = _lean_table(block, pm, MARKET_LEAN_K, n_nights)
    base['old_edge_model'] = _rule_table(block, old, k_list, n_nights)
    base[f'old_edge_model_lean{lean:g}'] = _rule_table(block, old, k_list, n_nights, lean=lean)
    under_all = np.where(priced, -1, 0)
    base['blanket_under'] = {'all_priced': bet_stats(block, under_all, n_nights)}
    over_all = np.where(priced, 1, 0)
    base['blanket_over'] = {'all_priced': bet_stats(block, over_all, n_nights)}
    res['baselines'] = base
    return res


def evaluate(oos_df: pd.DataFrame, k_list: Sequence[float] = DEFAULT_K, rows: pd.DataFrame | None = None,
             refit_scope: str = 'live', locked: bool = False, lean: float = LEAN_THRESHOLD,
             with_candidate: bool = True) -> dict:
    """Metrics for the dev block and, when locked=True and locked rows are present, the locked block.

    oos_df needs the load_rows() columns plus p_hat (unless with_candidate=False) and fold_start (assigned with
    assign_folds() when absent). `rows` is the full table used to fit the walk-forward market-only refit
    (loaded with load_rows(refit_scope) when None).
    """
    df = oos_df.copy()
    if 'fold_start' not in df.columns or df['fold_start'].isna().any():
        df['fold_start'] = assign_folds(df, DEFAULT_START, DEFAULT_STEP_DAYS)
        df = df[df['fold_start'].notna()]
    if not locked:
        df = df[~df['is_locked']]
    if rows is None:
        rows = load_rows(refit_scope)
    df = df.reset_index(drop=True)
    p_refit = market_refit_walk_forward(df, rows, refit_scope)
    df['p_refit'] = p_refit
    out = {'k_list': list(k_list), 'lean_threshold': lean, 'lock_date': LOCK_DATE, 'refit_scope': refit_scope}
    dev = df[~df['is_locked']]
    if len(dev):
        out['dev'] = _block_metrics(dev, k_list, lean, dev['p_refit'].to_numpy(float), with_candidate)
    if locked:
        lk = df[df['is_locked']]
        if len(lk):
            out['locked'] = _block_metrics(lk, k_list, lean, lk['p_refit'].to_numpy(float), with_candidate)
    return out


# --------------------------------------------------------------------------------------------
# reporting
# --------------------------------------------------------------------------------------------
def _fmt(v, kind='f'):
    if v is None:
        return '   -  '
    if kind == 'pct':
        return f'{100 * v:+6.1f}%'
    if kind == 'p':
        return f'{100 * v:5.1f}%'
    if kind == 'i':
        return f'{int(v):6d}'
    if kind == 'f3':
        return f'{v:6.3f}'
    if kind == 'f5':
        return f'{v:7.5f}'
    return f'{v:6.3f}'


def format_block(block: dict, title: str, with_candidate: bool = True) -> str:
    L = [f'== {title}: {block["n_rows"]} rows ({block["n_priced"]} priced, {block["n_push"]} pushes), '
         f'{block["n_nights"]} nights {block["nights"][0]}..{block["nights"][1]}, {block["n_player_games"]} player-games; '
         f'outcome ICC {_fmt(block["outcome_cluster"]["icc"])} n_eff {_fmt(block["outcome_cluster"]["n_eff"], "i")}']
    ll = block['logloss']['priced']
    br = block['brier']['priced']
    L.append('  log loss (priced rows): ' + '  '.join(f'{k} {_fmt(v, "f5")}' for k, v in ll.items() if k != 'p_hat_minus_p_mkt'))
    L.append('  brier    (priced rows): ' + '  '.join(f'{k} {_fmt(v, "f5")}' for k, v in br.items()))
    if with_candidate and 'calibration' in block:
        c = block['calibration']
        d = block.get('logloss_diff_vs_market', {})
        inc = block.get('incremental_to_market', {})
        L.append(f'  p_hat: calibration slope {_fmt(c["slope"])} (se {_fmt(c["slope_se"])}), intercept {_fmt(c["intercept"])}; '
                 f'mean {_fmt(c["mean_p_hat"])} sd {_fmt(c["sd_p_hat"])}; log-loss diff vs p_mkt {_fmt(d.get("mean"), "f5")} '
                 f'(se {_fmt(d.get("se"), "f5")}, z {_fmt(d.get("z"))}); incremental z of logit(p_hat) given logit(p_mkt): {_fmt(inc.get("z_logit_p_hat"))}')
    hdr = f'  {"rule":34s} {"bets":>6s} {"/night":>7s} {"nights%":>7s} {"pg":>5s} {"n_eff":>6s} {"hit":>6s} {"brk-ev":>6s} {"ROI":>7s} {"se":>6s} {"z":>5s} {"ROIbest":>7s} {"CLV":>7s} {"CLV+%":>6s} {"over":>5s}'
    L.append(hdr)

    def row(name, s):
        return (f'  {name:34s} {_fmt(s["n_bets"], "i")} {_fmt(s["bets_per_night"], "f3"):>7s} '
                f'{_fmt(s["share_nights_with_bet"], "p"):>7s} {_fmt(s["n_player_games"], "i")[-5:]:>5s} {_fmt(s["n_eff"], "i"):>6s} '
                f'{_fmt(s["hit_rate"], "p"):>6s} {_fmt(s["break_even"], "p"):>6s} {_fmt(s["roi"], "pct"):>7s} '
                f'{_fmt(s["roi_se"], "pct"):>6s} {_fmt(s["roi_z"], "f3")[-5:]:>5s} {_fmt(s["roi_best_close"], "pct"):>7s} '
                f'{_fmt(s["clv_mean"], "pct"):>7s} {_fmt(s["clv_share_pos"], "p"):>6s} {_fmt(s["n_over"], "i")[-5:]:>5s}')

    if with_candidate and 'picks' in block:
        for k, s in block['picks'].items():
            L.append(row(f'p_hat {k}', s))
        for key in block:
            if key.startswith('picks_lean'):
                for k, s in block[key].items():
                    L.append(row(f'p_hat {k} & |p-.5|>={key[10:]}', s))
    for bname, tab in block['baselines'].items():
        for k, s in tab.items():
            L.append(row(f'{bname} {k}', s))
    return '\n'.join(L)


def format_results(res: dict, with_candidate: bool = True) -> str:
    parts = []
    for blk in ('dev', 'locked'):
        if blk in res.get('metrics', res):
            parts.append(format_block(res.get('metrics', res)[blk], blk.upper(), with_candidate))
    return '\n'.join(parts)


def _provenance(rows: pd.DataFrame, candidate: ModuleType | None = None) -> dict:
    import sklearn
    prov = {
        'harness_version': HARNESS_VERSION,
        'harness_path': os.path.abspath(__file__),
        'harness_mtime': _dt.datetime.fromtimestamp(os.path.getmtime(__file__)).isoformat(timespec='seconds'),
        'dataset_path': rows.attrs.get('dataset_path'),
        'dataset_mtime': rows.attrs.get('dataset_mtime'),
        'dataset_bytes': rows.attrs.get('dataset_bytes'),
        'n_rows_loaded': int(len(rows)),
        'n_live_rows': int((rows['source'] == 'live').sum()),
        'run_at': _dt.datetime.now().isoformat(timespec='seconds'),
        'python': sys.version.split()[0], 'pandas': pd.__version__, 'numpy': np.__version__, 'sklearn': sklearn.__version__,
    }
    try:
        import xgboost
        prov['xgboost'] = xgboost.__version__
    except Exception:  # pragma: no cover
        prov['xgboost'] = None
    if candidate is not None:
        path = getattr(candidate, '__harness_path__', None) or candidate.__file__
        with open(path, 'rb') as f:
            prov['candidate_path'] = path
            prov['candidate_sha1'] = hashlib.sha1(f.read()).hexdigest()
            prov['candidate_mtime'] = _dt.datetime.fromtimestamp(os.path.getmtime(path)).isoformat(timespec='seconds')
    return prov


def _write_json(path: str, obj: dict):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w') as f:
        json.dump(obj, f, indent=1, default=_json_default)


def _json_default(o):
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.floating,)):
        return _f(o)
    if isinstance(o, (np.bool_,)):
        return bool(o)
    if isinstance(o, np.ndarray):
        return o.tolist()
    return str(o)


def _note_locked_run(what: str):
    os.makedirs(RESULTS_DIR, exist_ok=True)
    with open(os.path.join(RESULTS_DIR, 'LOCKED_RUNS.log'), 'a') as f:
        f.write(f'{_dt.datetime.now().isoformat(timespec="seconds")} {what}\n')
    print('*** LOCKED TEST BLOCK REPORTED (nights >= %s). Do not tune anything after this. ***' % LOCK_DATE, file=sys.stderr)


# --------------------------------------------------------------------------------------------
# CLI commands
# --------------------------------------------------------------------------------------------
def run_candidate(name: str, scope: str = 'live', locked: bool = False, start: str = DEFAULT_START,
                  step_days: int = DEFAULT_STEP_DAYS, k_list: Sequence[float] = DEFAULT_K, out_name: str | None = None,
                  verbose: bool = True) -> dict:
    t0 = time.time()
    cand = load_candidate(name)
    rows = load_rows(scope)
    if verbose:
        print(f'[{name}] dataset {rows.attrs["dataset_path"]} ({len(rows)} rows, scope={scope}); features {list(cand.FEATURES)}', file=sys.stderr)
    oos = walk_forward(rows, cand, start=start, step_days=step_days, scope=scope, locked=locked, verbose=verbose)
    t1 = time.time()
    metrics = evaluate(oos, k_list=k_list, rows=rows, refit_scope='live', locked=locked)
    t2 = time.time()
    out_name = out_name or os.path.splitext(os.path.basename(name))[0]
    res = {
        'candidate': out_name, 'features': oos.attrs['features'],
        'missing_features': [f for f in cand.FEATURES if f not in rows.columns],
        'scope': scope, 'start': start, 'step_days': step_days, 'locked_reported': bool(locked),
        'folds': oos.attrs['folds'],
        'timing': {'total_seconds': round(t2 - t0, 2), 'walk_forward_seconds': round(t1 - t0, 2),
                   'fit_seconds': round(sum(f['fit_seconds'] for f in oos.attrs['folds']), 2),
                   'predict_seconds': round(sum(f['predict_seconds'] for f in oos.attrs['folds']), 2),
                   'evaluate_seconds': round(t2 - t1, 2)},
        'provenance': _provenance(rows, cand),
        'metrics': metrics,
    }
    os.makedirs(RESULTS_DIR, exist_ok=True)
    _write_json(os.path.join(RESULTS_DIR, f'{out_name}.json'), res)
    preds = oos[[c for c in PRED_COLS if c in oos.columns]].copy()
    preds.to_pickle(os.path.join(RESULTS_DIR, f'{out_name}_preds.pkl'))
    if locked:
        _note_locked_run(f'run --candidate {name} --scope {scope} --start {start} --step {step_days}')
    if verbose:
        print(format_results(res))
        print(f'wrote {os.path.join(RESULTS_DIR, out_name + ".json")} and {out_name}_preds.pkl '
              f'({len(preds)} oos rows) in {t2 - t0:.1f}s', file=sys.stderr)
    return res


def run_baselines(locked: bool = False, start: str = DEFAULT_START, step_days: int = DEFAULT_STEP_DAYS,
                  k_list: Sequence[float] = DEFAULT_K, verbose: bool = True) -> dict:
    """Baselines only (raw market, market lean, market-only refit, old edge model, blanket under/over) on the
    same OOS rows a candidate would be scored on."""
    t0 = time.time()
    rows = load_rows('live')
    live = rows[rows['source'] == 'live'].copy()
    live['fold_start'] = assign_folds(live, start, step_days)
    oos = live[live['fold_start'].notna()].copy()
    if not locked:
        oos = oos[~oos['is_locked']]
    metrics = evaluate(oos, k_list=k_list, rows=rows, refit_scope='live', locked=locked, with_candidate=False)
    res = {'candidate': 'baselines', 'start': start, 'step_days': step_days, 'locked_reported': bool(locked),
           'timing': {'total_seconds': round(time.time() - t0, 2)}, 'provenance': _provenance(rows), 'metrics': metrics}
    _write_json(os.path.join(RESULTS_DIR, 'baselines.json'), res)
    if locked:
        _note_locked_run('baselines')
    if verbose:
        print(format_results(res, with_candidate=False))
        print(f'wrote {os.path.join(RESULTS_DIR, "baselines.json")}', file=sys.stderr)
    return res


def compare(names: Sequence[str], block: str = 'dev', k: float = 0.02) -> str:
    """Side-by-side table of saved results."""
    rows_out = []
    for name in names:
        path = os.path.join(RESULTS_DIR, f'{name}.json')
        if not os.path.exists(path):
            rows_out.append((name, None))
            continue
        with open(path) as f:
            rows_out.append((name, json.load(f)))
    kk = f'k={k:g}'
    lines = [f'block={block}, pick rule {kk}',
             f'{"candidate":28s} {"rows":>6s} {"LL p_hat":>9s} {"LL p_mkt":>9s} {"LL refit":>9s} {"dLL z":>6s} {"slope":>6s} '
             f'{"bets":>6s} {"/night":>7s} {"pg":>5s} {"hit":>6s} {"ROI":>7s} {"se":>6s} {"ROIbest":>7s} {"CLV":>7s} {"CLV+%":>6s} {"over":>5s}']
    for name, res in rows_out:
        if res is None or block not in res.get('metrics', {}):
            lines.append(f'{name:28s} (no results{"" if res is None else " for " + block})')
            continue
        b = res['metrics'][block]
        ll = b['logloss']['priced']
        cal = b.get('calibration', {})
        d = b.get('logloss_diff_vs_market', {})
        s = b.get('picks', {}).get(kk) or b['baselines'].get('market_refit', {}).get(kk)
        lines.append(f'{name:28s} {b["n_rows"]:6d} {_fmt(ll.get("p_hat"), "f5"):>9s} {_fmt(ll.get("p_mkt"), "f5"):>9s} '
                     f'{_fmt(ll.get("market_refit"), "f5"):>9s} {_fmt(d.get("z")):>6s} {_fmt(cal.get("slope")):>6s} '
                     f'{_fmt(s["n_bets"], "i")} {_fmt(s["bets_per_night"], "f3"):>7s} {_fmt(s["n_player_games"], "i")[-5:]:>5s} '
                     f'{_fmt(s["hit_rate"], "p"):>6s} {_fmt(s["roi"], "pct"):>7s} {_fmt(s["roi_se"], "pct"):>6s} '
                     f'{_fmt(s["roi_best_close"], "pct"):>7s} {_fmt(s["clv_mean"], "pct"):>7s} {_fmt(s["clv_share_pos"], "p"):>6s} '
                     f'{_fmt(s["n_over"], "i")[-5:]:>5s}')
    return '\n'.join(lines)


def main(argv: Sequence[str] | None = None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='cmd', required=True)
    r = sub.add_parser('run', help='walk-forward a candidate and write results/<name>.json + _preds.pkl')
    r.add_argument('--candidate', required=True, help='module name in candidates/ (or a path to a .py file)')
    r.add_argument('--scope', choices=['live', 'all'], default='live')
    r.add_argument('--locked', action='store_true', help='ALSO score and report the locked block (nights >= %s). Once, at the end.' % LOCK_DATE)
    r.add_argument('--start', default=DEFAULT_START)
    r.add_argument('--step', type=int, default=DEFAULT_STEP_DAYS)
    r.add_argument('--k', type=float, nargs='+', default=list(DEFAULT_K))
    r.add_argument('--name', default=None, help='results file name (default: candidate name)')
    b = sub.add_parser('baselines', help='write results/baselines.json')
    b.add_argument('--locked', action='store_true')
    b.add_argument('--start', default=DEFAULT_START)
    b.add_argument('--step', type=int, default=DEFAULT_STEP_DAYS)
    b.add_argument('--k', type=float, nargs='+', default=list(DEFAULT_K))
    c = sub.add_parser('compare', help='side-by-side table of saved results')
    c.add_argument('names', nargs='+')
    c.add_argument('--block', choices=['dev', 'locked'], default='dev')
    c.add_argument('--k', type=float, default=0.02)
    args = ap.parse_args(argv)
    if args.cmd == 'run':
        run_candidate(args.candidate, scope=args.scope, locked=args.locked, start=args.start, step_days=args.step,
                      k_list=tuple(args.k), out_name=args.name)
    elif args.cmd == 'baselines':
        run_baselines(locked=args.locked, start=args.start, step_days=args.step, k_list=tuple(args.k))
    elif args.cmd == 'compare':
        print(compare(args.names, block=args.block, k=args.k))


if __name__ == '__main__':
    main()
