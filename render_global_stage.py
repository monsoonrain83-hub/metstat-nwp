"""Lossless, non-publishing renderer for Phase 47-50 physical staging fields.

Existing MetStat classification and palette are used verbatim. Missing cells
are transparent, not white/zero. Absolute Z500 is a separate contour overlay,
never mislabeled as the existing combined RH+Z500 product. No network writes.
"""
import argparse
import hashlib
import io
import json
from datetime import datetime
from pathlib import Path
import numpy as np
from PIL import Image
import styles
from nwp_maps import classify
from world_core_products import Identity, checked

def sha(data):
    return hashlib.sha256(data).hexdigest()

def scale_rgba(values, scale):
    sc=styles.SC[scale]
    rgb=np.asarray([styles.hex2rgb(c) for c in sc['colors']],np.uint8)
    k=classify(values,sc['edges'])
    valid=np.isfinite(values)
    rgba=np.zeros(values.shape+(4,),np.uint8)
    rgba[valid,:3]=rgb[k[valid]]
    rgba[valid,3]=255
    return np.flipud(rgba)

def save_webp(rgba,path):
    im=Image.fromarray(rgba,'RGBA')
    buf=io.BytesIO()
    im.save(buf,'WEBP',lossless=True,quality=100,method=4,exact=True)
    data=buf.getvalue()
    with Image.open(io.BytesIO(data)) as test:
        decoded=np.asarray(test.convert('RGBA'))
        if not np.array_equal(decoded,rgba):
            raise ValueError('lossless WebP roundtrip mismatch')
    path.write_bytes(data)
    return sha(data)

def contours(values):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    h,w=values.shape
    fig=plt.figure(figsize=(w/100,h/100),dpi=100)
    try:
        fig.patch.set_alpha(0)
        ax=fig.add_axes([0,0,1,1])
        ax.patch.set_alpha(0);ax.set_axis_off()
        ax.set_xlim(0,w);ax.set_ylim(0,h)
        z=np.ma.masked_invalid(values)
        x=np.arange(w)+.5;y=np.arange(h)+.5
        levels=np.arange(480,620,1)
        cs=ax.contour(x,y,z,levels=levels,colors='k',linewidths=.45,corner_mask=False)
        ax.clabel(cs,levels=[v for v in cs.levels if v%5==0],fmt='%d',fontsize=6.5,inline=True,inline_spacing=2)
        ax.contour(x,y,z,levels=levels[levels%5==0],colors='k',linewidths=1,corner_mask=False)
        ax.contour(x,y,z,levels=[580],colors='k',linewidths=1.8,corner_mask=False)
        fig.canvas.draw()
        rgba=np.asarray(fig.canvas.buffer_rgba()).copy()
    finally:
        plt.close(fig)
    if rgba.shape!=(h,w,4):
        raise ValueError('contour raster geometry mismatch')
    rgba[rgba[:,:,3]==0]=0
    rgba[~np.flipud(np.isfinite(values))]=0
    return rgba

def render(source,out):
    meta=json.loads((source/'manifest.json').read_text())
    path=source/'corrected.npz'
    if sha(path.read_bytes())!=meta['sha256']:
        raise ValueError('staging hash mismatch')
    if meta.get('publication_ready') is not False:
        raise ValueError('expected non-production manifest')
    run=datetime.fromisoformat(meta['init_utc'])
    valid=datetime.fromisoformat(meta['valid_utc'])
    identity=Identity(meta['model'],meta['source_domain'],run,tuple(meta['native_grid']))
    lead=(valid-run).total_seconds()/3600
    if valid.utcoffset()!=run.utcoffset() or not 0<=lead<=384 or lead!=int(lead):
        raise ValueError('invalid forecast validity')
    nx,ny,lo,la,dx,dy=identity.grid
    out.mkdir(parents=True,exist_ok=False)
    fields={}
    specs={'temperature_2m_world':('t2m','temp','°C',-110,65),
           'z500_anomaly_dam':('z500a','z500a','dam',None,None)}
    with np.load(path,allow_pickle=False) as a:
        for name,(pid,scale,unit,mn,mx) in specs.items():
            if name not in a:continue
            v=checked(a[name],identity.shape,mn,mx)
            rgba=scale_rgba(v,scale)
            file=pid+'.webp'
            sc=styles.SC[scale]
            fields[pid]={'file':file,'sha256':save_webp(rgba,out/file),
                'units':unit,'palette':scale,'colors':sc['colors'],
                'edges':[float(e) if np.isfinite(e) else None for e in sc['edges']],
                'finite_fraction':float(np.isfinite(v).mean()),
                'min':float(np.nanmin(v)),'max':float(np.nanmax(v)),
                'source_quality':meta.get('quality',{}).get('temperature_2m' if pid=='t2m' else 'z500_anomaly'),
                'publication_ready':False}
        if 'z500_absolute_dam' in a:
            z=checked(a['z500_absolute_dam'],identity.shape,350,670)
            file='z500_absolute_lines.webp'
            fields['z500_absolute']={'file':file,'sha256':save_webp(contours(z),out/file),
                'units':'dam','render_type':'transparent_isohypses','contour_step_dam':1,
                'major_step_dam':5,'bold_dam':580,'finite_fraction':float(np.isfinite(z).mean()),
                'publication_ready':False}
    if not fields:raise ValueError('no renderable fields')
    result={'model':identity.model,'source_domain':identity.domain,'init_utc':run.isoformat(),
        'valid_utc':valid.isoformat(),'lead_hours':int(lead),'native_grid':identity.grid,
        'native_cell_bounds':[lo-dx/2,la-dy/2,lo+(nx-.5)*dx,la+(ny-.5)*dy],
        'image_order':'north_to_south,west_to_east','projection':'EPSG:4326',
        'source_manifest_sha256':sha((source/'manifest.json').read_bytes()),
        'source_array_sha256':meta['sha256'],'fields':fields,'publication_ready':False}
    (out/'manifest.json').write_text(json.dumps(result,indent=2,ensure_ascii=False))
    print(json.dumps(result,indent=2,ensure_ascii=False))
    return result


def render_accumulations(source,out):
    """Render corrected or explicitly uncorrected native previews; never publish."""
    import nwp_maps as N
    meta=json.loads((source/'manifest.json').read_text())
    if meta.get('publication_ready') is not False:
        raise ValueError('expected non-production accumulation manifest')
    run=datetime.fromisoformat(meta['init_utc'])
    identity=Identity(meta['model'],meta['domain'],run,tuple(meta['grid']))
    lead=meta['lead_hours']
    from world_core_products import due_windows
    allowed={p:(start,end,scale,'precipitation') for p,start,end,scale in due_windows(run,lead,N.PR_WIN)}
    if identity.model in ('ecmwf','gfs','icon','gem','ukmo'):
        allowed.update({p:(start,end,scale,'snowfall_water_equivalent') for p,start,end,scale in due_windows(run,lead,N.SN_WIN)})
    out.mkdir(parents=True,exist_ok=False)
    fields={}; unavailable={}
    for pid,q in meta['products'].items():
        if pid not in allowed:
            raise ValueError('unapproved accumulation product')
        start,end,scale,var=allowed[pid]
        if (q['interval_start_hours'],q['interval_end_hours'],q['scale'],q['variable'])!=(start,end,scale,var):
            raise ValueError('window or scale metadata mismatch')
        path=source/(pid+'.npz')
        if sha(path.read_bytes())!=q['sha256']:
            raise ValueError('accumulation hash mismatch')
        with np.load(path,allow_pickle=False) as a:
            corrected = 'world_mm' in a
            if not corrected and 'native_mm' not in a:
                unavailable[pid]='no corrected or native world field'
                continue
            # Native previews are explicitly named and never eligible for publication.
            # This allows QA of an otherwise valid field without hiding missing terrain.
            v=checked(a['world_mm' if corrected else 'native_mm'],identity.shape,0)
            file=pid+'.webp' if corrected else pid+'_native_preview.webp'
            sc=styles.SC[scale]
            fields[pid]={'file':file,'sha256':save_webp(scale_rgba(v,scale),out/file),
                'units':'mm water equivalent','palette':scale,'colors':sc['colors'],
                'edges':[float(e) if np.isfinite(e) else None for e in sc['edges']],
                'interval_start_hours':start,'interval_end_hours':end,'native_intervals':q['native_intervals'],
                'finite_fraction':float(np.isfinite(v).mean()),'terrain_qa':q.get('terrain_qa'),
                'correction_applied':bool(corrected and q['correction_applied']),
                'render_variant':'corrected_world' if corrected else 'native_uncorrected_preview',
                'correction_error':q.get('correction_error'), 'publication_ready':False}
    nx,ny,lo,la,dx,dy=identity.grid
    result={'model':identity.model,'init_utc':run.isoformat(),'lead_hours':lead,
        'native_grid':identity.grid,'native_cell_bounds':[lo-dx/2,la-dy/2,lo+(nx-.5)*dx,la+(ny-.5)*dy],
        'image_order':'north_to_south,west_to_east','projection':'EPSG:4326',
        'source_manifest_sha256':sha((source/'manifest.json').read_bytes()),
        'fields':fields,'unavailable':unavailable,'publication_ready':False}
    (out/'manifest.json').write_text(json.dumps(result,indent=2,ensure_ascii=False))
    print(json.dumps(result,indent=2,ensure_ascii=False))
    if not fields:
        raise ValueError('no renderable accumulation fields')
    return result

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--source',type=Path,required=True)
    p.add_argument('--out',type=Path,required=True)
    p.add_argument('--accumulations',action='store_true')
    a=p.parse_args()
    (render_accumulations if a.accumulations else render)(a.source,a.out)
