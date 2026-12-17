"""Promotion gate for the market-anchored pick model, run weekly after the research dataset is rebuilt.

    python3 ml/research/gate_anchored.py --name weekly_<date> [--start 2026-11-05] [--k 0.02] --out data/anchored_promotion.json

Runs the harness walk-forward for candidates/anchored_xgb.py (scope all) over every weekly fold from --start to the
latest evaluated night, then decides from the pooled out-of-sample rows (the harness's "dev" block, which here means
all folds, since no lock date applies to a weekly refit):

  pass if  log loss(p_hat) <= log loss(p_mkt) + 0.0003 on priced rows          (not worse than the raw market)
       and incremental_to_market z(logit p_hat | logit p_mkt) > 0                (adds information to the price)
       and ROI at the stored price with k = --k has roi + 1.0*se > 0             (not confidently losing)
       and n_bets / n_nights >= 3                                                (bets exist at the chosen margin)

The decision JSON is read by the workflow; a failed gate leaves the shipped model untouched.
"""
import argparse, json, os, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--name', required=True)
    ap.add_argument('--start', default='2026-11-05')
    ap.add_argument('--k', type=float, default=0.02)
    ap.add_argument('--out', required=True)
    ap.add_argument('--skip-run', action='store_true', help='reuse results/<name>.json')
    a = ap.parse_args()
    res_path = os.path.join(HERE, 'results', f'{a.name}.json')
    if not a.skip_run:
        cmd = [sys.executable, os.path.join(HERE, 'harness.py'), 'run', '--candidate', 'anchored_xgb', '--scope', 'all',
               '--start', a.start, '--name', a.name, '--k', str(a.k), '0.03', '0.05']
        env = dict(os.environ, HARNESS_LOCK_DATE='2099-01-01')  # no locked block in a weekly refit (harness honours it if supported)
        print('running:', ' '.join(cmd), file=sys.stderr)
        subprocess.run(cmd, check=True, env=env, cwd=HERE)
    with open(res_path) as f:
        res = json.load(f)
    dev = res['metrics']['dev']
    ll = dev['logloss']['priced']
    inc = dev.get('incremental_to_market') or {}
    kk = f'k={a.k:g}'
    picks = (dev.get('picks') or {}).get(kk) or {}
    import pandas as pd
    preds = pd.read_pickle(os.path.join(HERE, 'results', f'{a.name}_preds.pkl'))
    n_nights = int(preds.loc[~preds['is_locked'].astype(bool), 'night'].nunique())
    checks = {
        'logloss_not_worse': {'pass': ll.get('p_hat') is not None and ll['p_hat'] <= ll['p_mkt'] + 0.0003,
                              'p_hat': ll.get('p_hat'), 'p_mkt': ll.get('p_mkt')},
        'incremental_positive': {'pass': (inc.get('z_logit_p_hat') or 0) > 0, 'z': inc.get('z_logit_p_hat')},
        'roi_not_losing': {'pass': picks.get('roi') is not None and picks.get('roi_se') is not None and picks['roi'] + picks['roi_se'] > 0,
                           'roi': picks.get('roi'), 'roi_se': picks.get('roi_se'), 'n_bets': picks.get('n_bets')},
        'volume': {'pass': (picks.get('bets_per_night') or 0) >= 3, 'bets_per_night': picks.get('bets_per_night')},
    }
    promoted = all(c['pass'] for c in checks.values())
    decision = {'promoted': promoted, 'checks': checks, 'rows': dev.get('n_rows'), 'n_nights': n_nights, 'results_file': res_path,
                'calibration_slope': (dev.get('calibration') or {}).get('slope'),
                'reason': 'all checks passed' if promoted else 'failed: ' + ', '.join(k for k, c in checks.items() if not c['pass'])}
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    with open(a.out, 'w') as f:
        json.dump(decision, f, indent=1)
    print(json.dumps(decision, indent=1))
    return 0


if __name__ == '__main__':
    sys.exit(main())
