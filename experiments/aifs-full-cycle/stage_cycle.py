"""Repeatable AIFS download/render/QA for one cycle, never production publication."""
import argparse
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

from contract import cycle
from fetch import collect
from render import main as render
from review_bundle import HEIGHTS, assemble
from z500 import main as render_heights

def validate_run(label, catalog, now):
    t=cycle(label)
    if not timedelta(0) <= now-t <= timedelta(hours=36):
        raise ValueError('target is not a current operational cycle')
    if cycle(catalog['models']['aifsw']['run'])>=t:
        raise ValueError('target is older than or equal to publicly listed cycle')
    return t

def requests():
    h={lead:[] for lead in range(0,361,6)}
    for lead,fields in h.items():
        if lead:fields.append(('tp','sfc'))
        if lead<=24 or not lead%24:fields.append(('2t','sfc'))
        if ('z500h',lead) in HEIGHTS:fields.append(('z','pl'))
    return h

def download(label, out, collector=collect):
    plan=requests()
    # Check explicit terminal native precipitation before requesting the series.
    tail=('tp','sfc')
    collector(label,360,out,[tail])
    plan[360]=[q for q in plan[360] if q!=tail]
    with ThreadPoolExecutor(max_workers=5) as pool:
        jobs=[pool.submit(collector,label,lead,out,fields) for lead,fields in plan.items() if fields]
        for job in jobs:job.result()

def stage(args):
    catalog=json.loads(args.catalog.read_bytes())
    validate_run(args.cycle,catalog,datetime.now(timezone.utc))
    args.output.mkdir(parents=True,exist_ok=False)
    raw=args.output/'raw'
    raw.mkdir()
    download(args.cycle,raw)
    fields=args.output/'fields'
    heights=args.output/'heights'
    origin=argparse.Namespace(cycle=args.cycle,source=raw,legacy=args.legacy,
                              catalog=args.catalog,orog=args.orog,horizon=360)
    render(argparse.Namespace(**vars(origin),output=fields))
    render_heights(argparse.Namespace(**vars(origin),output=heights))
    return assemble(fields,heights,catalog,args.output/'AIFS-REVIEW-ONLY.zip')

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('cycle');p.add_argument('output',type=Path)
    p.add_argument('--legacy',type=Path,required=True)
    p.add_argument('--catalog',type=Path,required=True)
    p.add_argument('--orog',type=Path,required=True)
    a=p.parse_args()
    try:
        out=stage(a)
    except (OSError, ValueError, KeyError) as exc:
        print(f'AIFS staging failed closed: {exc}',file=sys.stderr)
        sys.exit(1)
    print(json.dumps(out,ensure_ascii=False))
