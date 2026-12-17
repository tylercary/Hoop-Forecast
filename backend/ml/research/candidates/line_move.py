"""Candidate LINE_MOVE: market-anchored logistic that adds what the FIRST look (the first, later-revised prediction)
tells us about the stored line.

    logit P(over) = a + b*logit(p_mkt) + c*first_gap + d*(first_p - 0.5) [+ e*gap_avg10] [+ f*unrealised_move] [+ g*first_p_c*first_gap]
                    + prop one-hots                                               (sklearn LogisticRegression, L2, C=1)

first_gap  = (first_line - line)/line, how the stored book's line moved between the first look and the stored
             prediction (negative = the line rose). Clipped to [-0.5, 0.5]; 0 plus a missing flag on the 35% of rows
             without a first look (unrevised rows, and all archive rows).
first_p    = the old model's probability at the first look, centred at 0.5; 0 when missing.
gap_avg10  = (10-game average - line)/line, clipped to [-1, 2] (the reference candidate's signal).
unrealised_move (variant v3): a ridge regression fitted on the training fold's first-look rows predicts the relative
             move first_line -> stored line from first-look information only (first_p, log first_line, the 10-game
             and season averages relative to the first line, days since last played, returner flag, hours to tip,
             prop, first-line bucket); the feature is predicted move minus the realised move, i.e. the part of the
             expected correction the stored line has NOT yet made. 0 (plus the missing flag) without a first look.
Variants are selected with the environment variable LINE_MOVE_VARIANT (v1 first-look only, v2 + gap_avg10,
v3 + unrealised move, v4 + first_p_c*first_gap interaction); the default is the variant chosen on dev.
Rows without a two-way price get logit(p_mkt) = 0 plus a missing indicator, as in the reference candidates.
No cl_* or outcome column is read. Pre-tip only.
"""
import os
import numpy as np
from sklearn.linear_model import LogisticRegression, Ridge

import harness

VARIANT = os.environ.get('LINE_MOVE_VARIANT', 'v2')
PROPS = ['points', 'rebounds', 'assists', 'threes', 'pra', 'pr', 'pa', 'ra']
BUCKET_EDGES = [0, 2.5, 5.5, 9.5, 14.5, 19.5, 24.5, 29.5, np.inf]
FIRST_GAP_CLIP = (-0.5, 0.5)
GAP_CLIP = (-1.0, 2.0)

FEATURES = ['p_mkt', 'first_gap', 'first_p', 'first_line', 'gap_avg10', 'stat_avg_10', 'stat_avg_season', 'prop_type',
            'days_since_last_played', 'returner_flag', 'hours_first_to_tip']


def _fill(v, clip=None):
    v = np.asarray(v, float)
    if clip is not None:
        v = np.clip(v, *clip)
    miss = ~np.isfinite(v)
    return np.where(miss, 0.0, v), miss


# ---- the move model (variant v3): first-look information -> relative move first_line -> stored line ---------------
def _move_design(df):
    fl = df['first_line'].to_numpy(float)
    with np.errstate(divide='ignore', invalid='ignore'):
        g10 = np.clip((df['stat_avg_10'].to_numpy(float) - fl) / fl, *GAP_CLIP)
        gse = np.clip((df['stat_avg_season'].to_numpy(float) - fl) / fl, *GAP_CLIP)
    cols = []
    for v, clip in ((df['first_p'].to_numpy(float) - 0.5, None), (np.log(fl), None), (g10, None), (gse, None),
                    (np.log1p(df['days_since_last_played'].to_numpy(float)), None),
                    (df['returner_flag'].to_numpy(float), None), (df['hours_first_to_tip'].to_numpy(float) / 24.0, None)):
        x, miss = _fill(v, clip)
        cols += [x, miss.astype(float)]
    prop = df['prop_type'].to_numpy()
    cols += [(prop == p).astype(float) for p in PROPS]
    b = np.digitize(fl, BUCKET_EDGES[1:-1])
    cols += [(b == i).astype(float) for i in range(len(BUCKET_EDGES) - 1)]
    return np.column_stack(cols)


def _fit_move(train_df):
    fl = train_df['first_line'].to_numpy(float)
    line = train_df['line'].to_numpy(float)
    m = np.isfinite(fl) & (fl > 0)
    if m.sum() < 200:
        return None
    y = (line[m] - fl[m]) / fl[m]
    X = _move_design(train_df[m])
    mu, sd = X.mean(0), X.std(0) + 1e-9
    rg = Ridge(alpha=1.0).fit((X - mu) / sd, y)
    return {'ridge': rg, 'mu': mu, 'sd': sd}


def _unrealised_move(move_model, df):
    fl = df['first_line'].to_numpy(float)
    line = df['line'].to_numpy(float)
    out = np.zeros(len(df))
    m = np.isfinite(fl) & (fl > 0)
    if move_model is None or not m.any():
        return out
    X = (_move_design(df[m]) - move_model['mu']) / move_model['sd']
    pred = move_model['ridge'].predict(X)
    realised = (line[m] - fl[m]) / fl[m]
    out[m] = np.clip(pred - realised, -0.5, 0.5)
    return out


# ---- the main design ----------------------------------------------------------------------------------------------
def _design(df, variant, move_model=None):
    pm = df['p_mkt'].to_numpy(float)
    missing = ~np.isfinite(pm)
    lm = np.where(missing, 0.0, harness.logit(np.where(missing, 0.5, pm)))
    fg, fg_miss = _fill(df['first_gap'].to_numpy(float), FIRST_GAP_CLIP)
    fp, _ = _fill(df['first_p'].to_numpy(float) - 0.5)
    cols = [lm, missing.astype(float), fg, fg_miss.astype(float), fp]
    names = ['logit_p_mkt', 'p_mkt_missing', 'first_gap', 'first_missing', 'first_p_c']
    if variant in ('v2', 'v3', 'v4'):
        g, g_miss = _fill(df['gap_avg10'].to_numpy(float), GAP_CLIP)
        cols += [g, g_miss.astype(float)]
        names += ['gap_avg10', 'gap_missing']
    if variant == 'v3':
        cols.append(_unrealised_move(move_model, df))
        names.append('unrealised_move')
    if variant == 'v4':
        cols.append(fp * fg)
        names.append('first_p_c_x_first_gap')
    prop = df['prop_type'].to_numpy()
    cols += [(prop == p).astype(float) for p in PROPS]
    names += PROPS
    return np.column_stack(cols), names


def fit(train_df):
    y = train_df['over'].to_numpy(float)
    move_model = _fit_move(train_df) if VARIANT == 'v3' else None
    X, names = _design(train_df, VARIANT, move_model)
    m = np.isfinite(y)
    clf = LogisticRegression(C=1.0, solver='lbfgs', max_iter=2000)
    clf.fit(X[m], y[m])
    return {'clf': clf, 'variant': VARIANT, 'move_model': move_model, 'n_train': int(m.sum()),
            'coef': dict(zip(names, clf.coef_[0].round(4).tolist()))}


def predict(model, df):
    X, _ = _design(df, model['variant'], model['move_model'])
    return model['clf'].predict_proba(X)[:, 1]
