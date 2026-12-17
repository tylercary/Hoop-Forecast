/**
 * Today's games without ESPN.
 *
 * The scoreboard route reads ESPN's public API, which production cannot
 * always reach (the request fails from Railway while it works elsewhere, so
 * the games page showed nothing and the uptime check failed). These helpers
 * build the same card shape from what the server already has: the Odds API
 * event list (teams and tip-off times for the current slate), with the last
 * good ESPN answer preferred when it is recent enough to still be right.
 */

import { getTeamAbbrevFromFullName } from './teamMappingService.js';

/** How long a stale ESPN scoreboard is still worth showing instead of the odds slate. */
export const STALE_SCOREBOARD_MAX_MS = 6 * 60 * 60 * 1000;
/** A game whose tip-off is this long past is treated as over when no score source exists. */
export const ASSUMED_GAME_LENGTH_MS = 3 * 60 * 60 * 1000;

function teamFromName(fullName) {
  const abbreviation = getTeamAbbrevFromFullName(fullName) || null;
  const name = String(fullName || '');
  return {
    abbreviation: abbreviation || name.slice(0, 3).toUpperCase(),
    displayName: name,
    shortName: name.split(' ').pop() || name,
    logo: '',
    score: '0',
    record: '',
    id: abbreviation || name
  };
}

/**
 * Game cards from Odds API events ({ id, commence_time, home_team, away_team }).
 * Scheduled until tip-off, in progress for ASSUMED_GAME_LENGTH_MS after it,
 * then final with no score (the source carries none). Sorted like the ESPN
 * route: live first, then scheduled, then final.
 */
export function gamesFromOddsEvents(events, now = Date.now()) {
  const order = { in_progress: 0, scheduled: 1, final: 2 };
  return (Array.isArray(events) ? events : [])
    .filter(e => e && e.home_team && e.away_team)
    .map(e => {
      const tip = new Date(e.commence_time).getTime();
      const status = !Number.isFinite(tip) || tip > now ? 'scheduled'
        : now - tip < ASSUMED_GAME_LENGTH_MS ? 'in_progress' : 'final';
      const home = teamFromName(e.home_team);
      const away = teamFromName(e.away_team);
      return {
        id: e.id,
        name: `${e.away_team} at ${e.home_team}`,
        shortName: `${away.abbreviation} @ ${home.abbreviation}`,
        status,
        statusDetail: status === 'in_progress' ? 'In progress' : status === 'final' ? 'Final' : '',
        period: 0,
        clock: '',
        startTime: Number.isFinite(tip) ? new Date(tip).toISOString() : '',
        venue: '',
        homeTeam: home,
        awayTeam: away,
        broadcasts: [],
        source: 'odds_events'
      };
    })
    .sort((a, b) => (order[a.status] ?? 9) - (order[b.status] ?? 9) || a.startTime.localeCompare(b.startTime));
}

/** The last good scoreboard when it is younger than STALE_SCOREBOARD_MAX_MS, else null. */
export function staleScoreboard(lastGood, now = Date.now()) {
  if (!lastGood || !Array.isArray(lastGood.games) || !Number.isFinite(lastGood.fetchedAt)) return null;
  if (now - lastGood.fetchedAt > STALE_SCOREBOARD_MAX_MS) return null;
  return lastGood.games.map(g => ({ ...g, source: 'espn_stale' }));
}
