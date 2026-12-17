/**
 * Availability features for one player before one game: how long since he
 * last played, how many of his team's games he missed, whether he is a
 * returner. The sportsbook shades returners (players 8+ days off went under
 * 58% this season while the old model leaned over on them), and the game log
 * alone cannot tell an injury return from scheduled rest because ESPN logs
 * only list games with a stat line.
 *
 * Definitions mirror backend/ml/research/extra_features.py
 * (add_availability_features) exactly, so a model fitted on the research
 * dataset scores the same numbers live:
 *   days_since_last_played          night minus the date of the last game with minutes > 0 before night
 *   last_game_minutes               minutes in that game
 *   games_last_7d / games_last_14d  player games with minutes > 0 dated in [night-7, night) / [night-14, night)
 *   team_games_last_7d / _14d       the team's games in the same windows (team_game_stats.json)
 *   team_days_since_last_game       night minus the team's last game date before night
 *   games_missed_7d / _14d          max(0, team games - player games) in the window
 *   games_missed_since_last_played  team games dated strictly between the last played game and night
 *   returner_flag                   1 when days_since_last_played >= 8 or games_missed_14d >= 2
 *   season_games_played             logged games (any minutes) in the night's season (Jul-Jun) before night
 *   share_cur_season_10             share of the last 10 logged games before night that fall in that season
 * Every value is null when unknown. Dates are the UTC calendar dates the
 * store and ESPN use ("night" = next_game.date).
 */

import { loadTeamGameStats } from './teamContextService.js';

const DAY_MS = 86400000;

/** 'YYYY-MM-DD' (or any ISO timestamp) -> whole days since the epoch, or null. */
export function dayNumber(value) {
  if (value == null) return null;
  const s = String(value);
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(s);
  const t = m ? Date.UTC(Number(m[1]), Number(m[2]) - 1, Number(m[3])) : Date.parse(s);
  if (!Number.isFinite(t)) return null;
  return Math.floor(t / DAY_MS);
}

/** The July 1 that opens the season a day belongs to, as a day number. */
export function seasonStartDay(day) {
  const d = new Date(day * DAY_MS);
  const year = d.getUTCMonth() >= 6 ? d.getUTCFullYear() : d.getUTCFullYear() - 1;
  return dayNumber(`${year}-07-01`);
}

function minutesOf(g) {
  const raw = g.min ?? g.minutes ?? g.min_played ?? g.MIN;
  if (raw == null) return 0;
  if (typeof raw === 'number') return Number.isFinite(raw) ? raw : 0;
  const s = String(raw).trim();
  if (s.includes(':')) {
    const [mm, ss] = s.split(':').map(Number);
    return (mm || 0) + (ss || 0) / 60;
  }
  const n = parseFloat(s);
  return Number.isFinite(n) ? n : 0;
}

// Lower bound: first index with a[i] >= x (a sorted ascending)
function lowerBound(a, x) {
  let lo = 0, hi = a.length;
  while (lo < hi) { const mid = (lo + hi) >> 1; if (a[mid] < x) lo = mid + 1; else hi = mid; }
  return lo;
}
// Upper bound: first index with a[i] > x
function upperBound(a, x) {
  let lo = 0, hi = a.length;
  while (lo < hi) { const mid = (lo + hi) >> 1; if (a[mid] <= x) lo = mid + 1; else hi = mid; }
  return lo;
}

let _index = null;
let _indexFor = null;
/**
 * Team schedule index from the team box-score file: per team the sorted day
 * numbers of its games (two entries when a team played twice on one UTC
 * date), and (date|opponent) -> team for inferring a player's team from his
 * last game.
 */
export function teamScheduleIndex(data = loadTeamGameStats()) {
  if (_index && _indexFor === data) return _index;
  const seen = new Map(); // team -> Set('d|e')
  const days = new Map(); // team -> number[]
  const dateTeam = new Map(); // 'YYYY-MM-DD|OPP' -> team
  for (const block of Object.values(data?.seasons || {})) {
    for (const g of block?.games || []) {
      if (!g || !g.t || !g.d) continue;
      const day = dayNumber(g.d);
      if (day == null) continue;
      const key = `${g.d}|${g.e ?? ''}`;
      if (!seen.has(g.t)) { seen.set(g.t, new Set()); days.set(g.t, []); }
      if (seen.get(g.t).has(key)) continue;
      seen.get(g.t).add(key);
      days.get(g.t).push(day);
      if (g.o) dateTeam.set(`${String(g.d).slice(0, 10)}|${g.o}`, g.t);
    }
  }
  for (const arr of days.values()) arr.sort((a, b) => a - b);
  _index = { days, dateTeam };
  _indexFor = data;
  return _index;
}

export const AVAILABILITY_KEYS = ['days_since_last_played', 'last_game_minutes', 'games_last_7d', 'games_last_14d',
  'team_games_last_7d', 'team_games_last_14d', 'team_days_since_last_game', 'games_missed_7d', 'games_missed_14d',
  'games_missed_since_last_played', 'returner_flag', 'season_games_played', 'share_cur_season_10'];

/**
 * @param {Array} games        the player's game log (any order); each game has a date
 *                             (`date` / `game_date` / `d`), minutes (`minutes` / `min`) and
 *                             opponent abbreviation (`opponent` / `o`)
 * @param {string} night       the upcoming game's UTC date (YYYY-MM-DD or ISO timestamp)
 * @param {object} [options]   { team: player's team abbreviation (inferred from the last game when
 *                               missing), teamStats: loadTeamGameStats() output }
 * @returns {object} the AVAILABILITY_KEYS plus team_resolved (null when unknown)
 */
export function availabilityFeatures(games, night, { team = null, teamStats = undefined } = {}) {
  const out = Object.fromEntries(AVAILABILITY_KEYS.map(k => [k, null]));
  out.team_resolved = team || null;
  const nightDay = dayNumber(night);
  if (nightDay == null) return out;

  const rows = [];
  for (const g of games || []) {
    if (!g) continue;
    const day = dayNumber(g.date ?? g.game_date ?? g.d);
    if (day == null || day >= nightDay) continue; // strictly before night: never the night's own game
    rows.push({ day, min: minutesOf(g), opp: g.opponent ?? g.o ?? null, iso: new Date(day * DAY_MS).toISOString().slice(0, 10) });
  }
  rows.sort((a, b) => a.day - b.day);
  const n = rows.length;
  const days = rows.map(r => r.day);

  // A known player with no game before the night (season opener after a lost
  // year) has zero games in every window; an unknown log leaves them null.
  const hasLog = Array.isArray(games) && games.length > 0;
  if (hasLog) {
    const lo7 = lowerBound(days, nightDay - 7);
    const lo14 = lowerBound(days, nightDay - 14);
    const played = (from) => { let c = 0; for (let i = from; i < n; i++) if (rows[i].min > 0) c++; return c; };
    out.games_last_7d = played(lo7);
    out.games_last_14d = played(lo14);
    let last = -1;
    for (let i = n - 1; i >= 0; i--) if (rows[i].min > 0) { last = i; break; }
    if (last >= 0) {
      out.days_since_last_played = nightDay - rows[last].day;
      out.last_game_minutes = rows[last].min;
    }
    const seasonStart = seasonStartDay(nightDay);
    const sIdx = lowerBound(days, seasonStart);
    out.season_games_played = n - sIdx;
    const wLo = Math.max(n - 10, 0);
    const nWin = n - wLo;
    out.share_cur_season_10 = nWin > 0 ? (n - Math.max(sIdx, wLo)) / nWin : null;
  }

  const index = teamScheduleIndex(teamStats === undefined ? loadTeamGameStats() : teamStats);
  let resolved = team || null;
  if (!resolved && n) {
    const lastGame = rows[n - 1];
    if (lastGame.opp) resolved = index.dateTeam.get(`${lastGame.iso}|${lastGame.opp}`) || null;
  }
  out.team_resolved = resolved;
  const td = resolved ? index.days.get(resolved) : null;
  if (td && td.length) {
    const hiT = lowerBound(td, nightDay);
    out.team_games_last_7d = hiT - lowerBound(td, nightDay - 7);
    out.team_games_last_14d = hiT - lowerBound(td, nightDay - 14);
    out.team_days_since_last_game = hiT > 0 ? nightDay - td[hiT - 1] : null;
    if (out.days_since_last_played != null) {
      const lastPlayedDay = nightDay - out.days_since_last_played;
      out.games_missed_since_last_played = hiT - upperBound(td, lastPlayedDay);
    }
    if (out.games_last_7d != null) out.games_missed_7d = Math.max(out.team_games_last_7d - out.games_last_7d, 0);
    if (out.games_last_14d != null) out.games_missed_14d = Math.max(out.team_games_last_14d - out.games_last_14d, 0);
  }
  if (out.days_since_last_played != null || out.games_missed_14d != null) {
    out.returner_flag = (out.days_since_last_played != null && out.days_since_last_played >= 8) ||
      (out.games_missed_14d != null && out.games_missed_14d >= 2) ? 1 : 0;
  }
  return out;
}
