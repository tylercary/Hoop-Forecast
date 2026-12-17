// Parity check: services/availabilityService.js vs the research features in dataset_plus.pkl.
//   node ml/research/parity/check_availability.mjs /path/sample.json
import fs from 'fs';
import { availabilityFeatures, AVAILABILITY_KEYS } from '../../../services/availabilityService.js';

const sample = JSON.parse(fs.readFileSync(process.argv[2], 'utf8'));
const mismatches = Object.fromEntries(AVAILABILITY_KEYS.map(k => [k, 0]));
const compared = Object.fromEntries(AVAILABILITY_KEYS.map(k => [k, 0]));
const examples = {};
let teamDiff = 0;
for (const row of sample) {
  const got = availabilityFeatures(row.games, row.night, { team: row.team });
  if ((got.team_resolved || null) !== (row.team_resolved || null)) teamDiff++;
  for (const k of AVAILABILITY_KEYS) {
    const e = row.expected[k];
    const g = got[k];
    if (e == null && g == null) continue;
    compared[k]++;
    const same = e != null && g != null && Math.abs(e - g) < 1e-6;
    if (!same) {
      mismatches[k]++;
      if (!examples[k]) examples[k] = { player: row.player_name, night: row.night, expected: e, got: g, team: row.team, team_resolved: row.team_resolved, got_team: got.team_resolved };
    }
  }
}
console.log(`rows ${sample.length}; team_resolved differs on ${teamDiff}`);
for (const k of AVAILABILITY_KEYS) console.log(`${k.padEnd(32)} compared ${String(compared[k]).padStart(5)}  mismatches ${mismatches[k]}`);
for (const [k, ex] of Object.entries(examples)) console.log('example', k, JSON.stringify(ex));
const total = Object.values(mismatches).reduce((a, b) => a + b, 0);
process.exit(total === 0 ? 0 : 1);
