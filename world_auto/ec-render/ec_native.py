"""Fetch and decode only the exact ECMWF fields needed for a World height tile."""
from dataclasses import dataclass
from datetime import datetime,timedelta,timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import hashlib,json,re,subprocess

import numpy as np
from eccodes import codes_get, codes_get_values, codes_grib_new_from_file, codes_release
UTC=timezone.utc
MAX_BYTES=3_000_000

@dataclass(frozen=True)
class Field:
    key: str
    level: int
    units: str
    param_id: int
    level_type: str = "isobaricInhPa"

PRESSURE=Field('sp',0,'Pa',134,'surface')
SURFACE_FIELDS={
    '2t':Field('2t',2,'K',167,'heightAboveGround'),
    '2d':Field('2d',2,'K',168,'heightAboveGround'),
    '10u':Field('10u',10,'m s**-1',165,'heightAboveGround'),
    '10v':Field('10v',10,'m s**-1',166,'heightAboveGround'),
    'msl':Field('msl',0,'Pa',151,'meanSea'),
    'tp':Field('tp',0,'m',228,'surface'),
}
def wind_fields(level: int) -> tuple[Field,Field]:
    if level not in (200,250,300,500): raise ValueError('unsupported upper wind level')
    return Field('u',level,'m s**-1',131),Field('v',level,'m s**-1',132)


def _sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()

def fields_for(level: int) -> tuple[Field,Field,Field]:
    """Required paired height, humidity and below-ground mask inputs."""
    if level not in (500,700,850): raise ValueError('unsupported height level')
    return Field('gh',level,'gpm',156),Field('r',level,'%',157),PRESSURE

def url_base(run: datetime, lead: int) -> str:
    """Use the public ECMWF server and exact date/cycle/lead only."""
    if (run.utcoffset()!=timedelta(0) or run.minute or run.second or run.microsecond
        or run.hour not in (0,6,12,18) or type(lead) is not int or lead%6
        or not 0<=lead<=(144 if run.hour in (6,18) else 360)):
        raise ValueError('unsupported UTC cycle or lead')
    return f'https://data.ecmwf.int/forecasts/{run:%Y%m%d}/{run:%H}z/ifs/0p25/oper/{run:%Y%m%d%H}0000-{lead}h-oper-fc'

def _transfer(url: str, path: Path, size: int, part: tuple[int,int] | None = None) -> bytes:
    args=['curl','-fsS','--retry','1','--connect-timeout','12','--max-time','25',
          '--max-filesize',str(size),'-D','-','-o',str(path)]
    if part:
        args+=['--range',f'{part[0]}-{part[1]}']
    res=subprocess.run([*args,url],check=True,capture_output=True,text=True)
    if part and not re.search(rf'(?im)^content-range:\s*bytes {part[0]}-{part[1]}/\d+\s*$',res.stdout):
        raise ValueError('wrong upstream byte range')
    payload=path.read_bytes()
    if part and len(payload)!=size: raise ValueError('truncated native message')
    return payload

def record(index: bytes, field: Field, run: datetime, lead: int) -> tuple[int,int]:
    """Bind an index entry to a single model, parameter, level, run and lead."""
    match=[]
    for line in index.splitlines():
        r=json.loads(line)
        if r.get('param')!=field.key: continue
        if field.level_type=='isobaricInhPa' and (r.get('levtype'),r.get('levelist'))!=('pl',str(field.level)): continue
        if field.level_type!='isobaricInhPa' and r.get('levtype')!='sfc': continue
        if (r.get('date'),r.get('time'),r.get('step'),r.get('domain'),r.get('stream'),r.get('type'))!=(run.strftime('%Y%m%d'),run.strftime('%H00'),str(lead),'g','oper','fc'):
            raise ValueError('wrong field index identity')
        match.append((r.get('_offset'),r.get('_length')))
    if len(match)!=1: raise ValueError('missing or ambiguous native field')
    off,n=match[0]
    if (type(off) is not int or type(n) is not int or off<0 or not 16<n<=MAX_BYTES):
        raise ValueError('invalid native byte range')
    return off,n

def decode(path: Path, field: Field, run: datetime, lead: int) -> np.ndarray:
    """Decode native message and prove geometry, units and forecast identity."""
    valid=run+timedelta(hours=lead)
    wanted={'paramId':field.param_id,'units':field.units,'level':field.level,'dataDate':int(run.strftime('%Y%m%d')),
            'dataTime':run.hour*100,'step':lead,'validityDate':int(valid.strftime('%Y%m%d')),'validityTime':int(valid.strftime('%H%M')),
            'gridType':'regular_ll','Ni':1440,'Nj':721,'latitudeOfFirstGridPointInDegrees':90.0,
            'latitudeOfLastGridPointInDegrees':-90.0,'longitudeOfFirstGridPointInDegrees':180.0,
            'longitudeOfLastGridPointInDegrees':179.75,'iDirectionIncrementInDegrees':.25,
            'jDirectionIncrementInDegrees':.25,'iScansNegatively':0,'jScansPositively':0,'jPointsAreConsecutive':0,
            'alternativeRowScanning':0,'numberOfMissing':0,'typeOfLevel':field.level_type}
    if field.key=='tp': wanted.update(stepType='accum',startStep=0,endStep=lead)
    with path.open('rb') as f:
        g=codes_grib_new_from_file(f)
        if g is None: raise ValueError('no GRIB')
        try:
            wrong=[k for k,v in wanted.items() if codes_get(g,k)!=v]
            if wrong: raise ValueError(f'{field}: {wrong}')
            a=codes_get_values(g).reshape(721,1440)
        finally: codes_release(g)
    if not np.isfinite(a).all(): raise ValueError('non-finite destination')
    if field.key=='sp' and not 30000<=float(a.min())<=float(a.max())<=115000:
        raise ValueError('unphysical surface pressure')
    if field.key=='gh' and not -700<=float(a.min())<=float(a.max())<=7500:
        raise ValueError('unphysical geopotential height')
    return a

class SourceFrame:
    """One native lead, with memoized source subsets and their SHA receipts."""
    def __init__(self, run: datetime, lead: int, old: Path | None = None) -> None:
        self.run,self.lead,self.base,self.old=run,lead,url_base(run,lead),old
        self.seen: dict[Field,tuple[np.ndarray,dict]]={}
        file=self.old/f'oper-{lead}.index' if self.old and run.strftime('%Y%m%d%H')=='2026121606' else None
        if file and file.is_file():
            self.index=file.read_bytes()
        else:
            with TemporaryDirectory() as d:
                self.index=_transfer(self.base+'.index',Path(d)/'inventory',250000)
    def cached(self,field: Field, size: int) -> tuple[Path,bytes] | None:
        if self.old is None or self.run.strftime('%Y%m%d%H')!='2026121606' or field.key not in ('gh','r'):
            return None
        key='z' if field.key=='gh' else 'r'
        name=f'{key}{field.level}-{self.lead}.grib2'
        path=self.old/name
        if not path.is_file(): return None
        if key=='z':
            receipts=[json.loads(x) for x in (self.old/'samples.jsonl').read_text(encoding='utf-8').splitlines()]
        else:
            receipts=json.loads((self.old/'humidity-ends.json').read_bytes())
        r=next((r for r in receipts if r.get('file')==name and r.get('url')==self.base+'.grib2' and r.get('lead')==self.lead),None)
        b=path.read_bytes()
        if r and len(b)==size and _sha(b)==r.get('sha256'):
            return path,b
        return None
    def read(self,field: Field) -> tuple[np.ndarray,dict]:
        if field in self.seen: return self.seen[field]
        off,size=record(self.index,field,self.run,self.lead)
        reused=self.cached(field,size)
        if reused:
            p,b=reused
            a=decode(p,field,self.run,self.lead)
        else:
            with TemporaryDirectory() as d:
                p=Path(d)/'data.grib2'
                b=_transfer(self.base+'.grib2',p,size,(off,off+size-1))
                if not b.startswith(b'GRIB') or not b.endswith(b'7777'): raise ValueError('not a complete GRIB2 message')
                a=decode(p,field,self.run,self.lead)
        audit={'url':self.base+'.grib2','offset':off,'length':size,'sha256':_sha(b),'param':field.key,'level':field.level,'units':field.units}
        self.seen[field]=(a,audit)
        return a,audit
