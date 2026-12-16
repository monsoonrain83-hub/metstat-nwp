"""Guarded GFS sidecar run by the existing forecast workflow, not a new cron."""
from datetime import datetime,timedelta,timezone
import argparse,json,os,subprocess,time,sys
from urllib.error import HTTPError,URLError
from pathlib import Path
import requests
from publish_world import get,POINTER,deploy
from world_cycle import due_cycle,ucar_run_listed
from world_publish_plan import iso_run
from shadow_world import fetch

CATALOG='https://thredds.ucar.edu/thredds/catalog/grib/NCEP/GFS/Global_0p25deg/catalog.xml'

def run_job(work: Path, publish: bool, minutes: int) -> None:
    """Retain the live horizon and conservatively stop if UCAR lists no exact cycle."""
    if not 0<=minutes<=75:raise ValueError('bounded source wait required')
    if publish and os.environ.get('METSTAT_WORLD_AUTO')!='1':raise ValueError('World publisher disabled')
    expected=due_cycle(datetime.now(timezone.utc))
    tag=expected.strftime('%Y%m%d%H')
    with requests.Session() as s:
        active=json.loads(get(s,POINTER,200000))['models']['gfs']
    if iso_run(active['run'])>=expected:
        print(json.dumps({'state':'already-published','run':tag}));return
    through=max(x['s'] for x in active['frames'])
    # Listing is not readiness; the native endpoint must decode the terminal lead.
    source=Path(__file__).resolve().parent
    sys.path.insert(0,str(source/'ec-render'))
    from gfs_ucar import inputs as native_inputs
    deadline=time.monotonic()+60*minutes
    while True:
        if datetime.now(timezone.utc)-expected>=timedelta(hours=6):
            print(json.dumps({'state':'superseded','run':tag}));return
        status,raw=fetch(CATALOG)
        if status==200 and ucar_run_listed(raw,expected):
            try:
                native_inputs(expected,through)
                break
            except (HTTPError,URLError,TimeoutError,ValueError,OSError):
                pass
        if time.monotonic()>=deadline:
            print(json.dumps({'state':'waiting-for-ucar-partition','run':tag}));return
        time.sleep(min(120,max(0,deadline-time.monotonic())))
    work.mkdir(parents=True,exist_ok=True)
    stage=work/('gfs-world-'+tag)
    subprocess.run([os.sys.executable,str(source/'ec-render/gfs_ucar.py'),'--run',expected.isoformat(),
                    '--lead',*map(str,range(6,through+1,6)),'--out',str(stage.absolute()),
                    '--palette',str(source/'ec-render/palettes.body')],check=True,
                   env={**os.environ,'PYTHONPATH':str(source),'MPLCONFIGDIR':str(work.absolute()/'.mpl')})
    if datetime.now(timezone.utc)-expected>=timedelta(hours=6):
        print(json.dumps({'state':'staged-but-superseded','run':tag}));return
    print(json.dumps(deploy(stage,'gfs',tag,dry_run=not publish)))

if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--work',type=Path,required=True)
    cli.add_argument('--wait-minutes',type=int,default=65)
    cli.add_argument('--publish',action='store_true')
    a=cli.parse_args();run_job(a.work,a.publish,a.wait_minutes)
