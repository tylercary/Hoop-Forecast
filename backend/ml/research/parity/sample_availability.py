"""Sample live rows from dataset_plus.pkl with the research availability features and the
player's game log, for a parity check of services/availabilityService.js.

    python3 ml/research/parity/sample_availability.py --n 3000 --out /path/sample.json
"""
import argparse, json, random, re, unicodedata
import pandas as pd

SUFFIXES = {'jr', 'sr', 'ii', 'iii', 'iv', 'v'}
KEYS = ['days_since_last_played', 'last_game_minutes', 'games_last_7d', 'games_last_14d', 'team_games_last_7d',
        'team_games_last_14d', 'team_days_since_last_game', 'games_missed_7d', 'games_missed_14d',
        'games_missed_since_last_played', 'returner_flag', 'season_games_played', 'share_cur_season_10']


def normalize_name(name):
    s = unicodedata.normalize('NFD', str(name or '')).lower()
    s = ''.join(ch for ch in s if not unicodedata.combining(ch))
    s = re.sub(r'[^a-z0-9\s]', '', s)
    return ' '.join(t for t in s.split() if t and t not in SUFFIXES)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--data', default='data/research/dataset_plus.pkl')
    ap.add_argument('--logs', default='data/backfill_gamelogs.json')
    ap.add_argument('--n', type=int, default=3000)
    ap.add_argument('--seed', type=int, default=7)
    ap.add_argument('--out', required=True)
    a = ap.parse_args()
    df = pd.read_pickle(a.data)
    live = df[df.source == 'live'].copy()
    rng = random.Random(a.seed)
    idx = rng.sample(range(len(live)), min(a.n, len(live)))
    live = live.iloc[idx]
    raw = json.load(open(a.logs))['players']
    by_norm = {}
    for key, rec in raw.items():
        n = normalize_name(key)
        bucket = by_norm.setdefault(n, {})
        for g in rec.get('games') or []:
            eid = str(g.get('e') or f"{g['d']}|{g.get('o')}")
            bucket.setdefault(eid, g)
    out = []
    for _, r in live.iterrows():
        games = by_norm.get(normalize_name(r['player_name']))
        row = {
            'player_name': r['player_name'], 'night': str(r['night'])[:10],
            'team': None if pd.isna(r.get('team')) else r.get('team'),
            'team_resolved': None if pd.isna(r.get('team_resolved')) else r.get('team_resolved'),
            'games': [{'date': g['d'], 'minutes': g.get('min'), 'opponent': g.get('o')} for g in (games or {}).values()],
            'expected': {k: (None if pd.isna(r[k]) else float(r[k])) for k in KEYS},
        }
        out.append(row)
    json.dump(out, open(a.out, 'w'))
    print(f'wrote {len(out)} rows to {a.out}')


if __name__ == '__main__':
    main()
