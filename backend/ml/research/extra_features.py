#!/usr/bin/env python3
"""
Extra (pre-tip) features for the HoopForecast research dataset.

    python3 backend/ml/research/extra_features.py [--in dataset.pkl] [--out dataset_plus.pkl]
                                                  [--gamelogs backfill_gamelogs.json]
                                                  [--teamstats team_game_stats.json]
                                                  [--no-report]

    from extra_features import build_plus          # df_plus, diagnostics = build_plus(df, gamelogs, teamstats)

Input : backend/data/research/dataset.pkl            (build_dataset.py)
        backend/data/backfill_gamelogs.json           (ESPN game logs, DNPs absent, dates are UTC days)
        backend/data/team_game_stats.json             (team box-score rows, every game, three seasons)
Output: backend/data/research/dataset_plus.pkl       (same rows and order as dataset.pkl, every original
                                                      column kept, the columns below appended)
        backend/ml/research/results/extra_features_coverage.json
        backend/ml/research/reports/extra-features.md

Every new column uses pre-tip information only: fv_* / mkt_* / first_* / model_value from the stored row,
and game-log / team windows that end STRICTLY before `night` (asserted). No cl_*, actual, over, push,
resid, pick_hit, evaluated_at or updated_at is read for any column.

New columns (NaN when unknown)
-------------------------------
Stat (the prop's own stat; combos sum their parts: pra=pts+reb+ast, pr=pts+reb, pa=pts+ast, ra=reb+ast):
  stat_avg_3, stat_avg_5, stat_avg_10   sum of fv_{part}_avg_k            (last 3/5/10 played games, any season)
  stat_avg_season                       sum of fv_{part}_avg_season       (last 50 played games, spans seasons)
  stat_std_10                           fv_{part}_std_10; combos: sqrt(sum of squared part stds) (independence approx.)
  cur_season_stat_avg                   sum of fv_cur_season_{part}_avg   (this season's games only)
  stat_per_min_10                       stat_avg_10 / fv_min_avg_10       (= fv_pts_per_min_10 for points)
  proj_minutes_rate                     fv_min_avg_3 * stat_per_min_10    (10-game rate applied to the last-3 minutes;
                                        fv_min_avg_10 * rate would reproduce stat_avg_10 exactly, hence min_avg_3)
  gap_avg3, gap_avg5, gap_avg10, gap_season, gap_cur_season, gap_model, gap_minutes_rate
                                        (that value - line) / line; gap_model uses model_value (live rows only)
Availability (from backfill_gamelogs.json + team_game_stats.json, windows end strictly before night):
  days_since_last_played                uncapped days from the player's last game with min > 0 before night
  last_game_minutes                     minutes in that game
  games_last_7d, games_last_14d         player games with min > 0 in [night-7, night) / [night-14, night)
  team_resolved                         row `team`, else the team of the player's last logged game (event id + opponent)
  team_games_last_7d, team_games_last_14d   team games in the same windows
  team_days_since_last_game             days from the team's last game before night
  games_missed_7d, games_missed_14d     max(0, team games - player games) in the window
  games_missed_since_last_played        team games strictly between the player's last played game and night
  returner_flag                         (days_since_last_played >= 8) or (games_missed_14d >= 2)
  season_games_played                   player's logged games in the night's season before night (season = Jul-Jun)
  share_cur_season_10                   share of the last 10 logged games before night that fall in the night's season
Market (pick-time snapshot, pre-tip):
  mkt_gap_mean                          (line - mkt_line_mean) / line        (stored book vs consensus)
  pinnacle_gap, has_pinnacle            (mkt_pinnacle_line - line) / line; 1 when a Pinnacle line was stored
  is_dfs_book                           1 when mkt_bookmaker_key in {prizepicks, underdog, pick6} or no two-way odds
  first_line, first_gap, first_p        first_betting_line; (first_line - line) / line; first_over_probability / 100
  hours_first_to_tip                    hours from the first prediction (first_at, else created_at) to commence_time
  hours_first_to_stored                 NOT COMPUTED (all NaN): it needs updated_at, which is on the forbidden list
Line:
  zero_heavy                            1 when prop in (threes, assists, rebounds) and line <= 2.5
  line_bucket                           '<=2.5','3-5.5','6-9.5','10-14.5','15-19.5','20-24.5','25-29.5','30+'
"""
import argparse
import json
import os
import re
import sys
import unicodedata
from collections import defaultdict

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
BACKEND = os.path.abspath(os.path.join(HERE, '..', '..'))
DEFAULT_IN = os.path.join(BACKEND, 'data', 'research', 'dataset.pkl')
DEFAULT_OUT = os.path.join(BACKEND, 'data', 'research', 'dataset_plus.pkl')
DEFAULT_GAMELOGS = os.path.join(BACKEND, 'data', 'backfill_gamelogs.json')
DEFAULT_TEAMSTATS = os.path.join(BACKEND, 'data', 'team_game_stats.json')
RESULTS_DIR = os.path.join(HERE, 'results')
REPORTS_DIR = os.path.join(HERE, 'reports')
DEV_LAST_NIGHT = '2026-12-02'   # nights > this are the locked test block; no outcome is read there

SUFFIXES = {'jr', 'sr', 'ii', 'iii', 'iv', 'v'}
PARTS = {'points': ['pts'], 'rebounds': ['reb'], 'assists': ['ast'], 'threes': ['threes'],
         'pra': ['pts', 'reb', 'ast'], 'pr': ['pts', 'reb'], 'pa': ['pts', 'ast'], 'ra': ['reb', 'ast']}
DFS_BOOKS = {'prizepicks', 'underdog', 'pick6'}
LINE_BINS = [0, 2.5, 5.5, 9.5, 14.5, 19.5, 24.5, 29.5, np.inf]
LINE_LABELS = ['<=2.5', '3-5.5', '6-9.5', '10-14.5', '15-19.5', '20-24.5', '25-29.5', '30+']

STAT_COLS = ['stat_avg_3', 'stat_avg_5', 'stat_avg_10', 'stat_avg_season', 'stat_std_10', 'cur_season_stat_avg',
             'stat_per_min_10', 'proj_minutes_rate',
             'gap_avg3', 'gap_avg5', 'gap_avg10', 'gap_season', 'gap_cur_season', 'gap_model', 'gap_minutes_rate']
AVAIL_COLS = ['days_since_last_played', 'last_game_minutes', 'games_last_7d', 'games_last_14d', 'team_resolved',
              'team_games_last_7d', 'team_games_last_14d', 'team_days_since_last_game', 'games_missed_7d',
              'games_missed_14d', 'games_missed_since_last_played', 'returner_flag', 'season_games_played',
              'share_cur_season_10']
MARKET_COLS = ['mkt_gap_mean', 'pinnacle_gap', 'has_pinnacle', 'is_dfs_book', 'first_line', 'first_gap', 'first_p',
               'hours_first_to_tip', 'hours_first_to_stored']
LINE_COLS = ['zero_heavy', 'line_bucket']
NEW_COLS = STAT_COLS + AVAIL_COLS + MARKET_COLS + LINE_COLS
STRING_COLS = {'team_resolved', 'line_bucket'}


# ----------------------------------------------------------------------------------------------------------------
# helpers
# ----------------------------------------------------------------------------------------------------------------
def normalize_name(name):
    """Mirror scripts/joinHistoricalOdds.mjs normalizeName: lowercase, strip accents and punctuation, drop
    Jr/Sr/II/III/IV/V. "Kevin Porter Jr." / "Luka Dončić" / "De'Aaron Fox" -> "kevin porter" / "luka doncic" / "deaaron fox"."""
    s = unicodedata.normalize('NFD', str(name or '')).lower()
    s = ''.join(ch for ch in s if not unicodedata.combining(ch))
    s = re.sub(r'[^a-z0-9\s]', '', s)
    return ' '.join(t for t in s.split() if t and t not in SUFFIXES)


def day_numbers(dates):
    """'YYYY-MM-DD' strings -> int64 days since the epoch (NaT -> very large sentinel kept out of the data)."""
    return pd.to_datetime(pd.Series(dates), errors='coerce').values.astype('datetime64[D]').astype(np.int64)


def season_start_days(night_days):
    """The July 1 that opens the season a night belongs to (Jul-Jun seasons), as epoch days."""
    nd = pd.to_datetime(night_days.astype('datetime64[D]'))
    start_year = np.where(nd.month >= 7, nd.year, nd.year - 1)
    starts = pd.to_datetime(pd.DataFrame({'year': start_year, 'month': 7, 'day': 1}))
    return starts.values.astype('datetime64[D]').astype(np.int64)


def load_gamelogs(path):
    """-> ({norm_name: {dates, mins, pts, reb, ast, fg3m, e, o}}, merge_log). Duplicate spellings of one player are
    merged on the normalised name, games deduped by ESPN event id, sorted by date."""
    raw = json.load(open(path))['players']
    buckets = defaultdict(dict)   # norm -> {event_id: game}
    spellings = defaultdict(set)
    for key, rec in raw.items():
        norm = normalize_name(key)
        spellings[norm].add(key)
        for g in rec.get('games') or []:
            eid = str(g.get('e') or f"{g['d']}|{g.get('o')}")
            if eid not in buckets[norm]:
                buckets[norm][eid] = g
    logs = {}
    for norm, games in buckets.items():
        gs = sorted(games.values(), key=lambda g: (g['d'], str(g.get('e'))))
        logs[norm] = {
            'dates': day_numbers([g['d'] for g in gs]),
            'mins': np.array([float(g.get('min') or 0) for g in gs]),
            'pts': np.array([float(g.get('pts') or 0) for g in gs]),
            'reb': np.array([float(g.get('reb') or 0) for g in gs]),
            'ast': np.array([float(g.get('ast') or 0) for g in gs]),
            'fg3m': np.array([float(g.get('fg3m') or 0) for g in gs]),
            'e': [str(g.get('e')) for g in gs],
            'o': [g.get('o') for g in gs],
        }
    merge_log = {n: sorted(s) for n, s in spellings.items() if len(s) > 1}
    return logs, merge_log


def load_teamstats(path):
    """-> (event_team: {(event_id, opponent): team}, date_team: {(day, opponent): team}, team_dates: {team: int64 days})."""
    raw = json.load(open(path))['seasons']
    event_team, date_team = {}, {}
    team_games = defaultdict(set)
    for season, block in raw.items():
        for g in block.get('games') or []:
            t, o, e, d = g.get('t'), g.get('o'), str(g.get('e')), g.get('d')
            event_team[(e, o)] = t
            date_team[(d, o)] = t
            team_games[t].add((d, e))
    team_dates = {t: day_numbers(sorted(d for d, _ in v)) for t, v in team_games.items()}
    return event_team, date_team, team_dates


def cluster_mean(y, groups):
    """Mean of a 0/1 series with a cluster-robust SE; returns (mean, se, n, n_clusters, n_eff)."""
    y = np.asarray(y, dtype=float)
    n = len(y)
    if n == 0:
        return np.nan, np.nan, 0, 0, np.nan
    m = y.mean()
    codes = pd.factorize(pd.Series(groups))[0]
    s = np.bincount(codes, weights=y - m)
    var = float((s ** 2).sum()) / n ** 2
    se = np.sqrt(var)
    n_eff = m * (1 - m) / var if var > 0 else np.nan
    return m, se, n, int(codes.max()) + 1, n_eff


def logit_cluster(X, y, groups, max_iter=60):
    """Logistic regression by IRLS with a cluster-robust (sandwich) covariance. Returns (beta, se)."""
    X = np.asarray(X, dtype=float)
    y = np.asarray(y, dtype=float)
    n, k = X.shape
    beta = np.zeros(k)
    H = None
    for _ in range(max_iter):
        eta = X @ beta
        p = 1 / (1 + np.exp(-eta))
        w = p * (1 - p)
        H = X.T @ (X * w[:, None]) + 1e-9 * np.eye(k)
        g = X.T @ (y - p)
        step = np.linalg.solve(H, g)
        beta = beta + step
        if np.max(np.abs(step)) < 1e-9:
            break
    p = 1 / (1 + np.exp(-(X @ beta)))
    bread = np.linalg.inv(H)
    codes = pd.factorize(pd.Series(groups))[0]
    U = X * (y - p)[:, None]
    S = np.zeros((codes.max() + 1, k))
    np.add.at(S, codes, U)
    V = bread @ (S.T @ S) @ bread
    return beta, np.sqrt(np.diag(V))


def md_table(df, floatfmt='{:.3f}'):
    cols = list(df.columns)
    out = ['| ' + ' | '.join(str(c) for c in cols) + ' |', '|' + '---|' * len(cols)]
    for _, r in df.iterrows():
        cells = []
        for c in cols:
            v = r[c]
            if isinstance(v, (float, np.floating)):
                cells.append('' if np.isnan(v) else (f'{int(v)}' if float(v).is_integer() and abs(v) >= 100 else floatfmt.format(v)))
            else:
                cells.append(str(v))
        out.append('| ' + ' | '.join(cells) + ' |')
    return '\n'.join(out)


# ----------------------------------------------------------------------------------------------------------------
# feature blocks
# ----------------------------------------------------------------------------------------------------------------
def _sum_parts(df, template, how='sum'):
    out = pd.Series(np.nan, index=df.index, dtype=float)
    for prop, parts in PARTS.items():
        m = (df['prop_type'] == prop).to_numpy()
        if not m.any():
            continue
        cols = [template.format(p=p) for p in parts]
        cols = [c for c in cols if c in df.columns]
        if len(cols) != len(parts):
            continue
        block = df.loc[m, cols].astype(float)
        if how == 'sum':
            vals = block.sum(axis=1, min_count=len(cols))
        else:   # root-sum-square for standard deviations
            vals = np.sqrt((block ** 2).sum(axis=1, min_count=len(cols)))
        out.loc[m] = vals.to_numpy()
    return out


def add_stat_features(df):
    line = df['line'].astype(float)
    safe_line = line.where(line.abs() > 1e-9)
    df['stat_avg_3'] = _sum_parts(df, 'fv_{p}_avg_3')
    df['stat_avg_5'] = _sum_parts(df, 'fv_{p}_avg_5')
    df['stat_avg_10'] = _sum_parts(df, 'fv_{p}_avg_10')
    df['stat_avg_season'] = _sum_parts(df, 'fv_{p}_avg_season')
    df['stat_std_10'] = _sum_parts(df, 'fv_{p}_std_10', how='rss')
    df['cur_season_stat_avg'] = _sum_parts(df, 'fv_cur_season_{p}_avg')
    min10 = df['fv_min_avg_10'].astype(float).where(df['fv_min_avg_10'] > 0)
    df['stat_per_min_10'] = df['stat_avg_10'] / min10
    df['proj_minutes_rate'] = df['fv_min_avg_3'].astype(float) * df['stat_per_min_10']
    df['gap_avg3'] = (df['stat_avg_3'] - line) / safe_line
    df['gap_avg5'] = (df['stat_avg_5'] - line) / safe_line
    df['gap_avg10'] = (df['stat_avg_10'] - line) / safe_line
    df['gap_season'] = (df['stat_avg_season'] - line) / safe_line
    df['gap_cur_season'] = (df['cur_season_stat_avg'] - line) / safe_line
    df['gap_model'] = (df['model_value'].astype(float) - line) / safe_line
    df['gap_minutes_rate'] = (df['proj_minutes_rate'] - line) / safe_line
    # consistency check: the stored combo averages are sums of the parts
    checks = {}
    for prop in ('pra', 'pr', 'pa', 'ra'):
        m = df['prop_type'] == prop
        col = f'fv_{prop}_avg_10'
        if col in df.columns and m.any():
            d = (df.loc[m, col].astype(float) - df.loc[m, 'stat_avg_10']).abs()
            checks[prop] = {'rows': int(m.sum()), 'max_abs_diff_vs_fv_combo_avg_10': float(np.nanmax(d.to_numpy())) if d.notna().any() else None}
    return checks


def add_market_features(df):
    line = df['line'].astype(float)
    safe_line = line.where(line.abs() > 1e-9)
    df['mkt_gap_mean'] = (line - df['mkt_line_mean'].astype(float)) / safe_line
    df['pinnacle_gap'] = (df['mkt_pinnacle_line'].astype(float) - line) / safe_line
    df['has_pinnacle'] = df['mkt_pinnacle_line'].notna().astype(float)
    key = df['mkt_bookmaker_key'].astype('object').where(df['mkt_bookmaker_key'].notna(), None)
    key_l = key.map(lambda k: str(k).lower() if k is not None else None)
    two_way = df['mkt_over_odds'].notna() & df['mkt_under_odds'].notna()
    is_dfs = key_l.isin(DFS_BOOKS) | ~two_way
    known = (df['mkt_present'] == 1) | key_l.notna() | two_way
    df['is_dfs_book'] = np.where(known, is_dfs.astype(float), np.nan)
    df['first_line'] = df['first_betting_line'].astype(float)
    df['first_gap'] = (df['first_line'] - line) / safe_line
    df['first_p'] = df['first_over_probability'].astype(float) / 100.0
    ct = pd.to_datetime(df['commence_time'], errors='coerce', utc=True, format='mixed')
    fa = pd.to_datetime(df['first_at'], errors='coerce', utc=True, format='mixed')
    ca = pd.to_datetime(df['created_at'], errors='coerce', utc=True, format='mixed')
    first_time = fa.where(fa.notna(), ca)
    df['hours_first_to_tip'] = (ct - first_time).dt.total_seconds() / 3600.0
    df['hours_first_to_stored'] = np.nan   # would need updated_at (forbidden); see docstring
    df['zero_heavy'] = (df['prop_type'].isin(['threes', 'assists', 'rebounds']) & (line <= 2.5)).astype(float)
    lb = pd.cut(line, bins=LINE_BINS, labels=LINE_LABELS, right=True, include_lowest=True)
    df['line_bucket'] = lb.astype('object').where(lb.notna(), None)


def add_availability_features(df, logs, event_team, date_team, team_dates):
    n = len(df)
    nights = day_numbers(df['night'].astype(str).tolist())
    season_start = season_start_days(nights)
    f = {c: np.full(n, np.nan) for c in AVAIL_COLS if c != 'team_resolved'}
    team_inferred = np.array([None] * n, dtype=object)
    last_played_day = np.full(n, np.nan)
    # diagnostics (never written to the dataset)
    on_night = np.zeros(n, dtype=bool)          # the player's log has a game dated exactly `night`
    last_used_day = np.full(n, -10 ** 9, dtype=np.int64)
    missing_player = np.zeros(n, dtype=bool)
    cache_pts10 = np.full(n, np.nan)             # window [hi-10, hi): mean pts, alignment check against fv_pts_avg_10
    cache_pts10_lag = np.full(n, np.nan)         # window [hi-11, hi-1): the same if the stored vector predates the last game
    cache_min10 = np.full(n, np.nan)

    norm_names = df['player_name'].map(normalize_name).to_numpy()
    for norm in pd.unique(norm_names):
        idx = np.flatnonzero(norm_names == norm)
        log = logs.get(norm)
        if log is None:
            missing_player[idx] = True
            continue
        dates, mins = log['dates'], log['mins']
        played = mins > 0
        m = len(dates)
        nt = nights[idx]
        hi = np.searchsorted(dates, nt, side='left')            # games strictly before night
        hi_incl = np.searchsorted(dates, nt, side='right')      # games on or before night
        on_night[idx] = (hi_incl - hi) > 0
        last_used_day[idx] = np.where(hi > 0, dates[np.maximum(hi - 1, 0)], -10 ** 9)
        lo7 = np.searchsorted(dates, nt - 7, side='left')
        lo14 = np.searchsorted(dates, nt - 14, side='left')
        played_cum = np.concatenate([[0], np.cumsum(played)])
        f['games_last_7d'][idx] = played_cum[hi] - played_cum[lo7]
        f['games_last_14d'][idx] = played_cum[hi] - played_cum[lo14]
        # last game with minutes > 0 strictly before night
        lp = np.maximum.accumulate(np.where(played, np.arange(m), -1)) if m else np.array([], dtype=int)
        li = np.where(hi > 0, lp[np.maximum(hi - 1, 0)], -1)
        has = li >= 0
        lpd = np.where(has, dates[np.maximum(li, 0)], np.nan)
        last_played_day[idx] = lpd
        f['days_since_last_played'][idx] = np.where(has, nt - lpd, np.nan)
        f['last_game_minutes'][idx] = np.where(has, mins[np.maximum(li, 0)], np.nan)
        # season counts (logged games, any minutes, mirroring fv_cur_season_games)
        ss = season_start[idx]
        s_idx = np.searchsorted(dates, ss, side='left')
        f['season_games_played'][idx] = hi - s_idx
        w_lo = np.maximum(hi - 10, 0)
        nwin = hi - w_lo
        in_season = hi - np.maximum(s_idx, w_lo)
        f['share_cur_season_10'][idx] = np.where(nwin > 0, in_season / np.maximum(nwin, 1), np.nan)
        # alignment check windows
        pts_cum = np.concatenate([[0.0], np.cumsum(log['pts'])])
        min_cum = np.concatenate([[0.0], np.cumsum(mins)])
        cache_pts10[idx] = np.where(nwin > 0, (pts_cum[hi] - pts_cum[w_lo]) / np.maximum(nwin, 1), np.nan)
        cache_min10[idx] = np.where(nwin > 0, (min_cum[hi] - min_cum[w_lo]) / np.maximum(nwin, 1), np.nan)
        hi1 = np.maximum(hi - 1, 0)
        w_lo1 = np.maximum(hi1 - 10, 0)
        nwin1 = hi1 - w_lo1
        cache_pts10_lag[idx] = np.where(nwin1 > 0, (pts_cum[hi1] - pts_cum[w_lo1]) / np.maximum(nwin1, 1), np.nan)
        # team of the last logged game before night
        teams_of_games = [event_team.get((e, o)) or date_team.get((pd.Timestamp(int(d), unit='D').strftime('%Y-%m-%d'), o))
                          for e, o, d in zip(log['e'], log['o'], dates)]
        for j, h in zip(idx, hi):
            if h > 0:
                team_inferred[j] = teams_of_games[h - 1]

    row_team = df['team'].astype('object').where(df['team'].notna(), None).to_numpy()
    team_resolved = np.array([rt if rt is not None else ti for rt, ti in zip(row_team, team_inferred)], dtype=object)
    team_agree = {'rows_with_both': 0, 'agree': 0}
    for rt, ti in zip(row_team, team_inferred):
        if rt is not None and ti is not None:
            team_agree['rows_with_both'] += 1
            team_agree['agree'] += int(rt == ti)

    for team in sorted({t for t in team_resolved if t is not None}):
        td = team_dates.get(team)
        idx = np.flatnonzero(team_resolved == team)
        if td is None or len(td) == 0:
            continue
        nt = nights[idx]
        hi_t = np.searchsorted(td, nt, side='left')
        f['team_games_last_7d'][idx] = hi_t - np.searchsorted(td, nt - 7, side='left')
        f['team_games_last_14d'][idx] = hi_t - np.searchsorted(td, nt - 14, side='left')
        f['team_days_since_last_game'][idx] = np.where(hi_t > 0, nt - td[np.maximum(hi_t - 1, 0)], np.nan)
        lpd = last_played_day[idx]
        ok = ~np.isnan(lpd)
        after_last = np.searchsorted(td, np.where(ok, lpd, 0).astype(np.int64), side='right')
        f['games_missed_since_last_played'][idx] = np.where(ok, hi_t - after_last, np.nan)

    f['games_missed_7d'] = np.maximum(f['team_games_last_7d'] - f['games_last_7d'], 0)
    f['games_missed_14d'] = np.maximum(f['team_games_last_14d'] - f['games_last_14d'], 0)
    d8 = f['days_since_last_played'] >= 8
    m2 = f['games_missed_14d'] >= 2
    known = ~np.isnan(f['days_since_last_played']) | ~np.isnan(f['games_missed_14d'])
    f['returner_flag'] = np.where(known, (d8 | m2).astype(float), np.nan)

    for c, v in f.items():
        df[c] = v
    df['team_resolved'] = team_resolved

    # ---- look-ahead assertions ------------------------------------------------------------------------------
    used = last_used_day > -10 ** 8
    lookahead_rows = int(np.sum(used & (last_used_day >= nights)))
    assert lookahead_rows == 0, f'{lookahead_rows} rows use a game dated on/after night'
    team_la = int(np.sum(~np.isnan(f['team_days_since_last_game']) & (f['team_days_since_last_game'] <= 0)))
    assert team_la == 0, f'{team_la} rows use a team game dated on/after night'
    fv10 = df['fv_pts_avg_10'].astype(float).to_numpy()
    fvmin = df['fv_min_avg_10'].astype(float).to_numpy()
    both = ~np.isnan(fv10) & ~np.isnan(cache_pts10)
    match = both & (np.abs(fv10 - cache_pts10) < 1e-6)
    match_lag = both & ~match & ~np.isnan(cache_pts10_lag) & (np.abs(fv10 - cache_pts10_lag) < 1e-6)
    live = (df['source'] == 'live').to_numpy()
    diag = {
        'rows': int(n),
        'rows_player_missing_from_cache': int(missing_player.sum()),
        'rows_with_log_game_on_night': int(on_night.sum()),
        'rows_with_log_game_on_night_live': int((on_night & live).sum()),
        'rows_with_log_game_on_night_archive': int((on_night & ~live).sum()),
        'rows_using_a_game_on_or_after_night': lookahead_rows,
        'rows_using_a_team_game_on_or_after_night': team_la,
        'assertion': 'passed: every player and team window ends strictly before night',
        'fv_alignment': {
            'note': 'cache window [last 10 logged games before night] vs stored fv_pts_avg_10 (|diff|<1e-6)',
            'live_rows_compared': int((both & live).sum()),
            'live_match_share': float(match[live].sum() / max((both & live).sum(), 1)),
            'live_match_if_stored_vector_predates_last_game_share': float(match_lag[live].sum() / max((both & live).sum(), 1)),
            'archive_rows_compared': int((both & ~live).sum()),
            'archive_match_share': float(match[~live].sum() / max((both & ~live).sum(), 1)),
            'archive_match_if_stored_vector_predates_last_game_share': float(match_lag[~live].sum() / max((both & ~live).sum(), 1)),
            'live_min_avg_10_match_share': float(np.sum(live & ~np.isnan(fvmin) & ~np.isnan(cache_min10) & (np.abs(fvmin - cache_min10) < 1e-6)) / max(np.sum(live & ~np.isnan(fvmin) & ~np.isnan(cache_min10)), 1)),
        },
        'team_inference': {'rows_with_row_team_and_inferred_team': team_agree['rows_with_both'],
                           'agreement_share': team_agree['agree'] / max(team_agree['rows_with_both'], 1),
                           'rows_team_resolved': int(sum(t is not None for t in team_resolved)),
                           'rows_team_from_inference': int(sum(rt is None and tr is not None for rt, tr in zip(row_team, team_resolved)))},
    }
    return diag


# ----------------------------------------------------------------------------------------------------------------
# validation tables (dev rows only)
# ----------------------------------------------------------------------------------------------------------------
def _dev(df):
    return df[df['night'].astype(str) <= DEV_LAST_NIGHT]


def rate_table(d, bucket, order=None):
    """Realised under rate by bucket with cluster-robust SE (cluster = player + night), market P(under) where priced,
    and the old model's stated P(under). Pushes excluded from rates."""
    d = d[d['over'].notna()].copy()
    d['_under'] = 1.0 - d['over'].astype(float)
    d['_cl'] = d['player_name'].map(normalize_name) + '|' + d['night'].astype(str)
    d['_pmkt_under'] = 1.0 - d['mkt_over_prob_novig'].astype(float)
    d['_pmodel_under'] = 1.0 - d['over_probability'].astype(float) / 100.0
    rows = []
    keys = order if order is not None else sorted(d[bucket].dropna().unique(), key=lambda v: (isinstance(v, str), v))
    for k in list(keys) + ['NaN']:
        g = d[d[bucket].isna()] if k == 'NaN' else d[d[bucket] == k]
        if len(g) == 0:
            continue
        m, se, n, ncl, neff = cluster_mean(g['_under'], g['_cl'])
        priced = g[g['_pmkt_under'].notna()]
        pm = priced['_pmkt_under'].mean() if len(priced) else np.nan
        pu = priced['_under'].mean() if len(priced) else np.nan
        rows.append({'bucket': str(k), 'n': n, 'clusters': ncl, 'under%': 100 * m, 'cl.SE%': 100 * se, 'n_eff': neff,
                     'priced n': len(priced), 'under% (priced)': 100 * pu, 'mkt P(under)%': 100 * pm,
                     'under - mkt (pts)': 100 * (pu - pm), 'old model P(under)%': 100 * g['_pmodel_under'].mean(),
                     'model_value gap%': 100 * g['gap_model'].mean() if 'gap_model' in g else np.nan})
    return pd.DataFrame(rows)


def bucketize(df):
    """Add the bucket columns used by the sanity tables (on a copy)."""
    d = df.copy()
    ds = d['days_since_last_played']
    d['_days_bucket'] = pd.cut(ds, bins=[0, 1, 2, 3, 5, 7, 14, 30, 100000],
                               labels=['1', '2', '3', '4-5', '6-7', '8-14', '15-30', '31+']).astype('object')
    gm = d['games_missed_since_last_played']
    d['_missed_bucket'] = pd.cut(gm, bins=[-1, 0, 1, 2, 5, 100000], labels=['0', '1', '2', '3-5', '6+']).astype('object')
    g14 = d['games_missed_14d']
    d['_missed14_bucket'] = pd.cut(g14, bins=[-1, 0, 1, 2, 100000], labels=['0', '1', '2', '3+']).astype('object')
    # returners split: did the whole team have the same break? (season opener / all-star) vs the player missed games
    rf = d['returner_flag']
    d['_returner_kind'] = np.where(rf.isna(), None,
                           np.where(rf == 0, 'not returner',
                           np.where(d['games_missed_since_last_played'].fillna(0) >= 1, 'returner: missed team games',
                                    'returner: team break (no games missed)')))
    return d


def informative_screen(df, cols):
    """For each numeric new column: cluster-robust z of a standardised column in
    logit P(over) = a + b*logit(mkt no-vig) + c*z(x), on live dev rows with a two-way price and no push."""
    d = _dev(df)
    d = d[(d['source'] == 'live') & d['over'].notna() & d['mkt_over_prob_novig'].notna()]
    p = d['mkt_over_prob_novig'].astype(float).clip(0.02, 0.98)
    mlog = np.log(p / (1 - p)).to_numpy()
    y = d['over'].astype(float).to_numpy()
    cl = (d['player_name'].map(normalize_name) + '|' + d['night'].astype(str)).to_numpy()
    rows = []
    # baseline: market only
    b0, s0 = logit_cluster(np.column_stack([np.ones(len(y)), mlog]), y, cl)
    rows.append({'column': '(market only)', 'n': len(y), 'coef per SD': np.nan, 'cluster z': np.nan,
                 'market slope': b0[1], 'note': f'market logit slope {b0[1]:.3f} (z {b0[1] / s0[1]:.1f})'})
    for c in cols:
        x = d[c].astype(float).to_numpy()
        ok = ~np.isnan(x)
        if ok.sum() < 500 or np.nanstd(x[ok]) == 0:
            rows.append({'column': c, 'n': int(ok.sum()), 'coef per SD': np.nan, 'cluster z': np.nan, 'market slope': np.nan, 'note': 'too few rows / constant'})
            continue
        xs = (x[ok] - x[ok].mean()) / x[ok].std()
        X = np.column_stack([np.ones(ok.sum()), mlog[ok], xs])
        try:
            b, s = logit_cluster(X, y[ok], cl[ok])
            rows.append({'column': c, 'n': int(ok.sum()), 'coef per SD': b[2], 'cluster z': b[2] / s[2], 'market slope': b[1], 'note': ''})
        except np.linalg.LinAlgError:
            rows.append({'column': c, 'n': int(ok.sum()), 'coef per SD': np.nan, 'cluster z': np.nan, 'market slope': np.nan, 'note': 'singular'})
    out = pd.DataFrame(rows)
    out['abs z'] = out['cluster z'].abs()
    return out.sort_values('abs z', ascending=False, na_position='last').drop(columns='abs z').reset_index(drop=True)


def quantile_table(df, col, q=5):
    d = _dev(df)
    d = d[(d['source'] == 'live') & d[col].notna()].copy()
    if len(d) < 50:
        return None
    try:
        d['_q'] = pd.qcut(d[col].astype(float), q, duplicates='drop').astype(str)
    except ValueError:
        return None
    order = sorted(d['_q'].unique(), key=lambda s: float(s.split(',')[0].strip('([')))
    t = rate_table(d, '_q', order=order)
    return t[t['bucket'] != 'NaN']


def coverage(df):
    live = df['source'] == 'live'
    dev = df['night'].astype(str) <= DEV_LAST_NIGHT
    cov = {}
    for c in NEW_COLS:
        s = df[c].notna()
        cov[c] = {'all': float(s.mean()), 'live': float(s[live].mean()), 'live_dev': float(s[live & dev].mean()),
                  'live_test': float(s[live & ~dev].mean()), 'archive': float(s[~live].mean())}
    return cov


# ----------------------------------------------------------------------------------------------------------------
# build
# ----------------------------------------------------------------------------------------------------------------
def build_plus(df, gamelogs_path=DEFAULT_GAMELOGS, teamstats_path=DEFAULT_TEAMSTATS):
    """Return (df_plus, diagnostics). df_plus keeps every column and the row order of df."""
    df = df.copy()
    before_cols = list(df.columns)
    ids = df['id'].to_numpy().copy()
    logs, merge_log = load_gamelogs(gamelogs_path)
    event_team, date_team, team_dates = load_teamstats(teamstats_path)
    combo_checks = add_stat_features(df)
    add_market_features(df)
    diag = add_availability_features(df, logs, event_team, date_team, team_dates)
    diag['combo_avg_consistency'] = combo_checks
    diag['gamelog_duplicate_spellings_merged'] = merge_log
    diag['gamelog_players_after_merge'] = len(logs)
    assert list(df.columns[:len(before_cols)]) == before_cols
    assert (df['id'].to_numpy() == ids).all()
    assert len(df.columns) == len(before_cols) + len(NEW_COLS), (len(df.columns), len(before_cols), len(NEW_COLS))
    return df, diag


DEFINITIONS = [
    ('stat_avg_3 / stat_avg_5 / stat_avg_10', 'sum over the prop\'s parts of fv_{part}_avg_k (last k played games, any season; combos sum pts/reb/ast parts)'),
    ('stat_avg_season', 'sum of fv_{part}_avg_season = the last 50 played games (spans seasons and playoffs; see features.md)'),
    ('stat_std_10', 'fv_{part}_std_10 for single stats; combos: sqrt(sum of squared part stds) (independence approximation, understates if parts co-move)'),
    ('cur_season_stat_avg', 'sum of fv_cur_season_{part}_avg (this season\'s games only; stored since 2026-10-25, live rows only)'),
    ('stat_per_min_10', 'stat_avg_10 / fv_min_avg_10 (equals fv_pts_per_min_10 / fv_reb_per_min_10 for points / rebounds)'),
    ('proj_minutes_rate', 'fv_min_avg_3 * stat_per_min_10: the 10-game per-minute rate applied to the last-3-game minutes (fv_min_avg_10 * rate reproduces stat_avg_10 exactly, so recent minutes are used)'),
    ('gap_avg3 / gap_avg5 / gap_avg10 / gap_season / gap_cur_season / gap_model / gap_minutes_rate', '(value - line) / line for the value named; gap_model uses the per-prop model_value (live rows only)'),
    ('days_since_last_played', 'uncapped days from night to the player\'s last ESPN game with min > 0 dated strictly before night (backfill_gamelogs.json, names normalised, duplicate spellings merged)'),
    ('last_game_minutes', 'minutes in that last played game'),
    ('games_last_7d / games_last_14d', 'player games with min > 0 dated in [night-7, night) / [night-14, night)'),
    ('team_resolved', 'row `team` when stored (live rows), else the team of the player\'s last logged game before night (ESPN event id + opponent matched to team_game_stats.json)'),
    ('team_games_last_7d / team_games_last_14d', 'team_resolved\'s games in the same windows (team_game_stats.json, all three seasons)'),
    ('team_days_since_last_game', 'days from night to the team\'s last game before night'),
    ('games_missed_7d / games_missed_14d', 'max(0, team games - player games) in the window'),
    ('games_missed_since_last_played', 'team games dated strictly between the player\'s last played game and night (0 = he played the team\'s last game)'),
    ('returner_flag', '1 when days_since_last_played >= 8 or games_missed_14d >= 2 (contract definition; note it is 1 for everyone in the opening week and after the All-Star break, use games_missed_since_last_played to separate)'),
    ('season_games_played', 'the player\'s logged games (any minutes) in the night\'s season (Jul-Jun) dated before night'),
    ('share_cur_season_10', 'share of the last 10 logged games before night that fall in the night\'s season'),
    ('mkt_gap_mean', '(line - mkt_line_mean) / line: the stored book\'s line vs the pick-time consensus mean'),
    ('pinnacle_gap / has_pinnacle', '(mkt_pinnacle_line - line) / line; has_pinnacle = 1 when a Pinnacle line was stored'),
    ('is_dfs_book', '1 when mkt_bookmaker_key is prizepicks / underdog / pick6 or the row has no two-way odds; NaN when no market block at all'),
    ('first_line / first_gap / first_p', 'first_betting_line; (first_line - line) / line (how the line moved between the first look and the stored prediction); first_over_probability / 100. Present only on revised live rows'),
    ('hours_first_to_tip', 'hours from the first prediction (first_at, else created_at, identical on every row) to commence_time; live rows only'),
    ('hours_first_to_stored', 'NOT COMPUTED (all NaN): hours from first look to the stored revision would need updated_at, which the rules list as forbidden. Use hours_first_to_tip'),
    ('zero_heavy', '1 when prop_type in (threes, assists, rebounds) and line <= 2.5'),
    ('line_bucket', 'string bucket of line: <=2.5, 3-5.5, 6-9.5, 10-14.5, 15-19.5, 20-24.5, 25-29.5, 30+'),
]


def write_report(df, diag, cov, path):
    live_dev = _dev(df[df['source'] == 'live'])
    arc = df[df['source'] == 'archive']
    ld = bucketize(live_dev)
    ad = bucketize(arc)
    L = []
    L.append('# Extra features: definitions, coverage, look-ahead check, sanity tables\n')
    L.append(f'Built by `backend/ml/research/extra_features.py` on 2026-12-16 from `dataset.pkl` ({len(df):,} rows), '
             f'`backfill_gamelogs.json` ({diag["gamelog_players_after_merge"]} players after merging duplicate spellings) and `team_game_stats.json`. '
             f'Output `backend/data/research/dataset_plus.pkl` (same rows and order, {len(NEW_COLS)} new columns), coverage in '
             '`backend/ml/research/results/extra_features_coverage.json`.\n')
    L.append('All tables below use **dev rows only** (nights <= 2026-12-02). No outcome of the locked test block (nights >= 2026-12-03) was read; '
             'only the coverage counts include it.\n')
    L.append('## 1. Definitions\n')
    L.append('Every column is pre-tip: fv_*/mkt_*/first_*/model_value from the stored row, plus game-log and team windows that end strictly before `night`. '
             'Forbidden inputs (actual, over, push, resid, pick_hit, evaluated_at, updated_at, cl_*) are not read.\n')
    L.append(md_table(pd.DataFrame(DEFINITIONS, columns=['column', 'definition'])))
    L.append('\nName matching mirrors `scripts/joinHistoricalOdds.mjs normalizeName` (lowercase, accents and punctuation stripped, Jr/Sr/II/III/IV/V dropped). '
             f'Duplicate spellings merged in the game-log cache: {len(diag["gamelog_duplicate_spellings_merged"])} players '
             f'({"; ".join(" / ".join(v) for v in list(diag["gamelog_duplicate_spellings_merged"].values())[:20])}).\n')
    cc = diag['combo_avg_consistency']
    L.append('Combo consistency: max |fv_{combo}_avg_10 - sum of parts| = ' + ', '.join(f'{k} {v["max_abs_diff_vs_fv_combo_avg_10"]:.2e}' for k, v in cc.items()) + '.\n')

    L.append('## 2. Coverage (share of rows non-NaN)\n')
    cv = pd.DataFrame([{'column': c, 'live dev': v['live_dev'], 'live test': v['live_test'], 'archive': v['archive'], 'all': v['all']} for c, v in cov.items()])
    L.append(md_table(cv))
    L.append('')

    L.append('## 3. Look-ahead validation\n')
    fa = diag['fv_alignment']
    L.append(f'- Rows: {diag["rows"]:,}; players missing from the game-log cache: {diag["rows_player_missing_from_cache"]}.')
    L.append(f'- Rows whose player log has a game dated ON `night`: **{diag["rows_with_log_game_on_night"]:,}** '
             f'(live {diag["rows_with_log_game_on_night_live"]:,}, archive {diag["rows_with_log_game_on_night_archive"]:,}). '
             'That game is the graded game itself (grading voids DNPs, so nearly every graded row has one). It is excluded from every window: '
             'all windows are built with `searchsorted(night, side="left")`, i.e. dates < night.')
    L.append(f'- Assertion: rows using a player game dated on/after night = **{diag["rows_using_a_game_on_or_after_night"]}**; '
             f'rows using a team game dated on/after night = **{diag["rows_using_a_team_game_on_or_after_night"]}**. {diag["assertion"]}.')
    L.append(f'- Alignment with the stored vectors: the cache window "last 10 logged games before night" reproduces `fv_pts_avg_10` exactly on '
             f'{100 * fa["live_match_share"]:.1f}% of {fa["live_rows_compared"]:,} live rows (`fv_min_avg_10`: {100 * fa["live_min_avg_10_match_share"]:.1f}%); '
             f'a further {100 * fa["live_match_if_stored_vector_predates_last_game_share"]:.1f}% match the window shifted one game back, i.e. the stored vector '
             'was built before the player\'s most recent game (prediction stored before the previous night\'s game finished). '
             f'Archive: {100 * fa["archive_match_share"]:.1f}% exact, {100 * fa["archive_match_if_stored_vector_predates_last_game_share"]:.1f}% one game back, of {fa["archive_rows_compared"]:,}.')
    ti = diag['team_inference']
    L.append(f'- Team: row `team` and the inferred team (last logged game, event id + opponent) agree on {100 * ti["agreement_share"]:.2f}% of '
             f'{ti["rows_with_row_team_and_inferred_team"]:,} live rows with both; {ti["rows_team_from_inference"]:,} rows (archive) take the inferred team; '
             f'{ti["rows_team_resolved"]:,} of {diag["rows"]:,} rows have a team.\n')

    L.append('## 4. Sanity tables (live dev rows, nights 2026-10-20..2026-12-02)\n')
    L.append('`under%` = realised under rate (pushes excluded); `cl.SE%` = cluster-robust SE with cluster = player + night; `n_eff` = effective n implied by that SE; '
             '`mkt P(under)%` = mean pick-time no-vig P(under) on priced rows; `under - mkt` = realised under rate on priced rows minus the market\'s, in points '
             '(what the market did not price); `old model P(under)%` = 1 - over_probability/100; `model_value gap%` = mean gap_model x 100.\n')
    L.append('### 4a. By returner_flag\n')
    L.append(md_table(rate_table(ld, 'returner_flag', order=[0.0, 1.0])))
    L.append('\n### 4b. By returner kind (team break vs games actually missed)\n')
    L.append(md_table(rate_table(ld, '_returner_kind', order=['not returner', 'returner: team break (no games missed)', 'returner: missed team games'])))
    L.append('\n### 4c. By days_since_last_played bucket\n')
    L.append(md_table(rate_table(ld, '_days_bucket', order=['1', '2', '3', '4-5', '6-7', '8-14', '15-30', '31+'])))
    L.append('\n### 4d. By games_missed_since_last_played\n')
    L.append(md_table(rate_table(ld, '_missed_bucket', order=['0', '1', '2', '3-5', '6+'])))
    L.append('\n### 4e. By games_missed_14d\n')
    L.append(md_table(rate_table(ld, '_missed14_bucket', order=['0', '1', '2', '3+'])))
    L.append('\n### 4f. Archive rows (Mar-Jun 2026), by days_since_last_played bucket\n')
    L.append(md_table(rate_table(ad, '_days_bucket', order=['1', '2', '3', '4-5', '6-7', '8-14', '15-30', '31+'])))
    L.append('\n### 4g. By is_dfs_book and zero_heavy (live dev)\n')
    L.append(md_table(rate_table(ld, 'is_dfs_book', order=[0.0, 1.0])))
    L.append('')
    L.append(md_table(rate_table(ld, 'zero_heavy', order=[0.0, 1.0])))
    L.append('')

    L.append('## 5. Which new columns look informative on dev (conditional on the market)\n')
    L.append('Live dev rows with a two-way price and no push. Each row fits `logit P(over) = a + b*logit(mkt no-vig over) + c*z(column)` with a cluster-robust '
             'sandwich (cluster = player + night); `coef per SD` is c for a one-SD move of the column (positive = more OVER than the price implies), `cluster z` its z-score. '
             'A screen, not a model: 20+ columns are tested, so |z| < 2.5 is noise-compatible, and several columns are near-copies of one another.\n')
    num_cols = [c for c in NEW_COLS if c not in STRING_COLS and c != 'hours_first_to_stored']
    scr = informative_screen(df, num_cols)
    L.append(md_table(scr))
    L.append('\n### 5b. Quintile tables for the leading columns (live dev)\n')
    for c in ['gap_avg10', 'gap_model', 'gap_season', 'gap_minutes_rate', 'mkt_gap_mean', 'first_gap', 'pinnacle_gap', 'days_since_last_played', 'games_missed_since_last_played', 'stat_per_min_10', 'hours_first_to_tip']:
        t = quantile_table(df, c)
        if t is None:
            continue
        L.append(f'**{c}**\n')
        L.append(md_table(t))
        L.append('')
    with open(path, 'w') as f:
        f.write('\n'.join(L) + '\n')
    return scr


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--in', dest='inp', default=DEFAULT_IN)
    ap.add_argument('--out', default=DEFAULT_OUT)
    ap.add_argument('--gamelogs', default=DEFAULT_GAMELOGS)
    ap.add_argument('--teamstats', default=DEFAULT_TEAMSTATS)
    ap.add_argument('--no-report', action='store_true')
    args = ap.parse_args()
    os.makedirs(RESULTS_DIR, exist_ok=True)
    os.makedirs(REPORTS_DIR, exist_ok=True)

    df = pd.read_pickle(args.inp)
    print(f'read {len(df):,} rows x {df.shape[1]} columns from {args.inp}', file=sys.stderr)
    plus, diag = build_plus(df, args.gamelogs, args.teamstats)
    cov = coverage(plus)
    plus.to_pickle(args.out)
    print(f'wrote {args.out}: {len(plus):,} rows x {plus.shape[1]} columns ({len(NEW_COLS)} new)', file=sys.stderr)
    payload = {'built_at': pd.Timestamp.utcnow().isoformat(), 'rows': int(len(plus)), 'new_columns': NEW_COLS,
               'definitions': dict(DEFINITIONS), 'coverage': cov, 'lookahead': diag}
    cov_path = os.path.join(RESULTS_DIR, 'extra_features_coverage.json')
    with open(cov_path, 'w') as f:
        json.dump(payload, f, indent=1, default=str)
    print(f'wrote {cov_path}', file=sys.stderr)
    if not args.no_report:
        rep = os.path.join(REPORTS_DIR, 'extra-features.md')
        write_report(plus, diag, cov, rep)
        print(f'wrote {rep}', file=sys.stderr)
    print(json.dumps({k: v for k, v in diag.items() if k != 'gamelog_duplicate_spellings_merged'}, indent=1, default=str))


if __name__ == '__main__':
    main()
