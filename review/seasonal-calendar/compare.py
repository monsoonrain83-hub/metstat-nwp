"""Audit matched cold-replay results and report the real gallery coverage."""
from collections import Counter
from hashlib import sha256
import json
import math
from pathlib import Path
from statistics import median

HERE = Path(__file__).parent
LIVE = HERE.parent / 'production-inputs'

def load(file: Path) -> dict:
    """Read a known local JSON data object."""
    return json.loads(file.read_text(encoding='utf-8'),
                      parse_constant=lambda x: (_ for _ in ()).throw(ValueError(x)))

def identify(pkg: dict, param: str) -> dict:
    """Validate physical assumptions, then address points by month and identity."""
    assert pkg['par'] == param
    assert [x['t'] for x in pkg['T']] == list(range(1053, 1058))
    out = {}
    for m in pkg['T']:
        for p in m['pts']:
            k = m['t'],p['src'],p.get('name'),p['lat'],p['lon']
            assert k not in out
            assert all(isinstance(v,(int,float)) and math.isfinite(v)
                       for v in [p['c'],p['mean'],p['mu'],p['skill'],*p['mem']])
            assert len(p['mem']) == 10
            assert abs(sum(p['mem']) / 10 - p['mean']) <= .101
            if param == 'prcp':
                assert min(p['c'],p['mean'],*p['mem']) + p['mu'] >= -.101
            out[k] = p
    return out

def main() -> None:
    """Generate a machine-readable receipt without changing any source data."""
    be, ce = (load(HERE / f'{x}.evidence.json') for x in ('baseline','corrected'))
    assert be['source'] == ce['source']
    assert be['state'] == ce['state']
    comparisons = {}
    for param in ('prcp','tmean'):
        before, after = (identify(load(HERE / f'{side}.{param}.json'),param)
                         for side in ('baseline','corrected'))
        deployed = identify(load(LIVE / f'sfc_result_{param}.json'),param)
        matched = before.keys() & after.keys()
        assert matched
        def summary(field: str) -> dict:
            samples = sorted(abs(before[k][field]-after[k][field]) for k in matched)
            return dict(median=round(median(samples),3),p90=round(samples[math.ceil(.9*len(samples))-1],3),
                        max=round(max(samples),3))
        comparisons[param] = dict(old=len(before),new=len(after),matched=len(matched),
                                  appearing=len(after.keys()-before.keys()),missing=len(before.keys()-after.keys()),
                                  mean_delta=summary('mean'),control_delta=summary('c'),
                                  same_as_live_points=len(deployed.keys()&before.keys()))
    gallery = load(LIVE / 'gallery_latest.json')
    refs = Counter(n for by_par in gallery['products'].values()
                   for months in by_par.values() for m in months for n in m['maps'].values())
    facts = dict(
        inputs=ce['source'],
        tests=ce['calls'],
        observed_gallery={'slots':sum(refs.values()),'unique_files':len(refs),'largest_reuse':max(refs.values()),
                          'sha256':sha256((LIVE/'gallery_latest.json').read_bytes()).hexdigest()},
        comparisons=comparisons,
        stage='offline; not scientific skill verification or deployment')
    (HERE/'receipt.json').write_text(json.dumps(facts,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(facts,indent=2))

if __name__=='__main__':
    main()
