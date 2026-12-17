/**
 * One row for a market-anchored pick model, with exactly the column names and
 * definitions of the research dataset (backend/ml/research/build_dataset.py +
 * extra_features.py), so a model fitted there scores the same numbers live.
 *
 * Groups:
 *   identity   player_name, prop_type, line, night, team
 *   fv_*       the stored feature vector (mlPredictionService.buildMLFeatures)
 *   mkt_*      pick-time market summary (marketFeatureService.summarizeBooks)
 *   ctx_*      edge context (opponent allowances, home, spread, absences)
 *   model_value, p_mkt, odds_over/under, price_over/under (implied, with vig), priced
 *   stat_*, gap_*            the prop's own averages and their gap to the line
 *   availability             availabilityService (days since last played, games missed, ...)
 *   mkt_gap_mean, pinnacle_gap, has_pinnacle, is_dfs_book, first_*, hours_first_to_tip
 *   zero_heavy, line_bucket
 * Unknown values are null (NaN in the research frame).
 */

import { availabilityFeatures, AVAILABILITY_KEYS } from '../services/availabilityService.js';

export const PARTS = {
  points: ['pts'], rebounds: ['reb'], assists: ['ast'], threes: ['threes'],
  pra: ['pts', 'reb', 'ast'], pr: ['pts', 'reb'], pa: ['pts', 'ast'], ra: ['reb', 'ast']
};
export const PROPS = Object.keys(PARTS);
export const MARKET_KEYS = ['line', 'bookmaker_key', 'over_odds', 'under_odds', 'over_prob_novig', 'n_books_priced',
  'line_min', 'line_max', 'line_spread', 'line_mean', 'n_books', 'pinnacle_line'];
const DFS_BOOKS = new Set(['prizepicks', 'underdog', 'pick6']);
const LINE_BINS = [2.5, 5.5, 9.5, 14.5, 19.5, 24.5, 29.5];
const LINE_LABELS = ['<=2.5', '3-5.5', '6-9.5', '10-14.5', '15-19.5', '20-24.5', '25-29.5', '30+'];
const ZERO_HEAVY_PROPS = new Set(['threes', 'assists', 'rebounds']);

export const num = (v) => {
  if (v == null || v === '') return null;
  const n = typeof v === 'boolean' ? (v ? 1 : 0) : Number(v);
  return Number.isFinite(n) ? n : null;
};

/** Implied probability (with vig) of American odds, or null. */
export function impliedProb(odds) {
  const o = num(odds);
  if (o == null || o === 0) return null;
  return o < 0 ? -o / (-o + 100) : 100 / (o + 100);
}

function sumParts(fv, prop, template, how = 'sum') {
  const parts = PARTS[prop];
  if (!parts) return null;
  let acc = 0;
  for (const p of parts) {
    const v = num(fv[template.replace('{p}', p)]);
    if (v == null) return null; // every part must be present (min_count = n parts)
    acc += how === 'sum' ? v : v * v;
  }
  return how === 'sum' ? acc : Math.sqrt(acc);
}

export function lineBucket(line) {
  const l = num(line);
  if (l == null || l < 0) return null;
  for (let i = 0; i < LINE_BINS.length; i++) if (l <= LINE_BINS[i]) return LINE_LABELS[i];
  return LINE_LABELS[LINE_LABELS.length - 1];
}

function hoursBetween(fromIso, toIso) {
  const a = Date.parse(fromIso || '');
  const b = Date.parse(toIso || '');
  if (!Number.isFinite(a) || !Number.isFinite(b)) return null;
  return (b - a) / 3600000;
}

/**
 * @param {object} input
 * @param {string} input.playerName
 * @param {string} input.prop            points | rebounds | assists | threes | pra | pr | pa | ra
 * @param {number} input.line
 * @param {string} input.night           upcoming game's UTC date (YYYY-MM-DD or ISO)
 * @param {string|null} [input.team]     player's team abbreviation
 * @param {object} input.featureVector   buildMLFeatures output (keys without the fv_ prefix)
 * @param {object|null} [input.market]   summarizeBooks output
 * @param {object|null} [input.edgeContext]
 * @param {number|null} [input.modelValue]  per-prop regressor projection
 * @param {Array} [input.games]          player's game log for availabilityService (ignored when
 *                                       input.availability is given)
 * @param {object} [input.availability]  precomputed availabilityFeatures output
 * @param {object|null} [input.first]    first prediction of this row when revised:
 *                                       { betting_line, over_probability, at }
 * @param {string|null} [input.createdAt]
 * @param {string|null} [input.commenceTime]
 * @param {object} [input.teamStats]     loadTeamGameStats() output (tests)
 */
export function buildAnchoredRow(input) {
  const { playerName, prop, night, team = null, featureVector = {}, market = null, edgeContext = null,
    modelValue = null, games = null, first = null, createdAt = null, commenceTime = null, teamStats } = input;
  const line = num(input.line);
  const row = { player_name: playerName, prop_type: prop, line, night: night ? String(night).slice(0, 10) : null, team: team || null };
  const fv = featureVector || {};
  for (const [k, v] of Object.entries(fv)) row[`fv_${k}`] = num(v);

  row.mkt_present = market ? 1 : 0;
  for (const k of MARKET_KEYS) {
    const v = market ? market[k] : null;
    row[`mkt_${k}`] = k === 'bookmaker_key' ? (v ?? null) : num(v);
  }
  for (const [k, v] of Object.entries(edgeContext || {})) {
    row[`ctx_${k}`] = k === 'opponent' || k === 'game_date' ? (v ?? null) : num(v);
  }
  row.model_value = num(modelValue);
  row.p_mkt = row.mkt_over_prob_novig;
  row.odds_over = row.mkt_over_odds;
  row.odds_under = row.mkt_under_odds;
  row.price_over = impliedProb(row.odds_over);
  row.price_under = impliedProb(row.odds_under);
  row.priced = row.p_mkt != null && row.odds_over != null && row.odds_under != null ? 1 : 0;

  const safeDiv = (a) => (a == null || line == null || Math.abs(line) <= 1e-9 ? null : (a - line) / line);
  row.stat_avg_3 = sumParts(fv, prop, '{p}_avg_3');
  row.stat_avg_5 = sumParts(fv, prop, '{p}_avg_5');
  row.stat_avg_10 = sumParts(fv, prop, '{p}_avg_10');
  row.stat_avg_season = sumParts(fv, prop, '{p}_avg_season');
  row.stat_std_10 = sumParts(fv, prop, '{p}_std_10', 'rss');
  row.cur_season_stat_avg = sumParts(fv, prop, 'cur_season_{p}_avg');
  const min10 = num(fv.min_avg_10);
  row.stat_per_min_10 = row.stat_avg_10 != null && min10 != null && min10 > 0 ? row.stat_avg_10 / min10 : null;
  const min3 = num(fv.min_avg_3);
  row.proj_minutes_rate = row.stat_per_min_10 != null && min3 != null ? min3 * row.stat_per_min_10 : null;
  row.gap_avg3 = safeDiv(row.stat_avg_3);
  row.gap_avg5 = safeDiv(row.stat_avg_5);
  row.gap_avg10 = safeDiv(row.stat_avg_10);
  row.gap_season = safeDiv(row.stat_avg_season);
  row.gap_cur_season = safeDiv(row.cur_season_stat_avg);
  row.gap_model = safeDiv(row.model_value);
  row.gap_minutes_rate = safeDiv(row.proj_minutes_rate);

  const avail = input.availability || availabilityFeatures(games || [], row.night, { team, teamStats });
  for (const k of AVAILABILITY_KEYS) row[k] = avail[k] ?? null;
  row.team_resolved = avail.team_resolved ?? null;

  row.mkt_gap_mean = row.mkt_line_mean == null || line == null ? null : (line - row.mkt_line_mean) / line;
  row.pinnacle_gap = row.mkt_pinnacle_line == null || line == null ? null : (row.mkt_pinnacle_line - line) / line;
  row.has_pinnacle = row.mkt_pinnacle_line != null ? 1 : 0;
  const key = row.mkt_bookmaker_key != null ? String(row.mkt_bookmaker_key).toLowerCase() : null;
  const twoWay = row.mkt_over_odds != null && row.mkt_under_odds != null;
  const known = row.mkt_present === 1 || key != null || twoWay;
  row.is_dfs_book = known ? ((key != null && DFS_BOOKS.has(key)) || !twoWay ? 1 : 0) : null;
  row.first_line = first ? num(first.betting_line) : null;
  row.first_gap = row.first_line == null || line == null ? null : (row.first_line - line) / line;
  row.first_p = first && num(first.over_probability) != null ? num(first.over_probability) / 100 : null;
  row.hours_first_to_tip = hoursBetween((first && first.at) || createdAt, commenceTime);
  row.hours_first_to_stored = null;
  row.zero_heavy = ZERO_HEAVY_PROPS.has(prop) && line != null && line <= 2.5 ? 1 : 0;
  row.line_bucket = lineBucket(line);
  return row;
}
