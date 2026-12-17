"""Candidate DISTRIBUTIONAL: projection + spread -> P_dist(over) through a distribution -> stacked with the market.

Pipeline (every weight fitted on the training fold only):

  1. projection mu_i   per prop, least squares of `actual` on a small set of pre-tip averages (variant PROJ):
       avgs         stat_avg_3, stat_avg_5, stat_avg_10, stat_avg_season
       minutes      proj_minutes_rate (= fv_min_avg_3 * stat_per_min_10) and fv_min_avg_5 * stat_per_min_10
       season_share share-weighted blend: s*cur_season_stat_avg, (1-s)*stat_avg_season, s   (s = share_cur_season_10)
       model        model_value (the per-prop regressor's projection)
       all          union of the above
       all_line     union of the above plus the line itself (a line-anchored projection; the gap features in disguise)
     NaN inputs are filled from a fallback column (cur_season -> stat_avg_season, model_value -> stat_avg_10) and a
     missing indicator is added. A tiny ridge keeps the solve stable.
  2. spread sigma_i   variant SPREAD:
       std10        sigma = f_p * stat_std_10 with f_p = sqrt(mean resid^2 / mean std10^2) per prop on train
       meanfn       sigma^2 = a_p*mu + b_p*mu^2 fitted per prop (non-negative least squares on squared residuals)
  3. distribution      variant DIST:
       normal       P_dist = 1 - Phi((floor(line)+0.5 - mu)/sigma)   (continuity at the half line; all lines are X.5)
       nb_counts    negative binomial for threes/assists/rebounds with a per-prop dispersion r_p fitted by MLE on
                    train given mu_i (P_dist = 1 - NB.cdf(floor(line))); normal for the other props
       nb_rowdisp   negative binomial for the three count props with a per-row dispersion from sigma_i
                    (r_i = mu^2/(sigma^2-mu), Poisson when sigma^2 <= mu); normal otherwise
  4. stack             variant STACK, logistic by Newton with cluster-robust SEs (harness.cluster_logit):
       pooled       logit P = a + b*logit(p_mkt) + c*logit(P_dist) + prop one-hots           (+ missing flags)
       pooled_min   as pooled without the prop one-hots (3 free parameters)
       perprop      as pooled but c differs per prop
       plus_gap10   pooled plus gap_avg10 (to test whether P_dist replaces or complements the reference signal)
       none         P = P_dist (no market); the harness's incremental test then measures P_dist | p_mkt out of sample

The variant is chosen with the environment variable DIST_VARIANT = "<proj>:<spread>:<dist>:<stack>"; the default
(below) is the variant selected on the dev block. logit(P_dist) is clipped to [-4, 4]. Rows without a two-way price
get logit(p_mkt) = 0 plus a missing indicator, as in the reference modules.
"""
import os
import sys

import numpy as np
from scipy import optimize, stats

import harness

PROPS = ['points', 'rebounds', 'assists', 'threes', 'pra', 'pr', 'pa', 'ra']
COUNT_PROPS = ('threes', 'assists', 'rebounds')
DEFAULT_VARIANT = 'all:std10:normal:pooled_min'
VARIANT = os.environ.get('DIST_VARIANT', DEFAULT_VARIANT)
PROJ, SPREAD, DIST, STACK = VARIANT.split(':')
LOGIT_CLIP = 4.0
MU_FLOOR = 0.05
SIGMA_FLOOR = 0.4
RIDGE = 1e-3

FEATURES = ['p_mkt', 'prop_type', 'stat_avg_3', 'stat_avg_5', 'stat_avg_10', 'stat_avg_season', 'stat_std_10',
            'cur_season_stat_avg', 'stat_per_min_10', 'proj_minutes_rate', 'fv_min_avg_3', 'fv_min_avg_5',
            'model_value', 'share_cur_season_10', 'gap_avg10']


# ------------------------------------------------------------------------------------------------
# projection
# ------------------------------------------------------------------------------------------------
def _col(df, name, fallback=None):
    x = df[name].to_numpy(float)
    miss = ~np.isfinite(x)
    if fallback is not None and miss.any():
        x = np.where(miss, df[fallback].to_numpy(float), x)
        x = np.where(np.isfinite(x), x, 0.0)
    return x, miss.astype(float)


def _proj_design(df):
    """Design matrix for the projection regression (no intercept; added in the fit)."""
    cols, names = [], []
    kinds = {'avgs': ['avgs'], 'minutes': ['minutes'], 'season_share': ['season_share'], 'model': ['model'],
             'all': ['avgs', 'minutes', 'season_share', 'model'],
             'all_line': ['avgs', 'minutes', 'season_share', 'model', 'line']}[PROJ]
    if 'avgs' in kinds:
        for c in ('stat_avg_3', 'stat_avg_5', 'stat_avg_10', 'stat_avg_season'):
            x, _ = _col(df, c, 'stat_avg_10')
            cols.append(x)
            names.append(c)
    if 'minutes' in kinds:
        rate, _ = _col(df, 'stat_per_min_10', None)
        rate = np.where(np.isfinite(rate), rate, 0.0)
        pm3, _ = _col(df, 'proj_minutes_rate', 'stat_avg_10')
        cols.append(pm3)
        names.append('proj_minutes_rate')
        m5 = df['fv_min_avg_5'].to_numpy(float)
        cols.append(np.where(np.isfinite(m5), m5, 0.0) * rate)
        names.append('min5_x_rate')
    if 'season_share' in kinds:
        s = df['share_cur_season_10'].to_numpy(float)
        s = np.where(np.isfinite(s), s, 0.0)
        cur, miss = _col(df, 'cur_season_stat_avg', 'stat_avg_season')
        s = np.where(miss > 0, 0.0, s)
        seas, _ = _col(df, 'stat_avg_season', 'stat_avg_10')
        cols += [s * cur, (1 - s) * seas, s]
        names += ['share_x_cur', 'oneminus_share_x_season', 'share']
    if 'model' in kinds:
        mv, miss = _col(df, 'model_value', 'stat_avg_10')
        cols += [mv, miss]
        names += ['model_value', 'model_missing']
    if 'line' in kinds:
        cols.append(df['line'].to_numpy(float))
        names.append('line')
    X = np.column_stack(cols)
    X = np.where(np.isfinite(X), X, 0.0)
    return X, names


def _fit_projection(df, y):
    prop = df['prop_type'].to_numpy()
    X, names = _proj_design(df)
    out = {'names': ['intercept'] + names}
    for p in PROPS:
        m = (prop == p) & np.isfinite(y)
        if m.sum() < 30:
            out[p] = None
            continue
        Xp = np.column_stack([np.ones(m.sum()), X[m]])
        A = Xp.T @ Xp + RIDGE * np.eye(Xp.shape[1])
        A[0, 0] -= RIDGE
        beta = np.linalg.solve(A, Xp.T @ y[m])
        out[p] = beta
    return out


def _project(model, df):
    prop = df['prop_type'].to_numpy()
    X, _ = _proj_design(df)
    mu = df['stat_avg_10'].to_numpy(float).copy()        # fallback when a prop has no fit
    for p in PROPS:
        m = prop == p
        beta = model.get(p)
        if beta is None or not m.any():
            continue
        mu[m] = np.column_stack([np.ones(m.sum()), X[m]]) @ beta
    mu = np.where(np.isfinite(mu), mu, df['stat_avg_10'].to_numpy(float))
    return np.maximum(mu, MU_FLOOR)


# ------------------------------------------------------------------------------------------------
# spread
# ------------------------------------------------------------------------------------------------
def _fit_spread(df, y, mu):
    prop = df['prop_type'].to_numpy()
    std10 = df['stat_std_10'].to_numpy(float)
    out = {}
    for p in PROPS:
        m = (prop == p) & np.isfinite(y) & np.isfinite(std10)
        if m.sum() < 30:
            out[p] = None
            continue
        r2 = (y[m] - mu[m]) ** 2
        if SPREAD == 'std10':
            s2 = std10[m] ** 2
            out[p] = float(np.sqrt(r2.mean() / max(s2.mean(), 1e-9)))
        elif SPREAD == 'meanfn':
            Z = np.column_stack([mu[m], mu[m] ** 2])
            coef, _ = optimize.nnls(Z, r2)
            out[p] = coef
        else:
            raise ValueError(SPREAD)
    return out


def _spread(model, df, mu):
    prop = df['prop_type'].to_numpy()
    std10 = df['stat_std_10'].to_numpy(float)
    std10 = np.where(np.isfinite(std10), std10, np.nan)
    sigma = np.full(len(df), np.nan)
    for p in PROPS:
        m = prop == p
        par = model.get(p)
        if par is None or not m.any():
            continue
        if SPREAD == 'std10':
            sigma[m] = par * std10[m]
        else:
            sigma[m] = np.sqrt(par[0] * mu[m] + par[1] * mu[m] ** 2)
    # fallback: 1.15 * std10, then sqrt(mu)
    sigma = np.where(np.isfinite(sigma), sigma, 1.15 * std10)
    sigma = np.where(np.isfinite(sigma), sigma, np.sqrt(np.maximum(mu, 1.0)))
    return np.maximum(sigma, SIGMA_FLOOR)


# ------------------------------------------------------------------------------------------------
# distribution
# ------------------------------------------------------------------------------------------------
def _nb_loglik_size(log_r, y, mu):
    r = np.exp(log_r)
    p = r / (r + mu)
    return -np.sum(stats.nbinom.logpmf(y, r, p))


def _fit_dispersion(df, y, mu):
    """Per-prop NB size r_p by MLE given the projection mu_i (count props only)."""
    prop = df['prop_type'].to_numpy()
    out = {}
    for p in COUNT_PROPS:
        m = (prop == p) & np.isfinite(y)
        if m.sum() < 30:
            out[p] = None
            continue
        yy = np.round(y[m]).astype(int)
        res = optimize.minimize_scalar(_nb_loglik_size, bounds=(np.log(0.2), np.log(500.0)), args=(yy, mu[m]),
                                       method='bounded')
        out[p] = float(np.exp(res.x))
    return out


def _p_over(model, df, mu, sigma):
    line = df['line'].to_numpy(float)
    thr = np.floor(line) + 0.5
    p = 1.0 - stats.norm.cdf((thr - mu) / sigma)
    if DIST in ('nb_counts', 'nb_rowdisp'):
        prop = df['prop_type'].to_numpy()
        k = np.floor(line).astype(int)
        for pr in COUNT_PROPS:
            m = prop == pr
            if not m.any():
                continue
            if DIST == 'nb_counts':
                r = model['dispersion'].get(pr)
                if r is None:
                    continue
                r = np.full(m.sum(), r)
            else:
                var = sigma[m] ** 2
                with np.errstate(divide='ignore', invalid='ignore'):
                    r = np.where(var > mu[m] * 1.001, mu[m] ** 2 / (var - mu[m]), np.inf)
                r = np.clip(r, 0.2, 1e6)
            q = r / (r + mu[m])
            pm = 1.0 - stats.nbinom.cdf(k[m], r, q)
            pois = 1.0 - stats.poisson.cdf(k[m], mu[m])
            p[m] = np.where(np.isfinite(r) & (r < 1e5), pm, pois)
    return np.clip(p, 1e-4, 1 - 1e-4)


# ------------------------------------------------------------------------------------------------
# stack
# ------------------------------------------------------------------------------------------------
def _stack_design(df, p_dist):
    pm = df['p_mkt'].to_numpy(float)
    missing = ~np.isfinite(pm)
    lm = np.where(missing, 0.0, harness.logit(np.where(missing, 0.5, pm)))
    ld = np.clip(harness.logit(p_dist), -LOGIT_CLIP, LOGIT_CLIP)
    prop = df['prop_type'].to_numpy()
    onehots = [(prop == p).astype(float) for p in PROPS[1:]]      # points is the reference level
    names = ['logit_p_mkt', 'p_mkt_missing']
    cols = [lm, missing.astype(float)]
    if STACK in ('pooled', 'pooled_min', 'plus_gap10'):
        cols.append(ld)
        names.append('logit_p_dist')
    elif STACK == 'perprop':
        for p in PROPS:
            cols.append(ld * (prop == p))
            names.append(f'logit_p_dist[{p}]')
    if STACK == 'plus_gap10':
        g = df['gap_avg10'].to_numpy(float)
        gm = ~np.isfinite(g)
        cols += [np.clip(np.where(gm, 0.0, g), -1, 2), gm.astype(float)]
        names += ['gap_avg10', 'gap_missing']
    if STACK != 'pooled_min':
        cols += onehots
        names += [f'prop[{p}]' for p in PROPS[1:]]
    return np.column_stack(cols), names


def fit(train_df):
    y_actual = train_df['actual'].to_numpy(float)
    y_over = train_df['over'].to_numpy(float)
    proj = _fit_projection(train_df, y_actual)
    mu = _project(proj, train_df)
    spread = _fit_spread(train_df, y_actual, mu)
    sigma = _spread(spread, train_df, mu)
    model = {'variant': VARIANT, 'projection': proj, 'spread': spread, 'dispersion': {}}
    if DIST == 'nb_counts':
        model['dispersion'] = _fit_dispersion(train_df, y_actual, mu)
    p_dist = _p_over(model, train_df, mu, sigma)
    # in-sample diagnostics of the projection
    line = train_df['line'].to_numpy(float)
    ok = np.isfinite(y_actual)
    model['train_mae'] = {'proj': float(np.mean(np.abs(mu[ok] - y_actual[ok]))),
                          'line': float(np.mean(np.abs(line[ok] - y_actual[ok])))}
    if STACK == 'none':
        model['stack'] = None
    else:
        X, names = _stack_design(train_df, p_dist)
        m = np.isfinite(y_over)
        res = harness.cluster_logit(y_over[m], X[m], train_df['cluster'].to_numpy()[m])
        if res['coef'][0] is None:
            raise RuntimeError('distributional: stack logistic fit failed')
        model['stack'] = {'coef': np.array(res['coef'], float), 'names': ['intercept'] + names,
                          'se': res['se'], 'z': res['z'], 'n': res['n']}
        z = dict(zip(model['stack']['names'], [None if v is None else round(v, 2) for v in res['z']]))
        co = dict(zip(model['stack']['names'], [round(v, 3) for v in res['coef']]))
        print(f'    [distributional {VARIANT}] n_train {res["n"]} MAE proj {model["train_mae"]["proj"]:.3f} '
              f'line {model["train_mae"]["line"]:.3f}; stack coef {co}; z {z}', file=sys.stderr)
    return model


def predict(model, df):
    mu = _project(model['projection'], df)
    sigma = _spread(model['spread'], df, mu)
    p_dist = _p_over(model, df, mu, sigma)
    if model['stack'] is None:
        return p_dist
    X, _ = _stack_design(df, p_dist)
    X = np.column_stack([np.ones(len(df)), X])
    return harness.expit(X @ model['stack']['coef'])


def components(model, df):
    """mu, sigma, P_dist for analysis scripts."""
    mu = _project(model['projection'], df)
    sigma = _spread(model['spread'], df, mu)
    return mu, sigma, _p_over(model, df, mu, sigma)
