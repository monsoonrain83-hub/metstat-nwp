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
from world_cycle import readiness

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
        ok=True
        for lead in [6,through]:
            code,body=fetch(url(lead))
            if readiness('ecmwf',expected,lead,code,body.decode('utf8',errors='replace'))!='ready':
                ok=False
                break
        if ok:break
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
