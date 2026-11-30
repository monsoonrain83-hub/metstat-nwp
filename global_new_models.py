#!/usr/bin/env python3
"""Phase 28: acquire real same-cycle global 2 m fields; publish only on explicit opt-in.
Run from metstat-nwp checkout. No change to existing production model registry on disk.
"""
import argparse, hashlib, json, os, time
from datetime import datetime, timezone, timedelta
from pathlib import Path
import numpy as np
import requests
from PIL import Image

HOST = 'https://wtafkik.ir/online'
UTC = timezone.utc

def palette_render(a, product, scale, grid, out):
    nx,ny,*_=grid
    a=np.asarray(a,dtype=np.float32)
    if a.shape!=(ny,nx): raise ValueError('grid mismatch')
    good=np.isfinite(a); frac=float(good.mean())
    if frac<.98: raise ValueError('insufficient finite coverage')
    mn,mx=float(a[good].min()),float(a[good].max())
    if mn<product['range'][0] or mx>product['range'][1]: raise ValueError('native value range or units mismatch')
    if not scale['lo'] or not scale['hi'] or scale['e'][0] is not None or scale['e'][-1] is not None: raise ValueError('unsupported scale')
    edges=np.asarray(scale['e'][1:-1],dtype=np.float64)
    colors=np.asarray([list(bytes.fromhex(x[1:])) for x in scale['c']],dtype=np.uint8)
    if len(colors)!=len(edges)+1 or not np.all(np.diff(edges)>0): raise ValueError('invalid scale')
    # Exactly the MetStat classify convention: left inclusive, right exclusive.
    ix=np.digitize(a,edges,right=False);rgb=colors[np.clip(ix,0,len(colors)-1)];rgb[~good]=(215,215,215)
    Image.fromarray(np.flipud(rgb),'RGB').save(out,format='WEBP',lossless=True,quality=100,method=4)
    b=out.read_bytes()
    if b[12:16]!=b'VP8L' or not np.array_equal(np.asarray(Image.open(out).convert('RGB')),np.flipud(rgb)): raise ValueError('lossless round-trip failure')
    return {'finite_fraction':frac,'min':mn,'max':mx,'sha256':hashlib.sha256(b).hexdigest()}

def scales_from_host():
    with requests.get(HOST+'/model_catalog.php',timeout=(15,60),stream=True,allow_redirects=False) as r:
        if r.status_code!=200: raise RuntimeError(f'catalog HTTP {r.status_code}')
        body=bytearray()
        for chunk in r.iter_content(65536):
            body.extend(chunk)
            if len(body)>32*1024*1024: raise ValueError('catalog too large')
    return json.loads(body)['scales']

def acquire(model,registry,scales,out,lead_list=None):
    import nwp_maps as N
    import s3fs
    from global_nwp_stage import cycle_candidates,resolve_cycle,valid_candidates,validate_global_geometry
    d=registry['models'][model]; dom=d['domain'];grid=d['grid']
    N.GRIDS[dom]=tuple(grid)
    src=N.S3Source(dom,s3fs.S3FileSystem(anon=True,default_block_size=262144))
    src.i0=src.j0=0;src.i1=src.nx;src.j1=src.ny
    now=datetime.now(UTC); out.mkdir(parents=True,exist_ok=False)
    products=registry['products']; leads=lead_list if lead_list is not None else registry['leads']
    for meta in cycle_candidates(src):
        run=resolve_cycle(meta)
        if not timedelta(0)<=now-run<=timedelta(hours=registry['max_age_hours']) or run.hour not in (0,6,12,18) or run.minute: continue
        items=[]
        for lead in leads:
            vs=valid_candidates(meta,run,lead)
            if not vs: continue
            valid=vs[0]
            if not src.exists(run,valid): continue
            try: raw=src.read(run,valid,[q['source'] for q in products.values()])
            except Exception as e: print('READ FAILED',model,lead,type(e).__name__,flush=True);continue
            for pid,q in products.items():
                if q['source'] not in raw: continue
                fn=f'{pid}_{valid:%Y%m%d%H}.webp';path=out/fn
                try:
                    arr=validate_global_geometry(src,raw[q['source']]);stats=palette_render(arr,q,scales[q['scale']],grid,path)
                except (ValueError,KeyError,OSError) as e:
                    path.unlink(missing_ok=True);print('REJECTED',model,pid,lead,str(e),flush=True);continue
                nx,ny,lat,lon,dx,dy=grid
                g={'logical_model':model,'field_source_domain':dom,'variable':pid,'native_variable':q['source'],'units':q['units'],
                   'init_utc':run.strftime('%Y-%m-%dT%H:%M:%SZ'),'valid_utc':valid.strftime('%Y-%m-%dT%H:%M:%SZ'),'lead_hours':lead,
                   'source_grid':[nx,ny],'source_grid_origin':[lon,lat],'source_grid_spacing':[dx,dy],'projection':'EPSG:4326 equirectangular','bbox_wgs84':[-180,-90,180,90],
                   'palette':q['scale'],'scale':scales[q['scale']],'nominal_resolution':d['res'],'calculation':'raw native field; no DEM correction','source_license':'CC BY 4.0','attribution':'Open-Meteo / '+d['producer'],**stats}
                items.append({'file':fn,'meta':g})
        if items:
            man={'model':model,'run':run.strftime('%Y%m%d%H'),'items':items,'source':'Open-Meteo AWS open data; https://github.com/open-meteo/open-data','geometry_basis':'pinned upstream RegularGrid definitions; no interpolated grid','status':'real_fields_staged'}
            (out/'manifest.json').write_text(json.dumps(man,ensure_ascii=False,indent=2),encoding='utf-8');return man
    raise RuntimeError('no current exact-cycle field passed gates')

def publish(man,out):
    key=os.environ.get('NWP_UPLOAD_KEY')
    if not key: raise RuntimeError('NWP_UPLOAD_KEY must be configured as an Actions secret')
    # Never leak credentials to another origin through redirects.
    for item in man['items']:
        path=out/item['file'];g=item['meta']
        if hashlib.sha256(path.read_bytes()).hexdigest()!=g['sha256']: raise RuntimeError('local hash mismatch')
        with path.open('rb') as f:
            r=requests.post(HOST+'/nwp_upload.php?a=worldnew',headers={'X-Upload-Key':key},data={'model':man['model'],'run':man['run'],'file':'world/'+item['file'],'meta':json.dumps(g,ensure_ascii=False)},files={'png':(path.name,f,'image/webp')},timeout=(15,100),allow_redirects=False)
        if r.status_code!=200: raise RuntimeError(f'upload rejected HTTP {r.status_code}: {r.text[:200]}')
        q=r.json()
        if q.get('ok') is not True or q.get('sha256')!=g['sha256']: raise RuntimeError('upload acknowledgement mismatch')
        print('PUBLISHED',man['model'],item['file'],flush=True)
    expected={'world/'+item['file']:item['meta']['sha256'] for item in man['items']}
    r=requests.post(HOST+'/nwp_upload.php?a=worldnewfinish',headers={'X-Upload-Key':key},json={'model':man['model'],'run':man['run'],'items':expected},timeout=(15,100),allow_redirects=False)
    if r.status_code!=200 or r.json().get('ok') is not True: raise RuntimeError(f'batch finalization failed HTTP {r.status_code}')
    print('COMPLETE',man['model'],man['run'],len(expected),flush=True)

def main():
    p=argparse.ArgumentParser();p.add_argument('--registry',required=True,type=Path);p.add_argument('--model',required=True);p.add_argument('--out',required=True,type=Path);p.add_argument('--publish',action='store_true');p.add_argument('--lead',type=int,action='append');a=p.parse_args()
    r=json.loads(a.registry.read_text());
    if a.model not in r['models'] or (a.lead and not set(a.lead)<=set(r['leads'])): p.error('unsupported model or lead')
    man=acquire(a.model,r,scales_from_host(),a.out,a.lead)
    print('STAGED',man['model'],man['run'],len(man['items']),flush=True)
    if a.publish: publish(man,a.out)
if __name__=='__main__': main()
