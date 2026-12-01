#!/usr/bin/env python3
"""Stage exact native global T2m frames; publication requires explicit human review."""
import argparse, hashlib, io, json, os, re
from datetime import datetime, timedelta, timezone
from pathlib import Path
import numpy as np
from PIL import Image

UTC = timezone.utc
IDS = {'arpege':'arpegew','jma':'jmag','cma':'cmag','aifs':'aifsw','aigfs':'aigfsw','graphcast':'graphgfs'}
LEADS = (0, 6, 12, 18, 24)

def digest(b): return hashlib.sha256(b).hexdigest()

def render_frame(a, grid, scale):
    nx,ny,*_ = grid
    a=np.asarray(a,dtype=np.float32)
    if a.shape!=(ny,nx): raise ValueError('wrong native grid dimensions')
    finite=np.isfinite(a); fraction=float(finite.mean())
    if fraction<.98 or a[finite].min() < -110 or a[finite].max() > 65:
        raise ValueError('missing or non-Celsius temperature field')
    colors=scale['c']; edges=scale['e']
    if len(edges)!=len(colors)+1 or edges[0] is not None or edges[-1] is not None:
        raise ValueError('invalid existing temperature scale')
    e=np.asarray(edges[1:-1],dtype=float)
    if not np.isfinite(e).all() or not np.all(np.diff(e)>0): raise ValueError('invalid class thresholds')
    pal=np.array([tuple(bytes.fromhex(c[1:])) for c in colors]+[(255,255,255)],np.uint8)
    idx=np.searchsorted(e,np.where(finite,a,0),side='right')
    rgb=pal[np.where(finite,idx,len(colors))][::-1].copy()
    buf=io.BytesIO();Image.fromarray(rgb).save(buf,'WEBP',lossless=True,method=4)
    b=buf.getvalue()
    if b[12:16]!=b'VP8L' or len(b)>4*1048576 or not np.array_equal(np.asarray(Image.open(io.BytesIO(b)).convert('RGB')),rgb):
        raise ValueError('lossless raster integrity')
    return b,fraction

def source_scale():
    import styles
    s=styles.SC['temp']
    return {'c':s['colors'],'e':[float(x) if np.isfinite(x) else None for x in s['edges']]}

def acquire(model,out):
    import s3fs
    import nwp_maps as N
    from global_new_models_probe import SOURCES
    from global_nwp_stage import cycle_candidates, resolve_cycle, valid_candidates, validate_global_geometry
    dom,grid=SOURCES[model]; N.GRIDS[dom]=grid
    src=N.S3Source(dom,s3fs.S3FileSystem(anon=True,default_block_size=262144))
    src.i0=src.j0=0;src.i1=src.nx;src.j1=src.ny
    now=datetime.now(UTC);scale=source_scale()
    for meta in cycle_candidates(src):
        run=resolve_cycle(meta)
        if run.hour not in (0,6,12,18) or not timedelta(0)<=now-run<=timedelta(hours=24):continue
        times=[valid_candidates(meta,run,h) for h in LEADS]
        if not all(times):continue
        files=[];rows=[]
        for vv in times:
            vt=vv[0]
            if not src.exists(run,vt):break
            a=src.read(run,vt,['temperature_2m']).get('temperature_2m')
            if a is None:break
            a=validate_global_geometry(src,a)
            b,fraction=render_frame(a,grid,scale)
            valid=vt.strftime('%Y%m%d%H');name='t2m_'+valid+'.webp'
            rows.append({'valid':valid,'sha256':digest(b),'finite_fraction':fraction,'source_domain':dom,'units':'°C'})
            files.append((name,b))
        if len(files)!=len(LEADS):continue
        out=Path(out);out.mkdir(parents=True,exist_ok=False)
        for name,b in files:(out/name).write_bytes(b)
        manifest={'model':IDS[model],'source_model':model,'run':run.strftime('%Y%m%d%H'),'source_domain':dom,'grid':grid,'scale':scale,'items':rows,'source':'Open-Meteo AWS data_spatial','source_paths':[src.tpath(run,v[0]) for v in times],'status':'review_required','geometry_basis':'pinned upstream grid; verify orientation independently before live publication','units_basis':'Open-Meteo temperature_2m in Celsius; no conversion or interpolation'}
        (out/'publish.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8')
        return manifest
    raise RuntimeError('no fresh single cycle with complete initial 0..24h field coverage')

def publish(directory,reviewed):
    """Retired raw-T2m publisher: preserve CLI compatibility, fail before network."""
    raise RuntimeError("worldbatch-v1 retired: elevation-corrected publisher required")


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);sub=p.add_subparsers(dest='action',required=True)
    a=sub.add_parser('stage');a.add_argument('--model',choices=sorted(IDS),required=True);a.add_argument('--out',type=Path,required=True)
    b=sub.add_parser('publish');b.add_argument('--directory',type=Path,required=True);b.add_argument('--reviewed',action='store_true')
    args=p.parse_args();print(json.dumps(acquire(args.model,args.out) if args.action=='stage' else publish(args.directory,args.reviewed),ensure_ascii=False,indent=2))
