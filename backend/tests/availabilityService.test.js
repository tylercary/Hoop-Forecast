import test from 'node:test';
import assert from 'node:assert/strict';
import { availabilityFeatures, dayNumber, seasonStartDay } from '../services/availabilityService.js';

const teamStats = {
  seasons: {
    '2026-27': {
      games: [
        { e: '1', d: '2026-11-01', t: 'LAL', o: 'BOS' }, { e: '1', d: '2026-11-01', t: 'BOS', o: 'LAL' },
        { e: '2', d: '2026-11-03', t: 'LAL', o: 'DEN' },
        { e: '3', d: '2026-11-05', t: 'LAL', o: 'PHX' },
        { e: '4', d: '2026-11-08', t: 'LAL', o: 'MIA' },
        { e: '5', d: '2026-11-10', t: 'LAL', o: 'DAL' }, // the night itself: never counted
      ],
    },
  },
};

test('day arithmetic', () => {
  assert.equal(dayNumber('2026-11-10') - dayNumber('2026-11-01'), 9);
  assert.equal(dayNumber('2026-11-10T02:30:00Z'), dayNumber('2026-11-10'));
  assert.equal(seasonStartDay(dayNumber('2026-11-10')), dayNumber('2026-07-01'));
  assert.equal(seasonStartDay(dayNumber('2027-03-01')), dayNumber('2026-07-01'));
  assert.equal(dayNumber('garbage'), null);
});

test('a player who played every team game is no returner', () => {
  const games = [
    { date: '2026-11-08', minutes: '31', opponent: 'MIA' },
    { date: '2026-11-05', minutes: '28', opponent: 'PHX' },
    { date: '2026-11-03', minutes: '33', opponent: 'DEN' },
    { date: '2026-11-01', minutes: '30', opponent: 'BOS' },
    { date: '2026-04-10', minutes: '30', opponent: 'BOS' }, // last season
  ];
  const f = availabilityFeatures(games, '2026-11-10', { team: 'LAL', teamStats });
  assert.equal(f.days_since_last_played, 2);
  assert.equal(f.last_game_minutes, 31);
  assert.equal(f.games_last_7d, 3); // Nov 3, 5, 8 (Nov 1 is outside [Nov 3, Nov 10))
  assert.equal(f.games_last_14d, 4);
  assert.equal(f.team_games_last_7d, 3);
  assert.equal(f.team_games_last_14d, 4);
  assert.equal(f.games_missed_7d, 0);
  assert.equal(f.games_missed_14d, 0);
  assert.equal(f.games_missed_since_last_played, 0);
  assert.equal(f.team_days_since_last_game, 2);
  assert.equal(f.returner_flag, 0);
  assert.equal(f.season_games_played, 4);
  assert.equal(f.share_cur_season_10, 0.8);
});

test('missing team games marks a returner even when the calendar gap is short', () => {
  const games = [
    { date: '2026-11-01', minutes: '30', opponent: 'BOS' },
    { date: '2026-11-03', minutes: '0', opponent: 'DEN' }, // garbage-time zero: not a played game
  ];
  const f = availabilityFeatures(games, '2026-11-10', { team: 'LAL', teamStats });
  assert.equal(f.days_since_last_played, 9);
  assert.equal(f.games_last_14d, 1);
  assert.equal(f.games_missed_14d, 3);
  assert.equal(f.games_missed_since_last_played, 3); // Nov 3, 5, 8
  assert.equal(f.returner_flag, 1);
});

test('the team is inferred from the last game when the caller does not know it', () => {
  const games = [{ date: '2026-11-08', minutes: '31', opponent: 'MIA' }];
  const f = availabilityFeatures(games, '2026-11-10', { teamStats });
  assert.equal(f.team_resolved, 'LAL');
  assert.equal(f.team_games_last_7d, 3);
});

test('unknown inputs stay null', () => {
  const f = availabilityFeatures([], '2026-11-10', { teamStats });
  assert.equal(f.days_since_last_played, null);
  assert.equal(f.returner_flag, null);
  assert.equal(f.team_resolved, null);
  const g = availabilityFeatures([{ date: '2026-11-08', minutes: '31' }], 'nope', { teamStats });
  assert.equal(g.games_last_7d, null);
});
