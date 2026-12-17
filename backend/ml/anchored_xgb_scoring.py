"""Score the market-anchored XGBoost pick model (ml/models/anchored_xgb_model.json) for rows built by
ml/anchoredRow.js. Mirrors candidates/anchored_xgb.py::_design exactly: the DMatrix base margin is logit(p_mkt)
(0 when unpriced), the features are [logit_p_mkt?, is_unpriced, line, <numeric...>, prop one-hots] in the
metadata's order, NaN for unknown values. Called from predict_xgboost.py (same process as the per-prop
regressors) so one spawn scores everything.
"""
import json
import math
import os

import numpy as np
import xgboost as xgb

EPS = 1e-6
_cache = None


def load(models_dir):
    global _cache
    if _cache is not None:
        return _cache or None
    mp = os.path.join(models_dir, 'anchored_xgb_model.json')
    mt = os.path.join(models_dir, 'anchored_xgb_metadata.json')
    if not (os.path.exists(mp) and os.path.exists(mt)):
        _cache = False
        return None
    bst = xgb.Booster()
    bst.load_model(mp)
    with open(mt) as f:
        meta = json.load(f)
    _cache = (bst, meta)
    return _cache


def _num(v):
    if v is None or isinstance(v, bool):
        return float(v) if isinstance(v, bool) else np.nan
    try:
        x = float(v)
    except (TypeError, ValueError):
        return np.nan
    return x if math.isfinite(x) else np.nan


def _logit(p):
    p = min(1 - EPS, max(EPS, p))
    return math.log(p / (1 - p))


def design(rows, meta, model_values=None):
    """Feature matrix and base margin for anchoredRow.js rows. model_values: {prop_type: per-prop projection}
    used to fill gap_model = (model_value - line)/line when the row left it null (the projection comes from the
    same process)."""
    numeric = meta['numeric']
    props = meta['props']
    use_lm = meta.get('use_lm', True)
    X = np.full((len(rows), len(meta['feature_names'])), np.nan)
    margin = np.zeros(len(rows))
    for i, row in enumerate(rows):
        pm = _num(row.get('p_mkt'))
        unpriced = not math.isfinite(pm)
        lm = 0.0 if unpriced else _logit(pm)
        margin[i] = lm
        cols = []
        if use_lm:
            cols.append(lm)
        cols.append(1.0 if unpriced else 0.0)
        line = _num(row.get('line'))
        cols.append(line)
        for c in numeric:
            v = _num(row.get(c))
            if c == 'gap_model' and not math.isfinite(v) and model_values:
                mv = _num(model_values.get(row.get('prop_type')))
                if math.isfinite(mv) and math.isfinite(line) and abs(line) > 1e-9:
                    v = (mv - line) / line
            cols.append(v)
        prop = row.get('prop_type')
        for p in props:
            cols.append(1.0 if prop == p else 0.0)
        X[i, :] = cols
    return X, margin


def predict(rows, models_dir, model_values=None):
    """P(over) per row (None where the row is unusable), the model version, and an error string or None."""
    loaded = load(models_dir)
    if not loaded:
        return [None] * len(rows), None, 'anchored model not trained'
    bst, meta = loaded
    X, margin = design(rows, meta, model_values)
    d = xgb.DMatrix(X, missing=np.nan, feature_names=meta['feature_names'], nthread=2)
    d.set_base_margin(margin)
    p = bst.predict(d)
    out = []
    for i, row in enumerate(rows):
        line = _num(row.get('line'))
        if not math.isfinite(line) or line <= 0 or row.get('prop_type') not in meta['props']:
            out.append(None)
            continue
        out.append(float(min(1 - EPS, max(EPS, p[i]))))
    return out, meta.get('version'), None
