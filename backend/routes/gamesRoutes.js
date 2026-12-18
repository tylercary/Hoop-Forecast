import express from 'express';
import axios from 'axios';
import NodeCache from 'node-cache';
import { mapEspnToNbaAbbrev } from '../services/nbaApiService.js';
import { getGameOdds } from '../services/oddsService.js';
import { predictGameOutcome } from '../services/gameOutcomePredictionService.js';
import { storeGamePrediction } from '../services/gamePredictionTrackingService.js';
import { getUpcomingEvents } from '../services/oddsEventCache.js';
import { gamesFromOddsEvents, todaysOddsEvents, staleScoreboard, gameDetailFromOddsEvent, STALE_SCOREBOARD_MAX_MS } from '../services/scheduleFallbackService.js';
import { getMatchupInjuries } from '../services/injuryService.js';
import { getTeamAbbrevFromFullName } from '../services/teamMappingService.js';

const router = express.Router();

const scoreboardCache = new NodeCache({ stdTTL: 30, useClones: false });
// The last scoreboard ESPN answered with, served (marked stale) when ESPN
// fails; see services/scheduleFallbackService.js
let lastGoodScoreboard = null;
// Last good detail per game id (same purpose), and the odds event behind an id
const lastGoodDetail = new Map();
async function oddsEventById(gameId) {
  const events = await getUpcomingEvents();
  return (events || []).find(e => String(e.id) === String(gameId)) || null;
}
const gameDetailCache = new NodeCache({ stdTTL: 30, useClones: false });

// ESPN_SITE_API_BASE overrides the host (tests point it at a dead port to exercise the fallbacks)
const ESPN_BASE = process.env.ESPN_SITE_API_BASE || 'https://site.api.espn.com/apis/site/v2/sports/basketball/nba';
const ESPN_HEADERS = {
  'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36',
  'Accept': 'application/json'
};

function mapStatus(espnStatus) {
  const name = espnStatus?.type?.name || '';
  if (name === 'STATUS_SCHEDULED') return 'scheduled';
  if (name === 'STATUS_FINAL' || espnStatus?.type?.completed) return 'final';
  if (name === 'STATUS_POSTPONED') return 'postponed';
  return 'in_progress';
}

function formatGame(event) {
  const competition = event.competitions?.[0];
  if (!competition) return null;

  const status = competition.status || event.status;
  const competitors = competition.competitors || [];
  const home = competitors.find(c => c.homeAway === 'home');
  const away = competitors.find(c => c.homeAway === 'away');

  const formatTeam = (team) => {
    if (!team) return null;
    const abbrev = mapEspnToNbaAbbrev(team.team?.abbreviation);
    return {
      abbreviation: abbrev,
      displayName: team.team?.displayName || '',
      shortName: team.team?.shortDisplayName || '',
      logo: team.team?.logo || '',
      score: team.score || '0',
      record: team.records?.[0]?.summary || '',
      id: team.team?.id || ''
    };
  };

  return {
    id: event.id,
    name: event.name || '',
    shortName: event.shortName || '',
    status: mapStatus(status),
    statusDetail: status?.type?.shortDetail || status?.type?.detail || '',
    period: status?.period || 0,
    clock: status?.displayClock || '',
    startTime: event.date || competition.date || '',
    venue: competition.venue?.fullName || '',
    homeTeam: formatTeam(home),
    awayTeam: formatTeam(away),
    broadcasts: competition.broadcasts?.[0]?.names || []
  };
}

/**
 * GET /api/games/today
 */
router.get('/today', async (req, res) => {
  try {
    const cached = scoreboardCache.get('today');
    if (cached) return res.json(cached);

    const { data } = await axios.get(`${ESPN_BASE}/scoreboard`, {
      headers: ESPN_HEADERS,
      timeout: 10000
    });

    const games = (data.events || [])
      .map(formatGame)
      .filter(Boolean)
      .sort((a, b) => {
        const order = { in_progress: 0, scheduled: 1, final: 2, postponed: 3 };
        return (order[a.status] ?? 9) - (order[b.status] ?? 9);
      });

    scoreboardCache.set('today', games);
    lastGoodScoreboard = { games, fetchedAt: Date.now() };
    res.json(games);
  } catch (err) {
    // ESPN is unreachable from production at times (while it answers from
    // elsewhere). Fall back to the last good scoreboard, then to the Odds API
    // slate the server already holds, so the games page still renders.
    console.error('[Games] Scoreboard fetch failed:', err.response?.status || '', err.message);
    const stale = staleScoreboard(lastGoodScoreboard);
    if (stale) return res.json(stale);
    try {
      const games = gamesFromOddsEvents(todaysOddsEvents(await getUpcomingEvents()));
      if (games.length) {
        scoreboardCache.set('today', games);
        return res.json(games);
      }
    } catch (fallbackErr) {
      console.error('[Games] Odds slate fallback failed:', fallbackErr.message);
    }
    res.status(500).json({ error: 'Failed to fetch games' });
  }
});

/**
 * GET /api/games/:gameId
 */
router.get('/:gameId', async (req, res) => {
  const { gameId } = req.params;
  try {
    const cached = gameDetailCache.get(gameId);
    if (cached) return res.json(cached);

    const { data } = await axios.get(`${ESPN_BASE}/summary`, {
      params: { event: gameId },
      headers: ESPN_HEADERS,
      timeout: 10000
    });

    // Base game info from header
    const event = data.header?.competitions?.[0];
    const status = event?.status;
    const competitors = event?.competitors || [];
    const home = competitors.find(c => c.homeAway === 'home');
    const away = competitors.find(c => c.homeAway === 'away');

    const formatTeamHeader = (team) => {
      if (!team) return null;
      const abbrev = mapEspnToNbaAbbrev(team.team?.abbreviation);
      return {
        abbreviation: abbrev,
        displayName: team.team?.displayName || '',
        shortName: team.team?.shortDisplayName || '',
        logo: team.team?.logo || '',
        score: team.score || '0',
        record: team.record?.[0]?.summary || '',
        id: team.team?.id || ''
      };
    };

    // Parse box score
    const boxScore = { homeTeam: null, awayTeam: null };
    const boxData = data.boxscore?.players || [];

    for (const teamBox of boxData) {
      const teamAbbrev = mapEspnToNbaAbbrev(teamBox.team?.abbreviation);
      const isHome = home?.team?.abbreviation === teamBox.team?.abbreviation;
      const side = isHome ? 'homeTeam' : 'awayTeam';

      const stats = teamBox.statistics?.[0];
      if (!stats) continue;

      const labels = stats.labels || [];
      const players = (stats.athletes || []).map(athlete => {
        const row = {};
        row.name = athlete.athlete?.displayName || '';
        row.shortName = athlete.athlete?.shortDisplayName || '';
        row.id = athlete.athlete?.id || '';
        row.position = athlete.athlete?.position?.abbreviation || '';
        row.starter = athlete.starter || false;

        (athlete.stats || []).forEach((val, i) => {
          const label = (labels[i] || '').toLowerCase();
          row[label] = val;
        });
        return row;
      });

      const totals = {};
      (stats.totals || []).forEach((val, i) => {
        const label = (labels[i] || '').toLowerCase();
        totals[label] = val;
      });

      boxScore[side] = {
        abbreviation: teamAbbrev,
        displayName: teamBox.team?.displayName || '',
        players,
        totals
      };
    }

    // Team stats from boxscore
    const teamStats = {};
    for (const teamBox of data.boxscore?.teams || []) {
      const abbrev = mapEspnToNbaAbbrev(teamBox.team?.abbreviation);
      const stats = {};
      for (const s of teamBox.statistics || []) {
        stats[s.name || s.label] = { value: s.displayValue || '', label: s.label || '' };
      }
      teamStats[abbrev] = stats;
    }

    // Injuries
    const injuries = {};
    for (const teamInj of data.injuries || []) {
      const abbrev = mapEspnToNbaAbbrev(teamInj.team?.abbreviation);
      injuries[abbrev] = (teamInj.injuries || []).map(inj => ({
        name: inj.athlete?.displayName || '',
        id: inj.athlete?.id || '',
        position: inj.athlete?.position?.abbreviation || '',
        status: inj.status || '',
        description: inj.type?.description || '',
        detail: inj.details?.detail || ''
      }));
    }

    // Predictor (win probability)
    const predictor = data.predictor ? {
      homeWinPct: parseFloat(data.predictor.homeTeam?.gameProjection) || 50,
      awayWinPct: parseFloat(data.predictor.awayTeam?.gameProjection) || 50
    } : null;

    // Game odds from pickcenter
    const pick = data.pickcenter?.[0];
    const odds = pick ? {
      provider: pick.provider?.name || '',
      details: pick.details || '',
      spread: pick.spread || 0,
      overUnder: pick.overUnder || 0,
      homeSpreadOdds: pick.homeTeamOdds?.spreadOdds || 0,
      awaySpreadOdds: pick.awayTeamOdds?.spreadOdds || 0,
      homeMoneyLine: pick.homeTeamOdds?.moneyLine || 0,
      awayMoneyLine: pick.awayTeamOdds?.moneyLine || 0
    } : null;

    // Team leaders — summary endpoint has them for live/final games,
    // but for scheduled games the arrays are empty so we fall back to scoreboard data
    const leaders = {};
    for (const teamLeaders of data.leaders || []) {
      const abbrev = mapEspnToNbaAbbrev(teamLeaders.team?.abbreviation);
      const parsed = (teamLeaders.leaders || [])
        .filter(cat => cat.leaders?.length > 0)
        .map(cat => ({
          category: cat.displayName || '',
          leader: {
            name: cat.leaders[0]?.athlete?.displayName || '',
            shortName: cat.leaders[0]?.athlete?.shortDisplayName || '',
            headshot: cat.leaders[0]?.athlete?.headshot?.href || '',
            value: cat.leaders[0]?.displayValue || '',
            id: cat.leaders[0]?.athlete?.id || ''
          }
        }));
      if (parsed.length > 0) leaders[abbrev] = parsed;
    }

    // Fallback: fetch leaders from scoreboard for scheduled games
    if (Object.keys(leaders).length === 0) {
      try {
        const { data: sbData } = await axios.get(`${ESPN_BASE}/scoreboard`, {
          headers: ESPN_HEADERS,
          timeout: 8000
        });
        const sbEvent = (sbData.events || []).find(e => e.id === gameId);
        const sbComp = sbEvent?.competitions?.[0];
        if (sbComp) {
          for (const competitor of sbComp.competitors || []) {
            const abbrev = mapEspnToNbaAbbrev(competitor.team?.abbreviation);
            const parsed = (competitor.leaders || [])
              .filter(cat => cat.leaders?.length > 0)
              .map(cat => ({
                category: cat.displayName || '',
                leader: {
                  name: cat.leaders[0]?.athlete?.displayName || '',
                  shortName: cat.leaders[0]?.athlete?.shortDisplayName || '',
                  headshot: cat.leaders[0]?.athlete?.headshot || '',
                  value: cat.leaders[0]?.displayValue || '',
                  id: cat.leaders[0]?.athlete?.id || ''
                }
              }));
            if (parsed.length > 0) leaders[abbrev] = parsed;
          }
        }
      } catch (e) {
        console.error('[Games] Fallback leaders fetch failed:', e.message);
      }
    }

    // Article preview
    const article = data.article ? {
      headline: data.article.headline || '',
      description: data.article.description || ''
    } : null;

    const game = {
      id: gameId,
      name: data.header?.gameNote || `${away?.team?.displayName || ''} @ ${home?.team?.displayName || ''}`,
      status: mapStatus(status),
      statusDetail: status?.type?.shortDetail || '',
      period: status?.period || 0,
      clock: status?.displayClock || '',
      startTime: event?.date || '',
      venue: data.gameInfo?.venue?.fullName || '',
      homeTeam: formatTeamHeader(home),
      awayTeam: formatTeamHeader(away),
      broadcasts: event?.broadcasts?.[0]?.names || [],
      boxScore,
      teamStats,
      injuries,
      predictor,
      odds,
      leaders,
      article
    };

    gameDetailCache.set(gameId, game);
    lastGoodDetail.set(gameId, { game, fetchedAt: Date.now() });
    res.json(game);
  } catch (err) {
    console.error('[Games] Game detail fetch failed:', err.response?.status || '', err.message);
    // ESPN unreachable (see /today): the last good detail, else the odds event
    // behind this id with consensus odds and the injury report
    const stale = lastGoodDetail.get(gameId);
    if (stale && Date.now() - stale.fetchedAt <= STALE_SCOREBOARD_MAX_MS) return res.json({ ...stale.game, source: 'espn_stale' });
    try {
      const event = await oddsEventById(gameId);
      if (event) {
        const [gameOdds, matchupInjuries] = await Promise.all([
          getGameOdds(event.home_team, event.away_team).catch(() => null),
          (async () => {
            const home = getTeamAbbrevFromFullName(event.home_team);
            const away = getTeamAbbrevFromFullName(event.away_team);
            return home && away ? getMatchupInjuries(home, away, event.id).catch(() => null) : null;
          })()
        ]);
        const game = gameDetailFromOddsEvent(event, { gameOdds, matchupInjuries });
        if (game) {
          gameDetailCache.set(gameId, game);
          return res.json(game);
        }
      }
    } catch (fallbackErr) {
      console.error('[Games] Odds event detail fallback failed:', fallbackErr.message);
    }
    res.status(500).json({ error: 'Failed to fetch game details' });
  }
});

/**
 * GET /api/games/:gameId/matchup
 * Matchup analyzer: odds from all sportsbooks + game prediction
 */
router.get('/:gameId/matchup', async (req, res) => {
  try {
    const { gameId } = req.params;

    // First get the game info to know the teams: ESPN, else the odds event
    // behind the id (the games list is built from those when ESPN is down)
    let event = null;
    let homeAbbrev, awayAbbrev, homeFullName, awayFullName;
    try {
      const { data } = await axios.get(`${ESPN_BASE}/summary`, {
        params: { event: gameId },
        headers: ESPN_HEADERS,
        timeout: 10000
      });
      event = data.header?.competitions?.[0];
      const competitors = event?.competitors || [];
      const home = competitors.find(c => c.homeAway === 'home');
      const away = competitors.find(c => c.homeAway === 'away');
      homeAbbrev = mapEspnToNbaAbbrev(home?.team?.abbreviation);
      awayAbbrev = mapEspnToNbaAbbrev(away?.team?.abbreviation);
      homeFullName = home?.team?.displayName || '';
      awayFullName = away?.team?.displayName || '';
    } catch (espnErr) {
      const oddsEvent = await oddsEventById(gameId);
      if (!oddsEvent) throw espnErr;
      homeFullName = oddsEvent.home_team;
      awayFullName = oddsEvent.away_team;
      homeAbbrev = getTeamAbbrevFromFullName(homeFullName);
      awayAbbrev = getTeamAbbrevFromFullName(awayFullName);
      const tip = new Date(oddsEvent.commence_time).getTime();
      event = { status: { type: { name: Number.isFinite(tip) && tip > Date.now() ? 'STATUS_SCHEDULED' : 'STATUS_IN_PROGRESS' } }, date: oddsEvent.commence_time };
    }

    // Fetch odds first (sequential so prediction can use Vegas data)
    const odds = await getGameOdds(homeFullName, awayFullName);

    // Then run prediction with Vegas calibration
    const prediction = await predictGameOutcome(homeAbbrev, awayAbbrev, {
      vegasOdds: odds
    });

    // Store prediction for tracking (only for games that haven't started yet).
    // Storing in-progress or final games would leak post-tip-off information
    // back into the model via the bias-correction layer.
    const gameStatus = event?.status?.type?.name;
    const isUpcoming = gameStatus === 'STATUS_SCHEDULED' || gameStatus === 'STATUS_PRE_GAME';
    if (prediction && isUpcoming) {
      const gameDate = event?.date || '';
      storeGamePrediction(prediction, gameId, homeAbbrev, awayAbbrev, gameDate.split('T')[0]);
    }

    res.json({
      gameId,
      homeTeam: { abbreviation: homeAbbrev, displayName: homeFullName },
      awayTeam: { abbreviation: awayAbbrev, displayName: awayFullName },
      odds,
      prediction
    });
  } catch (err) {
    console.error('[Games] Matchup analyzer failed:', err.message);
    res.status(500).json({ error: 'Failed to fetch matchup data' });
  }
});

export { router as gamesRoutes };
