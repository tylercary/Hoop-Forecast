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
