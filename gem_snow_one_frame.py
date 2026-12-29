"""Review-only single absent current GEM ME snow24 +24 publication.
No scheduler, no generic begin/put/sync/end, no replacement. Requires separate approval.
"""
import argparse, os, sys, time
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from gem_pending_contract import Product
from gem_snow_atomic_client import AtomicSnowClient, CAPABILITY
from gem_snow_render_job import build
RUN='2026122900'
HOST='https://wtafkik.ir/online'
SCOPE=RUN+':me:snow24:24'
PROOFS=('2fb809e39f1f4a1a55bc074a1dc526266c4265ae389ae78b361865511eedfc32','6ee65f754fc665edd11ac79b3322a205589f850b33369f8747541356c5a3e2b5')
KEY=Product(RUN,24,'snow24','me')

def current_catalog(get):
    """A stale/invalid catalog never grants permission; PHP state CAS is final."""
    r=get(HOST+'/data/manifest.json',timeout=(8,20),headers={'Cache-Control':'no-cache'},allow_redirects=False)
    if r.status_code!=200 or len(r.content)>25_000_000:return False
    j=r.json()
    return isinstance(j,dict) and j.get('models',{}).get('gem',{}).get('run')==RUN

def publish_absent(payload,*,check_current,call):
    """One exact absent row; if run advances, archived absent row is rejected by PHP.
    Never replaces any pre-existing row (legacy or versioned), never retries commit.
    """
    if payload.product!=KEY or tuple((e.snow_sha256,e.precip_sha256) for e in payload.endpoints)!=(PROOFS,):
        return None
    state={'preflight':False,'committed':False}
    def guarded(action,**kw):
        if action=='gemSnowStatus':
            if not check_current():return None
            z=call(action,**kw)
            if not state['committed']:
                if not isinstance(z,dict) or z.get('exists') is not False or z.get('sv') is not None:return None
                state['preflight']=True
            return z
        if action=='gemSnowCommit':
            if not state['preflight'] or state['committed'] or not check_current():return None
            state['committed']=True
            return call(action,**kw)
        return None
    return AtomicSnowClient(guarded,{CAPABILITY},attempt_limit=1).publish(payload)

def main():
    ap=argparse.ArgumentParser();ap.add_argument('--run',choices=[RUN],required=True);ap.add_argument('--approve-one-frame',choices=[SCOPE],required=True)
    args=ap.parse_args()
    if os.environ.get('METSTAT_GEM_SINGLE_CONFIRM')!=SCOPE:raise SystemExit('explicit one-frame approval absent')
    if os.environ.get('MX_HOST','').rstrip('/')!=HOST or not os.environ.get('MX_KEY'):raise SystemExit('existing authorized MetStat host/key required')
    if os.environ.get('METSTAT_DEM150_RAIN_MODELS','').strip():raise SystemExit('rain terrain change refused')
    import nwp_maps as m
    if m.FORCE or 'gem' not in m.MODELS:raise SystemExit('forced or disabled GEM refused')
    a=SimpleNamespace(regions=['iran','me'],host=HOST,key=os.environ['MX_KEY'],out=None,mock=False)
    eng=m.Engine(a);eng.up.deadline=time.time()+300
    sess=eng.up._sess()
    def is_current():
        try:return current_catalog(sess.get)
        except Exception:return False
    if not is_current():raise SystemExit('target run not current; no commit')
    # Read-only authenticated capability discovery. No generic begin or synchronization.
    try:
        p=sess.post(HOST+'/nwp_upload.php?a=ping',headers={'X-Upload-Key':a.key},timeout=(8,15),allow_redirects=False)
        caps=p.json() if p.status_code==200 else {}
    except Exception:raise SystemExit('host capability unavailable')
    if CAPABILITY not in caps.get('caps',[]):raise SystemExit('host atomic capability unavailable')
    eng.up._caps(caps)
    # Exact existing source/geometry, only previously verified public native pair.
    run=datetime.strptime(RUN,'%Y%m%d%H').replace(tzinfo=timezone.utc)
    src=m.MscGemSource('cmc_gem_gdps_15km',eng.fs)
    src._run=run;src._dir=m.MscGemSource.ROOT+'20261229/WXO-DD/model_gdps/15km/00/';src._steps={24:1};src._gem_runtime_bounded=True
    st=m.RunState('gem',run,{'main':src})
    if not m.gem_bind_native_source(st,src):raise SystemExit('native source identity refused')
    bank=m.gem_runtime.load_pinned_bank(m,HOST,get=sess.get,bank_path=Path(m.HERE)/'gem_snow_bank_pin.json',report=lambda code:print('bank:',code,flush=True))
    if bank is None:raise SystemExit('exact live reader/point bank not admitted')
    payload=build(m,eng,st,eng.regions['me'],KEY,id_pts=bank[0],crc=bank[1])
    if payload is None:raise SystemExit('native science/render withheld')
    receipt=publish_absent(payload,check_current=is_current,call=eng.up.gem_call_once)
    if receipt is None:raise SystemExit('no verified commit; absent current frame only, no retry')
    print('verified',receipt.product.run,receipt.product.pid,receipt.product.region,receipt.product.lead,receipt.sv,receipt.manifest_sha256,flush=True)

if __name__=='__main__':main()
