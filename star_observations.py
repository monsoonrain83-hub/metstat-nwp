"""Read-only NOAA STAR mirror verification. Builds observation-only local previews."""
import argparse
from datetime import datetime,timezone,timedelta
from hashlib import sha256
import json
from pathlib import Path
import re

import numpy as np
from PIL import Image
from rrqpe_ingest import BOX,RES,to_mercator,colorize

FILE = re.compile(r"RRQPE-INST-GLB(?:-5)?_v1r1_blend_s(\d{14})\d_e\d{15}_c\d{15}\.nc\Z")
SOURCE = 'NOAA/NESDIS Enterprise Rain Rate (RRQPE), NOAA STAR mirror'
SHAPE=(6501,18000)
META={'geospatial_lat_max':'70','geospatial_lat_min':'-60',
      'geospatial_lat_resolution':'0.02','geospatial_lon_resolution':'0.02',
      'geospatial_lon_min':'-180','geospatial_lon_max':'179.98'}

class NoRegionalCoverage(ValueError):
    pass

def stamp(name):
    match=FILE.fullmatch(name)
    if not match:
        raise ValueError('not an instantaneous Enterprise RRQPE object')
    t=datetime.strptime(match[1],'%Y%m%d%H%M%S').replace(tzinfo=timezone.utc)
    if t.strftime('%Y%m%d%H%M%S')!=match[1] or t.minute%10 or t.second:
        raise ValueError('not an observed ten-minute period')
    return t

def verified_time(path, meta):
    t=stamp(path.name)
    for k,v in META.items():
        if abs(float(meta.get('NC_GLOBAL#'+k,'inf'))-float(v))>1e-6:
            raise ValueError('unexpected geospatial grid: '+k)
    if meta.get('NC_GLOBAL#title')!='RRQPE_INST_GLB':
        raise ValueError('wrong source product')
    start=meta.get('NC_GLOBAL#time_coverage_start')
    if start!=t.strftime('%Y-%m-%dT%H:%M:%SZ'):
        raise ValueError('file time and coverage start differ')
    ending=datetime.fromisoformat(meta.get('NC_GLOBAL#time_coverage_end','').replace('Z','+00:00'))
    if not timedelta(minutes=8)<=ending-t<=timedelta(minutes=10):
        raise ValueError('wrong coverage period')
    return t

def apply_flags(raw,quality,missing=-9990):
    if raw.shape!=quality.shape:
        raise ValueError('value and quality grids are different')
    good=np.isin(quality,(0,1,2))&(raw>=0)&(raw!=missing)
    return np.where(good,raw.astype('float32')*np.float32(0.1),np.nan)

def load(path):
    from osgeo import gdal
    gdal.UseExceptions()
    if path.stat().st_size > 9_000_000:
        raise ValueError('unexpected source file size')
    main=gdal.Open(str(path))
    t=verified_time(path, main.GetMetadata())
    multi=gdal.OpenEx(str(path),gdal.OF_MULTIDIM_RASTER)
    root=multi.GetRootGroup()
    v,q=(root.OpenMDArray(name) for name in ('RRQPE','DQF'))
    for b in (v,q):
        dims=b.GetDimensions()
        if tuple(i.GetSize() for i in dims)!=SHAPE or tuple(i.GetName() for i in dims)!=('Rows','Columns'):
            raise ValueError('wrong source dimensions/order')
    if v.GetUnit()!='mm/h' or abs(v.GetScale()-0.1)>1e-6 or v.GetOffset()!=0 or v.GetNoDataValueAsDouble()!=-9990:
        raise ValueError('wrong units/packing')
    start=[round((70-BOX['lat1'])/RES),round((BOX['lon0']+180)/RES)]
    count=[round((BOX['lat1']-BOX['lat0'])/RES),round((BOX['lon1']-BOX['lon0'])/RES)]
    raw,qv=(b.ReadAsArray(array_start_idx=start,count=count) for b in (v,q))
    z=apply_flags(raw,qv)
    if not np.isfinite(z).any():
        raise NoRegionalCoverage('no valid satellite samples in regional window')
    return t,z

def render(paths,out):
    out.mkdir(exist_ok=True,parents=True)
    times=set()
    frames=[]
    rejected=[]
    for p in paths:
        try:
            t,z=load(p)
        except NoRegionalCoverage:
            rejected.append(dict(observation=stamp(p.name).isoformat(),
                                 reason='no regional coverage, not zero rain'))
            continue
        if t in times:
            raise ValueError('duplicate instant')
        times.add(t)
        f=out/t.strftime('star_observation_%Y%m%d%H%M.png')
        Image.fromarray(colorize(to_mercator(z))).save(f,optimize=True)
        with Image.open(f) as img: img.load(); dims=img.size
        iran=z[1000:1750,950:1925]  # verification box: 44–63.5 E, 25–40 N
        frames.append(dict(file=f.name,observation=t.isoformat(),fc=0,grid_deg=0.02,
                           valid_fraction=float(np.isfinite(z).mean()),iran_box_fraction=float(np.isfinite(iran).mean()),
                           regional_max_mm_h=float(np.nanmax(z)),shape=dims,
                           sha256=sha256(f.read_bytes()).hexdigest()))
    doc={'source':SOURCE,'published':False,'observations':frames,'rejected':rejected,'nowcast':'not produced'}
    (out/'qa_receipt.json').write_text(json.dumps(doc,indent=2))
    return doc

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--out',type=Path,required=True)
    p.add_argument('products',nargs='+',type=Path)
    a=p.parse_args()
    print(json.dumps(render(a.products,a.out),indent=2))
