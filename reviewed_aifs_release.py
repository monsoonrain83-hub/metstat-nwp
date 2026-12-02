"""Review and submit one bounded AIFS precipitation cycle.

This module never creates or changes geographic data. All heavy work is on
the runner. Publication is only possible with a GitHub-issued, evidence-bound
OIDC token accepted by the host's independent pinned policy.
"""
import hashlib
import io
import json
import os
import subprocess
from datetime import datetime,timedelta,timezone
from pathlib import Path
from zipfile import ZipFile,ZIP_STORED
import argparse
import numpy as np
from PIL import Image
from release_aifs_cycle import plan,protected_boundary,FLAGS,EXPECTED,URL,HASHES,sha
from world_cycle_audit import audit
from world_iran_adapter import polygon_mask

PIN={'boundary_sha256':'f5baf7608cfd306ab1ccbcf982ab0664f7a3b854b441d4d78c5d9ebe630b2264',
     'dem_sha256':'8ba8bd4e254db887992b1885ca343c3dfc419dd2476365b01460efa0fcc5b94d',
     'correction_version_sha256':'1b222183afbd38ffb3a65d43982afd7a94f67ec9b228f2a9d755b55e2390c61e',
     'orography_sha256':'edb705c0cc7a13ec0ce9103dd45d0f9586a8e2107337a3c7dd164aa67d129f0e'}
LEADS=(6,12,18,24)
CATALOG='https://wtafkik.ir/online/data/manifest.json'

def require(condition,message):
    if not condition: raise ValueError(message)

def fetch_catalog(session):
    with session.get(CATALOG,stream=True,allow_redirects=False,timeout=(10,40)) as r:
        require(r.status_code==200,'live catalog not available')
        buf=bytearray()
        for part in r.iter_content(65536):
            buf.extend(part)
            require(len(buf)<=64*1048576,'catalog size exceeds limit')
    return json.loads(buf)

def palette_hash(scale):
    # Identical serialization to the PHP uploader, without guessing float syntax.
    r=subprocess.run(['php','-r','$v=json_decode(stream_get_contents(STDIN),true,16,JSON_THROW_ON_ERROR); echo hash("sha256",json_encode($v,JSON_UNESCAPED_UNICODE|JSON_UNESCAPED_SLASHES|JSON_THROW_ON_ERROR));'],
                     input=json.dumps(scale,separators=(',',':')).encode(),stdout=subprocess.PIPE,check=True,timeout=5)
    return r.stdout.decode()

def build(root,catalog):
    paths=[root/'cycle'/f'f{h:03}.zip' for h in LEADS]
    result=audit(paths)
    require({(f['lead'],f['product']) for f in result['frames']}==EXPECTED,'missing frame')
    raw=(root/'boundary-audit/iran_boundary_site.json').read_bytes()
    protected_boundary(raw)
    require(sha(raw)==PIN['boundary_sha256'],'boundary digest changed')
    poly=json.loads(raw)['polygons']
    # Only the Iran window requires polygon evaluation.
    x=np.arange(1440)*.25-180;y=np.arange(721)*.25-90
    xi=np.flatnonzero((x>=43)&(x<=64));yi=np.flatnonzero((y>=24)&(y<=41))
    X,Y=np.meshgrid(x[xi],y[yi])
    mask=np.zeros((721,1440),bool);mask[np.ix_(yi,xi)]=polygon_mask(X,Y,poly)
    require(int(mask.sum())==2490,'protected raster mask differs')
    official=json.loads((root/'evidence/official-comparison.json').read_text())
    require(official['run']==result['init_utc'] and official['source']=='ECMWF Open Data AIFS Single','official comparison identity')
    comparisons={(r['lead'],r['product']):r for r in official['comparison']}
    require(len(official['comparison'])==8 and set(comparisons)=={(h,p) for h in LEADS for p in ('p6','pacc')},'comparison coverage')
    for (h,p),r in comparisons.items():
        # Open-Meteo precipitation is quantized to 0.1 mm. Bound every cell
        # to half that quantum per native six-hour interval, plus float error.
        bound=.05*(1 if p=='p6' else h//6)+.0001
        require(r['coverage']==1 and 0<=r['mae_mm']<=bound and 0<=r['max_abs_mm']<=bound,'official quantization comparison exceeds bound')
    scale=catalog['scales']['pr_h24']; ph=palette_hash(scale)
    colors=np.array([tuple(bytes.fromhex(c.lstrip('#'))) for c in scale['c']],np.uint8)
    edges=np.asarray([np.inf if e is None else e for e in scale['e']])
    require(len(colors)+1==len(edges),'palette structure')
    params={p['id']:p for p in catalog['params']}
    for p in ('p6','p24','pacc'):
        require(params[p]['unit']=='mm' and params[p]['sc']=='pr_h24','live parameter contract')
    rows=[]; totals={}; sums={k:np.zeros((721,1440),np.float64) for k in ('native_mm','world_mm')}
    run=datetime.fromisoformat(result['init_utc'])
    for h,path in zip(LEADS,paths):
        with ZipFile(path) as z:
            s=json.loads(z.read('stage/manifest.json'));r=json.loads(z.read('rendered/manifest.json'))
            require(all(s['source_evidence'].get(k)==v for k,v in PIN.items()),'source fingerprint differs')
            fields={}
            for p,q in r['fields'].items():
                require(q['colors']==scale['c'] and q['edges']==scale['e'],'live palette differs')
                qa=q['terrain_qa']
                require(qa['legacy_dem_mask_preserved'] is True and qa['native_iran_cells']==2490
                        and qa['native_iran_coverage_fraction']==1 and qa['outside_iran_unchanged'] is True
                        and qa['complete_iran_correction'] is True and qa['unsupported_iran_cells']==0,'terrain QA')
                with np.load(io.BytesIO(z.read('stage/'+p+'.npz')),allow_pickle=False) as a:
                    native=a['native_mm'];world=a['world_mm']
                    require(native.shape==world.shape==mask.shape and np.isfinite(native).all() and np.isfinite(world).all()
                            and native.min()>=0 and world.min()>=0,'physical data')
                    require(np.array_equal(native[~mask],world[~mask]) and not np.any((native==0)&(world!=0)),'outside mask or precipitation zero changed')
                    b=z.read('rendered/'+p+'.webp')
                    expected=colors[np.clip(np.searchsorted(edges,world,side='right')-1,0,len(colors)-1)]
                    with Image.open(io.BytesIO(b)) as im:
                        actual=np.asarray(im.convert('RGBA'))
                    require(actual.shape==mask.shape+(4,) and np.all(actual[:,:,3]==255)
                            and np.array_equal(actual[:,:,:3],expected[::-1]),'independent pixel replay')
                    fields[p]={'native_mm':native.copy(),'world_mm':world.copy()}
                rows.append({'product':p,'valid':(run+timedelta(hours=h)).strftime('%Y%m%d%H'),
                  'sha256':sha(b),'source_array_sha256':s['products'][p]['sha256'],
                  'interval_start_hours':q['interval_start_hours'],'interval_end_hours':h,'units':'mm',
                  'palette':'pr_h24','palette_sha256':ph,'finite_fraction':1.0,'corrected':True})
            for k in sums:
                sums[k]+=fields['p6'][k]
                require(np.allclose(sums[k],fields['pacc'][k],rtol=0,atol=.0001),'temporal accumulation mismatch')
                if h==24:require(np.array_equal(fields['p24'][k],fields['pacc'][k]),'p24 differs from pacc')
    evidence=json.dumps({'cycle':result,'official':official,'policy':PIN,'palette_sha256':ph,
       'outside_mask_exact':True,'independent_pixel_count':9*721*1440,'temporal_conservation_tolerance_mm':.0001,
       'legacy_formula':'unchanged verified engine and preserved DEM footprint; coastal same-cell aggregation',
       'approval_scope':'nine AIFS precipitation frames only'},separators=(',',':')).encode()
    approval={k:True for k in FLAGS}
    approval.update(PIN);approval.update(run=run.strftime('%Y%m%d%H'),domain=result['domain'],
                                         evidence_sha256=sha(evidence),frames=rows)
    return approval,evidence

def archive(root,dest):
    with ZipFile(dest,'x',ZIP_STORED) as z:
        for rel in ['boundary-audit/iran_boundary_site.json','cycle/cycle-audit.json']+[f'cycle/f{h:03}.zip' for h in LEADS]:
            z.write(root/rel,rel)

def publish(root,approval,evidence,session,key):
    raw=json.dumps(approval,separators=(',',':')).encode()
    bundle=root/'reviewed.zip';archive(root,bundle)
    rid,files=plan(bundle,approval,evidence,require_protected=True)
    require(timedelta(0)<=datetime.now(timezone.utc)-datetime.strptime(rid,'%Y%m%d%H').replace(tzinfo=timezone.utc)<=timedelta(hours=36),'run expired')
    audience='metstat-aifs:'+sha(raw)
    tokenurl=os.environ['ACTIONS_ID_TOKEN_REQUEST_URL']
    from urllib.parse import urlsplit
    u=urlsplit(tokenurl)
    require(u.scheme=='https' and u.hostname and u.hostname.endswith('.actions.githubusercontent.com') and not u.username and not u.password,'OIDC request endpoint')
    r=session.get(tokenurl,params={'audience':audience},headers={'Authorization':'Bearer '+os.environ['ACTIONS_ID_TOKEN_REQUEST_TOKEN']},timeout=(10,20),allow_redirects=False)
    require(r.status_code==200,'OIDC token request failed')
    token=r.json()['value']
    r=session.post(URL,params={'a':'worldrelease'},headers={'X-Upload-Key':key},
        data={'model':'aifsw','run':rid,'review':raw.decode(),'oidc':token},
        files=[('png[]',(n,b,'image/webp')) for n,b in files],timeout=(10,110),allow_redirects=False)
    if r.status_code!=200:
        # Never print an arbitrary body, credentials, token, or PHP traceback.
        allowed={'release not approved','missing existing catalog','model namespace conflict','older run',
                 'release palette mismatch','release palette changed','release immutable frame conflict',
                 'unsafe path','release model or run','release disk','release rejected'}
        codes={'issuer_unavailable','issuer_response','issuer_keys','signature_rejected','token_header','token_encoding',
               'workflow_identity','event_rejected','token_time','review_fingerprint','review_identity','review_coverage',
               'review_flags','review_format','unknown'}
        try:
            data=r.json() if len(r.content)<=16384 else {}
            msg=data.get('error');reason=data.get('reason')
        except (ValueError,AttributeError):
            msg=reason=None
        raise ValueError('host release HTTP '+str(r.status_code)+
                         (': '+msg if isinstance(msg,str) and msg in allowed else '')+
                         (' ['+reason+']' if isinstance(reason,str) and reason in codes else ''))
    v=r.json()
    require(v.get('ok') is True and v.get('model')=='aifsw' and v.get('run')==rid and v.get('accepted')==9 and v.get('done')>=9,'release acknowledgement')
    # Independently check the public catalog; no raw response or token logged.
    cat=fetch_catalog(session);m=cat['models']['aifsw']
    require(m['run']==rid and m['done']>=9,'public catalog not updated')
    got={(i['p'],i['v'],i.get('g',{}).get('sha256')) for i in cat['items'] if i.get('m')=='aifsw' and i.get('r')=='world'}
    require(all((q['product'],q['valid'],q['sha256']) in got for q in approval['frames']),'public catalog missing reviewed maps')
    print(json.dumps({'model':'aifsw','run':rid,'published':9,'catalog_verified':True}))

def main():
    import requests
    p=argparse.ArgumentParser();p.add_argument('--root',type=Path,required=True);p.add_argument('--catalog',type=Path);p.add_argument('--publish',action='store_true');a=p.parse_args()
    with requests.Session() as s:
        s.trust_env=False
        catalog=json.loads(a.catalog.read_text()) if a.catalog else fetch_catalog(s)
        approval,evidence=build(a.root,catalog)
        (a.root/'review.json').write_text(json.dumps(approval,separators=(',',':')))
        (a.root/'review-evidence.json').write_bytes(evidence)
        print(json.dumps({'run':approval['run'],'frames':len(approval['frames']),'review_verified':True,'published':False}))
        if a.publish:
            require(a.catalog is None,'publication requires live catalog')
            publish(a.root,approval,evidence,s,os.environ['MX_KEY'])

if __name__=='__main__':main()
