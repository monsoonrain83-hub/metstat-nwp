"""Build and verify one atomic generation of the monthly forecast pair."""
from datetime import datetime, timezone
from hashlib import sha256
import json
import math
import re

METHOD='persian-calendar-overlap-v1'
INDEX='sfc_persian_overlap_v1.json'
PARS=('prcp','tmean')
NAME=re.compile(r'[a-z0-9_]{1,40}\.json')

def iso(value):
    t=datetime.fromisoformat(value.replace('Z','+00:00'))
    if t.tzinfo is None: raise ValueError('Timezone required')
    return t
def unique(seq):
    seq=list(seq)
    return len(set(seq))==len(seq)
def read_json(raw):
    return json.loads(raw,parse_constant=lambda s: (_ for _ in ()).throw(ValueError('Nonfinite JSON: '+s)))
def clock(x, now):
    seconds=(now-iso(x['built'])).total_seconds()
    if not -300<=seconds<=40*3600 or iso(x['issued'])>iso(x['built']): raise ValueError('Stale or inverted dates')
def validate_pack(raw,kind,now):
    if len(raw)>10*1024*1024: raise ValueError('Pack larger than reader contract')
    x=read_json(raw)
    if x.get('ver')!=3 or x.get('input_method')!=METHOD or x.get('par')!=kind or type(x.get('tNow')) is not int:
        raise ValueError('Wrong pack generation or parameter')
    clock(x,now)
    times=[t['t'] for t in x['T']]
    if len(times)!=5 or any(type(t) is not int for t in times) or times!=list(range(times[0],times[0]+5)):
        raise ValueError('Five consecutive target months required')
    if not x['tNow']<=times[0]<=x['tNow']+1: raise ValueError('Invalid start month')
    if not isinstance(x.get('keys'),list) or not all(k in x.get('F',{}) for k in x['keys']):raise ValueError('Index information missing')
    for n,t in enumerate(x['T']):
        pts=t['pts']
        if len(pts)<5 or not unique((p['lat'],p['lon'],p.get('name'),p.get('src')) for p in pts):
            raise ValueError(f'Too few or duplicate points for {kind} month {n}')
        for p in pts:
            mem=p['mem'];v=(p['lat'],p['lon'],p['c'],p['mean'],p['mu'],p['skill'],*mem)
            if len(mem)!=10 or not all(type(a) in (int,float) and math.isfinite(a) for a in v):
                raise ValueError(f'Invalid members for {kind} month {n}')
            if not -90<=p['lat']<=90 or not -180<=p['lon']<=180 or not -1.001<=p['skill']<=1.001:
                raise ValueError('Invalid position or correlation')
            if abs(sum(mem)/10-p['mean'])>0.101:raise ValueError('Mean does not match members')
            if kind=='prcp' and min(p['c'],p['mean'],*mem)+p['mu'] < -0.101:raise ValueError('Negative total precipitation')
    return x,times

def build(raws,now):
    manifest={'version':1,'input_method':METHOD,'packs':{}}
    files={}
    info=None
    for kind in PARS:
        raw=raws[kind]
        x,times=validate_pack(raw,kind,now)
        key=(iso(x['issued']).isoformat(),x['tNow'],times)
        if info is not None and info!=key:raise ValueError('Precipitation and temperature are not from the same release')
        info=key
        digest=sha256(raw).hexdigest(); name=f'sfcov1_{kind}_{digest[:20]}.json'
        if not NAME.fullmatch(name):raise ValueError('Name fails the sfc transport contract')
        files[name]=raw
        manifest['packs'][kind]={'name':name,'sha256':digest,'bytes':len(raw)}
    manifest.update(issued=info[0],t_now=info[1],months=info[2])
    return files,manifest

def verify(manifest,read,now):
    raws={}
    for par in PARS:
        f=manifest['packs'][par]
        if not NAME.fullmatch(f['name']):raise ValueError('Unsafe file name')
        b=read(f['name'])
        if sha256(b).hexdigest()!=f['sha256'] or len(b)!=f['bytes']:raise ValueError('Published bytes do not match manifest')
        raws[par]=b
    _,recalculated=build(raws,now)
    if manifest!=recalculated:raise ValueError('Incorrect staging manifest')
    return True

class ChangeDetected(RuntimeError):
    """The expected active generation or input changed during staging."""


def encode_manifest(manifest):
    return (json.dumps(manifest, indent=2, sort_keys=True)+'\n').encode()


def advance_pair(raws, now, *, read, write_immutable, compare_and_swap, verify_source):
    """Release transaction protocol. The caller owns authorization/locking.

    read returns bytes or None, write_immutable creates a missing name without
    replacing it, and compare_and_swap must atomically compare the old pointer
    bytes and install the new ones. A simple read followed by sfput is not CAS.
    """
    data, manifest=build(raws,now)
    target=encode_manifest(manifest)
    previous=read(INDEX)
    if previous is not None:
        active=read_json(previous)
        if not isinstance(active,dict) or active.get('version')!=1:
            raise ChangeDetected('Existing pointer needs separate review')
        if iso(active['issued'])>iso(manifest['issued']):
            raise ChangeDetected('Would roll back forecast issuance')
        if iso(active['issued'])==iso(manifest['issued']):
            for par in PARS:
                old=active['packs'][par]
                name=old['name']
                if not isinstance(name,str) or not NAME.fullmatch(name):
                    raise ChangeDetected('Existing pointer has an invalid file name')
                raw=read(name)
                if raw is None or sha256(raw).hexdigest()!=old['sha256']:
                    raise ChangeDetected('Existing generation needs separate review')
                candidate_file=manifest['packs'][par]['name']
                if iso(read_json(raw)['built'])>iso(read_json(data[candidate_file])['built']):
                    raise ChangeDetected('Would roll back same-issue build')
    verify_source(manifest)
    for name, raw in data.items():
        existing=read(name)
        if existing is None:
            write_immutable(name,raw)
        elif existing!=raw:
            raise ChangeDetected('Immutable name already contains different bytes')
    verify(manifest,read,now)
    verify_source(manifest)
    if previous==target:
        if read(INDEX)!=previous:
            raise ChangeDetected('Active pointer changed during idempotent retry')
        return manifest
    if not compare_and_swap(INDEX,previous,target):
        raise ChangeDetected('Another generation replaced the active pointer')
    if read(INDEX)!=target:
        raise ChangeDetected('New pointer is not yet visible; do not repair blindly')
    return manifest
