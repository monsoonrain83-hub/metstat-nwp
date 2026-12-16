"""Remaining EC World products, rendered with the repository's registered scales."""
import hashlib,io,json,os,tempfile
from datetime import datetime,timedelta
from pathlib import Path
import numpy as np
from PIL import Image
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure
from render_ifs_world import grid,W,H,hl
from ec_native import SourceFrame,SURFACE_FIELDS,PRESSURE,wind_fields,Field

KNOT=1.94384449244
TEMP=[-38,-36,-34,-32]+list(range(-30,37))+[37.33,38.67,40,41.33,42.67,44,46,48,50]
WIND_TOP=list(range(20,211,5))+[220,230,240,250]
WIND_500=[20,40,60,80,100,120,140,160,180,200,220,240,260,280,300,350]
RAIN=[.1,.5,1,2,3,5,7,10,15,20,25,30,35,40,45,50,60,70,80,90,100,125,150,200,300]
RH=[1,10,20,30,40,50,60,70,80,90,95,99,100]

def rain_window(new: np.ndarray, old: np.ndarray) -> np.ndarray:
    """TP is cumulative m water equivalent; reject meaningful decreases/resets."""
    delta=(new-old)*1000
    if not np.isfinite(delta).all() or np.any(delta<-.15):
        raise ValueError('TP accumulation decreases beyond quantization tolerance')
    return np.maximum(delta,0)

def surface_rh(t_k: np.ndarray, td_k: np.ndarray) -> np.ndarray:
    """RH from same-sample T and Td, both Kelvin."""
    t,td=t_k-273.15,td_k-273.15
    if np.any((t < -105)|(t > 70)|(td < -120)|(td > t+1)):
        raise ValueError('implausible near-surface temperature/dewpoint')
    sat=lambda v: np.exp(17.625*v/(243.04+v))
    return np.clip(100*sat(td)/sat(t),0,100)

def paint(field: np.ndarray, colors: list[str], edges: list[float]) -> Image.Image:
    """Render exact palette bins; NaN is transparent, not zero."""
    if len(colors)!=len(edges)+1: raise ValueError('palette/edges mismatch')
    palette=np.array([list(bytes.fromhex(x.lstrip('#'))) for x in colors],dtype=np.uint8)
    rgba=np.dstack((palette[np.digitize(np.nan_to_num(field),edges)],np.where(np.isfinite(field),255,0).astype(np.uint8)))
    rgba[rgba[:,:,3]==0,:3]=0
    return Image.fromarray(rgba,'RGBA')

def overlay(image: Image.Image, *, kind: str, u: np.ndarray | None=None, v: np.ndarray | None=None, p: np.ndarray | None=None) -> Image.Image:
    """Use barbs for surface/500/300, streamlines for the 250/200 hPa jets."""
    fig=Figure(figsize=(W/100,H/100),dpi=100,facecolor=(0,0,0,0))
    can=FigureCanvasAgg(fig)
    ax=fig.add_axes([0,0,1,1],facecolor=(0,0,0,0))
    ax.set(xlim=(0,W),ylim=(H,0));ax.axis('off')
    if p is not None and kind=='sfc':
        s=2;c=ax.contour(np.arange(0,W,s)+.5,np.arange(0,H,s)+.5,p[::s,::s],levels=np.arange(940,1060,4),colors='k',linewidths=.55)
        ax.clabel(c,fmt='%d',fontsize=6,inline=True,inline_spacing=3)
    if u is not None and v is not None:
        if kind in {'w200','w250'}:
            d=14;x=np.arange(0,W,d)+.5;y=np.arange(0,H,d)+.5
            # Zero-valued vectors are legitimate calm; masked arrays stay masked.
            ax.streamplot(x,y,np.ma.masked_invalid(u[::d,::d]),np.ma.masked_invalid(-v[::d,::d]),
                          density=2.2,linewidth=.6,color=(.1,.1,.1,.60),arrowsize=.6)
        else:
            d=56;x=np.arange(d//2,W,d)+.5;y=np.arange(d//2,H,d)+.5
            U=np.ma.masked_invalid(u[d//2::d,d//2::d]);V=np.ma.masked_invalid(v[d//2::d,d//2::d])
            ax.barbs(x,y,U,-V,length=4.7,linewidth=.5,color='#222222',
                     barb_increments={'half':5,'full':10,'flag':50})
    ax.set(xlim=(0,W),ylim=(H,0))
    can.draw()
    image=Image.alpha_composite(image,Image.fromarray(np.asarray(can.buffer_rgba()).copy(),'RGBA'))
    if p is not None:
        marks=hl.encode_layer(hl.find_centers(p,'msl',pxd=8),W,H,scale=.62)
        if marks:
            with Image.open(io.BytesIO(marks)) as lab: image=Image.alpha_composite(image,lab)
    return image

def _save(im: Image.Image, target: Path) -> dict:
    fd,temp=tempfile.mkstemp(dir=target.parent,suffix='.webp')
    os.close(fd)
    try:
        im.save(temp,'WEBP',lossless=True,method=4)
        with Image.open(temp) as test:
            if test.size!=(W,H) or test.format!='WEBP':raise ValueError('invalid rendered World image')
            test.load()
        b=Path(temp).read_bytes()
        os.replace(temp,target)
    finally: Path(temp).unlink(missing_ok=True)
    return {'bytes':len(b),'sha256':hashlib.sha256(b).hexdigest(),'width':W,'height':H}

def render_products(run: datetime, lead: int, out: Path, pal: dict, field, old_tp, sp: np.ndarray) -> list[dict]:
    """Render the remaining seven products; all fields have already passed source identity checks."""
    valid=run+timedelta(hours=lead)
    receipts=[]
    full=np.ones((721,1440),dtype=bool)
    def add(p: str, im: Image.Image, src: list[dict], units: str) -> None:
        dest=out/f'{p}_{valid:%Y%m%d%H}.webp'
        receipts.append({'product':p,'run':run.strftime('%Y%m%d%H'),'valid':valid.isoformat(),'lead':lead,'file':dest.name,'source':src,'units':units,**_save(im,dest)})
    def get(key: str):return field(SURFACE_FIELDS[key])
    t,tt=get('2t')
    add('t2m',paint(grid(t-273.15,full),pal['wu_temp'],TEMP),[tt],'°C')
    td,ttr=get('2d')
    m,ms=get('msl')
    p=grid(m/100,full)
    us,urs=get('10u');vs,vrs=get('10v')
    surf=paint(grid(surface_rh(t,td),full),pal['wu_rh'],RH)
    add('sfc',overlay(surf,kind='sfc',u=grid(us*KNOT,full),v=grid(vs*KNOT,full),p=p),[tt,ttr,ms,urs,vrs],'%')
    tp,tr=get('tp');tp0,tr0=old_tp()
    add('p6',paint(grid(rain_window(tp,tp0),full),[pal['wu_pal'][0],*pal['wu_pal'][2:]],RAIN),[tr0,tr],'mm/6h')
    for lev in (200,250,300,500):
        u,ur=field(wind_fields(lev)[0]);v,vr=field(wind_fields(lev)[1])
        above=sp>=lev*100
        U=grid(u*KNOT,above);V=grid(v*KNOT,above)
        if lev==500:
            img=paint(np.hypot(U,V)*(3.6/KNOT),pal['herbie_wind'],WIND_500);unit='km/h'
        else:
            img=paint(np.hypot(U,V),pal['tt_windup'],WIND_TOP);unit='kt'
        pid=f'w{lev}'
        add(pid,overlay(img,kind=pid,u=U,v=V,p=p if lev==250 else None),[ur,vr,*([ms] if lev==250 else [])],unit)
    return receipts
