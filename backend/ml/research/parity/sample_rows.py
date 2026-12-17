"""Sample live rows from dataset_plus.pkl with their production inputs reconstructed, for a parity check of
backend/ml/anchoredRow.js (buildAnchoredRow) against the research columns.

    python3 ml/research/parity/sample_rows.py --n 3000 --out /path/sample.json
"""
import argparse, json, math, random, re, unicodedata
import pandas as pd

SUFFIXES = {'jr', 'sr', 'ii', 'iii', 'iv', 'v'}
MARKET_KEYS = ['line', 'bookmaker_key', 'over_odds', 'under_odds', 'over_prob_novig', 'n_books_priced',
               'line_min', 'line_max', 'line_spread', 'line_mean', 'n_books', 'pinnacle_line']
NUMERIC_EXPECTED = ['stat_avg_3', 'stat_avg_5', 'stat_avg_10', 'stat_avg_season', 'stat_std_10', 'cur_season_stat_avg',
                    'stat_per_min_10', 'proj_minutes_rate', 'gap_avg3', 'gap_avg5', 'gap_avg10', 'gap_season',
                    'gap_cur_season', 'gap_model', 'gap_minutes_rate', 'days_since_last_played', 'last_game_minutes',
                    'games_last_7d', 'games_last_14d', 'team_games_last_7d', 'team_games_last_14d',
                    'team_days_since_last_game', 'games_missed_7d', 'games_missed_14d', 'games_missed_since_last_played',
                    'returner_flag', 'season_games_played', 'share_cur_season_10', 'mkt_gap_mean', 'pinnacle_gap',
                    'has_pinnacle', 'is_dfs_book', 'first_line', 'first_gap', 'first_p', 'hours_first_to_tip', 'zero_heavy']
STRING_EXPECTED = ['team_resolved', 'line_bucket']


def normalize_name(name):
    s = unicodedata.normalize('NFD', str(name or '')).lower()
    s = ''.join(ch for ch in s if not unicodedata.combining(ch))
    s = re.sub(r'[^a-z0-9\s]', '', s)
    return ' '.join(t for t in s.split() if t and t not in SUFFIXES)


def clean(v):
    if v is None:
        return None
    if isinstance(v, float) and math.isnan(v):
        return None
    if hasattr(v, 'item'):
        v = v.item()
    if isinstance(v, float) and math.isnan(v):
        return None
    return v


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--data', default='data/research/dataset_plus.pkl')
    ap.add_argument('--logs', default='data/backfill_gamelogs.json')
    ap.add_argument('--n', type=int, default=3000)
    ap.add_argument('--seed', type=int, default=11)
    ap.add_argument('--out', required=True)
    a = ap.parse_args()
    df = pd.read_pickle(a.data)
    live = df[df.source == 'live']
    rng = random.Random(a.seed)
    live = live.iloc[rng.sample(range(len(live)), min(a.n, len(live)))]
    raw = json.load(open(a.logs))['players']
    by_norm = {}
    for key, rec in raw.items():
        bucket = by_norm.setdefault(normalize_name(key), {})
        for g in rec.get('games') or []:
            bucket.setdefault(str(g.get('e') or f"{g['d']}|{g.get('o')}"), g)
    fv_cols = [c for c in df.columns if c.startswith('fv_')]
    ctx_cols = [c for c in df.columns if c.startswith('ctx_')]
    out = []
    for _, r in live.iterrows():
        games = by_norm.get(normalize_name(r['player_name']), {})
        market = None
        if clean(r['mkt_present']) == 1:
            market = {k: clean(r[f'mkt_{k}']) for k in MARKET_KEYS}
        first = None
        if clean(r['first_present']) == 1:
            first = {'betting_line': clean(r['first_betting_line']), 'over_probability': clean(r['first_over_probability']),
                     'at': clean(r['first_at'])}
        out.append({
            'playerName': r['player_name'], 'prop': r['prop_type'], 'line': clean(r['line']), 'night': str(r['night'])[:10],
            'team': clean(r['team']), 'modelValue': clean(r['model_value']),
            'createdAt': clean(r['created_at']), 'commenceTime': clean(r['commence_time']),
            'featureVector': {c[3:]: clean(r[c]) for c in fv_cols},
            'market': market,
            'edgeContext': {c[4:]: clean(r[c]) for c in ctx_cols},
            'first': first,
            'games': [{'date': g['d'], 'minutes': g.get('min'), 'opponent': g.get('o')} for g in games.values()],
            'expected': {**{k: clean(r[k]) for k in NUMERIC_EXPECTED}, **{k: clean(r[k]) for k in STRING_EXPECTED}},
        })
    json.dump(out, open(a.out, 'w'))
    print(f'wrote {len(out)} rows to {a.out}')


if __name__ == '__main__':
    main()
