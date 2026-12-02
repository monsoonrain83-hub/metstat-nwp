"""Read-only artifact audit; never promotes staging or calls an uploader."""
import argparse
import hashlib
import json
import re
from pathlib import Path

MODELS = ('aifs','aigfs','arpege','jma','gfs','ecmwf','icon','gem','ukmo')
PRODUCTS = frozenset(('p1','p3','p6','p24','p48','p120','pacc','s1','s3','s6','snow24','s48','s120','snowacc'))

def read_json(path):
    if not path.is_file() or path.stat().st_size > 4*1024*1024:
        raise ValueError('missing or oversized manifest')
    return json.loads(path.read_text(encoding='utf-8'))

def hash_file(path):
    if not path.is_file() or path.is_symlink() or path.stat().st_size > 64*1024*1024:
        raise ValueError('missing, unsafe or oversized artifact')
    h=hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024*1024), b''):
            h.update(chunk)
    return h.hexdigest()

def audit_model(root, model):
    row={'model':model,'status':'missing_or_invalid','products':{},'publication_ready':False}
    try:
        base=root/('phase50-'+model)
        sm=base/'stage'/'manifest.json'
        stage=read_json(sm)
        if stage.get('model')!=model or stage.get('publication_ready') is not False:
            raise ValueError('source identity or staging flag mismatch')
        row['source_unavailable']=stage.get('unavailable',{})
        rm=base/'rendered'/'manifest.json'
        render=read_json(rm)
        if (render.get('model')!=model or render.get('publication_ready') is not False
            or render.get('init_utc')!=stage.get('init_utc')
            or render.get('lead_hours')!=stage.get('lead_hours')
            or render.get('native_grid')!=stage.get('grid')
            or render.get('source_manifest_sha256')!=hash_file(sm)):
            raise ValueError('render/source manifest mismatch')
        for pid, item in render['fields'].items():
            if pid not in PRODUCTS or pid not in stage['products']:
                raise ValueError('unknown product')
            native=stage['products'][pid]
            if hash_file(base/'stage'/(pid+'.npz'))!=native['sha256']:
                raise ValueError('source array hash mismatch')
            name=item['file']
            if name not in (pid+'.webp',pid+'_native_preview.webp'):
                raise ValueError('unexpected image name')
            if (item.get('publication_ready') is not False
                or hash_file(base/'rendered'/name)!=item['sha256']
                or item['interval_start_hours']!=native['interval_start_hours']
                or item['interval_end_hours']!=native['interval_end_hours']):
                raise ValueError('image hash, interval or staging flag mismatch')
            corrected=(name==pid+'.webp' and item.get('correction_applied') is True
                       and (item.get('terrain_qa') or {}).get('complete_iran_correction') is True
                       and (item.get('terrain_qa') or {}).get('outside_iran_unchanged') is True
                       and native.get('correction_applied') is True)
            row['products'][pid]={'image_integrity':True,'iran_correction_complete':corrected,
                                  'file':name,'publication_ready':False}
        row['status']='verified_staging_images' if row['products'] else 'no_images'
    except (OSError,ValueError,KeyError,TypeError,AttributeError) as exc:
        row['status']='missing_or_invalid'
        row['error']=str(exc)[:240]
        row['products']={}
    return row

def run(root,out,summary=None):
    rows=[audit_model(root,m) for m in MODELS]
    result={'schema':1,'publication_ready':False,'models':rows,
            'remaining_gates':['approved boundary and DEM','independent geometry and units verification',
            'legacy comparison and required scientific QA','secure publisher and live viewer verification']}
    out.write_text(json.dumps(result,indent=2,allow_nan=False),encoding='utf-8')
    if summary:
        with summary.open('a',encoding='utf-8') as f:
            f.write('## Staging artifact integrity (not publication approval)\n\n')
            f.write('| Model | Status | Images | Complete Iran correction |\n|---|---|---:|---:|\n')
            for row in rows:
                f.write(f"| {row['model']} | {row['status']} | {len(row['products'])} | "
                        f"{sum(p['iran_correction_complete'] for p in row['products'].values())} |\n")
    return result

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root',type=Path,required=True)
    p.add_argument('--out',type=Path,required=True)
    p.add_argument('--summary',type=Path)
    a=p.parse_args();run(a.root,a.out,a.summary)
