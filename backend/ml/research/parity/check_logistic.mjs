// Parity: Python-fitted logistic spec scored by ml/anchoredModel.js vs sklearn predict_proba.
//   node ml/research/parity/check_logistic.mjs /path/logistic_parity_<design>.json
import fs from 'fs';
import { scoreAnchored } from '../../anchoredModel.js';

const { spec, rows } = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
let worst = 0, n = 0;
for (const { row, p } of rows) {
  const q = scoreAnchored(spec, row);
  const d = Math.abs(q - p);
  if (d > worst) worst = d;
  n++;
}
console.log(`rows ${n}; max |JS - sklearn| = ${worst.toExponential(3)}`);
process.exit(worst < 1e-9 ? 0 : 1);
