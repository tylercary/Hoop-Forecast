import test from 'node:test';
import assert from 'node:assert/strict';
import { applyEarlySeasonGuard, anchoredOverUnder } from '../services/unifiedPredictionService.js';

// A market favourite (65% over, under at +170) and a model that agrees with it
const market = { over_odds: -215, under_odds: 170, over_prob_novig: 0.65 };
const games = Array.from({ length: 6 }, (_, i) => ({ date: `2026-12-0${1 + i}`, points: 30, season: '2026-27' }));

test('the guard shrinks an anchored verdict toward the market, so it cannot create a pick against a favourite', () => {
  const raw = anchoredOverUnder(65, market);
  assert.equal(raw.recommendation, null);
  // line 10.5 against a 30-point average: the "line far below average" shrink applies (factor 0.6)
  const g = applyEarlySeasonGuard(raw, { games, propType: 'points', line: 10.5, gameDate: '2026-12-17', center: 65 }, (p) => anchoredOverUnder(p, market));
  assert.ok(g.caution && g.caution.reasons.includes('line_far_below_average'));
  assert.equal(g.ouResult.overProbability, 65);
  assert.equal(g.ouResult.recommendation, null);
  // the same shrink toward 50 would have manufactured an under pick
  const bad = applyEarlySeasonGuard(raw, { games, propType: 'points', line: 10.5, gameDate: '2026-12-17' }, (p) => anchoredOverUnder(p, market));
  assert.equal(bad.ouResult.recommendation, 'UNDER');
});

test('a real disagreement with the market survives the shrink when the margin is large enough', () => {
  const raw = anchoredOverUnder(46, market); // model 54% under vs under price 37%
  assert.equal(raw.recommendation, 'UNDER');
  const g = applyEarlySeasonGuard(raw, { games, propType: 'points', line: 10.5, gameDate: '2026-12-17', center: 65 }, (p) => anchoredOverUnder(p, market));
  assert.equal(g.ouResult.recommendation, 'UNDER');
  assert.ok(g.ouResult.pick.edge > 0.02 && g.ouResult.pick.edge < raw.pick.edge);
});
