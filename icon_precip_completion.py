"""Read-only check of registered MetStat ICON cumulative-precipitation coverage."""
import argparse
import json
from datetime import datetime, timedelta


def check(catalog, regions=('iran', 'fars', 'me')):
    model = catalog['models']['icon']
    run = datetime.strptime(model['run'], '%Y%m%d%H')
    if run.hour not in (0, 6, 12, 18):
        raise ValueError('Unexpected ICON cycle')
    horizon = 180 if run.hour in (0, 12) else 120
    expected = {int((run + timedelta(hours=h)).strftime('%Y%m%d%H')): h
                for h in range(6, horizon + 1, 6)}
    registered = {r: set() for r in regions}
    for row in catalog['items']:
        if row.get('m') != 'icon' or row.get('p') != 'pacc' or row.get('r') not in registered:
            continue
        if str(row.get('run', model['run'])) != model['run']:
            continue
        try:
            time = int(row['v'])
        except (KeyError, TypeError, ValueError):
            continue
        if time in expected:
            registered[row['r']].add(expected[time])
    wanted = set(expected.values())
    missing = {r: sorted(wanted - steps) for r, steps in registered.items()}
    ready = not any(missing.values())
    return dict(run=model['run'], status=model.get('status'), expected_end=horizon,
                missing=missing, all_registered=ready,
                false_complete=model.get('status') == 'complete' and not ready)


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('catalog', help='Local copy of the public catalog JSON')
    p.add_argument('--regions', nargs='+', default=['iran', 'fars', 'me'])
    a = p.parse_args()
    with open(a.catalog, encoding='utf-8') as f:
        report = check(json.load(f), a.regions)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    raise SystemExit(0 if report['all_registered'] else 1)
