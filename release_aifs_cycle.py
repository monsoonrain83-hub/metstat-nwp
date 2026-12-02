"""AIFS pilot: exact reviewed 9-frame release to the independent phase70 endpoint.
Dry-run by default. Never constructs approvals, reads host config, or retries writes.
"""
import argparse
import hashlib
import io
import json
import os
import re
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zipfile import ZipFile
from world_cycle_audit import audit

URL='https://wtafkik.ir/online/nwp_world_release.php'
LEADS=(6,12,18,24)
EXPECTED={(h,p) for h in LEADS for p in ('p6','pacc')}|{(24,'p24')}
FLAGS=('approved','geometry_verified','units_verified','legacy_comparison_verified',
       'boundary_approved','license_verified','terrain_complete')
HASHES=('boundary_sha256','dem_sha256','orography_sha256','correction_version_sha256')

def require(ok, msg):
    if not ok:
        raise ValueError(msg)

def sha(b):
    return hashlib.sha256(b).hexdigest()

def ishash(s):
    return isinstance(s,str) and re.fullmatch('[a-f0-9]{64}',s) is not None

def bounded(z,name,max_bytes):
    info=z.getinfo(name)
    require(not info.is_dir() and 0<info.file_size<=max_bytes,'invalid archive entry: '+name)
    return z.read(info)

def read_file(path, limit):
    require(path.is_file() and not path.is_symlink() and 0<path.stat().st_size<=limit,'invalid input file')
    with path.open('rb') as f:
        b=f.read(limit+1)
    require(len(b)<=limit,'input too large')
    return b

PROTECTED_ASSET_SHA='03a49fa6b99e9f113538e09af3200a9388154653a20bb378d8fed90e84d4cede'
PROTECTED_POLYGONS_SHA='44f3dc95a51a31cf49b1f25d8cf14a53786d9190e3dded7ab7c131bc8c7eb030'

def protected_boundary(raw):
    doc=json.loads(raw)
    require(doc.get('source_sha256')==PROTECTED_ASSET_SHA,'unexpected protected asset')
    canonical=json.dumps(doc['polygons'],ensure_ascii=False,separators=(',',':')).encode()
    require(sha(canonical)==PROTECTED_POLYGONS_SHA,'protected Iran polygons changed')


def plan(archive, approval, evidence, require_protected=False):
    require(isinstance(approval,dict) and all(approval.get(k) is True for k in FLAGS),'independent approval required')
    require(ishash(approval.get('evidence_sha256')) and sha(evidence)==approval['evidence_sha256'],'independent evidence mismatch')
    rows=approval.get('frames')
    require(isinstance(rows,list) and len(rows)==9,'exact nine-frame approval required')
    available={}
    with ZipFile(io.BytesIO(read_file(archive,96*1048576))) as outer, tempfile.TemporaryDirectory() as td:
        names=outer.namelist()
        require(len(names)==len(set(names)) and len(names)<=16,'invalid outer archive')
        paths=[]
        protected='boundary-audit/iran_boundary_site.json'
        if protected in names:
            boundary=bounded(outer,protected,1048576)
            protected_boundary(boundary)
        else:
            require(not require_protected,'publication requires unchanged protected Iran boundary')
            boundary=bounded(outer,'boundary-audit/iran_boundary_10m.json',1048576)
        for h in LEADS:
            raw=bounded(outer,f'cycle/f{h:03}.zip',24*1048576)
            path=Path(td)/f'f{h:03}.zip'
            path.write_bytes(raw)
            paths.append(path)
        result=audit(paths)
        declared=json.loads(bounded(outer,'cycle/cycle-audit.json',1048576))
        require(result==declared,'cycle audit mismatch')
        require({(f['lead'],f['product']) for f in result['frames']}==EXPECTED,'incomplete pilot coverage')
        run=datetime.fromisoformat(result['init_utc'])
        require(run.utcoffset()==timedelta(0) and run.hour in (0,6,12,18),'invalid init UTC')
        rid=run.strftime('%Y%m%d%H')
        require(approval.get('run')==rid and approval.get('domain')==result['domain'],'approval cycle or domain mismatch')
        for h,path in zip(LEADS,paths):
            with ZipFile(path) as z:
                s=json.loads(bounded(z,'stage/manifest.json',4*1048576))
                r=json.loads(bounded(z,'rendered/manifest.json',4*1048576))
                se=s['source_evidence']
                require(sha(boundary)==se['boundary_sha256'],'boundary archive mismatch')
                for k in HASHES:
                    require(ishash(se.get(k)) and se[k]==approval.get(k),'approval source mismatch: '+k)
                valid=(run+timedelta(hours=h)).strftime('%Y%m%d%H')
                for p,q in r['fields'].items():
                    require((h,p) in EXPECTED,'unexpected product')
                    a=s['products'][p]
                    b=bounded(z,'rendered/'+p+'.webp',4*1048576)
                    require(b[:4]==b'RIFF' and b[8:16]==b'WEBPVP8L','not lossless WebP')
                    available[p,valid]=({'product':p,'valid':valid,'sha256':sha(b),
                        'source_array_sha256':a['sha256'],'interval_start_hours':q['interval_start_hours'],
                        'interval_end_hours':q['interval_end_hours'],'units':'mm','palette':q['palette'],
                        'finite_fraction':q['finite_fraction'],'corrected':True},b)
        files=[]
        seen=set()
        for row in rows:
            require(isinstance(row,dict),'invalid approval frame')
            k=(row.get('product'),row.get('valid'))
            require(k in available and k not in seen,'duplicate or unknown approval frame')
            seen.add(k)
            expected,b=available[k]
            require(all(row.get(f)==v for f,v in expected.items()),'approval frame mismatch')
            require(ishash(row.get('palette_sha256')),'missing reviewed palette hash')
            require(row['palette']=='pr_h24' and .98<=row['finite_fraction']<=1,'palette or coverage mismatch')
            files.append((f'{k[0]}_{k[1]}.webp',b))
        require(len(seen)==len(available)==9 and sum(len(b) for _,b in files)<=16*1048576,'batch mismatch')
        return rid,files

def send(rid,files,key,session=None,now=None):
    # Exact destination, TLS verification enabled, no redirects, no automatic retries.
    require(isinstance(key,str) and bool(key) and key.strip()==key,'missing upload key')
    run=datetime.strptime(rid,'%Y%m%d%H').replace(tzinfo=timezone.utc)
    now=now or datetime.now(timezone.utc)
    require(timedelta(0)<=now-run<=timedelta(hours=36),'expired or future run')
    if session is None:
        import requests
        session=requests.Session()
        session.trust_env=False
    headers={'X-Upload-Key':key}
    r=session.post(URL,params={'a':'ping'},headers=headers,timeout=(10,30),allow_redirects=False)
    require(r.status_code==200,'host preflight HTTP '+str(r.status_code))
    p=r.json()
    require(p.get('ok') is True and 'worldrelease-v2' in p.get('caps',[])
            and p.get('legacy_baseline_verified') is True and p.get('release_requires_approval') is True,
            'unexpected host capability')
    r=session.post(URL,params={'a':'worldrelease'},headers=headers,
        data={'model':'aifsw','run':rid},files=[('png[]',(n,b,'image/webp')) for n,b in files],
        timeout=(10,110),allow_redirects=False)
    require(r.status_code==200,'release HTTP '+str(r.status_code)+'; inspect host before retry')
    v=r.json()
    require(v.get('ok') is True and v.get('model')=='aifsw' and v.get('run')==rid
            and v.get('accepted')==len(files) and type(v.get('done')) is int and v['done']>=len(files),
            'unexpected release response; inspect host before retry')
    return {k:v[k] for k in ('model','run','accepted','done')}

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--artifact',type=Path,required=True)
    p.add_argument('--approval',type=Path,required=True)
    p.add_argument('--review-evidence',type=Path,required=True)
    p.add_argument('--publish',action='store_true')
    a=p.parse_args()
    approval=json.loads(read_file(a.approval,262144))
    run,files=plan(a.artifact,approval,read_file(a.review_evidence,16*1048576),require_protected=a.publish)
    result=send(run,files,os.environ.get('MX_KEY')) if a.publish else {
        'dry_run':True,'run':run,'model':'aifsw','frames':[n for n,_ in files],
        'bytes':sum(len(b) for _,b in files)}
    print(json.dumps(result,indent=2))

if __name__=='__main__':
    main()
