"""World release bridge; uses only the authenticated MetStat World namespace."""
import argparse,hashlib,json,os
from datetime import datetime,timezone
from pathlib import Path
from urllib.parse import urlsplit

import requests
from world_publish_plan import plan

BASE='https://wtafkik.ir/online'
POINTER='/data/world-zoom-v1/manifest-live-v1.json'
TIMEOUT=(12,25)

def sha(b: bytes) -> str: return hashlib.sha256(b).hexdigest()

def get(session: requests.Session,path: str,limit: int) -> bytes:
    if not path.startswith('/data/world-zoom-v1/') or '..' in path:
        raise ValueError('unexpected World readback path')
    with session.get(BASE+path,stream=True,timeout=TIMEOUT,allow_redirects=False,
                     headers={'Cache-Control':'no-cache'}) as r:
        if r.status_code!=200: raise RuntimeError(f'World public GET {r.status_code}')
        data=bytearray()
        for b in r.iter_content(65536):
            data.extend(b)
            if len(data)>limit: raise ValueError('World response exceeds the configured cap')
        return bytes(data)

def post(session: requests.Session,key: str,op: str,**kwargs) -> dict:
    if op not in {'world_put','world_commit','world_revert'}: raise ValueError('invalid World action')
    r=session.post(BASE+'/nwp_upload.php',params={'a':op},timeout=TIMEOUT,
                   allow_redirects=False,headers={'X-Upload-Key':key},**kwargs)
    if r.status_code!=200: raise RuntimeError(f'{op} rejected (HTTP {r.status_code})')
    j=r.json()
    if j.get('ok') is not True: raise RuntimeError(f'{op} returned no acknowledgment')
    return j

def deploy(stage: Path, model: str, run: str, *, dry_run: bool) -> dict:
    """Persist no session credential; restore the old pointer after an invalid readback."""
    with requests.Session() as session:
        old=get(session,POINTER,200000)
        new, files=plan(old,stage,model,run,datetime.now(timezone.utc))
        before,after=sha(old),sha(new)
        receipt={'model':model,'run':run,'images':len(files),'baseline':before,'proposed':after,'live':False}
        if dry_run:return receipt
        key=os.environ.get('MX_KEY','')
        if not key or os.environ.get('METSTAT_WORLD_AUTO')!='1':raise ValueError('World writing not enabled')
        base_payload={'expected':before,'model':model,'run':run}
        stage_receipts=json.loads((stage/'render-receipt.json').read_bytes())
        leads={r['file']:(r['lead'],r['product']) for r in stage_receipts}
        for path,dig in files.items():
            name=Path(path).name
            lead,product=leads[name]
            payload={**base_payload,'file':name,'lead':str(lead),'product':product,'sha256':dig}
            with (stage/name).open('rb') as f:
                result=post(session,key,'world_put',data=payload,files={'f':(name,f,'image/webp')})
            if result.get('sha256')!=dig:raise RuntimeError('stage digest mismatch')
            if sha(get(session,'/data/world-zoom-v1/'+path,6*1024*1024))!=dig:
                raise RuntimeError('public staged map digest mismatch')
        try:
            result=post(session,key,'world_commit',json={**base_payload,'manifest':new.decode('utf8')})
            if result.get('sha256')!=after: raise RuntimeError('commit acknowledgment mismatch')
            if sha(get(session,POINTER,200000))!=after: raise RuntimeError('public World pointer mismatch')
        except (ValueError,RuntimeError,requests.RequestException):
            # Network uncertainty is not permission to overwrite another publisher.
            try:
                current=sha(get(session,POINTER,200000))
            except Exception as exc:
                raise RuntimeError('uncertain World commit; inspect before retry') from exc
            if current==after:
                rollback=post(session,key,'world_revert',json={'expected':after,'restore':before,'model':model,'run':run})
                if rollback.get('sha256')!=before or sha(get(session,POINTER,200000))!=before:
                    raise RuntimeError('World rollback did not verify')
            elif current!=before:
                raise RuntimeError('unexpected public pointer; no automatic overwrite')
            raise
        receipt['live']=True
        return receipt

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--stage',required=True,type=Path);p.add_argument('--model',choices=['ecmwf','gfs'],required=True);p.add_argument('--run',required=True)
    p.add_argument('--publish',action='store_true',help='disabled unless configured on both runner and host')
    a=p.parse_args()
    print(json.dumps(deploy(a.stage,a.model,a.run,dry_run=not a.publish)))
