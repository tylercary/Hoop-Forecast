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

/** Calendar date of a timestamp in US Eastern time (the NBA's game day), as YYYY-MM-DD. */
export function easternGameDay(ms) {
  return new Intl.DateTimeFormat('en-CA', { timeZone: 'America/New_York', year: 'numeric', month: '2-digit', day: '2-digit' }).format(new Date(ms));
}

/**
 * The events on today's game day (Eastern), as ESPN's scoreboard would list
 * them. The odds slate spans ~36 hours, so without this tomorrow's games show
 * under today. When nothing is left today, the next game day's events.
 */
export function todaysOddsEvents(events, now = Date.now()) {
  const dated = (Array.isArray(events) ? events : [])
    .map(e => ({ e, tip: new Date(e?.commence_time).getTime() }))
    .filter(x => Number.isFinite(x.tip));
  if (!dated.length) return [];
  const today = easternGameDay(now);
  const todays = dated.filter(x => easternGameDay(x.tip) === today);
  if (todays.length) return todays.map(x => x.e);
  const nextDay = easternGameDay(Math.min(...dated.filter(x => x.tip > now).map(x => x.tip)));
  return dated.filter(x => easternGameDay(x.tip) === nextDay).map(x => x.e);
}

/** The last good scoreboard when it is younger than STALE_SCOREBOARD_MAX_MS, else null. */
export function staleScoreboard(lastGood, now = Date.now()) {
  if (!lastGood || !Array.isArray(lastGood.games) || !Number.isFinite(lastGood.fetchedAt)) return null;
  if (now - lastGood.fetchedAt > STALE_SCOREBOARD_MAX_MS) return null;
  return lastGood.games.map(g => ({ ...g, source: 'espn_stale' }));
}

function median(values) {
  const v = values.map(Number).filter(Number.isFinite).sort((a, b) => a - b);
  if (!v.length) return null;
  const mid = Math.floor(v.length / 2);
  return v.length % 2 ? v[mid] : (v[mid - 1] + v[mid]) / 2;
}

/** The ESPN-style `odds` block from a getGameOdds result (consensus = median across books), or null. */
export function oddsBlockFromGameOdds(gameOdds, homeAbbrev) {
  if (!gameOdds) return null;
  const spread = median((gameOdds.spread?.all_bookmakers || []).map(b => b.home_spread));
  const total = median((gameOdds.totals?.all_bookmakers || []).map(b => b.line));
  const homeMl = median((gameOdds.moneyline?.all_bookmakers || []).map(b => b.home_odds));
  const awayMl = median((gameOdds.moneyline?.all_bookmakers || []).map(b => b.away_odds));
  if (spread == null && total == null && homeMl == null) return null;
  const details = spread == null ? '' : spread === 0 ? 'PK' : `${homeAbbrev} ${spread > 0 ? '+' : ''}${spread}`;
  return {
    provider: 'Consensus',
    details,
    spread: spread ?? 0,
    overUnder: total ?? 0,
    homeSpreadOdds: median((gameOdds.spread?.all_bookmakers || []).map(b => b.home_odds)) ?? 0,
    awaySpreadOdds: median((gameOdds.spread?.all_bookmakers || []).map(b => b.away_odds)) ?? 0,
    homeMoneyLine: homeMl ?? 0,
    awayMoneyLine: awayMl ?? 0
  };
}

/** Injury lists ({ playerTeamInjuries, opponentInjuries } from injuryService) in the detail route's shape, by team. */
export function injuriesByTeam(matchupInjuries, homeAbbrev, awayAbbrev) {
  const map = (list) => (Array.isArray(list) ? list : []).map(inj => ({
    name: inj.playerName || inj.name || '',
    id: inj.playerId || inj.id || '',
    position: inj.position || '',
    status: inj.status || inj.structuredStatus || '',
    description: inj.reason || inj.description || '',
    detail: inj.detail || ''
  }));
  if (!matchupInjuries) return {};
  return { [homeAbbrev]: map(matchupInjuries.playerTeamInjuries), [awayAbbrev]: map(matchupInjuries.opponentInjuries) };
}

/**
 * Game detail (GET /api/games/:id shape) from an Odds API event when ESPN is
 * unreachable: header, consensus odds and injuries; no box score, team stats,
 * leaders or article (those only exist at ESPN).
 */
export function gameDetailFromOddsEvent(event, { gameOdds = null, matchupInjuries = null } = {}, now = Date.now()) {
  const [card] = gamesFromOddsEvents([event], now);
  if (!card) return null;
  const home = card.homeTeam.abbreviation;
  const away = card.awayTeam.abbreviation;
  return {
    ...card,
    boxScore: { homeTeam: null, awayTeam: null },
    teamStats: {},
    injuries: injuriesByTeam(matchupInjuries, home, away),
    predictor: null,
    odds: oddsBlockFromGameOdds(gameOdds, home),
    leaders: {},
    article: null
  };
}
