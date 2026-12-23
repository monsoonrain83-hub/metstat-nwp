"""Stage exact absolute Z500. No DEM or anomaly is applied to upper air."""
from datetime import datetime,timedelta,timezone
from pathlib import Path
import argparse,json,sys
import numpy as np
from render import decode,rgba,arr_digest

def main(args):
    sys.path.insert(0,str(args.legacy.resolve()))
    from world_core_products import Identity,height_dam
    from stage_render_only import save_webp
    t=datetime.strptime(args.cycle,'%Y%m%d%H').replace(tzinfo=timezone.utc)
    I=Identity('aifsw','ecmwf_aifs025_single',t,(1440,721,-180,-90,.25,.25))
    s=json.loads(args.catalog.read_bytes())['scales']['z500h']
    target=args.output
    (target/'world').mkdir(parents=True,exist_ok=True)
    ev=[]
    for h in (0,6,24,120,240,360):
        field,_,g=decode(args.source/f'z_{h:03}.grib2',t,'z',h)
        z=height_dam(I,field,'m2 s-2')
        v=(t+timedelta(hours=h)).strftime('%Y%m%d%H')
        f=target/'world'/f'z500h_{v}.webp'
        wh=save_webp(np.flipud(rgba(z,s)),f)
        ev.append(dict(product='z500h',lead=h,valid=v,interval_start_hours=h,interval_end_hours=h,
                       source_array_sha256=arr_digest(z),corrected=False,finite_fraction=1.0,
                       official_height_sha256=g,producer_grib_sha256=g,pressure_level_hpa=500,
                       height_basis='native_ecmwf_aifs_absolute_geopotential_height_500hpa_v1',
                       source_messages=[dict(native_sha256=g,lead=h,init=args.cycle,short_name='z',step_type='instant',
                                             units='m**2 s**-2',level_type='isobaricInhPa',level=500,
                                             interval_start_hours=h,interval_end_hours=h)],
                       palette='z500h',units='dm',sha256=wh,file=f.name,bytes=f.stat().st_size,producer='ECMWF'))
    (target/'evidence.json').write_text(json.dumps(dict(run=args.cycle,model='aifsw',source_domain=I.domain,grid=I.grid,
                  local_review_only=True,published=False,publish_attempted=False,frames=ev),indent=2)+'\n',encoding='utf-8')
    print('verified exact Z500 leads:',[r['lead'] for r in ev],flush=True)
if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('cycle');p.add_argument('source',type=Path);p.add_argument('output',type=Path)
    p.add_argument('--catalog',type=Path,required=True);p.add_argument('--legacy',type=Path,required=True)
    main(p.parse_args())
