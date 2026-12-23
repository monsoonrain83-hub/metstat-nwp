"""Prepare immutable fine-layer receipts to combine with an authorized site patch."""
from pathlib import Path
from hashlib import sha256
import json,sys,re

def main(path:Path)->None:
    source=json.loads((path/'evidence.json').read_bytes())
    run=source['run']
    if source['model']!='aifsw' or not re.fullmatch(r'20\d{8}',run):raise ValueError('unsupported run')
    w,s,e,n=source['iran_bounds']
    dx=(e-w)/(756-1)/2;dy=(n-s)/(613-1)/2
    bounds=[w-dx,s-dy,e+dx,n+dy]
    ref=[42.9937670482393,24.628806397304317,64.54864345411761,39.77225537339224]
    if max(abs(x-y) for x,y in zip(bounds,ref,strict=True))>1e-10:raise ValueError('Iran footprint was changed')
    registry={};out=path/'assets'/'metstat-terrain';out.mkdir(parents=True,exist_ok=True)
    for r in source['frames']:
        p,v=r['product'],r['valid']
        if p not in ('pacc','p6','p24','p48','p120','t2m') or not re.fullmatch(r'20\d{8}',v):raise ValueError('unsupported layer')
        data=(path/'iran'/r['file']).read_bytes();h=sha256(data).hexdigest()
        if h!=r['iran_sha256'] or len(data)!=r['iran_bytes'] or r['iran_size']!=[756,613] or r['corrected'] is not True:
            raise ValueError('unexpected overlay evidence')
        parent=(path/'world'/r['file']).read_bytes()
        if sha256(parent).hexdigest()!=r['sha256']:raise ValueError('unmatched exact parent')
        name=f"aifsw-{p}-{v}-{h[:16]}.webp"
        k=f'aifsw|world|{p}|{v}'
        if k in registry:raise ValueError('duplicate registry key')
        registry[k]=dict(run=run,bounds=ref,path='/assets/metstat-terrain/'+name,bytes=len(data),
          size=r['iran_size'],parent=r['sha256'],native=r['source_array_sha256'],digest=h,boundary=source['boundary_sha256'])
        (out/name).write_bytes(data)
    (path/'terrain_registry.json').write_text(json.dumps(registry,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(run,len(registry),sum(r['bytes'] for r in registry.values()))

if __name__=='__main__':main(Path(sys.argv[1]))
