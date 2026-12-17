/**
 * Pick thresholds: the over probability at which the edge model turns a lean
 * into an OVER pick, and the one at or below which it becomes an UNDER pick.
 * Everything in between is shown as a lean.
 *
 * One place for the numbers so the prediction service, Best Bets and the
 * grading all agree. Override without a deploy through Railway variables:
 *   PICK_OVER_THRESHOLD   default 56
 *   PICK_UNDER_THRESHOLD  default 46
 * They are independent on purpose: the two sides have behaved differently
 * (unders calibrated, overs weaker) in both last season's held-out test and
 * the first live games, so the over bar may end up higher than 100 - under.
 *
 * The under bar moved from 44 to 46 on 2026-11-11. Graded Nov 1-8 (5,641
 * rows), unders the model put at 54-56% hit 58.1% (534 rows) while those at
 * 56% and up hit 52.8% (373 rows) and those at 62%+ hit 41%: a bigger gap
 * from the line is more often the book knowing something than the model.
 * At the old bar the picks ran 197/373; at this one they would have run
 * 507/907. The over bar is untouched because no over has qualified yet.
 */
function readThreshold(name, fallback, min, max) {
  const raw = process.env[name];
  const value = raw == null || raw === '' ? NaN : Number(raw);
  if (!Number.isFinite(value) || value < min || value > max) return fallback;
  return value;
}

export const PICK_OVER = readThreshold('PICK_OVER_THRESHOLD', 56, 50, 95);
export const PICK_UNDER = readThreshold('PICK_UNDER_THRESHOLD', 46, 5, 50);

// Games a player must have logged THIS season before the model issues picks
// on him; until then his props are shown as leans. Opening week 2026-27 the
// model's picks ran 49% (overs 47%) with no slice above break-even: last
// season's logs do not describe this season's roles yet. 0 disables.
//   EARLY_SEASON_MIN_GAMES  default 5
export const EARLY_SEASON_MIN_GAMES = readThreshold('EARLY_SEASON_MIN_GAMES', 5, 0, 30);

/**
 * Pick rule against the price. A side is a pick only when the model's
 * probability for it beats the implied probability of the price the books
 * post for that side by at least PICK_EDGE_MIN (a probability, so 0.02 is two
 * points: a 54% under against an under priced at -110, which needs 52.4%).
 * Measured against the price, not against 50: unders are usually priced as
 * favourites, so a 53% under at -120 (54.5% break-even) is not a bet.
 *   PICK_EDGE_MIN  default 0.02, Railway variable
 *
 * @param {number} overProbability  model P(over) in percent (0-100)
 * @param {object|null} market      marketFeatureService.summarizeBooks output
 *                                  ({ over_odds, under_odds } American, consensus at the line)
 * @param {number} [minEdge]
 * @returns {{ side: 'OVER'|'UNDER'|null, edge: number|null, price: number|null,
 *             edge_over: number|null, edge_under: number|null }}
 *   edge is the picked side's margin over its price (or the best side's margin
 *   when there is no pick); price is that side's implied probability with vig
 */
export const PICK_EDGE_MIN = readThreshold('PICK_EDGE_MIN', 0.02, 0, 0.5);

function impliedProb(odds) {
  const o = Number(odds);
  if (!Number.isFinite(o) || o === 0) return null;
  return o < 0 ? -o / (-o + 100) : 100 / (o + 100);
}

export function pickForPrice(overProbability, market, minEdge = PICK_EDGE_MIN) {
  const none = { side: null, edge: null, price: null, edge_over: null, edge_under: null };
  const p = Number(overProbability) / 100;
  if (!Number.isFinite(p) || p <= 0 || p >= 1) return none;
  const priceOver = impliedProb(market?.over_odds);
  const priceUnder = impliedProb(market?.under_odds);
  if (priceOver == null || priceUnder == null) return none; // DFS-only lines carry no two-way price
  const edgeOver = p - priceOver;
  const edgeUnder = (1 - p) - priceUnder;
  const r = (x) => Math.round(x * 10000) / 10000;
  if (edgeOver >= minEdge && edgeOver >= edgeUnder) {
    return { side: 'OVER', edge: r(edgeOver), price: r(priceOver), edge_over: r(edgeOver), edge_under: r(edgeUnder) };
  }
  if (edgeUnder >= minEdge) {
    return { side: 'UNDER', edge: r(edgeUnder), price: r(priceUnder), edge_over: r(edgeOver), edge_under: r(edgeUnder) };
  }
  const bestOver = edgeOver >= edgeUnder;
  return { side: null, edge: r(bestOver ? edgeOver : edgeUnder), price: r(bestOver ? priceOver : priceUnder), edge_over: r(edgeOver), edge_under: r(edgeUnder) };
}

/** OVER / UNDER / null for a calibrated over probability (0-100). */
export function pickFor(overProbability) {
  if (!Number.isFinite(overProbability)) return null;
  if (overProbability >= PICK_OVER) return 'OVER';
  if (overProbability <= PICK_UNDER) return 'UNDER';
  return null;
}
