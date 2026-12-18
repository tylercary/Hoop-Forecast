import test from 'node:test';
import assert from 'node:assert/strict';
import { gamesFromOddsEvents, staleScoreboard, STALE_SCOREBOARD_MAX_MS } from '../services/scheduleFallbackService.js';

const now = Date.parse('2026-12-17T02:00:00Z');
const events = [
  { id: 'a1', commence_time: '2026-12-17T03:10:00Z', home_team: 'Los Angeles Lakers', away_team: 'Boston Celtics' },
  { id: 'b2', commence_time: '2026-12-17T00:30:00Z', home_team: 'Houston Rockets', away_team: 'Milwaukee Bucks' },
  { id: 'c3', commence_time: '2026-12-16T22:00:00Z', home_team: 'New York Knicks', away_team: 'Miami Heat' },
  { id: 'bad', commence_time: '2026-12-17T03:10:00Z', home_team: null, away_team: 'X' },
];

test('odds events become game cards with the ESPN route shape, live first', () => {
  const games = gamesFromOddsEvents(events, now);
  assert.deepEqual(games.map(g => g.id), ['b2', 'a1', 'c3']);
  assert.deepEqual(games.map(g => g.status), ['in_progress', 'scheduled', 'final']);
  const lal = games.find(g => g.id === 'a1');
  assert.equal(lal.homeTeam.abbreviation, 'LAL');
  assert.equal(lal.awayTeam.abbreviation, 'BOS');
  assert.equal(lal.shortName, 'BOS @ LAL');
  assert.equal(lal.startTime, '2026-12-17T03:10:00.000Z');
  assert.equal(lal.source, 'odds_events');
  for (const g of games) for (const k of ['id', 'name', 'status', 'statusDetail', 'startTime', 'homeTeam', 'awayTeam']) assert.ok(k in g, k);
});

test('a recent ESPN scoreboard is reused, an old one is not', () => {
  const games = [{ id: '1', status: 'final' }];
  assert.equal(staleScoreboard({ games, fetchedAt: now - 60_000 }, now)[0].source, 'espn_stale');
  assert.equal(staleScoreboard({ games, fetchedAt: now - STALE_SCOREBOARD_MAX_MS - 1 }, now), null);
  assert.equal(staleScoreboard(null, now), null);
});

import { gameDetailFromOddsEvent, oddsBlockFromGameOdds } from '../services/scheduleFallbackService.js';

test('game detail from an odds event carries the detail route shape, consensus odds and injuries', () => {
  const gameOdds = {
    spread: { all_bookmakers: [{ home_spread: -3.5, home_odds: -110, away_odds: -110 }, { home_spread: -4, home_odds: -105, away_odds: -115 }, { home_spread: -3.5, home_odds: -112, away_odds: -108 }] },
    totals: { all_bookmakers: [{ line: 228.5 }, { line: 229.5 }] },
    moneyline: { all_bookmakers: [{ home_odds: -160, away_odds: 140 }] }
  };
  const injuries = { playerTeamInjuries: [{ playerName: 'A. Guard', structuredStatus: 'out', reason: 'Knee' }], opponentInjuries: [] };
  const g = gameDetailFromOddsEvent(events[0], { gameOdds, matchupInjuries: injuries }, now);
  assert.equal(g.status, 'scheduled');
  assert.equal(g.homeTeam.abbreviation, 'LAL');
  assert.deepEqual(g.boxScore, { homeTeam: null, awayTeam: null });
  assert.equal(g.odds.spread, -3.5);
  assert.equal(g.odds.overUnder, 229);
  assert.equal(g.odds.homeMoneyLine, -160);
  assert.equal(g.odds.details, 'LAL -3.5');
  assert.equal(g.injuries.LAL[0].name, 'A. Guard');
  assert.equal(g.injuries.LAL[0].status, 'out');
  assert.deepEqual(g.injuries.BOS, []);
  assert.equal(g.leaders && Object.keys(g.leaders).length, 0);
  assert.equal(oddsBlockFromGameOdds(null, 'LAL'), null);
  assert.equal(oddsBlockFromGameOdds({ spread: { all_bookmakers: [] } }, 'LAL'), null);
});

import { todaysOddsEvents, easternGameDay } from '../services/scheduleFallbackService.js';

test("today's odds events keep only the current Eastern game day, else the next one", () => {
  // 2026-12-18T00:10Z is the evening of Dec 17 in New York; 2026-12-19T00:10Z is Dec 18
  const tonight = { id: 'a', commence_time: '2026-12-18T00:10:00Z', home_team: 'X', away_team: 'Y' };
  const lateTonight = { id: 'b', commence_time: '2026-12-18T03:10:00Z', home_team: 'X', away_team: 'Y' };
  const tomorrow = { id: 'c', commence_time: '2026-12-19T00:10:00Z', home_team: 'X', away_team: 'Y' };
  const at = Date.parse('2026-12-17T23:00:00Z');
  assert.equal(easternGameDay(at), '2026-12-17');
  assert.deepEqual(todaysOddsEvents([tomorrow, lateTonight, tonight], at).map(e => e.id), ['b', 'a']);
  // After the last game of the day has started, today's games still list (they are in progress/final)
  assert.deepEqual(todaysOddsEvents([tomorrow, lateTonight, tonight], Date.parse('2026-12-18T04:00:00Z')).map(e => e.id), ['b', 'a']);
  // A quiet day falls through to the next game day
  assert.deepEqual(todaysOddsEvents([tomorrow], at).map(e => e.id), ['c']);
  assert.deepEqual(todaysOddsEvents([], at), []);
});
