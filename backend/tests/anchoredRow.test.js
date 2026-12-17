import test from 'node:test';
import assert from 'node:assert/strict';
import { buildAnchoredRow, lineBucket, impliedProb } from '../ml/anchoredRow.js';

const teamStats = { seasons: { '2026-27': { games: [
  { e: '1', d: '2026-11-01', t: 'LAL', o: 'BOS' }, { e: '2', d: '2026-11-03', t: 'LAL', o: 'DEN' },
  { e: '3', d: '2026-11-05', t: 'LAL', o: 'PHX' }, { e: '4', d: '2026-11-08', t: 'LAL', o: 'MIA' },
] } } };

const featureVector = {
  pts_avg_3: 30, pts_avg_5: 28, pts_avg_10: 26, pts_avg_season: 25, pts_std_10: 6,
  reb_avg_3: 8, reb_avg_5: 8, reb_avg_10: 7, reb_avg_season: 7.5, reb_std_10: 3,
  ast_avg_3: 9, ast_avg_5: 8.5, ast_avg_10: 8, ast_avg_season: 8, ast_std_10: 4,
  min_avg_3: 36, min_avg_10: 34, cur_season_pts_avg: 27, cur_season_reb_avg: 7, cur_season_ast_avg: 8.5,
  days_rest: 2, is_home: true,
};
const market = { line: 40.5, bookmaker_key: 'draftkings', over_odds: -105, under_odds: -115, over_prob_novig: 0.4886,
  n_books_priced: 5, line_min: 40.5, line_max: 41.5, line_spread: 1, line_mean: 40.9, n_books: 6, pinnacle_line: 41.5 };
const games = [
  { date: '2026-11-08', minutes: '35', opponent: 'MIA' }, { date: '2026-11-05', minutes: '34', opponent: 'PHX' },
  { date: '2026-11-03', minutes: '33', opponent: 'DEN' }, { date: '2026-11-01', minutes: '36', opponent: 'BOS' },
];

test('combo props sum their parts and gaps are relative to the line', () => {
  const row = buildAnchoredRow({ playerName: 'Test Player', prop: 'pra', line: 40.5, night: '2026-11-10', team: 'LAL',
    featureVector, market, edgeContext: { opponent: 'DAL', is_home: 1, game_spread_abs: 4.5 }, modelValue: 42.3,
    games, createdAt: '2026-11-09T20:00:00Z', commenceTime: '2026-11-11T02:30:00Z', teamStats });
  assert.equal(row.stat_avg_10, 26 + 7 + 8);
  assert.equal(row.stat_avg_3, 30 + 8 + 9);
  assert.ok(Math.abs(row.stat_std_10 - Math.sqrt(36 + 9 + 16)) < 1e-9);
  assert.equal(row.cur_season_stat_avg, 27 + 7 + 8.5);
  assert.ok(Math.abs(row.gap_avg10 - (41 - 40.5) / 40.5) < 1e-9);
  assert.ok(Math.abs(row.gap_model - (42.3 - 40.5) / 40.5) < 1e-9);
  assert.ok(Math.abs(row.stat_per_min_10 - 41 / 34) < 1e-9);
  assert.ok(Math.abs(row.proj_minutes_rate - 36 * 41 / 34) < 1e-9);
  assert.equal(row.fv_pts_avg_10, 26);
  assert.equal(row.fv_is_home, 1);
  assert.equal(row.ctx_opponent, 'DAL');
  assert.equal(row.ctx_game_spread_abs, 4.5);
  assert.equal(row.p_mkt, 0.4886);
  assert.ok(Math.abs(row.price_under - 115 / 215) < 1e-9);
  assert.equal(row.priced, 1);
  assert.ok(Math.abs(row.mkt_gap_mean - (40.5 - 40.9) / 40.5) < 1e-9);
  assert.ok(Math.abs(row.pinnacle_gap - (41.5 - 40.5) / 40.5) < 1e-9);
  assert.equal(row.has_pinnacle, 1);
  assert.equal(row.is_dfs_book, 0);
  assert.equal(row.zero_heavy, 0);
  assert.equal(row.line_bucket, '30+');
  assert.equal(row.days_since_last_played, 2);
  assert.equal(row.returner_flag, 0);
  assert.equal(row.team_resolved, 'LAL');
  assert.equal(row.first_line, null);
  assert.ok(Math.abs(row.hours_first_to_tip - 30.5) < 1e-9);
});

test('DFS-only lines are flagged and unpriced; first look is recorded when given', () => {
  const dfs = { line: 2.5, bookmaker_key: 'prizepicks', over_odds: null, under_odds: null, over_prob_novig: null,
    n_books_priced: 0, line_min: 2.5, line_max: 2.5, line_spread: 0, line_mean: 2.5, n_books: 1, pinnacle_line: null };
  const row = buildAnchoredRow({ playerName: 'Test Player', prop: 'threes', line: 2.5, night: '2026-11-10', team: 'LAL',
    featureVector: { threes_avg_3: 3, threes_avg_5: 2.8, threes_avg_10: 2.6, threes_avg_season: 2.4, threes_std_10: 1.2, min_avg_3: 30, min_avg_10: 31 },
    market: dfs, modelValue: 2.9, games, first: { betting_line: 3.5, over_probability: 44, at: '2026-11-09T18:00:00Z' },
    createdAt: '2026-11-09T20:00:00Z', commenceTime: '2026-11-11T02:00:00Z', teamStats });
  assert.equal(row.is_dfs_book, 1);
  assert.equal(row.priced, 0);
  assert.equal(row.p_mkt, null);
  assert.equal(row.zero_heavy, 1);
  assert.equal(row.line_bucket, '<=2.5');
  assert.equal(row.has_pinnacle, 0);
  assert.equal(row.first_line, 3.5);
  assert.ok(Math.abs(row.first_gap - (3.5 - 2.5) / 2.5) < 1e-9);
  assert.equal(row.first_p, 0.44);
  assert.equal(row.hours_first_to_tip, 32);
});

test('no market block leaves the market columns unknown', () => {
  const row = buildAnchoredRow({ playerName: 'X', prop: 'points', line: 20.5, night: '2026-11-10', featureVector: { pts_avg_10: 21 }, games: [], teamStats });
  assert.equal(row.mkt_present, 0);
  assert.equal(row.is_dfs_book, null);
  assert.equal(row.stat_avg_3, null); // a missing part leaves the sum unknown
  assert.ok(Math.abs(row.gap_avg10 - (21 - 20.5) / 20.5) < 1e-9);
  assert.equal(row.p_mkt, null);
  assert.equal(row.priced, 0);
  assert.equal(lineBucket(9.5), '6-9.5');
  assert.equal(lineBucket(9.6), '10-14.5');
  assert.ok(Math.abs(impliedProb(150) - 0.4) < 1e-9);
});
