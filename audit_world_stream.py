"""Independent raster/accumulation audit of retained stream arrays; never authorizes release."""
import argparse, hashlib, json
from datetime import datetime,timedelta,timezone
from pathlib import Path
import numpy as np
from PIL import Image
from reviewed_aifs_release import fetch_catalog,palette_hash
from world_accumulation_stage import evidence_array_sha256
from release_aifs_cycle import protected_boundary
from world_iran_adapter import polygon_mask

def require(v,msg):
    if not v:raise ValueError(msg)
def sha(b):return hashlib.sha256(b).hexdigest()

def audit(root,boundary,catalog):
    d=json.loads((root/'manifest.json').read_text())
    require(d['publication_ready'] is False,'staging only')
    models={'jma':('jma_gsm',[720,361,-180,-90,.5,.5]),'arpege':('meteofrance_arpege_world025',[1440,721,-180,-90,.25,.25])}
    require(d['model'] in models and (d['domain'],d['grid'])==models[d['model']],'native identity')
    run=datetime.fromisoformat(d['init_utc'])
    require(run.utcoffset()==timedelta(0) and timedelta(0)<=datetime.now(timezone.utc)-run<=timedelta(hours=36),'stale cycle')
    raw=boundary.read_bytes();protected_boundary(raw)
    require(sha(raw)==d['boundary_sha256'],'boundary changed')
    nx,ny,lo,la,dx,dy=d['grid']
    x=lo+np.arange(nx)*dx;y=la+np.arange(ny)*dy
    xi=np.flatnonzero((x>=43)&(x<=64));yi=np.flatnonzero((y>=24)&(y<=41))
    X,Y=np.meshgrid(x[xi],y[yi])
    mask=np.zeros((ny,nx),bool);mask[np.ix_(yi,xi)]=polygon_mask(X,Y,json.loads(raw)['polygons'])
    params={p['id']:p for p in catalog['params']}
    expected={('t2m',h) for h in (0,6,12,18,24)}
    if d['model']=='jma':
        expected|={(p,h) for p in ('p6','pacc') for h in (6,12,18,24)}|{('p24',24)}
    require({(f['product'],f['lead_hours']) for f in d['frames']}==expected and len(d['frames'])==len(expected),'frame coverage')
    fields={};review=[]
    for f in d['frames']:
        p,h=f['product'],f['lead_hours']
        v=(run+timedelta(hours=h)).strftime('%Y%m%d%H')
        name=p+'_'+v
        require(f['valid']==v and f['file']=='world/'+name+'.webp' and f['array_file']=='arrays/'+name+'.npz','unexpected frame paths')
        b=(root/f['file']).read_bytes();a=(root/f['array_file']).read_bytes()
        require(sha(b)==f['sha256'] and sha(a)==f['array_file_sha256'],'artifact hash mismatch')
        require(b[:4]==b'RIFF' and b[8:16]==b'WEBPVP8L','not lossless WebP')
        with np.load(root/f['array_file'],allow_pickle=False) as data:
            n,w=data['native'],data['world']
        require(n.shape==w.shape==(ny,nx) and np.isfinite(n).all() and np.isfinite(w).all(),'invalid array geometry')
        require(evidence_array_sha256(n)==f['native_array_sha256'] and evidence_array_sha256(w)==f['array_sha256'],'array hash mismatch')
        require(np.array_equal(n[~mask],w[~mask]),'outside Iran changed')
        if p=='t2m':
            require(n.min()>=-110 and n.max()<=65 and w.min()>=-110 and w.max()<=65,'temperature physical range')
        else:
            require(n.min()>=0 and w.min()>=0 and not np.any((n==0)&(w!=0)),'precipitation physical range')
        scale=catalog['scales'][f['palette']]
        require(params[p]['sc']==f['palette'] and params[p]['unit']==f['unit'],'live parameter contract')
        edges=np.asarray(scale['e'][1:-1],np.float64)
        require(np.isfinite(edges).all() and np.all(np.diff(edges)>0),'palette thresholds')
        colors=np.asarray([tuple(bytes.fromhex(c.lstrip('#'))) for c in scale['c']],np.uint8)
        require(len(colors)==len(edges)+1,'palette size')
        expected_rgb=colors[np.searchsorted(edges,w,side='right')][::-1]
        with Image.open(root/f['file']) as im:actual=np.asarray(im.convert('RGBA'))
        require(actual.shape==(ny,nx,4) and np.all(actual[:,:,3]==255) and np.array_equal(actual[:,:,:3],expected_rgb),'live palette or pixel replay mismatch')
        fields[p,h]=(n,w)
        review.append({'product':p,'valid':v,'sha256':f['sha256'],'source_array_sha256':f['native_array_sha256'],
          'corrected_array_sha256':f['array_sha256'],'interval_start_hours':f['interval_start_hours'],'interval_end_hours':h,
          'units':f['unit'],'palette':f['palette'],'palette_sha256':palette_hash(scale),'finite_fraction':1.0,'corrected':True})
    if d['model']=='jma':
        for k in (0,1):
            total=np.zeros((ny,nx),np.float64)
            for h in (6,12,18,24):
                total+=fields['p6',h][k]
                require(np.allclose(total,fields['pacc',h][k],rtol=0,atol=.0001),'accumulation mismatch')
            require(np.array_equal(fields['p24',24][k],fields['pacc',24][k]),'24h difference')
    return {'model':d['model'],'domain':d['domain'],'run':run.strftime('%Y%m%d%H'),'native_grid':d['grid'],'frames':review,
      'pixel_count':len(review)*nx*ny,'outside_iran_exact':True,'live_palette_verified':True,
      'temporal_accumulation_verified':d['model']=='jma','publication_ready':False,
      'requires':['independent provider grid and source-value comparison','model-specific license review','server-side exact approval (max nine frames per batch)'],
      **{k:d[k] for k in ('boundary_sha256','dem_sha256','orography_sha256','correction_version_sha256')}}

if __name__=='__main__':
    import requests
    p=argparse.ArgumentParser();p.add_argument('--root',type=Path,required=True);p.add_argument('--boundary',type=Path,required=True);p.add_argument('--out',type=Path,required=True);a=p.parse_args()
    with requests.Session() as s:
        s.trust_env=False
        r=audit(a.root,a.boundary,fetch_catalog(s))
    a.out.write_text(json.dumps(r,ensure_ascii=False,indent=2,allow_nan=False))
    print(json.dumps({k:v for k,v in r.items() if k!='frames'},ensure_ascii=False))
