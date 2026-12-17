/**
 * Market-anchored logistic pick model: P(over) from a row built by
 * ml/anchoredRow.js and a model spec exported from the research harness
 * (ml/research/export_logistic.py). The spec is data, not code, so the model
 * can be refit weekly and shipped as a JSON file:
 *
 * {
 *   "type": "logistic", "version": "2026-12-16-anchored1", "intercept": -0.02,
 *   "terms": [
 *     { "name": "logit_p_mkt", "source": "logit", "column": "p_mkt", "coef": 0.85 },
 *     { "name": "p_mkt_missing", "source": "missing", "column": "p_mkt", "coef": 0.0 },
 *     { "name": "gap_avg10", "source": "value", "column": "gap_avg10", "clip": [-1, 2], "fill": 0, "coef": 0.3 },
 *     { "name": "gap_avg10_missing", "source": "missing", "column": "gap_avg10", "coef": 0.0 },
 *     { "name": "prop_points", "source": "onehot", "column": "prop_type", "equals": "points", "coef": 0.01 }
 *   ]
 * }
 *
 * Term sources:
 *   value    the column, optionally transformed (log1p), clipped ([lo, hi]), centred/scaled
 *            ((x - center) / scale) and filled when missing (fill; default 0 after centring)
 *   logit    logit of the column (clipped to [1e-6, 1-1e-6]); missing -> fill (default 0)
 *   missing  1 when the column is null, else 0
 *   onehot   1 when the column equals `equals`, else 0
 *   product  product of two `value`-style operands: { "operands": [termSpec, termSpec] }
 */

import fs from 'fs';
import path from 'path';
import { fileURLToPath } from 'url';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
export const ANCHORED_MODEL_FILE = path.join(__dirname, 'models', 'anchored_model.json');
const EPS = 1e-6;

export function logit(p) {
  const x = Math.min(1 - EPS, Math.max(EPS, p));
  return Math.log(x / (1 - x));
}
export function expit(z) {
  return 1 / (1 + Math.exp(-z));
}

const isNum = (v) => typeof v === 'number' && Number.isFinite(v);

function valueOf(term, row) {
  const raw = row[term.column];
  const present = isNum(raw);
  switch (term.source) {
    case 'missing':
      return present ? 0 : 1;
    case 'onehot':
      return raw != null && String(raw) === String(term.equals) ? 1 : 0;
    case 'logit':
      return present ? logit(raw) : (isNum(term.fill) ? term.fill : 0);
    case 'product': {
      const [a, b] = term.operands || [];
      if (!a || !b) throw new Error(`product term ${term.name} needs two operands`);
      return valueOf(a, row) * valueOf(b, row);
    }
    case 'value': {
      if (!present) return isNum(term.fill) ? term.fill : 0;
      let x = raw;
      if (term.transform === 'log1p') x = Math.log1p(Math.max(0, x));
      if (Array.isArray(term.clip)) x = Math.min(term.clip[1], Math.max(term.clip[0], x));
      if (isNum(term.center)) x -= term.center;
      if (isNum(term.scale) && term.scale !== 0) x /= term.scale;
      return x;
    }
    default:
      throw new Error(`unknown term source ${term.source} in ${term.name}`);
  }
}

/** Linear predictor (log-odds of over) for one row. */
export function linearPredictor(spec, row) {
  let z = isNum(spec.intercept) ? spec.intercept : 0;
  for (const term of spec.terms || []) {
    const v = valueOf(term, row);
    if (!Number.isFinite(v)) throw new Error(`term ${term.name} produced ${v}`);
    z += (isNum(term.coef) ? term.coef : 0) * v;
  }
  return z;
}

/** P(over) in (0,1) for one row, or null when the spec is unusable. */
export function scoreAnchored(spec, row) {
  if (!spec || spec.type !== 'logistic') return null;
  const p = expit(linearPredictor(spec, row));
  return Number.isFinite(p) ? Math.min(1 - EPS, Math.max(EPS, p)) : null;
}

let _spec;
/** The shipped spec (ml/models/anchored_model.json), cached; null when absent or invalid. */
export function loadAnchoredModel(file = ANCHORED_MODEL_FILE, { force = false } = {}) {
  if (_spec !== undefined && !force && file === ANCHORED_MODEL_FILE) return _spec;
  let spec = null;
  try {
    const parsed = JSON.parse(fs.readFileSync(file, 'utf8'));
    if (parsed && parsed.type === 'logistic' && Array.isArray(parsed.terms)) spec = parsed;
  } catch {
    spec = null;
  }
  if (file === ANCHORED_MODEL_FILE) _spec = spec;
  return spec;
}
