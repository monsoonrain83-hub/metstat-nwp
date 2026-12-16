"""Full-market ECMWF World worker. Default is local stage; never sends to host."""
import argparse,json
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
import numpy as np

from ec_native import SourceFrame,PRESSURE,SURFACE_FIELDS,Field,fields_for
from render_ifs_world import render_frame,palette_at
from world_weather import render_products

def build(run: datetime, leads: list[int], out: Path, palettes: Path, cache: Path | None = None, *, with_thickness: bool = False) -> list[dict]:
    """Render every existing ECMWF World product once for every requested lead."""
    if not leads or sorted(set(leads)) != list(range(6,max(leads)+1,6)):
        raise ValueError('a complete cycle stage needs contiguous six-hour slots')
    if out.exists(): raise ValueError('stage destination must be new')
    if not out.parent.is_dir(): raise ValueError('stage parent required')
    pal=json.loads(palettes.read_bytes())
    rh=palette_at(palettes)
    receipts=[]
    # A failed render cannot leave a valid-looking release directory.
    with TemporaryDirectory(dir=out.parent,prefix='.world-build-') as d:
        work=Path(d)/'ready'
        work.mkdir()
        for lead in leads:
            now=SourceFrame(run,lead,cache)
            prev=SourceFrame(run,lead-6,cache)
            sp,_=now.read(PRESSURE)
            from datetime import timedelta
            valid=run+timedelta(hours=lead)
            for lev in (500,700,850):
                items=[now.read(f) for f in fields_for(lev)]
                name=f'z{lev}_{valid:%Y%m%d%H}.webp'
                info=render_frame(*(v for v,_ in items),lev,work/name,rh)
                receipts.append({'file':name,'product':f'z{lev}','run':run.strftime('%Y%m%d%H'),
                                 'valid':valid.isoformat(),'lead':lead,'source':[r for _,r in items],**info})
            receipts.extend(render_products(run,lead,work,pal,now.read,lambda:prev.read(SURFACE_FIELDS['tp']),sp))
            if with_thickness:
                from ec_world_thickness import render
                fields=(Field('gh',500,'gpm',156),Field('gh',1000,'gpm',156),PRESSURE,SURFACE_FIELDS['msl'])
                data=[now.read(f) for f in fields]
                target=work/f'thk1000_{valid:%Y%m%d%H}.webp'
                receipt=render(*(a for a,_ in data),pal,target)
                receipts.append({'product':'thk1000','units':'dam','run':run.strftime('%Y%m%d%H'),'lead':lead,
                                 'valid':valid.isoformat(),'file':target.name,'source':[r for _,r in data],**receipt})
        (work/'render-receipt.json').write_text(json.dumps(receipts,indent=2),encoding='utf-8')
        if out.exists():raise ValueError('stage destination appeared')
        work.rename(out)
    return receipts

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--run',type=datetime.fromisoformat,required=True)
    p.add_argument('--through',type=int,required=True)
    p.add_argument('--out',type=Path,required=True)
    p.add_argument('--palettes',type=Path,required=True)
    p.add_argument('--cache',type=Path)
    p.add_argument('--with-thickness',action='store_true')
    a=p.parse_args()
    if a.through<6 or a.through%6: p.error('through must be a positive multiple of six')
    r=build(a.run,list(range(6,a.through+1,6)),a.out,a.palettes,a.cache,with_thickness=a.with_thickness)
    print(f'Staged {len(r)} native fields with exact source-to-map identity.')
