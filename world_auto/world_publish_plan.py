"""Scope-checked plan for the World pointer used by the same model publisher."""
from datetime import datetime,timedelta,timezone
import hashlib,json
from pathlib import Path
import re
from PIL import Image

FAMILIES={'ecmwf','gfs'}
PRODUCTS={'z500','z700','z850','p6','sfc','t2m','w200','w250','w300','w500','thk1000'}
GEOMETRY={'projection':'EPSG:4326 equirectangular','bbox':[-180,-90,180,90],'size':[2880,1440]}
LIMIT=6*1024*1024

def iso_run(value: str) -> datetime:
    if not isinstance(value,str) or not re.fullmatch(r'20[0-9]{8}',value): raise ValueError('bad run label')
    t=datetime.strptime(value,'%Y%m%d%H').replace(tzinfo=timezone.utc)
    if t.hour not in (0,6,12,18): raise ValueError('not a native cycle')
    return t

def classify(manifest: dict) -> None:
    if (manifest.get('schema'),manifest.get('region'),manifest.get('geometry'))!=(1,'world',GEOMETRY) or set(manifest.get('models',{}))!=FAMILIES:
        raise ValueError('wrong manifest geometry or model set')

def plan(current: bytes, stage: Path, model: str, run: str, now: datetime) -> tuple[bytes,dict[str,str]]:
    """Build one transaction from exact validated files, preserve the other family byte values."""
    old=json.loads(current)
    classify(old)
    if model not in FAMILIES or iso_run(run)>now or run<=old['models'][model]['run']:
        raise ValueError('unknown model, future run, or regression')
    base=old['models'][model]
    baseline_h=max(r['s'] for r in base['frames'])
    products={r['p'] for r in base['frames']}
    if not products or not products<=PRODUCTS: raise ValueError('unrecognized existing products')
    valid_run=iso_run(run)
    horizon=144 if model=='ecmwf' and valid_run.hour in (6,18) else 360 if model=='ecmwf' else 384
    receipts=json.loads((stage/'render-receipt.json').read_bytes())
    if len(receipts)>650:raise ValueError('too many frames')
    bylead={}
    inventory={}
    frames=[]
    for r in receipts:
        p,h=r['product'],r['lead']
        if p not in PRODUCTS or type(h) is not int or h%6 or not 6<=h<=horizon or r.get('run')!=run:
            raise ValueError('wrong product, lead or startup time')
        age=valid_run+timedelta(hours=h)
        if datetime.fromisoformat(r['valid'])!=age: raise ValueError('invalid valid time')
        name=f'{p}_{age:%Y%m%d%H}.webp'
        if r['file']!=name or name in inventory: raise ValueError('duplicate or wrong filename')
        file=stage/name
        if file.is_symlink() or not 0<file.stat().st_size<=LIMIT or file.stat().st_size!=r['bytes']:
            raise ValueError('invalid map size/path')
        b=file.read_bytes()
        sha=hashlib.sha256(b).hexdigest()
        if sha!=r['sha256']:raise ValueError('wrong map bytes')
        with Image.open(file) as img:
            if img.format!='WEBP' or img.size!=(2880,1440): raise ValueError('wrong apparent geometry')
            img.load()
        inventory[f'{model}/{run}/{name}']=sha
        bylead.setdefault(h,set()).add(p)
        frames.append({'p':p,'s':h,'digest':sha})
    if not bylead or set(bylead)!=set(range(6,max(bylead)+1,6)):
        raise ValueError('forecast window has gaps')
    if max(bylead)<min(baseline_h,horizon): raise ValueError('regresses available forecast horizon')
    frame_products=bylead[6]
    if not products<=frame_products or any(v!=frame_products for v in bylead.values()):
        raise ValueError('drops active product or inconsistent production coverage')
    source='ECMWF Open Data' if model=='ecmwf' else 'NOAA GFS 0.25°'
    new=dict(run=run,source=source,resolutionDegrees=.25,frames=sorted(frames,key=lambda r:(r['s'],r['p'])),
             previous={k:v for k,v in base.items() if k!='previous'})
    old['models'][model]=new
    return json.dumps(old,separators=(',',':'),ensure_ascii=False).encode(),inventory
