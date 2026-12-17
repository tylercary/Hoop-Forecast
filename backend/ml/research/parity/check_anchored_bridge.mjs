// End-to-end parity: dataset rows -> buildAnchoredRow (Node) -> predict_xgboost.py anchored scoring
// vs the research candidate's own predictions from the same exported booster.
//   node ml/research/parity/check_anchored_bridge.mjs /path/anchored_bridge_parity.json
import fs from 'fs';
import path from 'path';
import { spawnSync } from 'child_process';
import { fileURLToPath } from 'url';
import { buildAnchoredRow } from '../../anchoredRow.js';

const here = path.dirname(fileURLToPath(import.meta.url));
const script = path.join(here, '..', '..', 'predict_xgboost.py');
const modelsDir = path.join(here, '..', '..', 'models');
const sample = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const CHUNK = 150;
let worst = 0, n = 0, nulls = 0;
for (let i = 0; i < sample.length; i += CHUNK) {
  const part = sample.slice(i, i + CHUNK);
  const rows = part.map(s => buildAnchoredRow({ ...s, teamStats: undefined }));
  const res = spawnSync('python3', [script, '{}', 'PTS', modelsDir, '', JSON.stringify(rows)], { encoding: 'utf8', maxBuffer: 64 * 1024 * 1024 });
  if (res.status !== 0) { console.error(res.stderr); process.exit(2); }
  const out = JSON.parse(res.stdout);
  if (!Array.isArray(out.anchored)) { console.error('no anchored output', res.stdout.slice(0, 300)); process.exit(2); }
  out.anchored.forEach((p, j) => {
    const e = part[j].p;
    if (p == null) { nulls++; return; }
    const d = Math.abs(p - e);
    if (d > worst) worst = d;
    n++;
  });
}
console.log(`rows ${sample.length}; compared ${n}; null ${nulls}; max |bridge - research| = ${worst.toExponential(3)}`);
process.exit(worst < 1e-6 && nulls === 0 ? 0 : 1);
