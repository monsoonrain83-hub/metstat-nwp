"""Build a review-only AIFS cohort; no host credentials, approval or network writes."""
import argparse
import hashlib
import json
import re
from collections import Counter
from pathlib import Path
from zipfile import ZipFile, ZIP_STORED

from contract import classify, cycle, evidence, LEADS, PUBLISH_ROWS
from datetime import timedelta

from render import long_window_slots

def auxiliary(run):
    return ({(p,h) for p,n in [('p48',48),('p120',120)] for h in long_window_slots(run,360,n)} |
            {('t2m',h) for h in (0,6,12,18,*range(24,361,24))})
HEIGHTS = {('z500h',h) for h in (0,6,24,120,240,360)}

def sha(raw):
    return hashlib.sha256(raw).hexdigest()

def canonical(o):
    return json.dumps(o,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()

def image(raster,digest,wanted):
    b=raster.read_bytes()
    if (len(b)<25 or b[:4]!=b'RIFF' or b[8:16]!=b'WEBPVP8L'
        or b[20]!=47 or len(b)!=int.from_bytes(b[4:8],'little')+8 or sha(b)!=digest):
        raise ValueError('bad immutable WebP')
    v=int.from_bytes(b[21:25],'little')
    if ((v&0x3fff)+1,((v>>14)&0x3fff)+1)!=wanted:
        raise ValueError('unexpected WebP size')
    return b

def assemble(render,z500,catalog,out):
    cv=json.loads((render/'evidence.json').read_bytes())
    tt=cycle(cv['run'])
    required=PUBLISH_ROWS|auxiliary(tt)
    t, rows = evidence(render,required=required)
    if set(rows)!=required:raise ValueError('unexpected product or valid time in release inventory')
    key=t.strftime('%Y%m%d%H')
    live=catalog['models']['aifsw']['run']
    if cycle(live)>=t or classify(catalog,t,rows)!='candidate_new_cycle_needs_review':
        raise ValueError('current site already has same or newer run')
    hz=json.loads((z500/'evidence.json').read_bytes())
    if (hz.get('run'),hz.get('model'),hz.get('source_domain'),hz.get('grid'),hz.get('local_review_only'),hz.get('published'),hz.get('publish_attempted'))!=(
        key,'aifsw','ecmwf_aifs025_single',cv['grid'],True,False,False):
        raise ValueError('height receipt does not match candidate')
    previous=Counter(x['p'] for x in catalog['items'] if x['m']=='aifsw' and x['r']=='world')
    if any(not re.fullmatch(r'[0-9a-f]{64}',cv.get(k,'')) for k in (
        'dem_sha256','boundary_sha256','orography_sha256','correction_version_sha256')):
        raise ValueError('missing exact Iranian terrain fingerprints')
    members={}
    for (p,h),f in rows.items():
        for group, dims,field in (('world',(1440,721),'sha256'),('iran',(756,613),'iran_sha256')):
            dest=f'{group}/{f["file"]}'
            members[dest]=(render/group/f['file'],f[field],dims)
    zkeys=set()
    for f in hz['frames']:
        h=f['lead']; v=(t+timedelta(hours=h)).strftime('%Y%m%d%H'); k=('z500h',h)
        if (k in zkeys or f['product']!='z500h' or f['valid']!=v or f['file']!=f'z500h_{v}.webp'
            or f.get('corrected') is not False or f['pressure_level_hpa']!=500
            or f.get('height_basis')!='native_ecmwf_aifs_absolute_geopotential_height_500hpa_v1'):
            raise ValueError('unexpected native height evidence')
        if not re.fullmatch(r'[0-9a-f]{64}',f['official_height_sha256']):
            raise ValueError('missing raw geopotential record identity')
        zkeys.add(k)
        members[f'world/{f["file"]}']=(z500/'world'/f['file'],f['sha256'],(1440,721))
    if zkeys != HEIGHTS:
        raise ValueError('incomplete absolute geopotential inventory')
    current=Counter(p for p,_ in rows.keys()|zkeys)
    live_required=Counter(p for p,_ in PUBLISH_ROWS|auxiliary(cycle(live))|HEIGHTS)
    if any(current[p] < n and (p not in ('p48','p120') or not current[p]
           or n != live_required[p]) for p,n in previous.items()):
        raise ValueError('candidate would remove an available live product')
    plan={
        'model':'aifsw','run':key,'catalog_run_seen':live,'catalog_checked':catalog['updated'],
        'published':False,'publication_authorized':False,'mode':'private_review_bundle',
        'needs_exact_current_host_approval':True,'native_horizon_hours':max(LEADS),
        'counts':dict(current),'previous_counts':dict(previous),
        'terrain_fields':{k:cv[k] for k in ('dem_sha256','boundary_sha256','orography_sha256','correction_version_sha256')},
        'source_evidence':{'weather':sha((render/'evidence.json').read_bytes()),'height':sha((z500/'evidence.json').read_bytes())},
        'palettes_canonical_sorted_json_sha256':{p:sha(canonical(catalog['scales'][p])) for p in ('pr_h24','temp','z500h')},
        'members':{m:{'sha256':d,'size':src.stat().st_size} for m,(src,d,_) in sorted(members.items())},
    }
    tmp=out.with_suffix('.part')
    try:
        with ZipFile(tmp,'x',ZIP_STORED) as z:
            for path,(src,dimsig,dims) in sorted(members.items()):
                z.writestr(path,image(src,dimsig,dims))
            for kind,folder in [('weather',render),('height',z500)]:
                b=(folder/'evidence.json').read_bytes()
                if sha(b)!=plan['source_evidence'][kind]:raise ValueError('receipt changed')
                z.writestr(f'evidence/{kind}.json',b)
            z.writestr('REVIEW_ONLY.json',canonical(plan)+b'\n')
        with ZipFile(tmp) as z:
            if z.testzip() is not None or any(sha(z.read(p))!=m['sha256'] for p,m in plan['members'].items()):
                raise ValueError('bundle bytes changed')
        if out.exists():raise ValueError('refusing to replace review bundle')
        tmp.rename(out)
    finally:
        tmp.unlink(missing_ok=True)
    return {k:plan[k] for k in ('model','run','catalog_run_seen','counts','publication_authorized')} | {
        'world_maps':sum(current.values()),'iran_maps':len(rows),'sha256':sha(out.read_bytes()),'bytes':out.stat().st_size}

if __name__=='__main__':
    a=argparse.ArgumentParser(description=__doc__)
    a.add_argument('render',type=Path);a.add_argument('z500',type=Path)
    a.add_argument('catalog',type=Path);a.add_argument('output',type=Path)
    b=a.parse_args()
    print(json.dumps(assemble(b.render,b.z500,json.loads(b.catalog.read_bytes()),b.output)))
