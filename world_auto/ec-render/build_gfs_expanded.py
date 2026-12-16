"""Read-only native GFS World cohort: legacy + six new products, all leads or none."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
import argparse,json,os
from gfs_ucar import inputs,retrieve,LEVELS,CATALOG,ucar_run_listed,native_url,build as legacy
from gfs_more_world import build as extended,query,PRODUCTS,SURFACE

def build(run,leads,out,palette):
    if not leads or leads!=list(range(6,max(leads)+1,6)):
        raise ValueError('full contiguous forecast leads required')
    if out.exists() or not out.parent.is_dir():raise ValueError('new stage destination required')
    if not ucar_run_listed(retrieve(CATALOG,512000),run):
        raise ValueError('exact cycle not listed')
    required=set(PRODUCTS)|{'sfc'}|{f'z{p}' for p in LEVELS}
    with TemporaryDirectory(dir=out.parent,prefix='.cohort-') as tmp:
        st=Path(tmp)
        ready=st/'ready';ready.mkdir()
        receipts=[]
        for h in leads:
            # Do not keep all raw fields of a multi-hour World cohort in memory or on the target host.
            with TemporaryDirectory(dir=st,prefix=f'f{h:03d}-') as a:
                raw=Path(a)
                supports={k:query(run,h,k) for k in (*PRODUCTS,*SURFACE)}
                supports.update({str(k):native_url(run,h,k) for k in (*LEVELS,0)})
                if len(set(supports.values()))!=len(supports): raise ValueError('ambiguous native field')
                def transfer(x):
                    k,u=x
                    (raw/f'f{h:03d}-{k}.body').write_bytes(retrieve(u,6_000_000))
                with ThreadPoolExecutor(max_workers=3) as pool:list(pool.map(transfer,supports.items()))
                data=legacy(run,[h],raw/'z',palette,raw)+extended(run,[h],raw,raw/'more',palette)
                if len(data)!=len(required) or {x['product'] for x in data}!=required:
                    raise ValueError('not all required World products present')
                for r in data:
                    f=r['file']; p=raw/('more' if r['product'] in set(PRODUCTS)|{'sfc'} else 'z')/f
                    os.replace(p,ready/f)
                receipts.extend(data)
        (ready/'render-receipt.json').write_text(json.dumps(receipts,indent=2))
        if out.exists():raise ValueError('stage destination appeared')
        ready.rename(out)
    return receipts

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--run',required=True,type=datetime.fromisoformat)
    p.add_argument('--lead',required=True,type=int,nargs='+')
    p.add_argument('--out',required=True,type=Path)
    p.add_argument('--palette',required=True,type=Path)
    a=p.parse_args()
    print(f'Staged {len(build(a.run,a.lead,a.out,a.palette))} GFS World products; no host writes.')
