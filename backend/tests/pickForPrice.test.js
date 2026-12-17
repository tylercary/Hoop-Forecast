import test from 'node:test';
import assert from 'node:assert/strict';
import { pickForPrice } from '../config/pickThresholds.js';

test('an under must beat the under price, not 50', () => {
  // 53% under against -120 (54.5% break-even): no pick
  assert.equal(pickForPrice(47, { over_odds: 100, under_odds: -120 }).side, null);
  // 57% under against -110 (52.4%): 4.6 points of edge
  const r = pickForPrice(43, { over_odds: -110, under_odds: -110 });
  assert.equal(r.side, 'UNDER');
  assert.ok(Math.abs(r.edge - (0.57 - 0.5238)) < 0.001);
  assert.ok(Math.abs(r.price - 0.5238) < 0.001);
});

test('plus-money prices need less probability', () => {
  // 50% over against +115 (46.5% break-even) is a 3.5 point edge
  const r = pickForPrice(50, { over_odds: 115, under_odds: -140 });
  assert.equal(r.side, 'OVER');
  assert.ok(r.edge > 0.03);
});

test('the threshold is respected and the best side is still reported', () => {
  const r = pickForPrice(53, { over_odds: -110, under_odds: -110 }, 0.02);
  assert.equal(r.side, null);
  assert.ok(Math.abs(r.edge - (0.53 - 0.5238)) < 0.001);
  assert.equal(pickForPrice(53, { over_odds: -110, under_odds: -110 }, 0.005).side, 'OVER');
});

test('no two-way price means no pick', () => {
  assert.equal(pickForPrice(60, null).side, null);
  assert.equal(pickForPrice(60, { over_odds: null, under_odds: -110 }).side, null);
  assert.equal(pickForPrice(null, { over_odds: -110, under_odds: -110 }).side, null);
});
