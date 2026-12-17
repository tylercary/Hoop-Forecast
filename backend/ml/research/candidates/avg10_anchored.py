"""Reference candidate: market-anchored logistic with the one incremental signal the audit found.

    logit P(over) = a + b * logit(p_mkt) + c * gap_avg10 + prop one-hots        (sklearn LogisticRegression, L2, C=1)

gap_avg10 = (avg10 - line) / line where avg10 is the player's 10-game average of the prop (combo props sum their
parts: pra = pts+reb+ast, pr = pts+reb, pa = pts+ast, ra = reb+ast; threes uses fv_threes_avg_10). When the
dataset already carries a gap_avg10 column (dataset_plus.pkl) it is used; otherwise it is computed here from the
fv_*_avg_10 columns and the line. gap_avg10 is clipped to [-1, 2] to limit leverage from tiny lines (threes 0.5).
Rows without a two-way price get logit(p_mkt) = 0 plus a missing indicator.
"""
import numpy as np
from sklearn.linear_model import LogisticRegression

import harness

PARTS = {'points': ['pts'], 'rebounds': ['reb'], 'assists': ['ast'], 'threes': ['threes'],
         'pra': ['pts', 'reb', 'ast'], 'pr': ['pts', 'reb'], 'pa': ['pts', 'ast'], 'ra': ['reb', 'ast']}
PROPS = list(PARTS)
AVG10_COLS = [f'fv_{k}_avg_10' for k in ('pts', 'reb', 'ast', 'threes')]
GAP_CLIP = (-1.0, 2.0)

_COLUMNS = set(harness.dataset_columns())
HAS_GAP = 'gap_avg10' in _COLUMNS
FEATURES = ['p_mkt', 'gap_avg10', 'prop_type'] if HAS_GAP else ['p_mkt', 'prop_type'] + AVG10_COLS


def gap_avg10(df):
    """(avg10 - line)/line from the stored feature vector; NaN when a part is missing."""
    if 'gap_avg10' in df.columns:
        g = df['gap_avg10'].to_numpy(float)
    else:
        line = df['line'].to_numpy(float)
        avg = np.full(len(df), np.nan)
        prop = df['prop_type'].to_numpy()
        for p, parts in PARTS.items():
            m = prop == p
            if not m.any():
                continue
            s = np.zeros(m.sum())
            for k in parts:
                s = s + df.loc[m, f'fv_{k}_avg_10'].to_numpy(float)
            avg[m] = s
        with np.errstate(divide='ignore', invalid='ignore'):
            g = (avg - line) / line
    return np.clip(g, *GAP_CLIP)


def _design(df):
    pm = df['p_mkt'].to_numpy(float)
    missing = ~np.isfinite(pm)
    lm = np.where(missing, 0.0, harness.logit(np.where(missing, 0.5, pm)))
    g = gap_avg10(df)
    g_missing = ~np.isfinite(g)
    g = np.where(g_missing, 0.0, g)
    prop = df['prop_type'].to_numpy()
    onehots = np.column_stack([(prop == p).astype(float) for p in PROPS])
    return np.column_stack([lm, missing.astype(float), g, g_missing.astype(float), onehots])


def fit(train_df):
    y = train_df['over'].to_numpy(float)
    X = _design(train_df)
    m = np.isfinite(y)
    clf = LogisticRegression(C=1.0, solver='lbfgs', max_iter=1000)
    clf.fit(X[m], y[m])
    return {'clf': clf, 'n_train': int(m.sum()),
            'coef': dict(zip(['logit_p_mkt', 'p_mkt_missing', 'gap_avg10', 'gap_missing'] + PROPS, clf.coef_[0].round(4).tolist()))}


def predict(model, df):
    return model['clf'].predict_proba(_design(df))[:, 1]
