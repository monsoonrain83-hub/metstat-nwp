"""Fetch real NOAA AIGFS six-hour precipitation into a private staging folder."""
import argparse
import concurrent.futures
import hashlib
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.request import HTTPRedirectHandler, Request, build_opener

ROOT = 'https://nomads.ncep.noaa.gov/pub/data/nccf/com/aigfs/prod'
LEADS = tuple(range(6, 385, 6))
MAX_RECORD = 2_000_000

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

OPENER = build_opener(NoRedirect())

def exact_run(run):
    if not re.fullmatch(r'20[0-9]{8}', run):
        raise ValueError('invalid cycle')
    stamp = datetime.strptime(run, '%Y%m%d%H').replace(tzinfo=timezone.utc)
    if stamp.hour not in {0, 6, 12, 18}:
        raise ValueError('invalid cycle hour')
    return stamp

def fetch(url, maximum, span=None):
    headers = {'User-Agent': 'MetStat forecast verification', 'Accept-Encoding': 'identity'}
    if span is not None:
        headers['Range'] = f'bytes={span[0]}-{span[1]}'
    with OPENER.open(Request(url, headers=headers), timeout=18) as response:
        raw = response.read(maximum + 1)
        if len(raw) > maximum:
            raise ValueError('response exceeded configured size')
        if span is None:
            if response.status != 200:
                raise ValueError('unexpected index response')
        elif (response.status != 206 or len(raw) != span[1]-span[0]+1
              or not re.fullmatch(rf'bytes {span[0]}-{span[1]}/[0-9]+',
                                  response.headers.get('Content-Range',''))):
            raise ValueError('provider did not return exact requested range')
        return raw

def parse_index(index, run, lead):
    offsets, wanted = [], []
    for row in index.decode('ascii').splitlines():
        row = row.split(':')
        if len(row) < 6 or not row[0].isdigit() or not row[1].isdigit():
            raise ValueError('bad index row')
        off = int(row[1])
        if offsets and off <= offsets[-1]:
            raise ValueError('unordered offsets')
        offsets.append(off)
        if row[2:6] == [f'd={run}', 'APCP', 'surface', f'{lead-6}-{lead} hour acc fcst']:
            wanted.append(len(offsets) - 1)
    if len(wanted) != 1 and not (lead == 6 and len(wanted) == 2 and wanted[1] == wanted[0]+1):
        raise ValueError(f'expected unique exact NOAA APCP interval +{lead}')
    return [(offsets[i], offsets[i+1] if i+1 < len(offsets) else None) for i in wanted]

def download(run, lead, reader=fetch):
    exact_run(run)
    if lead not in LEADS:
        raise ValueError('lead not in expected six-hour series')
    stem = f'{ROOT}/aigfs.{run[:8]}/{run[-2:]}/model/atmos/grib2/aigfs.t{run[-2:]}z.sfc.f{lead:03}.grib2'
    index = reader(stem + '.idx', 500_000)
    chosen = []
    for start, following in parse_index(index, run, lead):
        pre = reader(stem, 16, (start, start + 15))
        if len(pre) != 16 or pre[:4] != b'GRIB' or pre[7] != 2:
            raise ValueError('not a GRIB2 record')
        size = int.from_bytes(pre[8:16], 'big')
        if not 20 < size <= MAX_RECORD or (following is not None and start + size != following):
            raise ValueError('GRIB size disagrees with source/index')
        frame = reader(stem, size, (start, start+size-1))
        if len(frame) != size or frame[:16] != pre or frame[-4:] != b'7777':
            raise ValueError('GRIB framing failed')
        chosen.append(frame)
    if len(chosen) == 2 and chosen[0] != chosen[1]:
        raise ValueError('conflicting duplicated initial accumulation')
    return chosen[0], {'lead':lead, 'interval_start':lead-6, 'interval_end':lead,
                       'source_url':stem, 'grib_sha256':hashlib.sha256(chosen[0]).hexdigest(),
                       'bytes':len(chosen[0])}

def validate_native(frame, run, lead):
    import eccodes as ec
    import numpy as np
    handle = ec.codes_new_from_message(frame)
    if handle is None:
        raise ValueError('GRIB decoder returned no record')
    try:
        keys = ('shortName','units','typeOfLevel','startStep','endStep','dataDate','dataTime',
                'Ni','Nj','numberOfMissing','discipline','parameterCategory','parameterNumber')
        required = ('tp','kg m**-2','surface',lead-6,lead,int(run[:8]),int(run[-2:])*100,
                    1440,721,0,0,1,8)
        if tuple(ec.codes_get(handle,key) for key in keys) != required:
            raise ValueError('native field metadata did not match the NOAA cycle and interval')
        values = ec.codes_get_values(handle)
        lon = ((ec.codes_get_array(handle,'longitudes')+180)%360)*4
        lat = (ec.codes_get_array(handle,'latitudes')+90)*4
        x,y = np.rint(lon).astype(int),np.rint(lat).astype(int)
        if (values.size != 1440*721 or not np.isfinite(values).all() or float(values.min()) < 0
            or np.max(abs(lon-x))>1e-6 or np.max(abs(lat-y))>1e-6
            or x.min()!=0 or x.max()!=1439 or y.min()!=0 or y.max()!=720
            or np.bincount(y*1440+x,minlength=1440*721).min()!=1):
            raise ValueError('native grid or precipitation values invalid')
        return {'shape':[721,1440], 'min_mm':float(values.min()), 'max_mm':float(values.max())}
    finally:
        ec.codes_release(handle)

def stage(run, folder, download_record=download, now=None, *, validate_record=validate_native):
    stamp = exact_run(run)
    now = now or datetime.now(timezone.utc)
    if not timedelta(0) <= now-stamp <= timedelta(hours=36):
        raise ValueError('only a due, recent cycle may be staged')
    folder.mkdir(parents=True, exist_ok=False)
    records = []
    def save(lead):
        frame, record = download_record(run,lead)
        native = validate_record(frame,run,lead)
        (folder / f'tp_{lead:03}.grib2').write_bytes(frame)
        return dict(record,native_qc=native)
    with concurrent.futures.ThreadPoolExecutor(max_workers=5) as pool:
        records = list(pool.map(save,LEADS))
    receipt = dict(model='aigfsw', run=run, source='NOAA NOMADS AIGFS', horizon=384,
                   all_required_ranges=True, publication_authorized=False,
                   native_grid_and_field_validated=True, records=records)
    tmp = folder / '.evidence.tmp'
    tmp.write_text(json.dumps(receipt,indent=2)+'\n')
    tmp.replace(folder / 'evidence.json')
    return receipt

if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('run')
    p.add_argument('folder',type=Path)
    args = p.parse_args()
    out = stage(args.run,args.folder)
    print(f"{out['run']}: {len(out['records'])} native GRIB ranges staged, not published",flush=True)
