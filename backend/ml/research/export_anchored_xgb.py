"""Train the market-anchored XGBoost pick model (candidates/anchored_xgb.py, the tournament winner) on every row
up to --train-end and export it for production:

    ml/models/anchored_xgb_model.json      the booster (xgboost JSON)
    ml/models/anchored_xgb_metadata.json   version, feature names, config, training window, gain importance

    python3 ml/research/export_anchored_xgb.py --train-end 2026-12-16 [--check 4000]

--check also writes a parity sample (production inputs per row + this model's probability) for
ml/research/parity/check_anchored_bridge.mjs, which rebuilds the rows in Node and scores them through
ml/predict_xgboost.py.
"""
import argparse, json, math, os, random, sys
import numpy as np, pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE); sys.path.insert(0, os.path.join(HERE, 'candidates'))
import harness  # noqa: E402
import anchored_xgb as cand  # noqa: E402

MODELS_DIR = os.path.join(HERE, '..', 'models')
MARKET_KEYS = ['line', 'bookmaker_key', 'over_odds', 'under_odds', 'over_prob_novig', 'n_books_priced',
               'line_min', 'line_max', 'line_spread', 'line_mean', 'n_books', 'pinnacle_line']


def clean(v):
    if v is None: return None
    if hasattr(v, 'item'): v = v.item()
    if isinstance(v, float) and math.isnan(v): return None
    return v


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--train-end', default=None, help='last night included (inclusive); default: every evaluated row')
    ap.add_argument('--version', default=None)
    ap.add_argument('--check', type=int, default=0)
    ap.add_argument('--check-out', default='/private/tmp/claude-501/s/358675841971/scratchpad/anchored_bridge_parity.json')
    a = ap.parse_args()
    rows = harness.load_rows('all')
    train = rows[rows['over'].notna()]
    if a.train_end:
        train = train[train['night'] <= a.train_end]
    train_end = str(train['night'].max())
    model = cand.fit(train)
    bst = model['bst']
    version = a.version or f'{train_end}-anchored-xgb-{cand.CONFIG["variant"]}'
    os.makedirs(MODELS_DIR, exist_ok=True)
    bst.save_model(os.path.join(MODELS_DIR, 'anchored_xgb_model.json'))
    meta = {
        'version': version, 'candidate': 'anchored_xgb', 'variant': cand.CONFIG['variant'],
        'feature_names': cand.FEATURE_NAMES, 'numeric': cand.NUMERIC, 'props': cand.PROPS, 'use_lm': cand.CONFIG['use_lm'],
        'config': {k: v for k, v in cand.CONFIG.items() if k != 'diag'}, 'rounds': model['rounds'],
        'train': {'n_rows': int(len(train)), 'n_live': int((train['source'] == 'live').sum()),
                  'nights': [str(train['night'].min()), train_end], 'live_nights': [str(train.loc[train.source == 'live', 'night'].min()), str(train.loc[train.source == 'live', 'night'].max())]},
        'inner_validation': {k: model['diag'].get(k) for k in ('best_iteration', 'best_val_logloss', 'val_logloss_margin_only', 'n_val_rows', 'n_val_nights')},
        'gain': model['diag']['gain'], 'dataset_mtime': rows.attrs.get('dataset_mtime'),
        'xgboost_version': __import__('xgboost').__version__,
    }
    with open(os.path.join(MODELS_DIR, 'anchored_xgb_metadata.json'), 'w') as f:
        json.dump(meta, f, indent=1)
    print(json.dumps({k: meta[k] for k in ('version', 'rounds', 'train', 'inner_validation')}, indent=1))
    print('top gain:', json.dumps(dict(list(meta['gain'].items())[:8])))
    if a.check:
        live = rows[rows['source'] == 'live']
        rng = random.Random(5)
        sample = live.iloc[rng.sample(range(len(live)), min(a.check, len(live)))]
        p = cand.predict(model, sample)
        fv_cols = [c for c in rows.columns if c.startswith('fv_')]
        ctx_cols = [c for c in rows.columns if c.startswith('ctx_')]
        avail_keys = ['days_since_last_played', 'last_game_minutes', 'games_last_7d', 'games_last_14d', 'team_games_last_7d',
                      'team_games_last_14d', 'team_days_since_last_game', 'games_missed_7d', 'games_missed_14d',
                      'games_missed_since_last_played', 'returner_flag', 'season_games_played', 'share_cur_season_10', 'team_resolved']
        out = []
        for (_, r), pi in zip(sample.iterrows(), p):
            market = {k: clean(r[f'mkt_{k}']) for k in MARKET_KEYS} if clean(r['mkt_present']) == 1 else None
            first = ({'betting_line': clean(r['first_betting_line']), 'over_probability': clean(r['first_over_probability']), 'at': clean(r['first_at'])}
                     if clean(r['first_present']) == 1 else None)
            out.append({'playerName': r['player_name'], 'prop': r['prop_type'], 'line': clean(r['line']), 'night': str(r['night'])[:10],
                        'team': clean(r['team']), 'modelValue': clean(r['model_value']), 'createdAt': clean(r['created_at']),
                        'commenceTime': clean(r['commence_time']), 'featureVector': {c[3:]: clean(r[c]) for c in fv_cols},
                        'market': market, 'edgeContext': {c[4:]: clean(r[c]) for c in ctx_cols}, 'first': first,
                        # availability is precomputed here (its own parity is proven by check_availability.mjs)
                        'availability': {k: clean(r[k]) for k in avail_keys},
                        'p': float(pi)})
        json.dump(out, open(a.check_out, 'w'))
        print(f'wrote parity sample {a.check_out} ({len(out)} rows)')


if __name__ == '__main__':
    main()
