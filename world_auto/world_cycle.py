"""Fail-closed gate for automatically picking exact native World inputs."""
from datetime import datetime, timedelta, timezone
import json
import re
from pathlib import Path

UTC = timezone.utc
CYCLES = (0, 6, 12, 18)
ECMWF_HEIGHT = frozenset((p, str(n)) for p in ('gh','r') for n in (500,700,850))
GFS_HEIGHT = frozenset((p, f'{n} mb') for p in ('HGT','RH') for n in (500,700,850))

def due_cycle(now: datetime) -> datetime:
    """The current expected six-hour model cycle, never a provider fallback."""
    if now.tzinfo is None:
        raise ValueError('timezone required')
    t = now.astimezone(UTC)
    return t.replace(hour=max(h for h in CYCLES if h <= t.hour),minute=0,second=0,microsecond=0)

def readiness(model: str, run: datetime, lead: int, status: int, body: str) -> str:
    """Check exact provider identity and fields; a stale/partial response cannot start work."""
    if lead not in range(6,385,6) or model not in {'gfs','ecmwf'} or due_cycle(run)!=run:
        raise ValueError('unsupported World job')
    if status!=200:
        return 'not-yet-listed' if status==404 else 'source-unverified'
    if not body.strip():
        return 'source-unverified'
    seen=set()
    try:
        if model=='ecmwf':
            for line in body.splitlines():
                r=json.loads(line)
                expected={'domain':'g','date':run.strftime('%Y%m%d'),'time':run.strftime('%H00'),
                          'class':'od','type':'fc','stream':'oper','step':str(lead)}
                if any(r.get(k)!=v for k,v in expected.items()):
                    return 'wrong-run-or-lead'
                k=(r.get('param'),r.get('levelist'))
                if k in ECMWF_HEIGHT and r.get('levtype')=='pl':
                    if k in seen or type(r.get('_offset')) is not int or r['_offset']<0 or type(r.get('_length')) is not int or r['_length']<=16:
                        return 'source-unverified'
                    seen.add(k)
            return 'ready' if seen==ECMWF_HEIGHT else 'fields-incomplete'
        for line in body.splitlines():
            cols=line.split(':')
            if len(cols)<7 or not cols[0].isdigit() or not cols[1].isdigit():
                return 'source-unverified'
            if cols[2]!='d='+run.strftime('%Y%m%d%H'):
                return 'wrong-run-or-lead'
            k=(cols[3],cols[4])
            if k in GFS_HEIGHT:
                if not re.fullmatch(rf'{lead} hour fcst',cols[5].strip()):
                    return 'wrong-run-or-lead'
                if k in seen:
                    return 'source-unverified'
                seen.add(k)
        return 'ready' if seen==GFS_HEIGHT else 'fields-incomplete'
    except (TypeError,ValueError,AttributeError,KeyError):
        return 'source-unverified'

def action(*, current: datetime, expected: datetime, state: str, active: set[str], job_key: str) -> str:
    """No duplicate start, late cycle rollback, or all-model dispatch."""
    if expected<=current: return 'no-op-published-or-older'
    if job_key in active: return 'no-op-already-running'
    return 'stage-exact-run' if state=='ready' else 'wait-for-exact-source'

def ucar_run_listed(xml: bytes, run: datetime) -> bool:
    """Return listing only, not a guarantee that the native lead/data can be decoded."""
    from xml.etree import ElementTree as ET
    if len(xml) > 512_000 or b'<!DOCTYPE' in xml.upper():
        raise ValueError('unsafe or oversized catalogue')
    root=ET.fromstring(xml)
    folder='grib/NCEP/GFS/Global_0p25deg'
    name=f'GFS_Global_0p25deg_{run:%Y%m%d_%H}00.grib2'
    href='{http://www.w3.org/1999/xlink}href'
    matches=[e for e in root.iter() if e.tag.endswith('}catalogRef') and
             e.get('urlPath')==f'{folder}/{name}' and
             e.get(href)==f'/thredds/catalog/{folder}/{name}/catalog.xml']
    if len(matches)>1:
        raise ValueError('duplicate advertised run')
    return bool(matches)
