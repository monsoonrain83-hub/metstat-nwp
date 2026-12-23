"""Read-only native-run gate for MetStat global models; never publishes forecasts."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime,timedelta,timezone
from hashlib import sha256
from pathlib import Path
from urllib.error import HTTPError,URLError
from urllib.request import Request,build_opener,HTTPRedirectHandler
import argparse,json,re,sys

UTC=timezone.utc
CATALOG='https://wtafkik.ir/online/model_catalog.php'
FR='https://meteofrance-pnt.s3.rbx.io.cloud.ovh.net/pnt'
EC='https://data.ecmwf.int/forecasts'
US='https://nomads.ncep.noaa.gov/pub/data/nccf/com/aigfs/prod'
JP='https://openmeteo.s3.amazonaws.com/data_spatial/jma_gsm/latest.json'
CY_FMT='%Y%m%d%H'
PRODUCTS={'p6':6,'p24':24,'pacc':6}
FR_WINDOWS=('000H024H','025H048H','049H072H','073H102H')
FR_PRODUCTS=('SP1','IP1')
ALL=('arpegew','aifsw','aigfsw','jmag')
MIN_AGE=timedelta(hours=2)
MAX_AGE=timedelta(hours=30)

class FixedOrigin(HTTPRedirectHandler):
    """Refuse provider redirects; a proxy landing page is not a GRIB index."""
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        return None

HTTP=build_opener(FixedOrigin())

@dataclass(frozen=True)
class Probe:
    label: str
    status: str
    detail: str
    checksum: str=''

def fetch(url: str, method: str='GET', limit: int=2_000_000) -> tuple:
    """Fetch only bounded public catalog or source metadata from configured HTTPS."""
    request=Request(url,method=method,headers={'User-Agent':'MetStat-native-readiness/1.0','Cache-Control':'no-cache','Accept-Encoding':'identity'})
    with HTTP.open(request,timeout=15) as resp:
        raw=resp.read(limit+1)
        if len(raw)>limit:
            raise ValueError('response exceeds read limit')
        return raw,dict(resp.headers.items())

def decode(raw: bytes):
    return json.loads(raw)

def stamp(t: datetime) -> str:
    return t.astimezone(UTC).strftime(CY_FMT)

def parse(s: str) -> datetime:
    if not re.fullmatch(r'20\d{8}',s):
        raise ValueError('invalid exact run')
    t=datetime.strptime(s,CY_FMT).replace(tzinfo=UTC)
    if t.hour%6:
        raise ValueError('not an operational cycle')
    return t

def iso(s: str) -> datetime:
    t=datetime.fromisoformat(s.replace('Z','+00:00'))
    if t.tzinfo is None:
        raise ValueError('source date must include time zone')
    return t.astimezone(UTC)

def end(m: str,t: datetime) -> int:
    if m=='jmag':
        return 132 if t.hour in (6,18) else 264
    return {'arpegew':102,'aifsw':360,'aigfsw':384}[m]

def host_state(cat: dict, model: str) -> dict:
    """Audit the exact required live six-hour lead identities, not the UI badge."""
    meta=cat['models'].get(model,{})
    label=meta.get('run')
    if not label:
        return {'run':None,'status':'absent','missing':{},'seen':{}}
    run=parse(label); h=end(model,run)
    seen={p:set() for p in PRODUCTS}
    for r in cat['items']:
        if r.get('m')!=model or r.get('r')!='world' or r.get('run',label)!=label or r.get('p') not in seen:
            continue
        lead=r.get('s'); p=r['p']
        if type(lead) is not int or not PRODUCTS[p]<=lead<=h or lead%6 or r.get('v')!=stamp_valid(run,lead) or r.get('x')!='webp':
            continue
        g=r.get('g')
        if not isinstance(g,dict) or not re.fullmatch(r'[0-9a-f]{64}',g.get('sha256','')):
            continue
        if type(g.get('interval_end_hours')) is not int or g.get('interval_end_hours')!=lead or g.get('interval_start_hours')!=({'p6':lead-6,'p24':lead-24,'pacc':0}[p]):
            continue
        seen[p].add(lead)
    missing={p:sorted(set(range(low,h+1,6))-seen[p]) for p,low in PRODUCTS.items()}
    return {'run':label,'status':'forecast_coverage_complete' if not any(missing.values()) and meta.get('status')=='complete' else 'forecast_coverage_incomplete',
            'horizon':h,'missing':missing,'seen':{p:len(v) for p,v in seen.items()}}

def stamp_valid(t: datetime,lead: int) -> str:
    return (t+timedelta(hours=lead)).strftime(CY_FMT)

def error(label: str, exc: Exception) -> Probe:
    if isinstance(exc,HTTPError):
        return Probe(label,'not_available' if exc.code==404 else 'unverified',f'HTTP {exc.code}')
    return Probe(label,'unverified',type(exc).__name__)

def fr_url(t: datetime,window: str,product: str='SP1') -> str:
    ts=t.strftime('%Y-%m-%dT%H:00:00Z')
    return f'{FR}/{ts}/arpege/025/{product}/arpege__025__{product}__{window}__{ts}.grib2'

def france(t: datetime) -> list:
    def check(pair):
        product,window=pair
        label=f'{product} {window}'
        try:
            _,h=fetch(fr_url(t,window,product),method='HEAD',limit=0)
            n=int(next((v for k,v in h.items() if k.lower()=='content-length'),'0'))
            if n<1000000:
                return Probe(label,'unverified','object too short')
            return Probe(label,'ready',f'{n} bytes; requires native field validation')
        except (OSError,URLError,ValueError) as e:
            return error(label,e)
    with ThreadPoolExecutor(max_workers=4) as p:
        return list(p.map(check,((q,h) for q in FR_PRODUCTS for h in FR_WINDOWS)))

def aifs_url(t: datetime,h: int) -> str:
    return f'{EC}/{t:%Y%m%d}/{t:%H}z/aifs-single/0p25/oper/{t:%Y%m%d%H}0000-{h}h-oper-fc.index'

def aifs_record(raw: bytes,t: datetime,h: int) -> bool:
    """Qualify one native AIFS Single surface forecast record, not merely a matching name."""
    rows=[decode(line) for line in raw.splitlines() if line.strip()]
    required={'domain':'g','class':'ai','type':'fc','stream':'oper',
              'levtype':'sfc','model':'aifs-single','param':'tp'}
    valid=[row for row in rows if isinstance(row,dict)
           and all(row.get(key)==value for key,value in required.items())
           and str(row.get('date'))==t.strftime('%Y%m%d')
           and str(row.get('time','')).zfill(4)==t.strftime('%H00')
           and str(row.get('step'))==str(h)
           and type(row.get('_offset')) is int and row['_offset']>=0
           and type(row.get('_length')) is int and row['_length']>16]
    return len(valid)==1

def aigfs_url(t: datetime,h: int) -> str:
    return f'{US}/aigfs.{t:%Y%m%d}/{t:%H}/model/atmos/grib2/aigfs.t{t:%H}z.sfc.f{h:03d}.grib2.idx'

def aigfs_record(raw: bytes,t: datetime,h: int) -> bool:
    target=f':d={stamp(t)}:APCP:surface:{h-6}-{h} hour acc fcst:'.encode('ascii')
    return sum(target in line for line in raw.splitlines())==1

AIGFS_INITIAL_RECORD_LIMIT = 2_000_000
AIGFS_SURFACE_OBJECT_LIMIT = 128_000_000


def _aigfs_range(url: str, start: int, length: int) -> bytes:
    """Read and verify one bounded exact NOAA range without following redirects."""
    if not 0 <= start < AIGFS_SURFACE_OBJECT_LIMIT or not 16 <= length <= AIGFS_INITIAL_RECORD_LIMIT:
        raise ValueError('AIGFS range exceeds its read budget')
    end=start+length-1
    request=Request(url,headers={'User-Agent':'MetStat-native-readiness/1.0',
                                'Accept-Encoding':'identity','Range':f'bytes={start}-{end}'})
    with HTTP.open(request,timeout=15) as r:
        match=re.fullmatch(rf'bytes {start}-{end}/([0-9]+)',r.headers.get('Content-Range',''))
        if r.status!=206 or match is None or not end<int(match[1])<=AIGFS_SURFACE_OBJECT_LIMIT:
            raise ValueError('AIGFS source did not return the exact bounded range')
        body=r.read(length+1)
    if len(body)!=length:
        raise ValueError('AIGFS range was not the declared length')
    return body


def _aigfs_initial_duplicates(raw: bytes, t: datetime, index_url: str) -> bool:
    """Recognize two adjacent, byte-identical records for the first 0–6h interval only."""
    rows=[x.split(b':') for x in raw.splitlines()]
    offsets: list[int]=[]
    duplicates: list[int]=[]
    target=[f'd={stamp(t)}'.encode('ascii'),b'APCP',b'surface',b'0-6 hour acc fcst']
    for j,row in enumerate(rows):
        if len(row)<7 or row[0]!=str(j+1).encode('ascii') or not re.fullmatch(rb'[0-9]{1,9}',row[1]):
            return False
        off=int(row[1])
        if not 0<=off<AIGFS_SURFACE_OBJECT_LIMIT or (offsets and off<=offsets[-1]):
            return False
        offsets.append(off)
        if row[2:6]==target:
            duplicates.append(j)
    if len(duplicates)!=2 or duplicates[1]!=duplicates[0]+1:
        return False
    parts=[]
    for j in duplicates:
        file_url=index_url.removesuffix('.idx')
        off=offsets[j]
        head=_aigfs_range(file_url,off,16)
        if len(head)!=16 or head[:4]!=b'GRIB' or head[7]!=2:
            return False
        length=int.from_bytes(head[8:16],'big')
        if not 20<length<=AIGFS_INITIAL_RECORD_LIMIT or (j+1<len(offsets) and off+length!=offsets[j+1]):
            return False
        raw_record=_aigfs_range(file_url,off,length)
        if len(raw_record)!=length or not raw_record.startswith(head) or raw_record[-4:]!=b'7777':
            return False
        parts.append(raw_record)
    return parts[0]==parts[1]


def indexed(m: str,t: datetime) -> list:
    url,match=(aifs_url,aifs_record) if m=='aifsw' else (aigfs_url,aigfs_record)
    def check(h):
        lab=f'tp +{h}h'
        try:
            location=url(t,h)
            raw,_=fetch(location,limit=500_000)
            if match(raw,t,h):
                return Probe(lab,'ready','exact native precipitation record',sha256(raw).hexdigest())
            if m=='aigfsw' and h==6 and _aigfs_initial_duplicates(raw,t,location):
                return Probe(lab,'ready','byte-identical initial NOAA precipitation duplicate',sha256(raw).hexdigest())
            return Probe(lab,'unverified','exact native precipitation record missing or ambiguous')
        except (OSError,URLError,ValueError) as e:
            return error(lab,e)
    terminal=check(end(m,t))
    if terminal.status!='ready':
        return [terminal]
    with ThreadPoolExecutor(max_workers=8) as p:
        return list(p.map(check,range(6,end(m,t),6)))+[terminal]

def japan_candidates(candidates: list[datetime]) -> list[tuple[datetime,list[Probe]]]:
    """A moving provider pointer must be read once, then matched exactly.

    A completed run can remain current at the provider past two nominal
    slots; walking only the two newest clock slots loses that usable run.
    An older, unrelated pointer or incomplete data may never authorize it.
    """
    if not candidates:
        return []
    label='JMA exact cycle grid metadata'
    try:
        raw,_=fetch(JP,limit=160000)
        a=decode(raw)
        if not isinstance(a,dict):
            raise ValueError('source metadata must be an object')
        t=iso(a['reference_time'])
        if t not in candidates:
            return [(candidates[0],[Probe(label,'not_available','provider run is not an eligible cycle')])]
        times=a.get('valid_times')
        if a.get('completed') is not True or not isinstance(times,list) or len(times)>512:
            return [(t,[Probe(label,'not_available','target cycle not declared complete')])]
        slots={iso(q) for q in times}
        required={t+timedelta(hours=h) for h in range(0,end('jmag',t)+1,6)}
        status='ready' if len(slots)==len(times) and required<=slots else 'not_available'
        detail=('all exact time slots; GRIB content still needs validation' if status=='ready'
                else 'one or more required time slots are absent')
        return [(t,[Probe(label,status,detail,sha256(raw).hexdigest())])]
    except (OSError,URLError,ValueError,TypeError,AttributeError,KeyError) as e:
        return [(candidates[0],[error(label,e)])]

def cycle_candidates(now: datetime,existing: str|None) -> list:
    rounded=now.replace(minute=0,second=0,microsecond=0)
    rounded-=timedelta(hours=rounded.hour%6)
    old=parse(existing) if existing else None
    return [t for i in range(6) if MIN_AGE<=now-(t:=rounded-timedelta(hours=i*6))<=MAX_AGE and (old is None or t>old)]

def findings(cat: dict, now: datetime, args: dict) -> dict:
    out={}
    for m in args['models']:
        host=host_state(cat,m); old=host['run']
        if old and parse(old)>now:
            out[m]={'public':host,'decision':'clock_or_catalog_disagreement','checks':[]}
            continue
        candidates=cycle_candidates(now,old)
        if args.get('cycle'):
            t=parse(args['cycle'])
            candidates=[t] if t in candidates else []
        checked=[]; available=None; keep_long=False
        # Indexed providers stay bounded to two candidate cycles. JMA uses
        # one read of its latest pointer and checks the actual eligible run.
        if m=='jmag':
            trials=japan_candidates(candidates)
        else:
            probe=france if m=='arpegew' else lambda t:indexed(m,t)
            trials=((t,probe(t)) for t in candidates[:2])
        for t,probes in trials:
            status='ready_for_native_validation' if probes and all(p.status=='ready' for p in probes) else ('source_unverified' if any(p.status=='unverified' for p in probes) else 'waiting_on_provider')
            checked.append({'run':stamp(t),'horizon':end(m,t),'status':status,'checks':[vars(p) for p in probes]})
            if status=='ready_for_native_validation':
                if (m=='jmag' and host['status']=='forecast_coverage_complete'
                        and host.get('horizon',0)>end(m,t)):
                    checked[-1]['promotion']='retain_longer_existing_forecast'
                    keep_long=True
                    continue
                available=stamp(t)
                break
        if available:
            dec='prepare_candidate_only'
        elif keep_long:
            dec='preserve_longer_public_forecast'
        elif not checked:
            dec='no_new_due_cycle' if host['status']=='forecast_coverage_complete' else 'review_current_coverage'
        else:
            dec='keep_live_forecast'
        out[m]={'public':host,'decision':dec,'candidate':available,'checks':checked}
    return {'checked_utc':now.isoformat(),'published':False,'mode':'read_only','models':out}

def main() -> int:
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--model',choices=ALL,action='append')
    ap.add_argument('--cycle')
    ap.add_argument('--output',type=Path,default=Path('world-readiness.json'))
    ns=ap.parse_args()
    try:
        raw,_=fetch(CATALOG,limit=35_000_000); cat=decode(raw)
        if not isinstance(cat.get('models'),dict) or not isinstance(cat.get('items'),list):
            raise ValueError('untrusted catalog shape')
        result=findings(cat,datetime.now(UTC),{'models':ns.model or ALL,'cycle':ns.cycle})
    except (OSError,ValueError,KeyError) as e:
        print('Read-only readiness unavailable:',type(e).__name__,file=sys.stderr)
        return 2
    ns.output.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    for model,f in result['models'].items():
        probes=[(x['run'],x['status']) for x in f['checks']]
        print(f"{model} live={f['public']['run']} {f['public']['status']} candidate={f.get('candidate')} checked={probes} action={f['decision']}")
    return 0

if __name__=='__main__':
    raise SystemExit(main())
