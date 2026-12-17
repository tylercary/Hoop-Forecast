"""Reference candidate: market-only logistic refit, P(over) = expit(a + b * logit(p_mkt)).

Rows without a two-way price (DFS books) get logit(p_mkt) = 0 plus a missing indicator, so they are predicted
at roughly the base rate. Should land at the harness's internal market-only refit baseline exactly on the
priced rows; it exists to validate the harness and to anchor the comparison table.
"""
import numpy as np

import harness

FEATURES = ['p_mkt']


def _design(df):
    pm = df['p_mkt'].to_numpy(float)
    missing = ~np.isfinite(pm)
    lm = np.where(missing, 0.0, harness.logit(np.where(missing, 0.5, pm)))
    return np.column_stack([lm, missing.astype(float)])


def fit(train_df):
    y = train_df['over'].to_numpy(float)
    X = _design(train_df)
    m = np.isfinite(y)
    res = harness.cluster_logit(y[m], X[m], train_df['cluster'].to_numpy()[m])
    if res['coef'][0] is None:
        raise RuntimeError('market_only: logistic fit failed')
    return {'coef': np.array(res['coef'], float), 'n_train': int(m.sum())}


def predict(model, df):
    X = np.column_stack([np.ones(len(df)), _design(df)])
    return harness.expit(X @ model['coef'])
