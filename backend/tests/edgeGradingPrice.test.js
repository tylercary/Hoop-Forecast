import test from 'node:test';
import assert from 'node:assert/strict';
import { pickPrice, eligibleRows } from '../services/edgeGradingService.js';

const base = {
  evaluated: true, actual_value: 20, betting_line: 22.5, predicted_value: 21.0,
  player_name: 'Test Player', prop_type: 'points', recommendation: 'UNDER',
  model_variant: 'edge', model_version: '2026-11-09-clamp1',
  next_game: { date: '2026-12-01' }, created_at: '2026-12-01T00:00:00Z',
};

test('a stored best bet on the pick side wins', () => {
  const p = { ...base, best_bet: { side: 'under', odds: 105, bookmaker: 'fanduel' }, market: { under_odds: -118, over_odds: -104 } };
  assert.deepEqual(pickPrice(p), { odds: 105, book: 'fanduel', price_source: 'best_bet' });
});

test('without a best bet the consensus price of the picked side is used', () => {
  const p = { ...base, best_bet: null, market: { under_odds: -118, over_odds: -104 } };
  assert.deepEqual(pickPrice(p), { odds: -118, book: 'consensus', price_source: 'market' });
  const over = { ...p, recommendation: 'OVER' };
  assert.equal(pickPrice(over).odds, -104);
});

test('a best bet on the other side is ignored', () => {
  const p = { ...base, best_bet: { side: 'over', odds: 110, bookmaker: 'draftkings' }, market: { under_odds: -120 } };
  assert.equal(pickPrice(p).odds, -120);
});

test('no price at all falls back to -110', () => {
  assert.deepEqual(pickPrice({ ...base, market: null }), { odds: -110, book: null, price_source: 'default' });
  assert.equal(pickPrice({ ...base, market: { under_odds: null } }).odds, -110);
});

test('eligibleRows carries the market price into the graded row', () => {
  const rows = eligibleRows([{ ...base, market: { under_odds: -125, over_odds: 102 } }], 'edge', 'all');
  assert.equal(rows.length, 1);
  assert.equal(rows[0].odds, -125);
  assert.equal(rows[0].book, 'consensus');
});
