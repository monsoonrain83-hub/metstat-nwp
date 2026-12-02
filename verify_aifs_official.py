"""Read-only live catalog and official ECMWF cross-source comparison.
No changes to production state; no approval generation.
"""
import argparse
import hashlib
import io
import json
import os
from datetime import datetime
from pathlib import Path
from zipfile import ZipFile
import numpy as np

HOST='https://wtafkik.ir/online'
LEADS=(6,12,18,24)

def check_host():
    import requests
    result={}
    with requests.Session() as s:
        s.trust_env=False
        try:
            with s.get(HOST+'/data/manifest.json',stream=True,timeout=(10,40),allow_redirects=False) as r:
                result['catalog_http']=r.status_code
                if r.status_code==200:
                    b=bytearray()
                    for chunk in r.iter_content(65536):
                        b.extend(chunk)
                        if len(b)>64*1048576: raise ValueError('catalog too large')
                    d=json.loads(b)
                    models=d.get('models',{})
                    ids=('gfs','gfs25','icon','gem','ukmo','ecmwf','ecmwf9','aifs','aifsw','aigfsw','arpegew','jmag')
                    counts={k:0 for k in ids}
                    for item in d.get('items',[]):
                        if item.get('r')=='world' and item.get('m') in counts: counts[item['m']]+=1
                    result['catalog_updated']=d.get('updated')
                    result['models']={k:{'run':v.get('run'),'status':v.get('status'),'done':v.get('done'),'world_items':counts[k]} for k,v in models.items() if k in counts and isinstance(v,dict)}
        except Exception as e:
            result['catalog_error']=type(e).__name__
        key=os.environ.get('MX_KEY')
        if key:
            try:
                r=s.post(HOST+'/nwp_world_release.php',params={'a':'ping'},headers={'X-Upload-Key':key},timeout=(10,30),allow_redirects=False)
                result['release_http']=r.status_code
                if r.status_code==200:
                    p=r.json()
                    result['release_ready']=p.get('ok') is True and p.get('legacy_baseline_verified') is True and p.get('release_requires_approval') is True and 'worldrelease-v2' in p.get('caps',[])
            except Exception as e:result['release_error']=type(e).__name__
        else:result['release_probe']='no configured credential'
    return result

def decode_grib(path,run):
    import eccodes as ec
    result={}
    with path.open('rb') as f:
        while (g:=ec.codes_grib_new_from_file(f)) is not None:
            try:
                get=lambda k:ec.codes_get(g,k)
                assert get('shortName')=='tp'
                assert int(get('dataDate'))==int(run.strftime('%Y%m%d')) and int(get('dataTime'))==run.hour*100
                end=int(get('endStep')); start=int(get('startStep'))
                assert end in LEADS and end not in result and start in (0,end-6)
                assert get('stepType')=='accum'
                assert (int(get('Ni')),int(get('Nj')))==(1440,721)
                units=get('units')
                factor={'m':1000.,'kg m**-2':1.,'kg m-2':1.,'mm':1.}.get(units)
                if factor is None:raise ValueError('unknown GRIB units')
                lat=ec.codes_get_array(g,'latitudes');lon=ec.codes_get_array(g,'longitudes')
                y=np.rint((lat+90)*4).astype(np.int64)
                x=np.rint(((lon+180)%360)*4).astype(np.int64)%1440
                assert np.allclose(lat,-90+y*.25,rtol=0,atol=1e-5)
                assert np.allclose((lon+180)%360,x*.25,rtol=0,atol=1e-5)
                assert np.all((y>=0)&(y<721))
                idx=y*1440+x
                assert idx.size==1440*721 and np.unique(idx).size==idx.size
                values=ec.codes_get_values(g)*factor
                assert np.isfinite(values).all() and not int(get('numberOfMissing'))
                arr=np.empty(idx.size,dtype=np.float64);arr[idx]=values
                result[end]=(start,arr.reshape(721,1440),units)
            finally:ec.codes_release(g)
    assert set(result)==set(LEADS)
    return result

def compare(root,out):
    from ecmwf.opendata import Client
    meta=json.loads((root/'cycle/cycle-audit.json').read_text())
    run=datetime.fromisoformat(meta['init_utc'])
    assert meta['model']=='aifs' and meta['leads']==list(LEADS)
    path=out/'official-tp.grib2'
    Client(source='ecmwf',model='aifs-single',resol='0p25').retrieve(
        date=int(run.strftime('%Y%m%d')),time=run.hour,stream='oper',type='fc',param='tp',step=list(LEADS),target=str(path))
    fields=decode_grib(path,run)
    total=np.zeros((721,1440),np.float64)
    report=[]
    for h in LEADS:
        start,raw,units=fields[h]
        interval=raw-total if start==0 else raw
        total=raw.copy() if start==0 else total+raw
        with ZipFile(root/'cycle'/f'f{h:03}.zip') as z:
            for p,official in [('p6',interval),('pacc',total)]:
                with np.load(io.BytesIO(z.read('stage/'+p+'.npz')),allow_pickle=False) as a:
                    other=a['native_mm'].astype(np.float64)
                assert other.shape==official.shape
                good=np.isfinite(other)&np.isfinite(official)
                assert good.mean()>=.98
                d=(other-official)[good]
                report.append({'lead':h,'product':p,'official_start_step':start,'official_units':units,'coverage':float(good.mean()),'bias_mm':float(d.mean()),'mae_mm':float(np.abs(d).mean()),'p99_abs_mm':float(np.quantile(np.abs(d),.99)),'max_abs_mm':float(np.abs(d).max()),'official_negative_cells':int((official<0).sum())})
    return {'run':run.isoformat(),'source':'ECMWF Open Data AIFS Single','grib_sha256':hashlib.sha256(path.read_bytes()).hexdigest(),'license':'CC BY 4.0 + ECMWF Terms of Use','comparison':report,'publication_ready':False}

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--retained',type=Path,required=True);p.add_argument('--out',type=Path,required=True)
    a=p.parse_args();a.out.mkdir(parents=True,exist_ok=True)
    host=check_host()
    (a.out/'live.json').write_text(json.dumps(host,indent=2))
    print(json.dumps(host,indent=2))
    result=compare(a.retained,a.out)
    (a.out/'official-comparison.json').write_text(json.dumps(result,indent=2,allow_nan=False))
    print(json.dumps(result,indent=2,allow_nan=False))
