"""Read the protected, exact active Iran layer, without modifying any geometry.

Only the pinned public asset is accepted; no JavaScript execution, no geographic
substitution, no simplification, no automatic repair. A changed asset requires
review of the Iran geometry fingerprint before use.
"""
import argparse
import hashlib
import json
from pathlib import Path
import numpy as np
from world_iran_adapter import polygon_mask

ASSET='assets/ms21b_map_layers_03a49fa6b99e9f11.js'
URL='https://wtafkik.ir/'+ASSET
SHA='03a49fa6b99e9f113538e09af3200a9388154653a20bb378d8fed90e84d4cede'
MAX_BYTES=3*1024*1024
ANCHOR='layers["iran"]='

def extract(raw):
    if hashlib.sha256(raw).hexdigest()!=SHA:
        raise ValueError('protected geographic asset fingerprint differs')
    s=raw.decode('utf-8')
    if s.count(ANCHOR)!=1:raise ValueError('unexpected Iran layer declaration')
    start=s.index(ANCHOR)+len(ANCHOR)
    features,n=json.JSONDecoder().raw_decode(s[start:])
    if s[start+n:start+n+1]!=';' or len(features)!=1 or features[0]['p']['name']!='ایران':
        raise ValueError('unexpected Iran geometry structure')
    polys=features[0]['g']
    if len(polys)!=27 or sum(len(r) for p in polys for r in p)!=4259:
        raise ValueError('protected Iran geometry count differs')
    polygon_mask(np.array([52.]),np.array([32.]),polys)
    if not polygon_mask(np.array([51.4]),np.array([35.7]),polys)[0]:
        raise ValueError('Tehran outside Iran mask')
    return {'source':'Protected METSTAT Iran layer, unchanged',
            'source_uri':URL,'source_sha256':SHA,
            'source_geometry_sha256':hashlib.sha256(s[start:start+n].encode()).hexdigest(),
            'geometry_policy':'exact coordinate arrays; no repair, simplify or replacement',
            'verified_for_publication':False,'polygons':polys}

def acquire(out,local=None):
    if local is not None:
        raw=local.read_bytes()
    else:
        import requests
        with requests.Session() as s:
            s.trust_env=False
            with s.get(URL,stream=True,timeout=(10,40),allow_redirects=False) as r:
                if r.status_code!=200:raise ValueError('protected asset HTTP '+str(r.status_code))
                b=bytearray()
                for chunk in r.iter_content(65536):
                    b.extend(chunk)
                    if len(b)>MAX_BYTES:raise ValueError('asset exceeds size budget')
                raw=bytes(b)
    if len(raw)>MAX_BYTES:raise ValueError('asset exceeds size budget')
    result=extract(raw)
    out.parent.mkdir(parents=True,exist_ok=True)
    out.write_text(json.dumps(result,ensure_ascii=False,separators=(',',':')),encoding='utf-8')
    print(json.dumps({k:v for k,v in result.items() if k!='polygons'},ensure_ascii=False))
    return result

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--out',type=Path,required=True)
    p.add_argument('--local',type=Path)
    a=p.parse_args();acquire(a.out,a.local)
