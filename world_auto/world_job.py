"""No I/O. Qualify the inventory of every required ECMWF World lead."""
from datetime import datetime, timedelta
import json

UPPER = {('pl',p,str(h)) for p in ('gh','r') for h in (500,700,850)} | {
    ('pl',p,str(h)) for p in ('u','v') for h in (200,250,300,500)}
SURFACE = {('sfc',p,'') for p in ('sp','2t','2d','10u','10v','msl','tp')}

def qualifies(run:datetime,through:int,inventories:dict[int,bytes])->bool:
    """True only when each necessary key is present once on the exact cycle/lead."""
    if run.utcoffset()!=timedelta(0) or run.hour not in (0,6,12,18) or any((run.minute,run.second,run.microsecond)):
        return False
    if type(through) is not int or not 6<=through<=(144 if run.hour in (6,18) else 360) or through%6:
        return False
    if set(inventories)!=set(range(0,through+1,6)):
        return False
    for lead,b in inventories.items():
        if not b or len(b)>250000: return False
        required = UPPER | SURFACE if lead else {('sfc','tp','')}
        seen=set()
        try:
            for raw in b.splitlines():
                row=json.loads(raw)
                lev=row.get('levtype')
                key=(lev,row.get('param'),row.get('levelist','') if lev=='pl' else '')
                if key not in required: continue
                if key in seen or any(row.get(k)!=v for k,v in (
                  ('date',run.strftime('%Y%m%d')),('time',run.strftime('%H00')),('step',str(lead)),
                  ('domain','g'),('stream','oper'),('type','fc'),('class','od'))):
                    return False
                off,n=row.get('_offset'),row.get('_length')
                if type(off) is not int or off<0 or type(n) is not int or not 16<n<=3000000:
                    return False
                seen.add(key)
        except (ValueError,TypeError,AttributeError): return False
        if seen!=required: return False
    return True

"""One exact-cycle World job, called by the existing publisher workflow."""
import argparse
from datetime import datetime,timedelta,timezone
import json,os,time
from pathlib import Path
from subprocess import run as subprocess
import requests

from world_cycle import due_cycle
from world_publish_plan import iso_run
from publish_world import get, POINTER, deploy
from shadow_world import fetch
from concurrent.futures import ThreadPoolExecutor

def main() -> None:
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--work',type=Path,required=True)
    p.add_argument('--publish',action='store_true')
    p.add_argument('--wait-minutes',type=int,default=65)
    args=p.parse_args()
    if not 0<=args.wait_minutes<=75: p.error('bounded wait required')
    os.environ.setdefault('MPLCONFIGDIR',str(args.work.absolute()/'.mplcache'))
    if args.publish and os.environ.get('METSTAT_WORLD_AUTO')!='1':
        p.error('explicit World enable required')
    expected=due_cycle(datetime.now(timezone.utc)); cycle=expected.strftime('%Y%m%d%H')
    with requests.Session() as s:
        manifest=json.loads(get(s,POINTER,200000))
    current=manifest['models']['ecmwf']
    if iso_run(current['run'])>=expected:
        print(json.dumps({'state':'already-published','run':cycle}))
        return
    # Preserve the current operational horizon; a 06/18 run is physically limited to 144h.
    through=min(max(f['s'] for f in current['frames']),144 if expected.hour in (6,18) else 360)
    date,hh=expected.strftime('%Y%m%d'),expected.strftime('%H')
    url=lambda lead:f'https://data.ecmwf.int/forecasts/{date}/{hh}z/ifs/0p25/oper/{date}{hh}0000-{lead}h-oper-fc.index'
    deadline=time.monotonic()+60*args.wait_minutes
    while True:
        if datetime.now(timezone.utc)-expected>=timedelta(hours=6):
            print(json.dumps({'state':'superseded','run':cycle}));return
        code,tail=fetch(url(through))
        if code==200:
            # Index arrival is cheap; verify all expected fields before starting the renderer.
            parts={through:tail}
            leads=[h for h in range(0,through,6)]
            with ThreadPoolExecutor(max_workers=4) as pool:
                checks=list(pool.map(lambda h: fetch(url(h)),leads))
            parts.update({h:b for h,(status,b) in zip(leads,checks) if status==200})
            if qualifies(expected,through,parts):break
        if time.monotonic()>=deadline:
            print(json.dumps({'state':'waiting-for-provider','run':cycle}));return
        time.sleep(min(120,max(0,deadline-time.monotonic())))
    # Only this cycle may write a stage; invoke the same real renderer as replay.
    args.work.mkdir(parents=True,exist_ok=True)
    stage=args.work/('ifs-world-'+cycle)
    work=Path(__file__).resolve().parent
    subprocess([os.sys.executable,str(work/'ec-render/build_cycle.py'),'--run',expected.isoformat(),
                '--through',str(through),'--out',str(stage.absolute()),'--palettes',str(work/'ec-render/palettes.body')],check=True)
    if datetime.now(timezone.utc)-expected>=timedelta(hours=6):
        print(json.dumps({'state':'staged-but-superseded','run':cycle}));return
    print(json.dumps(deploy(stage,'ecmwf',cycle,dry_run=not args.publish)))
if __name__=='__main__': main()
