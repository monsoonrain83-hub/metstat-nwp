"""Read-only, exact-cycle producer gate for MetStat's three world models.

Use before staging any publication. This does not alter a host catalog,
authorize a release, or redistribute the JMA comparison archive.
"""
import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import json
import re
from urllib.request import urlopen, Request
from xml.etree import ElementTree

UTC = timezone.utc
WORLD = {
    'aigfsw': ('ncep_aigfs025', (1440, 721)),
    'arpegew': ('meteofrance_arpege_world025', (1440, 721)),
    'jmag': ('jma_gsm', (720, 361)),
}
SPANS = ('000H024H', '025H048H', '049H072H', '073H102H')
OPEN_METEO = 'https://openmeteo.s3.amazonaws.com/data_spatial/'
NOAA = 'https://nomads.ncep.noaa.gov/pub/data/nccf/com/aigfs/prod/'
ARPEGE = 'https://meteofrance-pnt.s3.rbx.io.cloud.ovh.net/'
JMA = 'https://database.rish.kyoto-u.ac.jp/arch/jmadata/data/gpv/original/'


def utc(token):
    t = datetime.fromisoformat(token.replace('Z', '+00:00'))
    if t.utcoffset() not in (None, timedelta(0)) or t.minute or t.second or t.microsecond:
        raise ValueError('expect UTC whole-hour timestamp')
    return t.replace(tzinfo=UTC)


def horizon(model, run):
    if model == 'arpegew':
        return 102
    if model == 'jmag':
        return 264 if run.hour in (0, 12) else 132
    if model == 'aigfsw':
        return 384
    raise ValueError('unknown model')


def parse_schedule(model, metadata, now, requested_cycle=None):
    if metadata.get('completed') is not True:
        raise ValueError('source cycle not complete')
    run = utc(metadata['reference_time'])
    if run.hour not in (0, 6, 12, 18) or not timedelta(0) <= now - run <= timedelta(hours=36):
        raise ValueError('cycle invalid, stale or not yet issued')
    if requested_cycle is not None and run != requested_cycle:
        raise ValueError('source cycle changed; retry with a new pinned run')
    valid = [utc(t) for t in metadata['valid_times']]
    lead_hours = sorted(int((t-run).total_seconds() // 3600) for t in valid)
    if not lead_hours or len(set(lead_hours)) != len(lead_hours) or lead_hours[0] < 0:
        raise ValueError('missing, duplicate or negative validity')
    # A longer native ARPEGE run cannot change the configured site cap.
    end = horizon(model, run)
    missing = set(range(6, end+1, 6)) - set(lead_hours)
    if missing or 'precipitation' not in metadata['variables']:
        raise ValueError(f'precipitation prerequisites incomplete: {sorted(missing)}')
    return run, end, lead_hours


def bytes_http(url, *, limit, headers=None, status=200):
    req = Request(url, headers=headers or {})
    with urlopen(req, timeout=30) as r:
        if r.status != status or r.geturl() != url:
            raise ValueError(f'unexpected response for {url}')
        blob = r.read(limit+1)
        if len(blob)>limit:
            raise ValueError(f'bounded download exceeded for {url}')
        return blob, dict(r.headers)


def fetch_metadata(model):
    return json.loads(bytes_http(OPEN_METEO+WORLD[model][0]+'/latest.json',limit=524288)[0])


def noaa_intervals(index, run, end):
    rows = index.splitlines()
    pattern = f':d={run:%Y%m%d%H}:APCP:surface:{end-6}-{end} hour acc fcst:'
    selected = [i for i, record in enumerate(rows) if pattern in record]
    if len(selected) != 1 and not (end == 6 and len(selected) == 2):
        raise ValueError('NOAA interval offset is absent or ambiguous')
    result=[]
    for i in selected:
        start=int(rows[i].split(':')[1])
        nxt=int(rows[i+1].split(':')[1]) if i+1 < len(rows) else None
        if start < 0 or (nxt is not None and not 0 < nxt-start <= 4_000_000):
            raise ValueError('NOAA record offset invalid')
        result.append((start, None if nxt is None else nxt-1))
    return result


def noaa_interval_range(index, run, end):
    ranges=noaa_intervals(index,run,end)
    if len(ranges)!=1 or ranges[0][1] is None:
        raise ValueError('single explicit NOAA GRIB range required')
    return ranges[0]


def noaa_fetch_interval(run, end):
    """Provide one source-native record, not a synthetic zero or old-cycle fill."""
    if type(end) is not int or end < 6 or end > 384 or end%6:
        raise ValueError('unsupported NOAA interval')
    url=(f'{NOAA}aigfs.{run:%Y%m%d}/{run:%H}/model/atmos/grib2/'
         f'aigfs.t{run:%H}z.sfc.f{end:03d}.grib2')
    index=bytes_http(url+'.idx',limit=524288)[0].decode('ascii')

    def request_range(start, last):
        size=last-start+1
        data,headers=bytes_http(url,limit=size,headers={'Range':f'bytes={start}-{last}'},status=206)
        content_range=next((v for k,v in headers.items() if k.lower()=='content-range'),'')
        if len(data)!=size or not re.fullmatch(rf'bytes {start}-{last}/\d+',content_range):
            raise ValueError('NOAA returned a nonmatching range')
        return data

    records=[]
    for start,last in noaa_intervals(index,run,end):
        if last is None:
            prefix=request_range(start,start+15)
            size=int.from_bytes(prefix[8:16],'big')
            if prefix[:4]!=b'GRIB' or not 20 <= size <= 4_000_000:
                raise ValueError('NOAA terminal GRIB header invalid')
            last=start+size-1
        data=request_range(start,last)
        if (data[:4]!=b'GRIB' or data[-4:]!=b'7777'
                or int.from_bytes(data[8:16],'big')!=len(data)):
            raise ValueError('NOAA GRIB payload invalid')
        records.append(data)
    if any(record != records[0] for record in records[1:]):
        raise ValueError('duplicate NOAA +6 precipitation records disagree')
    return records[0],url+'.idx'


def producer_inventory(model, run, end):
    if model == 'aigfsw':
        first,first_url=noaa_fetch_interval(run,6)
        last,last_url=noaa_fetch_interval(run,end)
        return dict(producer='NOAA/NCEP', inventory=last_url,
                    sampled_native_interval=[end-6,end],sha256=hashlib.sha256(last).hexdigest(),
                    first_interval_inventory=first_url,first_interval=[0,6],
                    first_interval_sha256=hashlib.sha256(first).hexdigest())
    if model == 'arpegew':
        stamp=run.strftime('%Y-%m-%dT%H:%M:%SZ')
        prefix=f'pnt/{stamp}/arpege/025/SP1/'
        url=f'{ARPEGE}?list-type=2&prefix={prefix}'
        tree=ElementTree.fromstring(bytes_http(url,limit=2_000_000)[0])
        paths={x.text for x in tree.findall('.//{*}Key')}
        packages=[prefix+f'arpege__025__SP1__{span}__{stamp}.grib2' for span in SPANS]
        # Longer 12Z runs may advertise an 073H096H + 097H114H split.
        if run.hour==12 and not set(packages)<=paths:
            packages=packages[:-1]+[prefix+f'arpege__025__SP1__{span}__{stamp}.grib2'
                                    for span in ('073H096H','097H114H')]
        if not set(packages)<=paths:
            raise ValueError('missing exact-cycle ARPEGE surface package through configured horizon')
        return dict(producer='Météo-France',inventory=url,surface_packages=packages)
    listing=f'{JMA}{run:%Y/%m/%d}/'
    body=bytes_http(listing,limit=12_000_000)[0].decode('utf-8','replace')
    regex=rf'Z__C_RJTD_{run:%Y%m%d%H}0000_GSM_GPV_Rgl_FD(\d{{2}})(\d{{2}})_grib2\.bin'
    found=sorted({24*int(day)+int(hour) for day,hour in re.findall(regex,body)})
    if not set(range(0,end+1,6))<=set(found):
        raise ValueError('exact-cycle JMA independent reference missing valid times')
    return dict(producer='JMA via Kyoto RISH, comparison only',inventory=listing,
                reference_leads=[i for i in found if i<=end],redistribution_allowed=False)


def audit(model, now, requested_cycle=None):
    before=fetch_metadata(model)
    run,end,leads=parse_schedule(model,before,now,requested_cycle)
    receipt=producer_inventory(model,run,end)
    if fetch_metadata(model) != before:
        raise ValueError('Open-Meteo source metadata changed during audit')
    return dict(model=model,cycle=run.isoformat(),configured_end=end,
                source_end=max(leads),grid=WORLD[model][1],evidence=receipt,
                metadata_sha256=hashlib.sha256(json.dumps(before,sort_keys=True).encode()).hexdigest(),
                published=False,release_authorized=False)


if __name__ == '__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--model',choices=WORLD,required=True)
    p.add_argument('--cycle',type=utc,help='optional exact ISO UTC initial time')
    a=p.parse_args()
    print(json.dumps(audit(a.model,datetime.now(UTC),a.cycle),indent=2))
