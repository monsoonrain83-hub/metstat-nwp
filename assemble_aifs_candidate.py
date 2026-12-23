"""Build disposable AIFS candidate; writes no live files or catalog."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timezone,timedelta
from pathlib import Path
import collections, hashlib, json, os, re, sys, zipfile
import eccodes as ec
import numpy as np
from omfiles import OmFileReader
import requests

from aifs_native_rain import get_endpoint, interval
if not __debug__: raise RuntimeError("Run staging without disabling verification")
root=Path(os.environ['METSTAT_MODEL_SCOPE'])
sys.path.insert(0,str(root/'arpege_stage'))
from world_iran_adapter import correct_iran,polygon_mask
from world_core_products import Identity,height_dam,t2m_c
from stage_render_only import save_webp,scale_rgba

run=datetime.strptime(sys.argv[1],'%Y%m%d%H').replace(tzinfo=timezone.utc)
dest=Path(sys.argv[2])
dest.mkdir(parents=True,exist_ok=False)
image_dir=dest/'maps';image_dir.mkdir()
assets=root/'arpege_stage/assets'
b=assets/'iran_boundary_site.json'
dem=assets/'dem_iran.npz'
orog_path=root/'full_horizon/night_12z/next18/ecmwf_aifs025_single.orog'
sha=lambda b:hashlib.sha256(b).hexdigest()
ah=lambda a:sha(np.ascontiguousarray(a,dtype='<f4').tobytes())
hashes={'boundary_sha256':sha(b.read_bytes()),'dem_sha256':sha(dem.read_bytes())}
if hashes!={'boundary_sha256':'f5baf7608cfd306ab1ccbcf982ab0664f7a3b854b441d4d78c5d9ebe630b2264','dem_sha256':'8ba8bd4e254db887992b1885ca343c3dfc419dd2476365b01460efa0fcc5b94d'}:
    raise ValueError('terrain/boundary fingerprint mismatch')
f=OmFileReader(str(orog_path)); oro=(f if f.is_array else f.get_child_by_index(0))[:]
hashes['orography_sha256']=sha(b'{"dtype":"<f4","shape":[721,1440]}\n'+np.ascontiguousarray(oro,dtype='<f4').tobytes())
if hashes['orography_sha256']!='edb705c0cc7a13ec0ce9103dd45d0f9586a8e2107337a3c7dd164aa67d129f0e':raise ValueError('orography fingerprint mismatch')
poly=json.loads(b.read_bytes())['polygons']
id=Identity('aifsw','ecmwf_aifs025_single',run,(1440,721,-180,-90,.25,.25))
x=-180+np.arange(1440)*.25;y=-90+np.arange(721)*.25
ix=np.flatnonzero((x>=43)&(x<=64));iy=np.flatnonzero((y>=24)&(y<=41))
mask=np.zeros(id.shape,bool);mask[np.ix_(iy,ix)]=polygon_mask(*np.meshgrid(x[ix],y[iy]),poly)
assert mask.sum()==2490
ones=np.ones(id.shape,np.float32)
factor,_,q=correct_iran(id,'precipitation',ones,oro,poly)
assert q['complete_iran_correction'] and q['unsupported_iran_cells']==0 and np.array_equal(factor[~mask],ones[~mask])
zscale=json.loads((root/'aifs_height_release/schema.json').read_bytes())['scale']
zcolors=np.asarray([list(bytes.fromhex(c[1:]))+[255] for c in zscale['c']],np.uint8)
frames=[]
def put(p,h,s,native,sh,units,palette,corrected=None,**proof):
    native=native.astype(np.float32)
    a=native if corrected is None else corrected
    assert a.shape==native.shape==id.shape and np.isfinite(a).all() and np.array_equal(a[~mask],native[~mask])
    v=(run+timedelta(hours=h)).strftime('%Y%m%d%H')
    n=f'{p}_{v}.webp'
    rgba=np.flipud(zcolors[np.digitize(a,zscale['e'][1:-1])]) if p=='z500h' else scale_rgba(a,palette)
    digest=save_webp(rgba,image_dir/n)
    frames.append(dict(product=p,lead=h,valid=v,start=s,source_sha256=sh,source_array_sha256=ah(native),
                      sha256=digest,file=n,units=units,palette=palette,
                      bytes=(image_dir/n).stat().st_size,**proof))

def native_field(h,key):
    url=(f'https://data.ecmwf.int/forecasts/{run:%Y%m%d}/{run:%H}z/aifs-single/0p25/oper/'
         f'{run:%Y%m%d%H}0000-{h}h-oper-fc')
    for i in range(3):
        try:
            r=requests.get(url+'.index',timeout=(7,24));r.raise_for_status()
            rows=[z for z in map(json.loads,r.text.splitlines()) if z.get('param')==key and
                  (z.get('levtype')=='pl' and z.get('levelist')=='500' if key=='z' else z.get('levtype')=='sfc')]
            row,=rows
            assert (row['date'],row['time'],int(row['step']),row['model'])==(run.strftime('%Y%m%d'),run.strftime('%H00'),h,'aifs-single')
            la=row['_offset']; le=row['_length']; hi=la+le-1
            assert type(la) is int and type(le) is int and la>=0 and 16<=le<=8_000_000
            with requests.get(url+'.grib2',headers={'Range':f'bytes={la}-{hi}'},stream=True,timeout=(8,24)) as r:
                r.raise_for_status()
                assert r.status_code==206 and re.fullmatch(rf'bytes {la}-{hi}/[0-9]+',r.headers['Content-Range'])
                raw=r.raw.read(le+1)
            assert len(raw)==le and raw[:4]==b'GRIB' and raw[-4:]==b'7777' and int.from_bytes(raw[8:16],'big')==le
            break
        except (requests.Timeout,requests.ConnectionError):
            if i==2:raise
    g=ec.codes_new_from_message(raw)
    try:
        unit,typ,lev,step,start={'z':('m**2 s**-2','isobaricInhPa',500,'instant',h),
             'sf':('kg m**-2','surface',0,'accum',0),'2t':('K','heightAboveGround',2,'instant',h)}[key]
        get=lambda k:ec.codes_get(g,k)
        tags='shortName units typeOfLevel level stepType startStep endStep dataDate dataTime Ni Nj numberOfMissing'
        assert [get(k) for k in tags.split()]==[key,unit,typ,lev,step,start,h,int(run.strftime('%Y%m%d')),run.hour*100,1440,721,0]
        lat,lon=(ec.codes_get_array(g,k) for k in ('latitudes','longitudes'))
        yy=np.rint((lat+90)*4).astype(np.int64)
        xx=np.rint(((lon+180)%360)*4).astype(np.int64)%1440
        idx=yy*1440+xx
        assert np.all((0<=yy)&(yy<721)) and np.unique(idx).size==idx.size==721*1440 and np.allclose(lat,yy*.25-90,rtol=0,atol=1e-6) and np.allclose(((lon+180)%360-xx*.25+180)%360-180,0,rtol=0,atol=1e-6)
        a=np.empty(idx.size);a[idx]=ec.codes_get_values(g)
        assert np.isfinite(a).all()
        err=float(get('packingError')) if key=='sf' else 0
        assert np.isfinite(err) and err>=0
        return a.reshape(id.shape),err,sha(raw)
    finally:ec.codes_release(g)

rain={0:(np.zeros(id.shape),0.,None)}
def produce_rain(h, current):
    rain[h]=current
    for p,s in [('p6',h-6),('pacc',0)]+([('p24',h-24)] if h>=24 else []):
        a,b=rain[s],rain[h]; native,proof=interval(a[0],b[0],a[1],b[1])
        native=native.astype(np.float32); adj=native*factor
        assert np.all(adj[native==0]==0)
        put(p,h,s,native,[a[2],b[2]],'mm','pr_h24',corrected=adj,packing=proof)
    if h>24:rain.pop(h-24,None)

# Limit live decoded grids to current 24h plus one in-flight batch.
with ThreadPoolExecutor(6) as pool:
    leads=list(range(6,361,6))
    for k in range(0,len(leads),6):
        group=leads[k:k+6]
        for h,got in zip(group,pool.map(lambda h:get_endpoint(run,h),group)):
            produce_rain(h,got)
        print('rain through +',group[-1],len(frames),flush=True)
    spec=[(key,h) for h in (0,6,12,18,24,360) for key in ('z','sf','2t')]
    for (k,h),(a,e,sh) in zip(spec,pool.map(lambda t:native_field(t[1],t[0]),spec)):
        if k=='z':
            z=height_dam(id,a,'m2 s-2')
            put('z500h',h,h,z,[sh],'dam','z500h')
        elif k=='2t':
            n=t2m_c(id,a,'K'); w,_,q=correct_iran(id,'temperature_2m',n,oro,poly)
            assert q['complete_iran_correction'] and q['unsupported_iran_cells']==0
            put('t2m',h,h,n,[sh],'°C','temp',corrected=w)
        elif h>0:
            assert a.min()>=0
            put('snowacc',h,0,a,[sh],'mm water equivalent','pr_acc')
            if h==24:put('snow24',h,0,a,[sh],'mm water equivalent','pr_h24')
idx=collections.Counter(x['product'] for x in frames)
assert idx=={'p6':60,'pacc':60,'p24':57,'z500h':6,'t2m':6,'snowacc':5,'snow24':1}
assert len({x['file'] for x in frames})==len(frames)
proof={'published':False,'run':run.strftime('%Y%m%d%H'),'forecast_lead':360,
       'counts':idx,'source':'ECMWF Open Data AIFS Single exact GRIB','terrain_only_in_iran':['precipitation','2m temperature'],
       'withheld':{'z500an':'same calendar day/hour verified ERA5 normal not available locally'},'pin':hashes,'frames':frames}
(dest/'evidence.json').write_text(json.dumps(proof,indent=2,allow_nan=False))
with zipfile.ZipFile(dest/'stage.zip','w',zipfile.ZIP_STORED) as z:
    for row in frames:z.write(image_dir/row['file'],f"maps/{row['file']}")
    z.write(dest/'evidence.json','evidence.json')
with zipfile.ZipFile(dest/'stage.zip') as z:
    assert z.testzip() is None and all(sha(z.read('maps/'+r['file']))==r['sha256'] for r in frames)
print(json.dumps(idx),len(frames),(dest/'stage.zip').stat().st_size,flush=True)
