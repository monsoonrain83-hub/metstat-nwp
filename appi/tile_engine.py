"""Display raster only; categorical nearest source cell, no science interpolation."""
from pathlib import Path
import hashlib
from PIL import Image
import numpy as np
from matplotlib.colors import to_rgba
from concentration import PALETTE
DUST_EDGES=[0,5,10,25,50,100,200,400,800,1600]
DUST_COLORS=['#f5efe3','#e8d8c0','#dcc19b','#d5a76d','#c7894e','#ae6237','#864223','#602d28','#3a1831']
PERSIST_COLORS=['#e5e9ee','#f4d54c','#ec8e32','#ac3345']
def category_grid(a,p):
 a=np.asarray(a,float)
 if p=='appiaq24': return np.where(np.isfinite(a)&(a>=0),np.searchsorted([1.,2.,3.,5.,10.],a,side='left'),np.nan),PALETTE
 if p=='appipm24':return np.where(np.isfinite(a)&(a>=0)&(a<=5)&(a==np.floor(a)),a,np.nan),PALETTE
 if p=='appiper72':return np.where(np.isfinite(a)&(a>=0)&(a<=3)&(a==np.floor(a)),a,np.nan),PERSIST_COLORS
 if p=='appidust24':
  return np.where(np.isfinite(a)&(a>=0),np.clip(np.searchsorted(DUST_EDGES,a,side='right')-1,0,len(DUST_COLORS)-1),np.nan),DUST_COLORS
 raise ValueError('unknown display product')
def render_grid(a,p,lat,lon,extent,filename,scale=24):
 a,palette=category_grid(a,p);lat=np.asarray(lat);lon=np.asarray(lon)
 assert a.shape==(len(lat),len(lon))
 assert np.allclose(np.diff(lon),.4) and np.allclose(np.diff(lat),.4)
 x0,x1,y0,y1=extent;width,height=round((x1-x0)*scale),round((y1-y0)*scale)
 x=x0+(np.arange(width)+.5)*(x1-x0)/width;y=y1-(np.arange(height)+.5)*(y1-y0)/height
 xx=np.floor((x-lon[0])/.4+.5).astype(int);yy=np.floor((y-lat[0])/.4+.5).astype(int)
 valid=(yy[:,None]>=0)&(yy[:,None]<len(lat))&(xx[None,:]>=0)&(xx[None,:]<len(lon))
 z=a[np.ix_(np.clip(yy,0,len(lat)-1),np.clip(xx,0,len(lon)-1))]
 valid&=np.isfinite(z)&(z>=0)&(z<len(palette))
 img=np.zeros((height,width,4),dtype='uint8')
 pal=np.array([np.array(to_rgba(q))*255 for q in palette],dtype='uint8')
 img[valid]=pal[z[valid].astype('int')]
 out=Image.fromarray(img);Path(filename).parent.mkdir(parents=True,exist_ok=True)
 out.save(filename,lossless=True) if str(filename).endswith('.webp') else out.save(filename)
 with Image.open(filename) as check:
  assert check.size==(width,height);check.verify()
 inside=(lat[:,None]>=y0)&(lat[:,None]<=y1)&(lon[None,:]>=x0)&(lon[None,:]<=x1)
 b=Path(filename).read_bytes()
 return dict(display_image_width=width,display_image_height=height,display_valid_pixels=int(valid.sum()),native_valid_cells_in_view=int((np.isfinite(a)&inside).sum()),native_valid_cells_full_domain=int(np.isfinite(a).sum()),native_grid_degrees=.4,file_sha256=hashlib.sha256(b).hexdigest(),file_bytes=len(b))
