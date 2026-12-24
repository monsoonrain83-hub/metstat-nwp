"""Proposed existing-workflow APPI job, default disabled. Not executed against live host.
Use explicit deployment gate and existing host credentials only after user approval."""
import os,sys,json,subprocess,argparse
from pathlib import Path
from ci_plan import select
from urllib.parse import urlparse
def checked_host(host):
 u=urlparse(host)
 if u.scheme!='https' or u.hostname!='wtafkik.ir' or u.port is not None or u.username or u.password or u.query or u.fragment or u.path.rstrip('/')!='/online':
  raise ValueError('unexpected APPI host')
 return host.rstrip('/')
def combine_catalog(base,sidecar):
 # Preserve the ordinary site catalog; only admit independent APPI rows.
 if not isinstance(base,dict) or not isinstance(base.get('items'),list):raise ValueError('NWP catalog shape')
 if not isinstance(sidecar,dict) or set(sidecar)!={'schema','items'} or sidecar['schema']!=1 or not isinstance(sidecar['items'],list) or len(sidecar['items'])>240:raise ValueError('APPI sidecar shape')
 from catalog_bridge import validated_entry
 seen=set();extra=[]
 for row in sidecar['items']:
  m,p,r,run,v,lead=validated_entry(row['appi'])
  f=f"data/appi/{m}/{run}/{r}/{p}_{v}."+("webp" if r=="me" else "png")
  if (row.get('m'),row.get('p'),row.get('r'),row.get('run'),row.get('v'),row.get('s'),row.get('f'))!=(m,p,r,run,v,lead,f) or f in seen:raise ValueError('APPI sidecar row identity')
  seen.add(f);extra.append(row)
 return {**base,'items':base['items']+extra}
class TransientCatalogGateway(RuntimeError):
 """Only an explicitly retryable public GET gateway failure; not absent data."""
 def __init__(self,endpoint,status):
  super().__init__(f'{endpoint}: HTTP {status}, catalog unverified')
  self.endpoint,self.status=endpoint,status

def read_catalog_json(host,endpoint,cap,allow_empty=False):
 import requests,time
 deadline=time.monotonic()+45
 headers={'Cache-Control':'no-cache','Accept':'application/json'}
 with requests.get(host+'/'+endpoint,timeout=(10,25),allow_redirects=False,headers=headers,stream=True) as r:
  if r.status_code in (502,504):
   raise TransientCatalogGateway(endpoint,r.status_code)
  # A 503 may be the endpoint deliberately rejecting an invalid existing catalog.
  # Never retry or translate it into empty APPI data. Same for 401/403/429.
  if r.status_code!=200 and not (allow_empty and r.status_code==404):
   r.raise_for_status();raise ValueError(endpoint+' unexpected status')
  if not r.headers.get('Content-Type','').lower().startswith('application/json'):
   raise ValueError(endpoint+' non-JSON response')
  b=bytearray()
  for chunk in r.iter_content(chunk_size=65536):
   if time.monotonic()>deadline:raise TimeoutError(endpoint+' read deadline')
   b.extend(chunk)
   if len(b)>cap:raise ValueError(endpoint+' response too large')
  q=json.loads(b)
  if r.status_code==404:
   if q=={'error':'APPI catalog unavailable'}:return None
   raise ValueError('unexpected APPI 404 body')
  return q

def read_catalog(host,*,preflight_retry=False,sleep=None):
 # Only initial read-only preflight may retry once. Re-read both catalogs,
 # never mix an earlier base with a later sidecar after a gateway failure.
 if sleep is None:
  import time
  sleep=time.sleep
 for attempt in range(2 if preflight_retry else 1):
  try:
   base=read_catalog_json(host,'model_catalog.php',29_999_999)
   if not isinstance(base,dict) or not isinstance(base.get('items'),list):raise ValueError('NWP catalog shape')
   sidecar=read_catalog_json(host,'appi_catalog_only.php',2_000_000,allow_empty=True)
   return base if sidecar is None else combine_catalog(base,sidecar)
  except TransientCatalogGateway as exc:
   if not preflight_retry or attempt:raise
   print(f'APPI initial catalog preflight transient {exc.endpoint} HTTP {exc.status}; one bounded retry in 3s',flush=True)
   sleep(3)
 raise RuntimeError('unreachable APPI preflight')
def check_public_samples(host,cat):
 import requests,hashlib,io
 from PIL import Image
 target=select(cat)
 if target['status']!='already_complete':raise RuntimeError('incomplete catalog')
 samples=[]
 for m in ('ecmwf','ecmwf9'):
  for r in ('iran','me','eu'):
   a=sorted((x for x in cat['items'] if x.get('m')==m and x.get('r')==r and x.get('run')==target['run'] and x.get('p') in ('appiaq24','appiper72')),key=lambda x:x['s'])
   if not a:raise RuntimeError('missing public APPI series')
   samples.extend((a[0],a[-1]))
 for item in samples:
  import re
  f=item['f'];v=item['appi']
  if not re.fullmatch(r'data/appi/(ecmwf|ecmwf9)/20\d{8}/(iran|me|eu)/(appiaq24|appiper72)_20\d{8}\.(png|webp)',f):raise RuntimeError('raster path')
  with requests.get(host+'/'+f,timeout=(10,25),allow_redirects=False,stream=True)as resp:
   resp.raise_for_status()
   b=resp.raw.read(v['file_bytes']+1)
  if len(b)!=v['file_bytes'] or hashlib.sha256(b).hexdigest()!=v['file_sha256']:raise RuntimeError('public raster file identity')
  with Image.open(io.BytesIO(b)) as im:
   if im.size!=(v['display_image_width'],v['display_image_height']):raise RuntimeError('public raster geometry')
   im.verify()
 print('APPI 12 public sample files verified against exact source manifest and SHA')
def choose_ready_source(plan, head=None):
    """Check exact primary sources before heavy acquisition. No stale or mixed IFS cycles.
    CAMS may use the immediately preceding complete native run if valid coverage extends
    to 72h after IFS init and the actual stated CAMS cycle is retained (max age 18h).
    """
    from datetime import datetime,timedelta
    from urllib.request import Request,urlopen
    from urllib.error import HTTPError,URLError
    from source_plan import source_plan
    if head is None:
        def head(url):
            try:
                with urlopen(Request(url,method='HEAD'),timeout=15) as r:return r.status
            except HTTPError as exc:
                if exc.code==404:return 404
                raise
    def checked_head(url):
        """Only transport failures are deferred; coding/validation errors still surface."""
        try:
            return head(url), None
        except HTTPError as exc:
            return exc.code, None
        except (TimeoutError, URLError) as exc:
            return None, type(exc).__name__

    nominal=plan["cams_cycle"]
    for res in (.1,.25):
        src=source_plan(plan["ifs_cycle"],nominal,res,duration=72)
        for end in (src["ifs_index_plan"][0],src["ifs_index_plan"][-1]):
            for name in ("index","pl_index","sfc_index"):
                if name not in end:continue
                code,error=checked_head(end[name])
                if code==404:return None,"IFS native source not ready: "+end[name]
                if code!=200:return None,f"IFS native source status unverified ({error or code}): "+end[name]
    init=datetime.fromisoformat(plan["ifs_cycle"]);cam=datetime.fromisoformat(nominal)
    while (init-cam).total_seconds()<=18*3600:
        cycle=cam.isoformat()
        src=source_plan(plan["ifs_cycle"],cycle,.1,duration=72)
        urls=src["cams_object_plan"]
        codes=[]
        for url in (urls[0],urls[-1]):
            code,error=checked_head(url)
            if code not in (200,404):
                return None,f"CAMS source status unverified ({error or code}): "+url
            codes.append(code)
        if codes==[200,200]:
            return {**plan,"cams_cycle":cycle},"CAMS native cycle ready: "+cycle
        cam-=timedelta(hours=12)
    return None,"No CAMS cycle with verified start/end coverage within 18 hours"

def main():
 q=argparse.ArgumentParser();q.add_argument('--catalog',help='local manifest for dry-run planning');q.add_argument('--scratch',default='appi_scratch');q.add_argument('--out',default='appi_out');q.add_argument('--static',default='static');q.add_argument('--plan-only',action='store_true');q.add_argument('--publish',action='store_true');a=q.parse_args()
 if a.publish and (os.getenv('METSTAT_APPI_ENABLED')!='1' or os.getenv('METSTAT_APPI_RELEASE_APPROVED')!='1'):raise ValueError('exact release gate not enabled')
 if a.catalog and a.publish:raise ValueError('cannot publish from a local fixture catalog')
 if a.catalog:cat=json.loads(Path(a.catalog).read_text());host=None
 else:
  if not a.publish:raise ValueError('explicit local catalog required for local plan')
  host=checked_host(os.environ['MX_HOST']);cat=read_catalog(host,preflight_retry=True)
 p=select(cat);print(json.dumps(p),flush=True)
 if p['status']=='already_complete' and a.publish and not a.plan_only:check_public_samples(host,cat);return
 if p['status']!='build' or a.plan_only:return
 if not a.publish:raise ValueError('use auto_appi.py directly to build a local scratch candidate')
 p,reason=choose_ready_source(p)
 print(reason,flush=True)
 if p is None:
  print('APPI deferred: exact source not ready; existing sidecar preserved',flush=True);return
 key=os.environ.get('MX_KEY','')
 if not key:raise ValueError('missing upload credential')
 subprocess.run([sys.executable,str(Path(__file__).with_name('auto_appi.py')),'--ifs-cycle',p['ifs_cycle'],'--cams-cycle',p['cams_cycle'],'--scratch',a.scratch,'--out',a.out,'--static',a.static],check=True)
 latest=select(read_catalog(host))
 if latest.get('status')!='build' or latest.get('run')!=p['run'] or latest.get('expected_maps')!=p['expected_maps']:raise RuntimeError('authoritative weather run changed or package already complete')
 import requests
 out=Path(a.out)/'appi_transfer.zip'
 # Never retry an ambiguous write; verify actual current catalog once after attempt.
 try:
  with out.open('rb')as f:r=requests.post(host+'/appi_ingest.php',files={'bundle':('appi_transfer.zip',f,'application/zip')},headers={'X-Upload-Key':key},timeout=(15,180),allow_redirects=False)
  if r.status_code!=200 or not r.json().get('ok'):raise RuntimeError('APPI host did not accept package')
 except Exception:
  if select(read_catalog(host))['status']!='already_complete':raise
 result=read_catalog(host)
 if select(result)['status']!='already_complete':raise RuntimeError('public catalog failed readback')
 check_public_samples(host,result)
if __name__=='__main__':main()
