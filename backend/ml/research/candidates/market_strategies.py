"""Candidate MARKET_STRATEGIES: no player model; P(over) from market structure only.

    logit P(over) = a + b * logit(p_mkt) + market-structure terms         (harness.cluster_logit, Newton, tiny ridge)

Market-structure terms (all pre-tip, all from the mkt_* / first_* columns):
  cons     (consensus_of_other_books - line) / line, clipped to [-0.3, 0.3], 0 + missing flag when the stored book is
           the only book.  consensus_of_other_books = (mkt_line_mean * n_books - line) / (n_books - 1); mkt_line_mean
           includes the stored book, so this is the pick-time line of everybody else.  >0 = others sit above the line.
  pin      (mkt_pinnacle_line - line) clipped to [-2, 2], 0 + has-Pinnacle flag (Pinnacle present on ~16% of rows).
  move     line - first_line (how far the stored line moved from the first look), clipped to [-3, 3], 0 + flag.
  book     stored-book one-hots (fanduel, draftkings; everything else is the base) and a plus-money-under flag
           (price_under < 0.5, i.e. the under pays plus money) and a plus-money-over flag.
Rows without a two-way price (DFS books) get logit(p_mkt) = 0 plus a missing indicator, as in the references.

VARIANT selects the term set; thin wrapper modules market_strategies_v*.py set it so each variant keeps its own
results file.  The default is the variant chosen on dev (see reports/cand-market_strategies.md).
    v1: cons                     v2: cons + pin + move
    v3: book                     v4: cons + pin + move + book
    v0: market refit only (sanity; equals the harness's internal market-only refit on priced rows)
    v5: UNFITTED shift, p_hat = expit(logit(p_mkt) + 2.0 * cons_gap): take the other books' line half-way at face
        value (a 1-point gap on a 20.5 points line is ~0.14 sd ~ 0.23 logit, i.e. ~4.7 per unit of relative gap;
        2.0 is half of that).  Nothing is estimated; it measures what trusting the consensus over the stored book costs.
"""
import numpy as np

import harness

VARIANT = 'v1'
TERMS = {'v0': (), 'v1': ('cons',), 'v2': ('cons', 'pin', 'move'), 'v3': ('book',), 'v4': ('cons', 'pin', 'move', 'book'),
         'v5': ('cons',)}
SHIFT_WEIGHT = 2.0   # v5 only
FEATURES = ['p_mkt', 'mkt_line_mean', 'mkt_n_books', 'mkt_pinnacle_line', 'first_line', 'mkt_bookmaker_key',
            'mkt_over_odds', 'mkt_under_odds']


def _design(df, variant=None):
    terms = TERMS[variant or VARIANT]
    line = df['line'].to_numpy(float)
    pm = df['p_mkt'].to_numpy(float)
    missing = ~np.isfinite(pm)
    lm = np.where(missing, 0.0, harness.logit(np.where(missing, 0.5, pm)))
    cols = [lm, missing.astype(float)]
    names = ['logit_p_mkt', 'p_mkt_missing']
    if 'cons' in terms:
        n = df['mkt_n_books'].to_numpy(float)
        mean_all = df['mkt_line_mean'].to_numpy(float)
        with np.errstate(invalid='ignore', divide='ignore'):
            others = np.where(n >= 2, (mean_all * n - line) / (n - 1), np.nan)
            g = (others - line) / line
        gm = ~np.isfinite(g)
        cols += [np.where(gm, 0.0, np.clip(g, -0.3, 0.3)), gm.astype(float)]
        names += ['cons_gap', 'cons_missing']
    if 'pin' in terms:
        d = df['mkt_pinnacle_line'].to_numpy(float) - line
        hp = np.isfinite(d)
        cols += [np.where(hp, np.clip(d, -2, 2), 0.0), hp.astype(float)]
        names += ['pin_diff', 'has_pinnacle']
    if 'move' in terms:
        mv = line - df['first_line'].to_numpy(float)
        hm = np.isfinite(mv)
        cols += [np.where(hm, np.clip(mv, -3, 3), 0.0), hm.astype(float)]
        names += ['move', 'revised']
    if 'book' in terms:
        bk = df['mkt_bookmaker_key'].astype(str).to_numpy()
        pu = harness.american_to_prob(df['mkt_under_odds'].to_numpy(float))
        po = harness.american_to_prob(df['mkt_over_odds'].to_numpy(float))
        cols += [(bk == 'fanduel').astype(float), (bk == 'draftkings').astype(float),
                 (np.isfinite(pu) & (pu < 0.5)).astype(float), (np.isfinite(po) & (po < 0.5)).astype(float)]
        names += ['book_fanduel', 'book_draftkings', 'plus_money_under', 'plus_money_over']
    return np.column_stack(cols), names


def fit(train_df, variant=None):
    variant = variant or VARIANT
    if variant == 'v5':   # fixed coefficients: intercept 0, logit(p_mkt) 1, missing 0, cons_gap SHIFT_WEIGHT, cons_missing 0
        return {'coef': np.array([0.0, 1.0, 0.0, SHIFT_WEIGHT, 0.0]), 'names': ['intercept', 'logit_p_mkt', 'p_mkt_missing', 'cons_gap', 'cons_missing'],
                'n_train': 0, 'z': None, 'variant': variant}
    y = train_df['over'].to_numpy(float)
    X, names = _design(train_df, variant)
    m = np.isfinite(y)
    res = harness.cluster_logit(y[m], X[m], train_df['cluster'].to_numpy()[m])
    if res['coef'][0] is None:
        raise RuntimeError('market_strategies: logistic fit failed')
    return {'coef': np.array(res['coef'], float), 'names': ['intercept'] + names, 'n_train': int(m.sum()),
            'z': res['z'], 'variant': variant or VARIANT}


def predict(model, df):
    X, _ = _design(df, model.get('variant'))
    return harness.expit(np.column_stack([np.ones(len(df)), X]) @ model['coef'])
