"""Fit a market-anchored logistic model on research rows and export it as the JSON spec that
backend/ml/anchoredModel.js scores live (see that file for the term grammar).

    python3 ml/research/export_logistic.py --design avg10_anchored --train-end 2026-12-16 --out ml/models/anchored_model.json
    python3 ml/research/export_logistic.py --design avg10_anchored --train-end 2026-12-02 --check 4000   # parity sample

Designs are declared here as term lists so the Python fit and the JavaScript scorer share one definition;
the fit uses sklearn LogisticRegression (L2, C configurable, lbfgs) on the exact design matrix the terms describe.
"""
import argparse, json, math, os, random, sys
import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import harness  # noqa: E402

PROPS = ['points', 'rebounds', 'assists', 'threes', 'pra', 'pr', 'pa', 'ra']


def design_market_only():
    return [
        {'name': 'logit_p_mkt', 'source': 'logit', 'column': 'p_mkt'},
        {'name': 'p_mkt_missing', 'source': 'missing', 'column': 'p_mkt'},
    ]


def design_avg10_anchored():
    terms = design_market_only() + [
        {'name': 'gap_avg10', 'source': 'value', 'column': 'gap_avg10', 'clip': [-1.0, 2.0], 'fill': 0.0},
        {'name': 'gap_avg10_missing', 'source': 'missing', 'column': 'gap_avg10'},
    ]
    terms += [{'name': f'prop_{p}', 'source': 'onehot', 'column': 'prop_type', 'equals': p} for p in PROPS]
    return terms


DESIGNS = {'market_only': design_market_only, 'avg10_anchored': design_avg10_anchored}


def term_value(term, df):
    col = term.get('column')
    src = term['source']
    if src == 'missing':
        return (~pd.notna(df[col])).astype(float).to_numpy()
    if src == 'onehot':
        return (df[col].astype(str) == str(term['equals'])).astype(float).to_numpy()
    if src == 'logit':
        x = df[col].astype(float).to_numpy()
        fill = float(term.get('fill', 0.0))
        out = np.where(np.isfinite(x), harness.logit(np.where(np.isfinite(x), x, 0.5)), fill)
        return out
    if src == 'product':
        a, b = term['operands']
        return term_value(a, df) * term_value(b, df)
    if src == 'value':
        x = df[col].astype(float).to_numpy()
        present = np.isfinite(x)
        y = x.copy()
        if term.get('transform') == 'log1p':
            y = np.log1p(np.maximum(0, y))
        if 'clip' in term:
            y = np.clip(y, term['clip'][0], term['clip'][1])
        if 'center' in term:
            y = y - float(term['center'])
        if 'scale' in term and float(term['scale']) != 0:
            y = y / float(term['scale'])
        fill = float(term.get('fill', 0.0))
        return np.where(present, y, fill)
    raise ValueError(f'unknown source {src}')


def design_matrix(terms, df):
    return np.column_stack([term_value(t, df) for t in terms])


def fit(terms, df, C=1.0):
    y = df['over'].to_numpy(float)
    m = np.isfinite(y)
    X = design_matrix(terms, df)
    clf = LogisticRegression(C=C, solver='lbfgs', max_iter=2000)
    clf.fit(X[m], y[m])
    return clf, int(m.sum())


def export(terms, clf, meta):
    spec = {'type': 'logistic', 'version': meta['version'], 'intercept': float(clf.intercept_[0]),
            'terms': [dict(t, coef=float(c)) for t, c in zip(terms, clf.coef_[0])], 'fitted': meta}
    return spec


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--design', choices=sorted(DESIGNS), required=True)
    ap.add_argument('--scope', choices=['live', 'all'], default='live')
    ap.add_argument('--train-end', default='2026-12-16', help='last night included in the fit (inclusive)')
    ap.add_argument('--C', type=float, default=1.0)
    ap.add_argument('--version', default=None)
    ap.add_argument('--out', default=None)
    ap.add_argument('--check', type=int, default=0, help='also write a parity sample of N rows with Python predictions')
    ap.add_argument('--check-out', default=None)
    a = ap.parse_args()
    rows = harness.load_rows(a.scope)
    train = rows[(rows['night'] <= a.train_end) & rows['over'].notna()]
    terms = DESIGNS[a.design]()
    clf, n = fit(terms, train, a.C)
    version = a.version or f"{a.train_end}-{a.design}"
    meta = {'version': version, 'design': a.design, 'scope': a.scope, 'train_end': a.train_end, 'n_train': n, 'C': a.C,
            'nights': [str(train['night'].min()), str(train['night'].max())],
            'dataset': rows.attrs.get('dataset_path'), 'dataset_mtime': rows.attrs.get('dataset_mtime')}
    spec = export(terms, clf, meta)
    print(json.dumps({k: v for k, v in spec.items() if k != 'terms'}, indent=1))
    for t in spec['terms']:
        print(f"  {t['name']:<24} {t['coef']:+.5f}")
    if a.out:
        with open(a.out, 'w') as f:
            json.dump(spec, f, indent=1)
        print(f'wrote {a.out}')
    if a.check:
        live = rows[rows['source'] == 'live']
        rng = random.Random(3)
        idx = rng.sample(range(len(live)), min(a.check, len(live)))
        sample = live.iloc[idx]
        p = clf.predict_proba(design_matrix(terms, sample))[:, 1]
        cols = sorted({t['column'] for t in terms if t.get('column')} | {op['column'] for t in terms for op in t.get('operands', [])})
        recs = []
        for (_, r), pi in zip(sample.iterrows(), p):
            row = {}
            for c in cols:
                v = r[c]
                if hasattr(v, 'item'):
                    v = v.item()
                if isinstance(v, float) and math.isnan(v):
                    v = None
                row[c] = v
            recs.append({'row': row, 'p': float(pi)})
        out = a.check_out or os.path.join('/private/tmp/claude-501/s/358675841971/scratchpad', f'logistic_parity_{a.design}.json')
        json.dump({'spec': spec, 'rows': recs}, open(out, 'w'))
        print(f'wrote parity sample {out} ({len(recs)} rows)')


if __name__ == '__main__':
    main()
