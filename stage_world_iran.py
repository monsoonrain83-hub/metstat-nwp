"""Read a phase45 native probe and stage actual Iran-corrected physical fields.
No upload, no anomaly without real climatology, no invented accumulation window.
"""
import argparse
import hashlib
import json
from datetime import datetime
from pathlib import Path
import numpy as np
from world_core_products import Identity, height_dam
from world_iran_adapter import correct_iran

def stage(source, boundary, out):
    meta = json.loads((source/'manifest.json').read_text())
    b = json.loads(boundary.read_text())
    rawpath = source/'fields.npz'
    if hashlib.sha256(rawpath.read_bytes()).hexdigest()!=meta['sha256']:
        raise ValueError('native probe hash mismatch')
    nx,ny,la,lo,dx,dy = meta['grid_nx_ny_lat0_lon0_dx_dy']
    identity=Identity(meta['model'],meta['domain'],datetime.fromisoformat(meta['init_utc']),(nx,ny,lo,la,dx,dy))
    if meta['latitude_order']!='south_to_north' or meta['longitude_order']!='west_to_east':
        raise ValueError('unrecognized orientation')
    out.mkdir(parents=True,exist_ok=False)
    data={}; qa={}; missing={}
    with np.load(rawpath,allow_pickle=False) as fields:
        for variable in meta['correction_fields']:
            if variable not in fields or 'source_orography' not in fields:
                missing[variable]='native field or orography unavailable'
                continue
            try:
                world,iran,q=correct_iran(identity,variable,fields[variable],fields['source_orography'],b['polygons'])
            except ValueError as exc:
                missing[variable]=str(exc)
                continue
            data[variable+'_world']=world
            data[variable+'_iran']=iran
            q['interval_verified']=False if variable!='temperature_2m' else None
            qa[variable]=q
        if 'geopotential_height_500hPa' in fields:
            data['z500_absolute_dam']=height_dam(identity,fields['geopotential_height_500hPa'],'m')
    missing['z500_anomaly']='actual verified ERA5 1991-2020 reference not supplied'
    dest=out/'corrected.npz'
    np.savez_compressed(dest,**data)
    result={'model':meta['model'],'init_utc':meta['init_utc'],'valid_utc':meta['valid_utc'],
        'source_manifest_sha256':hashlib.sha256((source/'manifest.json').read_bytes()).hexdigest(),
        'source_domain':identity.domain,'native_grid':identity.grid,
        'boundary_source':b['source'],'boundary_sha256':hashlib.sha256(boundary.read_bytes()).hexdigest(),
        'boundary_verified_for_publication':False,'geometry_independently_verified':False,
        'fields':list(data),'quality':qa,'missing':missing,'publication_ready':False,
        'sha256':hashlib.sha256(dest.read_bytes()).hexdigest()}
    (out/'manifest.json').write_text(json.dumps(result,indent=2))
    print(json.dumps(result,indent=2))
    if not data: raise RuntimeError('no usable corrected/height field')
    return result

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for key in ('source','boundary','out'):p.add_argument('--'+key,type=Path,required=True)
    a=p.parse_args();stage(a.source,a.boundary,a.out)
