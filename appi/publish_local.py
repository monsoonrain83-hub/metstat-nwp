"""APPI-only atomic publisher filesystem fixture, no network or production writes.
Run under existing IFS model/forecast execution after source validation.
Must be tested against exact live host and authorized before activation.
"""
import json,hashlib,os,fcntl,tempfile,shutil
from pathlib import Path
from catalog_bridge import validated_entry
MAX_BYTES=50_000_000
def digest(path):
 b=Path(path).read_bytes();return len(b),hashlib.sha256(b).hexdigest()
def json_read(path,default=None):return json.loads(Path(path).read_text()) if Path(path).exists() else default
def atomic_json(path,obj):
 path=Path(path);f=tempfile.NamedTemporaryFile(mode='w',encoding='utf8',dir=path.parent,prefix='.catalog-',delete=False)
 try:
  with f:json.dump(obj,f,ensure_ascii=False,separators=(',',':'));f.flush();os.fsync(f.fileno())
  os.replace(f.name,path)
 finally:
  if os.path.exists(f.name):os.unlink(f.name)
def publish_fixture(root,fixture,*,diagnostics_dir=None,simulate_error=False):
 root=Path(root).resolve();fixture=Path(fixture).resolve();out=root/'data/appi'
 if not (root/'data/manifest.json').is_file():raise ValueError('existing base weather manifest required')
 # independent local APPI lock: no ordinary NWP publisher/state file mutation
 out.mkdir(parents=True,exist_ok=True)
 with open(out/'.appi.lock','a') as lock:
  fcntl.flock(lock.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
  base=json_read(root/'data/manifest.json');new=json_read(fixture/'catalog.json')
  expected=set();rows=[];assets={};total=0
  for row in new['items']:
   if 'appi' not in row:continue
   e=row['appi'];m,p,r,run,ts,lead=validated_entry(e)
   if base['models'].get(m,{}).get('run')!=run:raise ValueError('base IFS run no longer current')
   f=f"data/nwp/{m}/{run}/{r}/{p}_{ts}."+('webp' if r=='me' else 'png')
   if row['f']!=f or f in expected:raise ValueError('path mismatch')
   expected.add(f);src=fixture/f
   size,sha=digest(src)
   if size!=e['file_bytes'] or sha!=e['file_sha256']:raise ValueError('invalid tile hash')
   path=f.replace('data/nwp/','data/appi/',1);assets[path]=src;total+=size
   rows.append(dict(row,f=path))
  if not rows or len(rows)>240:raise ValueError('invalid APPI package')
  if diagnostics_dir:
   d=Path(diagnostics_dir);index=(d/'diagnostics-index.mjs').read_text().strip()
   assert index.startswith('export const diagnosticsIndex=') and index.endswith(';')
   desc=json.loads(index[len('export const diagnosticsIndex='):-1])
   for name,q in desc.items():
    local=d/q['url'][2:]
    if local.parent!=d or not local.name.startswith('diagnostics-'):raise ValueError('diagnostic path')
    size,sha=digest(local)
    if size!=q['bytes'] or sha!=q['sha256']:raise ValueError('diagnostic hash')
    url='data/appi/diagnostics/'+local.name;assets[url]=local;total+=size
    q['url']=url
   for row in rows:row['appi']['diagnostic_assets']=desc
  if total>MAX_BYTES:raise ValueError('APPI package limit')
  prev=json_read(out/'catalog.json',{'schema':1,'items':[]})
  # Immutable actual files. Never replace a prior verified map by different bytes.
  staged=[]
  try:
   for path,src in assets.items():
    dst=root/path;dst.parent.mkdir(parents=True,exist_ok=True)
    if dst.exists():
     if digest(dst)!=digest(src):raise ValueError('immutable path hash collision')
     continue
    tmp=Path(str(dst)+'.stage')
    with open(tmp,'wb') as f:
     f.write(src.read_bytes());f.flush();os.fsync(f.fileno())
    if digest(tmp)!=digest(src):raise ValueError('staging digest')
    staged.append((tmp,dst))
   if simulate_error:raise RuntimeError('injected interrupted publish')
   # Check authoritative ordinary weather run again; if changed, do not publish APPI manifest.
   last=json_read(root/'data/manifest.json')
   if any(last['models'].get(row['m'],{}).get('run')!=row['run'] for row in rows):raise RuntimeError('weather run changed during preparation')
   for tmp,dst in staged:os.replace(tmp,dst)
   # Keep 2 latest APPI runs/model in the manifest. Physical cleanup intentionally separate.
   merged={row['f']:row for row in prev['items']};merged.update({row['f']:row for row in rows})
   keep={m:sorted({r['run'] for r in merged.values() if r['m']==m},reverse=True)[:2] for m in ('ecmwf','ecmwf9')}
   merged=[r for r in merged.values() if r['run'] in keep.get(r['m'],[])]
   atomic_json(out/'catalog.json',{'schema':1,'items':merged})
  finally:
   for tmp,_ in staged:
    if tmp.exists():tmp.unlink()
  return {'items':len(rows),'bytes':total,'manifest_rows':len(merged),'retained_runs':keep}
