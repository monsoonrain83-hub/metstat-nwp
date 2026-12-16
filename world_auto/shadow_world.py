"""Read-only exact-cycle shadow of the World publisher (no writes to the site)."""
from datetime import datetime, timezone
import argparse
import json
from xml.etree import ElementTree as ET
from urllib.error import HTTPError,URLError
from urllib.request import urlopen
from world_cycle import due_cycle,readiness,ucar_run_listed

LIMIT=512_000
UCAR='https://thredds.ucar.edu/thredds/catalog/grib/NCEP/GFS/Global_0p25deg/catalog.xml'

def fetch(url: str) -> tuple[int,bytes]:
    """Bounded read; failed transport never counts as an unpublished source."""
    try:
        with urlopen(url,timeout=15) as r:
            if r.geturl()!=url:
                return 0,b''
            data=r.read(LIMIT+1)
            if len(data)>LIMIT:
                return 0,b''
            return r.status,data
    except HTTPError as e:
        return int(e.code),b''
    except (URLError,TimeoutError,OSError):
        return 0,b''

def probe(now: datetime) -> dict:
    """Gather exact initial forecasts without reading AWS or choosing an older run."""
    t=due_cycle(now)
    day,cyc=t.strftime('%Y%m%d'),t.strftime('%H')
    urls={
        'ecmwf':f'https://data.ecmwf.int/forecasts/{day}/{cyc}z/ifs/0p25/oper/{day}{cyc}0000-6h-oper-fc.index',
        'gfs':f'https://nomads.ncep.noaa.gov/pub/data/nccf/com/gfs/prod/gfs.{day}/{cyc}/atmos/gfs.t{cyc}z.pgrb2.0p25.f006.idx',
    }
    out={}
    for m,url in urls.items():
        code,b=fetch(url)
        out[m]={'run':t.isoformat(),'lead':6,'status':code,'state':readiness(m,t,6,code,b.decode('utf8',errors='replace'))}
    code,b=fetch(UCAR)
    if code==200:
        try: out['gfs']['ucar_run_listed']=ucar_run_listed(b,t)
        except (ValueError,ET.ParseError): out['gfs']['ucar_run_listed']=None
    else:
        out['gfs']['ucar_run_listed']=None
    return out

def main() -> None:
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--at',type=datetime.fromisoformat)
    args=parser.parse_args()
    print(json.dumps(probe(args.at or datetime.now(timezone.utc)),indent=2))

if __name__=='__main__': main()
