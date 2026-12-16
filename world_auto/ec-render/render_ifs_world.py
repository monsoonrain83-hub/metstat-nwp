"""Render a native ECMWF World Z/RH frame locally; never publish a partial run."""
import argparse,hashlib,io,json,os,tempfile
from datetime import datetime,timedelta
from pathlib import Path
import matplotlib
matplotlib.use('Agg')
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure
import numpy as np
from PIL import Image
from scipy.ndimage import map_coordinates

from ec_native import SourceFrame,fields_for
import hl_palette_reference as hl

W,H=2880,1440
RH_EDGES=np.array([1,10,20,30,40,50,60,70,80,90,95,99,100])
LONS=-180+(np.arange(W)+.5)/8
LATS=90-(np.arange(H)+.5)/8

def grid(field: np.ndarray, valid: np.ndarray) -> np.ndarray:
    """Interpolate to cell centres, wrapping longitude and avoiding terrain bleed."""
    if field.shape!=(721,1440) or valid.shape!=field.shape:
        raise ValueError('expected exact ECMWF global grid')
    rr,cc=np.meshgrid((90-LATS)/.25,(LONS+180)/.25,indexing='ij')
    coords=np.stack((rr,cc))
    def add_seam(a):return np.concatenate((a,a[:,:1]),axis=1)
    weight=map_coordinates(add_seam(valid.astype(np.float32)),coords,order=1,mode='nearest')
    numer=map_coordinates(add_seam(np.where(valid,field,0.0)),coords,order=1,mode='nearest')
    return np.divide(numer,weight,out=np.full(numer.shape,np.nan),where=weight>=.999)

def render_frame(z:np.ndarray,rh:np.ndarray,sp:np.ndarray,level:int,dest:Path,palette:np.ndarray)-> dict:
    """Encode a global WebP tile with Weather.us RH fill, height contours and L/H."""
    if level not in (500,700,850) or len(palette)!=len(RH_EDGES)+1:
        raise ValueError('unexpected level or palette')
    above=(sp>=level*100)&(rh>=0)
    z_map=grid(z/10,above)
    rh_map=grid(rh,above)
    ps_map=grid(sp/100,np.ones_like(above,dtype=bool))
    if not np.isfinite(rh_map).any() or not np.isfinite(z_map).any():
        raise ValueError('all data masked')
    colors=palette[np.digitize(np.nan_to_num(rh_map),RH_EDGES)]
    rgba=np.dstack((colors,np.where(np.isfinite(rh_map),255,0).astype(np.uint8)))
    rgba[rgba[:,:,3]==0,:3]=0
    im=Image.fromarray(rgba,'RGBA')
    fig=Figure(figsize=(W/100,H/100),dpi=100,facecolor=(0,0,0,0))
    canvas=FigureCanvasAgg(fig)
    ax=fig.add_axes([0,0,1,1],facecolor=(0,0,0,0))
    ax.set(xlim=(0,W),ylim=(H,0));ax.axis('off')
    # Native-resolution contour geometry, no smoothing into invalid cells.
    a=z_map[::2,::2]
    x=np.arange(0,W,2)+.5; y=np.arange(0,H,2)+.5
    step={500:4,700:4,850:4}[level]
    levels=np.arange(np.floor(np.nanmin(a)/step)*step,np.ceil(np.nanmax(a)/step)*step+step,step)
    special={540:'#0678ce',579:'#d32f24'} if level==500 else {}
    cs=ax.contour(x,y,a,levels=[l for l in levels if l not in special],colors='#151015',linewidths=.48,alpha=.77)
    ax.clabel(cs,fmt='%d',fontsize=6,inline=True,inline_spacing=3)
    for k,c in special.items():
        if np.nanmin(a)<k<np.nanmax(a):
            ax.contour(x,y,a,levels=[k],colors=c,linewidths=1.25)
    canvas.draw()
    overlay=Image.fromarray(np.asarray(canvas.buffer_rgba()).copy(),'RGBA')
    im=Image.alpha_composite(im,overlay)
    centers=hl.find_centers(z_map,level,ps=ps_map,pxd=8)
    lbl=hl.encode_layer(centers,W,H,scale=.68)
    if lbl:
        with Image.open(io.BytesIO(lbl)) as lab: im=Image.alpha_composite(im,lab)
    fd,tmp=tempfile.mkstemp(dir=dest.parent,suffix='.webp')
    os.close(fd)
    try:
        im.save(tmp,'WEBP',lossless=True,method=4)
        with Image.open(tmp) as out:
            if out.size!=(W,H) or out.format!='WEBP':raise ValueError('invalid output')
            out.load()
        b=Path(tmp).read_bytes()
        os.replace(tmp,dest)
    finally: Path(tmp).unlink(missing_ok=True)
    return {'sha256':hashlib.sha256(b).hexdigest(),'bytes':len(b),'width':W,'height':H,
            'valid_fraction':float(np.isfinite(rh_map).mean()),'low_high_centers':len(centers),
            'negative_rh_masked_native_pixels':int((rh<0).sum())}

def run_one(run: datetime, lead: int, out: Path, palette: np.ndarray, cache: Path | None = None) -> list[dict]:
    """Fetch source automatically, then render all three existing pressure maps."""
    frame=SourceFrame(run,lead,cache)
    receipts=[]
    for level in (500,700,850):
        zrh=[frame.read(f) for f in fields_for(level)]
        valid=run+timedelta(hours=lead)
        path=out/f'z{level}_{valid:%Y%m%d%H}.webp'
        info=render_frame(*(a for a,_ in zrh),level,path,palette)
        receipts.append({'run':run.strftime('%Y%m%d%H'),'lead':lead,'valid':valid.isoformat(),
                         'product':f'z{level}','file':path.name,'source':[r for _,r in zrh],**info})
    return receipts

def palette_at(path: Path) -> np.ndarray:
    """Load the existing RH palette, not a replacement palette."""
    data=json.loads(path.read_bytes())['wu_rh']
    if len(data)!=14: raise ValueError('unexpected RH palette definition')
    return np.array([list(bytes.fromhex(s.lstrip('#'))) for s in data],dtype=np.uint8)

def main() -> None:
    args=argparse.ArgumentParser(description=__doc__)
    args.add_argument('--run',required=True,type=datetime.fromisoformat)
    args.add_argument('--lead',required=True,nargs='+',type=int)
    args.add_argument('--out',required=True,type=Path)
    args.add_argument('--palette',required=True,type=Path)
    args.add_argument('--cache',type=Path)
    a=args.parse_args()
    a.out.mkdir(parents=True,exist_ok=True)
    p=palette_at(a.palette)
    receipt=[r for lead in dict.fromkeys(a.lead) for r in run_one(a.run,lead,a.out,p,a.cache)]
    (a.out/'render-receipt.json').write_text(json.dumps(receipt,indent=2),encoding='utf-8')
if __name__=='__main__': main()
