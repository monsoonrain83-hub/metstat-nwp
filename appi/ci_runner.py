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
def validate_ordinary_catalog(base):
 # APPI is authoritative only in the separately validated sidecar.
 if not isinstance(base,dict) or not isinstance(base.get('items'),list):raise ValueError('NWP catalog shape')
 for row in base['items']:
  if not isinstance(row,dict):raise ValueError('NWP catalog row shape')
  if 'appi' in row or str(row.get('p','')).startswith('appi') or '/appi/' in str(row.get('f','')):raise ValueError('unexpected APPI row in ordinary catalog')
 return base

def combine_catalog(base,sidecar):
 # Preserve the ordinary site catalog; only admit independent APPI rows.
 validate_ordinary_catalog(base)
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
   validate_ordinary_catalog(base)
   sidecar=read_catalog_json(host,'appi_catalog_only.php',2_000_000,allow_empty=True)
   return base if sidecar is None else combine_catalog(base,sidecar)
  except TransientCatalogGateway as exc:
   if not preflight_retry or attempt:raise
   print(f'APPI initial catalog preflight transient {exc.endpoint} HTTP {exc.status}; one bounded retry in 3s',flush=True)
   sleep(3)
 raise RuntimeError('unreachable APPI preflight')
def check_public_samples(host,cat,model=None):
 import requests,hashlib,io
 from PIL import Image
 target=select(cat,model)
 if target['status']!='already_complete':raise RuntimeError('incomplete catalog')
 samples=[]
 for m in (('ecmwf','ecmwf9') if model is None else (model,)):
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
 print(f'APPI {len(samples)} public sample files verified against exact source manifest and SHA')
def choose_ready_source(plan, head=None):
    """Check exact primary sources before heavy acquisition. No stale or mixed IFS cycles.
    CAMS may use the immediately preceding complete native run if valid coverage extends
    to 72h after IFS init and the actual stated CAMS cycle is retained (max age 18h).
    """
    from datetime import datetime,timedelta
    from urllib.request import Request,urlopen
    from urllib.error import HTTPError,URLError
    from http.client import RemoteDisconnected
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
        except (TimeoutError, URLError, RemoteDisconnected) as exc:
            return None, type(exc).__name__

    nominal=plan["cams_cycle"]
    for res in ((.25,) if plan.get('model')=='ecmwf' else (.1,.25)):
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

def approved_reader_identity(asset,sha256):
 """Explicit operator-approved compatible content-addressed reader, not a hardcoded version."""
 import re,base64
 if not isinstance(asset,str) or not isinstance(sha256,str) or not re.fullmatch(r'[a-f0-9]{64}',sha256) or not re.fullmatch(r'ms_online_[a-z0-9_]+_[a-f0-9]{16}\.js',asset) or not asset.endswith('_'+sha256[:16]+'.js'):
  raise ValueError('compressed APPI requires approved reader asset and exact SHA256')
 return '/'+asset,'sha256-'+base64.b64encode(bytes.fromhex(sha256)).decode()

def bounded_reader_get(url,limit,kind):
 """Credential-free read-only GET; no redirects/retries, exact bounded bytes."""
 import requests,time
 deadline=time.monotonic()+30
 with requests.get(url,timeout=(10,20),allow_redirects=False,headers={'Cache-Control':'no-cache','Pragma':'no-cache','Accept':'text/html' if kind=='index' else 'application/javascript'},stream=True)as r:
  if r.status_code!=200:raise RuntimeError('approved reader unavailable')
  mime=r.headers.get('Content-Type','').split(';',1)[0].strip().lower()
  if mime not in (('text/html','application/xhtml+xml') if kind=='index' else ('text/javascript','application/javascript','application/x-javascript','text/ecmascript','application/ecmascript')):raise ValueError('approved reader content type')
  data=bytearray()
  for chunk in r.iter_content(chunk_size=65536):
   if time.monotonic()>deadline:raise TimeoutError('approved reader deadline')
   data.extend(chunk)
   if len(data)>limit:raise ValueError('approved reader response cap')
  return bytes(data)

def _reader_attempt(host,asset,sha256):
 """Isolate the complete read-only gate so a slow peer cannot extend its wall budget."""
 result=subprocess.run([sys.executable,str(Path(__file__).resolve()),'--approved-reader-check',host,asset,sha256],stdout=subprocess.PIPE,timeout=63)
 if result.returncode==75:raise TimeoutError('approved reader GET timeout')
 result.check_returncode()
 _,expected_sri=approved_reader_identity(asset,sha256)
 if result.stdout!=expected_sri.encode()+b'\n':raise ValueError('approved reader check response')
 return expected_sri

def verify_approved_reader(host,asset,sha256,getter=None):
 """Retry only a read timeout, once; restart the entire index + asset gate."""
 if getter is not None:return _verify_approved_reader_once(host,asset,sha256,getter)
 import time
 checked_host(host);approved_reader_identity(asset,sha256)
 try:
  return _reader_attempt(host,asset,sha256)
 except (TimeoutError,subprocess.TimeoutExpired):
  print('APPI approved reader GET timed out; one bounded whole-gate retry in 3s',flush=True)
  time.sleep(3)
 return _reader_attempt(host,asset,sha256)

def _approved_reader_worker(host,asset,sha256):
 """Internal subprocess entry; no writes, render or credentials."""
 import requests
 try:
  sri=_verify_approved_reader_once(host,asset,sha256)
 except (TimeoutError,requests.exceptions.Timeout):
  return 75
 print(sri,flush=True)
 return 0

def _verify_approved_reader_once(host,asset,sha256,getter=None):
 """Must pass immediately before compressed publication; index SRI + actual asset bytes."""
 import hashlib,re
 from html.parser import HTMLParser
 expected_path,expected_sri=approved_reader_identity(asset,sha256)
 origin=checked_host(host).removesuffix('/online')
 getter=getter or bounded_reader_get
 class ReaderHTML(HTMLParser):
  def __init__(self):
   super().__init__(convert_charrefs=True);self.matches=[]
  def handle_starttag(self,tag,attrs):
   if tag!='script':return
   sources=[v for k,v in attrs if k=='src']
   if any(isinstance(v,str) and urlparse(v).path.lstrip('/').startswith('ms_online_') and '/' not in urlparse(v).path.lstrip('/') for v in sources):
    if len({k for k,_ in attrs})!=len(attrs):raise ValueError('duplicate reader attributes')
    self.matches.append(dict(attrs))
 html=getter(origin+'/index.html',1_000_000,'index')
 if not isinstance(html,bytes) or not 0<len(html)<=1_000_000:raise ValueError('approved index size')
 parser=ReaderHTML();parser.feed(html.decode('utf-8','strict'));parser.close()
 if len(parser.matches)!=1:raise ValueError('expected one active core reader')
 tag=parser.matches[0]
 if tag.get('src')!=expected_path or tag.get('integrity')!=expected_sri or tag.get('crossorigin')!='anonymous' or tag.get('type','') not in ('','text/javascript','application/javascript'):
  raise ValueError('active index does not reference approved reader SRI')
 raw=getter(origin+expected_path,8_000_000,'script')
 if not isinstance(raw,bytes) or not 0<len(raw)<=8_000_000 or hashlib.sha256(raw).hexdigest()!=sha256:raise ValueError('approved reader asset SHA mismatch')
 return expected_sri

def verify_scope_bundle(path,plan,model=None,*,codec_policy=None):
 """Fail closed before upload: exact complete model(s), no extra rows or namespaces."""
 import zipfile,hashlib,re
 from datetime import datetime,timedelta
 from ci_plan import REQUIRED_MODELS,PIDS,REGIONS
 from catalog_bridge import validated_entry
 wanted=REQUIRED_MODELS if model is None else (model,)
 if not set(wanted)<=set(REQUIRED_MODELS):raise ValueError('unsupported exact model scope')
 expected={(m,r,p,h) for m in wanted for r in REGIONS for p in PIDS for h in ([72] if p=='appiper72' else [24,48,72])}
 actual=set();references=set();diagnostic_identity={}
 with zipfile.ZipFile(path) as z:
  # Do not extract archive paths. Only exact positively enumerated regular
  # files are accepted; reject symlink/special-entry metadata by construction.
  import stat
  for info in z.infolist():
   mode=(info.external_attr>>16)&0xFFFF
   if info.is_dir() or (stat.S_IFMT(mode) not in (0,stat.S_IFREG)) or mode&0o111:raise ValueError('non-regular ZIP entry')
  names=z.namelist()
  if len(names)>128 or sum(i.file_size for i in z.infolist() if i.filename!='catalog.json')>50_000_000:raise ValueError('bundle raw cap')
  if len(names)!=len(set(names)) or z.getinfo('catalog.json').file_size>2_000_000:raise ValueError('bundle shape')
  c=json.loads(z.read('catalog.json'))
  if set(c)!={'schema','items'} or c['schema']!=1 or not isinstance(c['items'],list) or len(c['items'])!=len(expected):raise ValueError('incomplete scope')
  for row in c['items']:
   x=row['appi'];m,p,r,run,v,h=validated_entry(x)
   f=f"data/appi/{m}/{run}/{r}/{p}_{v}."+("webp" if r=="me" else "png")
   identity=(m,r,p,h)
   if identity not in expected or identity in actual or run!=plan['run'] or row.get('f')!=f or (row.get('m'),row.get('r'),row.get('p'),row.get('s'),row.get('v'),row.get('run'))!=(m,r,p,h,v,run):raise ValueError('scope row identity')
   actual.add(identity)
   assets=x.get('diagnostic_assets',{})
   if set(assets)!=({'cams','wide','population'} if model=='ecmwf' else {'cams','iran','wide','population'}):raise ValueError('diagnostic scope')
   expected_ifs=datetime.fromisoformat(plan['ifs_cycle']);expected_cams=datetime.fromisoformat(plan['cams_cycle'])
   for name,q in assets.items():
    source,res={'cams':('CAMS',.4),'wide':('IFS',.25),'iran':('IFS',.1),'population':('WorldPop',.1)}[name]
    if q['source']!=source or q['resolution']!=res:raise ValueError('diagnostic native source')
    if source=='WorldPop':
     if not isinstance(q.get('cycle'),str) or not re.fullmatch(r'20\d{2}',q['cycle']) or q.get('valid_start') is not None or q.get('valid_end') is not None:raise ValueError('static diagnostic provenance')
    else:
     if datetime.fromisoformat(q['cycle'])!=(expected_cams if source=='CAMS' else expected_ifs) or datetime.fromisoformat(q['valid_start'])!=expected_ifs or datetime.fromisoformat(q['valid_end'])!=expected_ifs+timedelta(hours=72):raise ValueError('diagnostic exact cycle/window')
    name=q['url']
    if not re.fullmatch(r'data/appi/diagnostics/diagnostics-[a-z0-9-]+-[a-f0-9]{12}\.json',name) or not re.fullmatch(r'[a-f0-9]{64}',q['sha256']) or not name.endswith(q['sha256'][:12]+'.json'):raise ValueError('diagnostic path')
    if type(q['bytes']) is not int or not (0<q['bytes']<=8_000_000) or z.getinfo(name).file_size!=q['bytes']:raise ValueError('diagnostic cap')
    key=(q['bytes'],q['sha256'])
    if name in diagnostic_identity and diagnostic_identity[name]!=key:raise ValueError('diagnostic reference conflict')
    if name not in diagnostic_identity:
     raw=z.read(name)
     if hashlib.sha256(raw).hexdigest()!=q['sha256']:raise ValueError('diagnostic integrity')
     if codec_policy is not None:
      doc=json.loads(raw)
      if not isinstance(doc,dict) or not isinstance(doc.get('fields'),dict) or not doc['fields'] or any(doc.get(k)!=q.get(k) for k in ('source','cycle','valid_start','valid_end','resolution')):raise ValueError('diagnostic codec manifest')
      for field in doc['fields'].values():
       if not isinstance(field,dict) or ('codec' in field and (field['codec']!='gzip' or not codec_policy)):raise ValueError('compressed diagnostic requires reader gate')
    diagnostic_identity[name]=key;references.add(name)
   if not 0<x['file_bytes']<=4_000_000 or z.getinfo(f).file_size!=x['file_bytes'] or hashlib.sha256(z.read(f)).hexdigest()!=x['file_sha256']:raise ValueError('raster integrity')
   references.add(f)
  if actual!=expected or set(names)!=references|{'catalog.json'}:raise ValueError('unexpected scope paths')
 return len(actual)

def last_complete_run(cat, model):
    """Latest metadata-validated complete independent public APPI package."""
    rows = {}
    for x in cat.get('items', []):
        run = x.get('run')
        if (x.get('m') == model and isinstance(x.get('appi'), dict)
                and isinstance(x.get('f'), str) and x['f'].startswith('data/appi/')
                and isinstance(run, str) and len(run) == 10
                and run.isascii() and run.isdigit()):
            rows.setdefault(run, []).append(x)
    for run in sorted(rows, reverse=True):
        if len(rows[run]) == 30 and select({'models': {model: {'run': run}}, 'items': rows[run]}, model)['status'] == 'already_complete':
            return run
    return ''

def select_staged(cat, ready=None):
    """One exact scope; oldest complete public package first, 9km wins ties."""
    by = {m: select(cat, m) for m in ('ecmwf', 'ecmwf9')}
    candidates = []
    for model, p in by.items():
        if p['status'] != 'build':
            continue
        last = last_complete_run(cat, model)
        if last and p['run'] <= last:
            continue  # no republish or regression of an already complete public series
        candidates.append((last, model != 'ecmwf9', {**p, 'model': model}))
    for _, _, p in sorted(candidates, key=lambda item: item[:2]):
        if ready is None:
            return p  # pure local/plan-only, zero source requests
        verified, reason = ready(p)
        print(reason, flush=True)
        if verified is not None:
            return verified  # never probe another model after a ready candidate
    if all(p['status'] == 'already_complete' for p in by.values()):
        return {'status': 'already_complete', 'scopes': by}
    return {'status': 'deferred', 'scopes': by}

def main():
 q=argparse.ArgumentParser();q.add_argument('--catalog',help='local manifest for dry-run planning');q.add_argument('--scratch',default='appi_scratch');q.add_argument('--out',default='appi_out');q.add_argument('--static',default='static');q.add_argument('--plan-only',action='store_true');q.add_argument('--publish',action='store_true');scope=q.add_mutually_exclusive_group();scope.add_argument('--model',choices=('ecmwf','ecmwf9'));scope.add_argument('--staged',action='store_true');q.add_argument('--ifs-fetch-workers',type=int,choices=(1,2),default=1);q.add_argument('--compress-native',action='store_true');q.add_argument('--reader-asset',default=os.getenv('METSTAT_APPI_READER_ASSET'));q.add_argument('--reader-sha256',default=os.getenv('METSTAT_APPI_READER_SHA256'));a=q.parse_args()
 if a.publish and (os.getenv('METSTAT_APPI_ENABLED')!='1' or os.getenv('METSTAT_APPI_RELEASE_APPROVED')!='1'):raise ValueError('exact release gate not enabled')
 if a.catalog and a.publish:raise ValueError('cannot publish from a local fixture catalog')
 if a.catalog:cat=json.loads(Path(a.catalog).read_text());host=None
 else:
  if not a.publish:raise ValueError('explicit local catalog required for local plan')
  host=checked_host(os.environ['MX_HOST']);cat=read_catalog(host,preflight_retry=True)
 def staged_ready(plan):
  if a.compress_native:approved_reader_identity(a.reader_asset,a.reader_sha256)
  return choose_ready_source(plan)
 p=select_staged(cat,ready=staged_ready if a.publish and not a.plan_only else None) if a.staged else select(cat,a.model)
 if a.staged:
  if p['status']=='build':a.model=p['model']
  else:
   print(json.dumps(p),flush=True)
   if p['status']=='already_complete' and a.publish and not a.plan_only:
    for model in ('ecmwf','ecmwf9'):check_public_samples(host,cat,model)
   return
 # Never rebuild an already committed model package when the missing model
 # is now ready: the immutable raster path may have a different CAMS cycle.
 if a.model is None and p['status']=='build':
  by={m:select(cat,m) for m in ('ecmwf','ecmwf9')}
  missing=[m for m,q in by.items() if q.get('status')=='build' and q.get('run')==p['run']]
  done=[m for m,q in by.items() if q.get('status')=='already_complete' and q.get('run')==p['run']]
  if len(missing)==1 and len(done)==1:
   a.model=missing[0];p=by[a.model]
 print(json.dumps(p),flush=True)
 if p['status']=='already_complete' and a.publish and not a.plan_only:check_public_samples(host,cat,a.model);return
 if p['status']!='build' or a.plan_only:return
 if not a.publish:raise ValueError('use auto_appi.py directly to build a local scratch candidate')
 if a.compress_native:approved_reader_identity(a.reader_asset,a.reader_sha256)
 if not a.staged:
  p,reason=choose_ready_source(p)
  print(reason,flush=True)
  if p is None:
   print('APPI deferred: exact source not ready; existing sidecar preserved',flush=True);return
 if a.compress_native:verify_approved_reader(host,a.reader_asset,a.reader_sha256)
 key=os.environ.get('MX_KEY','')
 if not key:raise ValueError('missing upload credential')
 args=[sys.executable,str(Path(__file__).with_name('auto_appi.py')),'--ifs-cycle',p['ifs_cycle'],'--cams-cycle',p['cams_cycle'],'--scratch',a.scratch,'--out',a.out,'--static',a.static]
 if a.model:args+=['--output-model',a.model]
 if a.compress_native:args+=['--compress-native']
 if a.ifs_fetch_workers==2:args+=['--ifs-fetch-workers','2']
 subprocess.run(args,check=True)
 latest_cat=read_catalog(host)
 latest=select(latest_cat,a.model)
 if a.staged and last_complete_run(latest_cat,a.model)>=p['run']:raise RuntimeError('newer or already complete public APPI package')
 if latest.get('status')!='build' or latest.get('run')!=p['run'] or latest.get('expected_maps')!=p['expected_maps']:raise RuntimeError('authoritative weather run changed or package already complete')
 import requests
 out=Path(a.out)/'appi_transfer.zip'
 verify_scope_bundle(out,p,a.model,codec_policy=a.compress_native)
 if a.compress_native:
  # Recheck immediately before the write: another approved UI release may
  # have changed the index while the native source was being acquired.
  verify_approved_reader(host,a.reader_asset,a.reader_sha256)
 # Never retry an ambiguous write; verify actual current catalog once after attempt.
 try:
  with out.open('rb')as f:r=requests.post(host+'/appi_ingest.php',files={'bundle':('appi_transfer.zip',f,'application/zip')},headers={'X-Upload-Key':key},timeout=(15,180),allow_redirects=False)
  if r.status_code!=200 or not r.json().get('ok'):raise RuntimeError('APPI host did not accept package')
 except Exception:
  if select(read_catalog(host),a.model)['status']!='already_complete':raise
 result=read_catalog(host)
 if select(result,a.model)['status']!='already_complete':raise RuntimeError('public catalog failed readback')
 check_public_samples(host,result,a.model)
if __name__=='__main__':
 if len(sys.argv)==5 and sys.argv[1]=='--approved-reader-check':
  sys.exit(_approved_reader_worker(*sys.argv[2:]))
 main()
