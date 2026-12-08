"""Download verified range records from an exact public AIFS single cycle."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from urllib.request import Request,urlopen
import argparse,json,re,time

def read(url,headers=None,limit=1_200_000):
    err=None
    for attempt in range(3):
        try:
            with urlopen(Request(url,headers={'User-Agent':'MetStat weather QA',**(headers or {})}),timeout=17) as q:
                data=q.read(limit+1)
                if len(data)>limit:raise ValueError('response exceeds limit')
                return data,q.status,q.headers
        except (OSError,ValueError) as e:
            err=e
            if attempt<2:time.sleep(attempt+1)
    raise err

def collect(cycle,lead,out,fields=None):
    base=f'https://data.ecmwf.int/forecasts/{cycle[:8]}/{cycle[8:]}z/aifs-single/0p25/oper/{cycle}0000-{lead}h-oper-fc'
    expect={'tp'} if lead else set()
    expect|={'2t'} if lead%24==0 or lead<=24 else set()
    expected=list((k,'sfc') for k in sorted(expect)) if fields is None else list(fields)
    raw,_,_=read(base+'.index')
    idx=[json.loads(row) for row in raw.splitlines()]
    for param,kind in expected:
        matches=[i for i in idx if i.get('param')==param and i.get('levtype')==kind and i.get('date')==cycle[:8]
            and (kind!='pl' or str(i.get('levelist'))=='500') and i.get('time')==cycle[8:]+'00' and i.get('step')==str(lead) and i.get('model')=='aifs-single']
        if len(matches)!=1:raise ValueError((param,lead,'invalid source record count',len(matches)))
        off,n=matches[0]['_offset'],matches[0]['_length'];end=off+n-1
        if type(off) is not int or type(n) is not int or not (off>=0 and 20<n<=1_200_000):raise ValueError('invalid range')
        dest=out/f'{param}_{lead:03}.grib2'
        b,status,headers=read(base+'.grib2',{'Range':f'bytes={off}-{end}'},n)
        if status!=206 or not re.fullmatch(rf'bytes {off}-{end}/\d+',headers.get('Content-Range','')) or len(b)!=n or b[:4]!=b'GRIB' or b[-4:]!=b'7777' or int.from_bytes(b[8:16],'big')!=n:
            raise ValueError((param,lead,'invalid GRIB range response'))
        tmp=dest.with_suffix('.part');tmp.write_bytes(b);tmp.replace(dest)
    print(cycle,lead,len(expected),flush=True)

if __name__=='__main__':
    a=argparse.ArgumentParser();a.add_argument('cycle');a.add_argument('output',type=Path)
    x=a.parse_args();ts=datetime.strptime(x.cycle,'%Y%m%d%H')
    if ts.hour not in (0,6,12,18) or len(x.cycle)!=10:raise ValueError('invalid cycle')
    x.output.mkdir(exist_ok=True,parents=True);errors=[]
    with ThreadPoolExecutor(max_workers=7) as pool:
        fs=[(h,pool.submit(collect,x.cycle,h,x.output)) for h in range(0,361,6)]
        for h,f in fs:
            try:f.result()
            except (OSError,ValueError,KeyError) as e:errors.append((h,repr(e)))
    print('errors',errors,flush=True)
    raise SystemExit(bool(errors))
