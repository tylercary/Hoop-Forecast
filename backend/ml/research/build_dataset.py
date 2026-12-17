#!/usr/bin/env python3
"""
Flatten the graded prediction export (with feature vectors) into one research
table, so every backtest and candidate model reads the same rows.

    python3 backend/ml/research/build_dataset.py [--in FILE] [--out-dir DIR]

Input : backend/data/predictions_export_fv.json  (node backend/scripts/pullPredictions.mjs --features --with-archive)
Output: backend/data/research/dataset.pkl        (pandas DataFrame, pickle)
        backend/data/research/dataset.csv.gz
        backend/data/research/columns.json       (column groups)

One row per stored prediction. Columns are grouped by prefix:
  (none)   identity, outcome, the model's own output
  mkt_     pick-time market summary (marketFeatureService.summarizeBooks)
  cl_      closing snapshot (closingLineService), cl_present = 1 when stored
  first_   the first prediction shown, when the record was revised on a line move
  ctx_     edge_context (opponent / risk context at prediction time)
  stats_   the summary stats block
  fv_      the stored feature vector (union of keys across rows; NaN when absent)

Outcome columns: actual, line, push (actual == line), over (actual > line, NaN on push),
resid (actual - line). Rows are NOT filtered here except that actual must be present.
The file is streamed object by object so the 400MB export does not need to be
held as Python objects all at once.
"""
import argparse
import gzip
import json
import os
import sys

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
BACKEND = os.path.abspath(os.path.join(HERE, '..', '..'))
DEFAULT_IN = os.path.join(BACKEND, 'data', 'predictions_export_fv.json')
DEFAULT_OUT = os.path.join(BACKEND, 'data', 'research')

MARKET_KEYS = ['line', 'bookmaker_key', 'over_odds', 'under_odds', 'over_prob_novig', 'n_books_priced',
               'line_min', 'line_max', 'line_spread', 'line_mean', 'n_books', 'pinnacle_line']
CLOSING_KEYS = MARKET_KEYS + ['captured_at', 'minutes_to_tip']
FIRST_KEYS = ['predicted_value', 'betting_line', 'over_probability', 'recommendation', 'at']
STATS_KEYS = ['overall_avg', 'recent_3_avg', 'recent_5_avg', 'volatility', 'std_dev']


def num(v):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return np.nan
    return f


def iter_predictions(path):
    """Yield each object of the top-level "predictions" array without json.load on the whole file."""
    with open(path, 'r') as f:
        text = f.read()
    start = text.index('"predictions"')
    start = text.index('[', start) + 1
    dec = json.JSONDecoder()
    i = start
    n = len(text)
    while True:
        while i < n and text[i] in ' \n\r\t,':
            i += 1
        if i >= n or text[i] == ']':
            break
        obj, end = dec.raw_decode(text, i)
        i = end
        yield obj
    del text


def flatten(p, source):
    row = {
        'id': p.get('id'),
        'source': source,
        'player_name': p.get('player_name'),
        'prop_type': p.get('prop_type'),
        'created_at': p.get('created_at'),
        'updated_at': p.get('updated_at'),
        'evaluated_at': p.get('evaluated_at'),
        'model_version': p.get('model_version') or 'unversioned',
        'model_variant': p.get('model_variant'),
        'revisions': num(p.get('revisions')) if p.get('revisions') is not None else 0.0,
        'line': num(p.get('betting_line')),
        'actual': num(p.get('actual_value')),
        'predicted_value': num(p.get('predicted_value')),
        'model_value': num(p.get('model_value')),
        'pre_anchor_value': num(p.get('pre_anchor_value')),
        'edge_residual': num(p.get('edge_residual')),
        'over_probability': num(p.get('over_probability')),
        'recommendation': p.get('recommendation'),
        'confidence': p.get('confidence'),
        'sigma': num(p.get('sigma')),
        'opponent': p.get('opponent'),
        'game_history_hash': p.get('game_history_hash'),
        'has_feature_vector': bool(p.get('feature_vector')),
    }
    ng = p.get('next_game') or {}
    row['game_date'] = ng.get('date')
    row['team'] = ng.get('team')
    row['ng_opponent'] = ng.get('opponent')
    row['is_home'] = num(ng.get('is_home')) if ng.get('is_home') is not None else np.nan
    row['commence_time'] = ng.get('commence_time')

    c = p.get('caution') or {}
    row['caution_leans_only'] = 1.0 if c.get('leans_only') else 0.0
    row['caution_reasons'] = '|'.join(c.get('reasons') or []) if c else ''
    row['caution_season_games'] = num(c.get('season_games'))
    row['caution_raw_over_probability'] = num(c.get('raw_over_probability'))

    m = p.get('market') or {}
    row['mkt_present'] = 1.0 if m else 0.0
    for k in MARKET_KEYS:
        v = m.get(k)
        row[f'mkt_{k}'] = v if k == 'bookmaker_key' else num(v)

    cl = p.get('closing') or {}
    row['cl_present'] = 1.0 if cl else 0.0
    for k in CLOSING_KEYS:
        v = cl.get(k)
        row[f'cl_{k}'] = v if k in ('bookmaker_key', 'captured_at') else num(v)
    bo = cl.get('best_over') or {}
    bu = cl.get('best_under') or {}
    row['cl_best_over_odds'] = num(bo.get('odds'))
    row['cl_best_over_book'] = bo.get('bookmaker')
    row['cl_best_over_line'] = num(bo.get('line'))
    row['cl_best_under_odds'] = num(bu.get('odds'))
    row['cl_best_under_book'] = bu.get('bookmaker')
    row['cl_best_under_line'] = num(bu.get('line'))
    lines = cl.get('lines') or []
    row['cl_n_lines'] = float(len(lines))
    # no-vig over probability at the stored line, from the closing ladder, when the market moved off it
    at_line = next((l for l in lines if abs(num(l.get('line')) - row['line']) < 0.01), None) if lines else None
    row['cl_over_prob_at_line'] = num(at_line.get('over_prob_novig')) if at_line else np.nan

    fp = p.get('first_prediction') or {}
    row['first_present'] = 1.0 if fp else 0.0
    for k in FIRST_KEYS:
        v = fp.get(k)
        row[f'first_{k}'] = v if k in ('recommendation', 'at') else num(v)

    ctx = p.get('edge_context') or {}
    for k, v in ctx.items():
        if k in ('opponent', 'game_date'):
            row[f'ctx_{k}'] = v
        elif isinstance(v, (int, float, bool)) or v is None:
            row[f'ctx_{k}'] = num(v)
        else:
            row[f'ctx_{k}'] = json.dumps(v)

    st = p.get('stats') or {}
    for k in STATS_KEYS:
        row[f'stats_{k}'] = num(st.get(k))

    fv = p.get('feature_vector') or {}
    for k, v in fv.items():
        row[f'fv_{k}'] = num(v)
    return row


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--in', dest='inp', nargs='+', default=[DEFAULT_IN],
                    help='export file(s). With more than one, archive rows (created before 2026-10-01) are read only from '
                         'the later files, so a joined archive (joinHistoricalOdds.mjs) replaces the plain one.')
    ap.add_argument('--out-dir', default=DEFAULT_OUT)
    args = ap.parse_args()
    os.makedirs(args.out_dir, exist_ok=True)

    rows = []
    n_in = 0
    # the export concatenates live then archive; the archive is last season's older pipeline
    for idx, path in enumerate(args.inp):
        for p in iter_predictions(path):
            n_in += 1
            if p.get('actual_value') is None:
                continue
            created = (p.get('created_at') or '')
            source = 'live' if created >= '2026-10-01' else 'archive'
            if source == 'archive' and idx == 0 and len(args.inp) > 1:
                continue
            rows.append(flatten(p, source))
            if n_in % 10000 == 0:
                print(f'  {n_in} read, {len(rows)} kept', file=sys.stderr)
    df = pd.DataFrame(rows)
    del rows

    # The archive stores a few display dates ("Mar 28, 2026"); normalise every game_date to YYYY-MM-DD
    iso = df['game_date'].astype('string').str.match(r'^\d{4}-\d{2}-\d{2}')
    parsed = pd.to_datetime(df.loc[~iso.fillna(False), 'game_date'], errors='coerce', format='mixed')
    df.loc[~iso.fillna(False), 'game_date'] = parsed.dt.strftime('%Y-%m-%d')
    df['game_date'] = df['game_date'].astype('string').str.slice(0, 10)

    df['push'] = (df['actual'] == df['line']).astype(float)
    df['over'] = np.where(df['push'] == 1, np.nan, (df['actual'] > df['line']).astype(float))
    df['resid'] = df['actual'] - df['line']
    df['night'] = df['game_date'].fillna(df['created_at'].str[:10])
    df['is_pick'] = df['recommendation'].isin(['OVER', 'UNDER']).astype(float)
    df['pick_side'] = np.where(df['recommendation'] == 'OVER', 1.0, np.where(df['recommendation'] == 'UNDER', 0.0, np.nan))
    df['pick_hit'] = np.where(df['is_pick'] == 1, (df['over'] == df['pick_side']).astype(float), np.nan)
    df.loc[df['push'] == 1, 'pick_hit'] = np.nan
    df = df.sort_values(['night', 'created_at', 'player_name', 'prop_type']).reset_index(drop=True)

    groups = {
        'identity': ['id', 'source', 'player_name', 'prop_type', 'created_at', 'updated_at', 'evaluated_at', 'game_date', 'night',
                     'team', 'opponent', 'ng_opponent', 'is_home', 'commence_time', 'model_version', 'model_variant', 'revisions',
                     'game_history_hash', 'has_feature_vector'],
        'outcome': ['line', 'actual', 'push', 'over', 'resid'],
        'model_output': ['predicted_value', 'model_value', 'pre_anchor_value', 'edge_residual', 'over_probability', 'recommendation',
                         'confidence', 'sigma', 'is_pick', 'pick_side', 'pick_hit', 'caution_leans_only', 'caution_reasons',
                         'caution_season_games', 'caution_raw_over_probability'],
        'market': [c for c in df.columns if c.startswith('mkt_')],
        'closing': [c for c in df.columns if c.startswith('cl_')],
        'first_prediction': [c for c in df.columns if c.startswith('first_')],
        'context': [c for c in df.columns if c.startswith('ctx_')],
        'stats': [c for c in df.columns if c.startswith('stats_')],
        'feature_vector': sorted(c for c in df.columns if c.startswith('fv_')),
    }
    with open(os.path.join(args.out_dir, 'columns.json'), 'w') as f:
        json.dump(groups, f, indent=1)
    df.to_pickle(os.path.join(args.out_dir, 'dataset.pkl'))
    with gzip.open(os.path.join(args.out_dir, 'dataset.csv.gz'), 'wt') as f:
        df.to_csv(f, index=False)

    print(f'read {n_in} predictions, kept {len(df)} graded rows, {df.shape[1]} columns')
    print(df.groupby('source').agg(rows=('id', 'size'), first=('night', 'min'), last=('night', 'max'),
                                   with_fv=('has_feature_vector', 'mean'), with_market=('mkt_present', 'mean'),
                                   with_closing=('cl_present', 'mean')).to_string())
    print('feature-vector columns:', len(groups['feature_vector']))
    print('wrote', os.path.join(args.out_dir, 'dataset.pkl'))


if __name__ == '__main__':
    main()
