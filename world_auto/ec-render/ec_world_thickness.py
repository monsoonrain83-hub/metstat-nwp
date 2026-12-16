import argparse,json
from datetime import datetime,timedelta
from pathlib import Path
import numpy as np
from PIL import Image
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure
from ec_native import Field,PRESSURE,SURFACE_FIELDS,SourceFrame
from render_ifs_world import W,H,grid
from world_weather import paint,_save
EDGES=np.arange(504,595,5).tolist()
MARKS={540:'#0678ce',579:'#d32f24'}
def compute(z500,z1000,sp):
    a=np.asarray(z500)-np.asarray(z1000)
    if not np.isfinite(a).all() or np.any((a<3500)|(a>7500)):
        raise ValueError('invalid native thickness')
    return a/10,(sp>=100000)
def render(z500,z1000,sp,msl,pal,dest):
    native,valid=compute(z500,z1000,sp)
    field=grid(native,valid); p=grid(msl/100,np.ones_like(valid))
    img=paint(field,pal['wu_temp'][::2][:20],EDGES)
    fig=Figure(figsize=(W/100,H/100),dpi=100,facecolor=(0,0,0,0))
    can=FigureCanvasAgg(fig);ax=fig.add_axes([0,0,1,1],facecolor=(0,0,0,0));ax.axis('off')
    ax.set(xlim=(0,W),ylim=(H,0))
    x=np.arange(0,W,2)+.5;y=np.arange(0,H,2)+.5
    v=np.ma.masked_invalid(field[::2,::2]); lo=float(v.min());hi=float(v.max())
    for k,c in MARKS.items():
        if lo<k<hi:
            cc=ax.contour(x,y,v,levels=[k],colors=c,linewidths=2.0,zorder=5)
            ax.clabel(cc,fmt='%d',fontsize=8)
    # Where 1000 hPa is underground, keep the whole product transparent.
    cp=ax.contour(x,y,np.ma.masked_where(v.mask,p[::2,::2]),levels=np.arange(960,1053,4),colors='#1a1515',linewidths=.50,alpha=.8)
    ax.clabel(cp,fmt='%d',fontsize=6)
    can.draw()
    rgba=np.asarray(can.buffer_rgba()).copy();rgba[~np.isfinite(field)]=0
    out=Image.alpha_composite(img,Image.fromarray(rgba,'RGBA'))
    pixels=np.asarray(out)
    exact={str(k):int(np.count_nonzero(np.all(pixels[:,:,:3]==np.frombuffer(bytes.fromhex(c[1:]),dtype=np.uint8),axis=-1)&(pixels[:,:,3]==255))) for k,c in MARKS.items()}
    return dict(valid_fraction=float(np.isfinite(field).mean()),thickness_min=lo,thickness_max=hi,special_color_pixels=exact,**_save(out,dest))
def run_one(run,lead,out,pal,cache=None):
    fr=SourceFrame(run,lead,cache)
    source=[fr.read(k) for k in (Field('gh',500,'gpm',156),Field('gh',1000,'gpm',156),PRESSURE,SURFACE_FIELDS['msl'])]
    v=run+timedelta(hours=lead); dest=out/f'thk1000_{v:%Y%m%d%H}.webp'
    info=render(*(a for a,_ in source),pal,dest)
    return dict(product='thk1000',units='dam',run=run.strftime('%Y%m%d%H'),lead=lead,valid=v.isoformat(),file=dest.name,source=[m for _,m in source],**info)
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--run',type=datetime.fromisoformat,required=True);p.add_argument('--lead',type=int,required=True);p.add_argument('--out',type=Path,required=True);p.add_argument('--palette',type=Path,required=True);p.add_argument('--cache',type=Path)
    a=p.parse_args();print(json.dumps(run_one(a.run,a.lead,a.out,json.loads(a.palette.read_bytes()),a.cache),indent=2))
