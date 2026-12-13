#!/usr/bin/env python3
"""Build isolated seasonal pair for review only; does not publish or use host keys."""
from argparse import ArgumentParser
from datetime import datetime,timezone
from hashlib import sha256
from pathlib import Path
import json
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from seasonal_versioned_pack import INDEX,METHOD,PARS,build,encode_manifest,iso,verify
from playwright.sync_api import sync_playwright

JS= """async (par)=>{
 const before=SF.issued?.toISOString();
 if(!before || !SF.J?.fc?.z || SF.J.fc.mock===true) throw new Error("Missing real forecast inputs");
 SF.o.par=par; SF.o.reg=""; SF.noPre=true; SF.out={}; SF.views={};
 await sfRunAuto();
 if(before!==SF.issued?.toISOString()) throw new Error("Input changed while rendering");
 return window.sfPack();
}"""
PROVENANCE="stage_receipt.json"

def validate_site(site):
    u=urlsplit(site)
    if (u.scheme!='https' or not u.hostname or u.username or u.password or u.query or
        u.fragment or u.path not in ('','/')):
        raise ValueError('Use an HTTPS origin without credentials or a path')
    return site.rstrip('/')

def browser_pair(site, *, bootstrap=sync_playwright, configure=None):
    site=validate_site(site)
    result={}
    with bootstrap() as p:
        b=p.chromium.launch()
        try:
            page=b.new_page(viewport={'width':1200,'height':900})
            page.set_default_timeout(180000)
            if configure:configure(page)
            page.route('**/version.json*',lambda r:r.abort())
            q=page.goto(site+'/index.html',wait_until='domcontentloaded',timeout=25000)
            if q is None or not q.ok or urlsplit(q.url).netloc!=urlsplit(site).netloc:
                raise ValueError('Renderer did not come from the configured origin')
            page.wait_for_function("typeof sfRunAuto==='function' && typeof sfPack==='function'",timeout=20000)
            method=page.evaluate("typeof SF_INPUT_METHOD==='string'?SF_INPUT_METHOD:null")
            if method!=METHOD:
                raise ValueError('Live renderer is not the reviewed calendar method; did not train or publish')
            page.evaluate('async()=>{ SF.noPre=true; SF.reviewCalendar=true; await sfLoad(); }')
            for name in PARS:
                x=page.evaluate(JS,name)
                if not isinstance(x,dict):raise ValueError('Missing calculated '+name)
                result[name]=json.dumps(x,ensure_ascii=False,allow_nan=False).encode()
        finally:
            b.close()
    return result

def stage(raws,out,*,now=None,expected_issuance=None,origin=None):
    """Build both files or leave output untouched. No external state changes."""
    now=now or datetime.now(timezone.utc)
    files,manifest=build(raws,now)
    if expected_issuance and iso(expected_issuance)!=iso(manifest['issued']):
        raise ValueError('Expected issue differs from rendered pair')
    out=Path(out)
    if out.exists():
        raise ValueError('Stage output already exists; choose a new directory')
    out.parent.mkdir(parents=True,exist_ok=True)
    with TemporaryDirectory(dir=out.parent,prefix='.pair-') as temp:
        ready=Path(temp)/'ready'
        ready.mkdir()
        for name,raw in files.items():(ready/name).write_bytes(raw)
        verify(manifest,lambda n:(ready/n).read_bytes(),now)
        (ready/INDEX).write_bytes(encode_manifest(manifest))
        (ready/PROVENANCE).write_text(json.dumps({
            'mode':'review_only','publisher_enabled':False,'origin':origin,
            'method':METHOD,'issued':manifest['issued'],'months':manifest['months'],
            'numeric_pack_sha256':{p:sha256(raws[p]).hexdigest() for p in PARS}},indent=2)+'\n')
        if out.exists():raise ValueError('Stage output was created concurrently')
        ready.rename(out)
    return manifest

def main():
    p=ArgumentParser(description=__doc__)
    src=p.add_mutually_exclusive_group(required=True)
    src.add_argument('--site')
    src.add_argument('--pack-dir',type=Path)
    p.add_argument('--out',required=True,type=Path)
    p.add_argument('--expected-issuance')
    a=p.parse_args()
    raws=browser_pair(a.site) if a.site else {x:(a.pack_dir/f'sfc_result_{x}.json').read_bytes() for x in PARS}
    m=stage(raws,a.out,expected_issuance=a.expected_issuance,origin=a.site)
    print('REVIEW ONLY:',m['issued'],m['months'],','.join(m['packs']))
if __name__=='__main__':main()
