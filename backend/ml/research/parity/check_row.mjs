// Parity check: ml/anchoredRow.js (buildAnchoredRow) vs the research columns in dataset_plus.pkl.
//   node ml/research/parity/check_row.mjs /path/sample.json
import fs from 'fs';
import { buildAnchoredRow } from '../../anchoredRow.js';

const sample = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const keys = Object.keys(sample[0].expected);
const mism = Object.fromEntries(keys.map(k => [k, 0]));
const comp = Object.fromEntries(keys.map(k => [k, 0]));
const examples = {};
for (const s of sample) {
  const row = buildAnchoredRow({ ...s, teamStats: undefined });
  for (const k of keys) {
    const e = s.expected[k];
    const g = row[k];
    if (e == null && g == null) continue;
    comp[k]++;
    const same = typeof e === 'string' || typeof g === 'string' ? e === g : (e != null && g != null && Math.abs(e - g) < 1e-6);
    if (!same) {
      mism[k]++;
      if (!examples[k]) examples[k] = { player: s.playerName, prop: s.prop, night: s.night, line: s.line, expected: e, got: g };
    }
  }
}
console.log(`rows ${sample.length}`);
for (const k of keys) console.log(`${k.padEnd(32)} compared ${String(comp[k]).padStart(5)}  mismatches ${mism[k]}`);
for (const [k, ex] of Object.entries(examples)) console.log('example', k, JSON.stringify(ex));
process.exit(Object.values(mism).reduce((a, b) => a + b, 0) === 0 ? 0 : 1);
