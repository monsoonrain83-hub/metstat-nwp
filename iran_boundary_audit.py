"""Compare existing Iran mask/DEM footprint with a pinned finer boundary.

Natural Earth 1:10m is a cartographic reference, not an official national
boundary. Results remain staging-only; never replace production geography.
No DEM gaps are filled or deleted merely to improve coverage percentages.
"""
import argparse
import hashlib
import json
from pathlib import Path
import urllib.request
import numpy as np
from scipy.ndimage import map_coordinates
import nwp_maps as N
from world_iran_adapter import polygon_mask
from global_new_models_probe import SOURCES

REV='f1890d9f152c896d250a77557a5751a93d494776'
URL='https://raw.githubusercontent.com/nvkelso/natural-earth-vector/'+REV+'/geojson/ne_10m_admin_0_countries.geojson'
MAX_BYTES=40*1024*1024

def load_boundary(raw):
    doc=json.loads(raw)
    features=[f for f in doc['features'] if f['properties'].get('ADM0_A3')=='IRN']
    if len(features)!=1:raise ValueError('expected one Iran feature')
    g=features[0]['geometry']
    polys=g['coordinates'] if g['type']=='MultiPolygon' else [g['coordinates']] if g['type']=='Polygon' else None
    if not polys:raise ValueError('Iran geometry missing')
    # Existing guard and ring checks are reused; no simplification.
    polygon_mask(np.array([52.]),np.array([32.]),polys)
    return polys

def compare(old,new,R,grid):
    nx,ny,la,lo,dx,dy=grid
    xs=np.flatnonzero((lo+np.arange(nx)*dx>=43)&(lo+np.arange(nx)*dx<=64))
    ys=np.flatnonzero((la+np.arange(ny)*dy>=24)&(la+np.arange(ny)*dy<=41))
    x,y=np.meshgrid(lo+xs*dx,la+ys*dy)
    masks=[polygon_mask(x,y,p) for p in (old,new)]
    ax,bx,ay,by=R.geo
    c=np.array([ay+by*y-N.FY0,ax+bx*x-N.FX0])
    report={}
    for name,p,mask in zip(('old','finer'),(old,new),masks):
        region=polygon_mask(R.lon,R.lat,p)
        support=np.isfinite(R.dem)&region
        weights=map_coordinates(support.astype(np.float32),c,order=1,mode='constant',cval=0,prefilter=False)
        missing=mask&(weights<=1e-6)
        report[name]={'native_mask_cells':int(mask.sum()),'unsupported_dem_cells':int(missing.sum()),
                      'unsupported_coordinates':[[float(a),float(b)] for a,b in zip(x[missing],y[missing])],
                      'dem_pixels_supported':int(support.sum()),'dem_pixels_inside_polygon':int(region.sum())}
    report['added_native_cells']=int((masks[1]&~masks[0]).sum())
    report['removed_native_cells']=int((masks[0]&~masks[1]).sum())
    return report

def run(out,old_file,local=None):
    if local is None:
        with urllib.request.urlopen(URL,timeout=90) as response:raw=response.read(MAX_BYTES+1)
    else:raw=local.read_bytes()
    if len(raw)>MAX_BYTES:raise ValueError('source exceeds size cap')
    polys=load_boundary(raw)
    old=json.loads(old_file.read_text())['polygons']
    R=N.Region('iran')
    out.mkdir(parents=True,exist_ok=False)
    boundary={'source':'Natural Earth v5.1.2 admin0 1:10m; cartographic, not official','source_uri':URL,
              'source_sha256':hashlib.sha256(raw).hexdigest(),'verified_for_publication':False,'polygons':polys}
    (out/'iran_boundary_10m.json').write_text(json.dumps(boundary,separators=(',',':')))
    report={'source_sha256':boundary['source_sha256'],'old_boundary_sha256':hashlib.sha256(old_file.read_bytes()).hexdigest(),
            'models':{m:compare(old,polys,R,g) for m,(dom,g) in SOURCES.items()},
            'publication_ready':False}
    (out/'comparison.json').write_text(json.dumps(report,indent=2))
    print(json.dumps({m:{k:{'cells':v['native_mask_cells'],'unsupported':v['unsupported_dem_cells']} for k,v in r.items() if k in ('old','finer')} for m,r in report['models'].items()},indent=2))
    return report

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--out',type=Path,required=True)
    p.add_argument('--old',type=Path,default=Path('phase47_iran_boundary_stage.json'))
    p.add_argument('--local',type=Path)
    a=p.parse_args();run(a.out,a.old,a.local)
