import test from 'node:test';
import assert from 'node:assert/strict';
import { scoreAnchored, linearPredictor, logit, expit } from '../ml/anchoredModel.js';

const spec = {
  type: 'logistic', intercept: 0.1,
  terms: [
    { name: 'logit_p_mkt', source: 'logit', column: 'p_mkt', coef: 0.8 },
    { name: 'p_mkt_missing', source: 'missing', column: 'p_mkt', coef: -0.05 },
    { name: 'gap_avg10', source: 'value', column: 'gap_avg10', clip: [-1, 2], coef: 0.3 },
    { name: 'gap_missing', source: 'missing', column: 'gap_avg10', coef: 0.02 },
    { name: 'days', source: 'value', column: 'days_since_last_played', transform: 'log1p', center: 1.0, scale: 0.5, coef: -0.1 },
    { name: 'prop_points', source: 'onehot', column: 'prop_type', equals: 'points', coef: 0.07 },
    { name: 'gap_x_zero', source: 'product', coef: 0.5, operands: [
      { source: 'value', column: 'gap_avg10', clip: [-1, 2] }, { source: 'value', column: 'zero_heavy' }] },
  ],
};

test('the linear predictor follows the spec term by term', () => {
  const row = { p_mkt: 0.45, gap_avg10: 0.2, days_since_last_played: 2, prop_type: 'points', zero_heavy: 0 };
  const expected = 0.1 + 0.8 * logit(0.45) + 0.3 * 0.2 + (-0.1) * ((Math.log1p(2) - 1.0) / 0.5) + 0.07;
  assert.ok(Math.abs(linearPredictor(spec, row) - expected) < 1e-12);
  assert.ok(Math.abs(scoreAnchored(spec, row) - expit(expected)) < 1e-12);
});

test('missing values use the missing indicators and fills, clips apply, products multiply', () => {
  const row = { p_mkt: null, gap_avg10: 5, days_since_last_played: null, prop_type: 'threes', zero_heavy: 1 };
  // a missing value takes its fill (default 0) as the FINAL term value, after centring and scaling
  const expected = 0.1 + 0.8 * 0 + (-0.05) + 0.3 * 2 + 0 + (-0.1) * 0 + 0 + 0.5 * 2 * 1;
  assert.ok(Math.abs(linearPredictor(spec, row) - expected) < 1e-12);
});

test('bad specs score null and probabilities stay inside (0,1)', () => {
  assert.equal(scoreAnchored(null, {}), null);
  assert.equal(scoreAnchored({ type: 'xgb' }, {}), null);
  const huge = { type: 'logistic', intercept: 0, terms: [{ name: 'g', source: 'value', column: 'g', coef: 1000 }] };
  const p = scoreAnchored(huge, { g: 1 });
  assert.ok(p < 1 && p > 0.999);
});
