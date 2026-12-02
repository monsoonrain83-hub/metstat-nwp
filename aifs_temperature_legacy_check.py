"""Independent AIFS T2m comparison against the existing unmasked Iran DEM engine.
No new lapse rate, no publication, no assumption that mask differences are errors.
"""
import argparse
import hashlib
import json
from datetime import datetime,timedelta
from pathlib import Path
from types import SimpleNamespace
import numpy as np
import nwp_maps as N
from world_iran_adapter import polygon_mask

def compare(native,corrected,boundary,rendered):
    src=json.loads((native/'manifest.json').read_text())
    cor=json.loads((corrected/'manifest.json').read_text())
    ren=json.loads((rendered/'manifest.json').read_text())
    assert src['model']==cor['model']==ren['model']=='aifs'
    assert src['domain']=='ecmwf_aifs025_single'
    assert src['grid_nx_ny_lat0_lon0_dx_dy']==[1440,721,-90,-180,.25,.25]
    run=datetime.fromisoformat(src['init_utc'])
    valid=datetime.fromisoformat(src['valid_utc'])
    assert valid-run==timedelta(hours=24)
    assert src['init_utc']==cor['init_utc']==ren['init_utc']
    assert src['valid_utc']==cor['valid_utc']==ren['valid_utc']
    assert all(m['publication_ready'] is False for m in (src,cor,ren))
    assert cor['quality']['temperature_2m']['complete_iran_correction'] is True
    for root,meta,name in ((native,src,'fields.npz'),(corrected,cor,'corrected.npz')):
        assert hashlib.sha256((root/name).read_bytes()).hexdigest()==meta['sha256']
    assert hashlib.sha256((native/'manifest.json').read_bytes()).hexdigest()==cor['source_manifest_sha256']
    assert hashlib.sha256((corrected/'manifest.json').read_bytes()).hexdigest()==ren['source_manifest_sha256']
    assert hashlib.sha256(boundary.read_bytes()).hexdigest()==cor['boundary_sha256']
    with np.load(native/'fields.npz',allow_pickle=False) as a:
        raw=a['temperature_2m']; oro=a['source_orography']
    with np.load(corrected/'corrected.npz',allow_pickle=False) as a:
        world=a['temperature_2m_world']; regional=a['temperature_2m_iran']
    assert raw.shape==world.shape==(721,1440)
    assert np.array_equal(np.isfinite(raw),np.isfinite(world))
    polygons=json.loads(boundary.read_text())['polygons']
    xs=np.flatnonzero((-180+np.arange(1440)*.25>=43)&(-180+np.arange(1440)*.25<=64))
    ys=np.flatnonzero((-90+np.arange(721)*.25>=24)&(-90+np.arange(721)*.25<=41))
    lon,lat=np.meshgrid(-180+xs*.25,-90+ys*.25)
    mask=np.zeros(raw.shape,bool);mask[np.ix_(ys,xs)]=polygon_mask(lon,lat,polygons)
    assert np.array_equal(raw[~mask],world[~mask],equal_nan=True)
    R=N.Region('iran')
    assert regional.shape==R.dem.shape
    # Direct legacy calculation using original DEM, not the adapter-masked DEM.
    oro=np.where(oro==-999,0,oro)
    source=SimpleNamespace(dom=src['domain'],lo0=-180,la0=-90,dx=.25,dy=.25,i0=0,j0=0,hsurf=lambda:oro)
    state=SimpleNamespace(srcs={'main':source})
    engine=object.__new__(N.Engine)
    legacy=engine.lapse(state,R,lambda:raw)
    assert legacy.shape==regional.shape
    overlap=np.isfinite(legacy)&np.isfinite(regional)&np.isfinite(R.dem)
    assert overlap.any()
    residual=(regional[overlap]-legacy[overlap]).astype(np.float64)
    delta=(world[mask]-raw[mask]).astype(np.float64)
    field=ren['fields']['t2m']
    assert field['units']=='°C' and field['palette']=='temp'
    assert hashlib.sha256((rendered/field['file']).read_bytes()).hexdigest()==field['sha256']
    return {'model':'aifs','init_utc':src['init_utc'],'lead_hours':24,
       'global_finite_fraction':float(np.isfinite(world).mean()),
       'outside_iran_unchanged':True,'regional_overlap_pixels':int(overlap.sum()),
       'legacy_comparison_bias_C':float(residual.mean()),
       'legacy_comparison_mae_C':float(np.abs(residual).mean()),
       'legacy_comparison_rmse_C':float(np.sqrt(np.mean(residual**2))),
       'legacy_comparison_max_abs_C':float(np.abs(residual).max()),
       'native_iran_max_adjustment_C':float(np.nanmax(np.abs(delta))),
       'dem_sha256':hashlib.sha256((Path(N.ASSETS)/'dem_iran.npz').read_bytes()).hexdigest(),
       'boundary_sha256':cor['boundary_sha256'],
       'note':'Diagnostic only: legacy and staging mask/taper differ; not an observational validation or an approved boundary.',
       'publication_ready':False}

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('native','corrected','boundary','rendered','out'):
        p.add_argument('--'+name,type=Path,required=True)
    a=p.parse_args()
    r=compare(a.native,a.corrected,a.boundary,a.rendered)
    a.out.write_text(json.dumps(r,indent=2,allow_nan=False))
    print(json.dumps(r,indent=2,allow_nan=False))
