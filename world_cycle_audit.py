"""Offline, fail-closed audit of one model's exact-cycle staging archives.
No extraction, credentials, network, uploader, or promotion to production.
"""
import argparse
import hashlib
import json
import re
from datetime import datetime, timedelta
from pathlib import Path
from zipfile import ZipFile

HEX = re.compile(r'[0-9a-f]{64}\Z')
PRODUCTS = {'p1':1,'p3':3,'p6':6,'p24':24,'p48':48,'p120':120,'pacc':0}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def stamp(value):
    t = datetime.fromisoformat(value)
    require(t.utcoffset() == timedelta(0) and not t.minute and not t.second and not t.microsecond, 'invalid UTC hour')
    return t


def audit(paths):
    common = None
    seen = set()
    intervals = {}
    frames = []
    require(1 <= len(paths) <= 48, 'archive count outside audit budget')
    for path in paths:
        with ZipFile(path) as z:
            names = z.namelist()
            require(len(names) == len(set(names)) and len(names) <= 64, 'duplicate or excessive archive entries')
            def read(name, limit=64*1024*1024):
                info = z.getinfo(name)
                require(not info.is_dir() and info.file_size <= limit, 'archive entry outside size budget')
                return z.read(info)
            sb = read('stage/manifest.json', 4*1024*1024)
            s = json.loads(sb)
            r = json.loads(read('rendered/manifest.json', 4*1024*1024))
            # This cycle assembler is currently enabled only for AIFS 0.25°.
            require(s['model']=='aifs' and s['domain']=='ecmwf_aifs025_single'
                    and s['grid']==[1440,721,-180,-90,.25,.25], 'unexpected AIFS model or grid')
            require(r['projection']=='EPSG:4326'
                    and r['image_order']=='north_to_south,west_to_east'
                    and r['native_cell_bounds']==[-180.125,-90.125,179.875,90.125],
                    'unexpected raster geometry')
            e = s['source_evidence']
            require(s['publication_ready'] is False and r['publication_ready'] is False and e['boundary_approved'] is False, 'not an unapproved staging artifact')
            require(e['schema'] == 1 and e['boundary_sha256'] == s['boundary_sha256'] and e['orography_error'] is None, 'inconsistent source evidence')
            hashes = tuple(e[k] for k in ('boundary_sha256','dem_sha256','orography_sha256','orography_usable_sha256','correction_version_sha256')) + (s['source_metadata_sha256'],)
            require(all(isinstance(h,str) and HEX.fullmatch(h) for h in hashes), 'missing evidence hash')
            identity = (s['model'],s['domain'],stamp(s['init_utc']),tuple(s['grid']),hashes)
            if common is None:
                common = identity
            require(common == identity, 'mixed cycle, grid or evidence version')
            lead = s['lead_hours']
            require(type(lead) is int and 0 < lead <= 384 and lead not in seen, 'duplicate or invalid lead')
            seen.add(lead)
            require(r['source_manifest_sha256'] == digest(sb) and r['model'] == s['model'] and r['init_utc'] == s['init_utc'] and r['lead_hours'] == lead and r['native_grid'] == s['grid'], 'render identity mismatch')
            schedule = s['source_schedule_hours']
            require(isinstance(schedule,list) and all(type(h) is int and 0<=h<=384 for h in schedule)
                    and schedule == sorted(set(schedule)) and 0 in schedule and lead in schedule,
                    'invalid native schedule')
            for key, item in e['native_intervals'].items():
                variable, end_text = key.split(':')
                end = int(end_text)
                require(variable in ('precipitation','snowfall_water_equivalent') and end in schedule and end > 0 and end <= lead, 'invalid interval evidence key')
                require(stamp(item['valid_utc']) == identity[2] + timedelta(hours=end) and HEX.fullmatch(item['sha256']), 'interval timestamp or hash mismatch')
                expected = f'openmeteo/data_spatial/{s["domain"]}/{identity[2]:%Y/%m/%d/%H%M}Z/{identity[2]+timedelta(hours=end):%Y-%m-%dT%H%M}.om'
                require(item['source_path'] == expected, 'interval path mismatch')
                prior = intervals.setdefault(key,item['sha256'])
                require(prior == item['sha256'], 'source interval changed within same cycle')
            for pid, p in r['fields'].items():
                if pid not in PRODUCTS:
                    continue
                q = s['products'][pid]
                start = lead-PRODUCTS[pid] if PRODUCTS[pid] else 0
                native = [v for v in schedule if start <= v <= lead]
                pairs = [list(x) for x in zip(native,native[1:])]
                require(native and native[0] == start and native[-1] == lead and pairs, 'window outside native schedule')
                require(q['variable'] == 'precipitation' and q['unit'] == 'mm water equivalent' and p['units'] == q['unit'], 'precipitation unit mismatch')
                require(all(v['interval_start_hours']==start and v['interval_end_hours']==lead and v['native_intervals']==pairs for v in (q,p)), 'window interval mismatch')
                require(all(f'precipitation:{b}' in e['native_intervals'] for _,b in pairs), 'missing interval fingerprint')
                require(q['publication_ready'] is False and p['publication_ready'] is False, 'unexpected publication flag')
                require(q['sha256'] == digest(read('stage/'+pid+'.npz')), 'array hash mismatch')
                require(p['file'] == pid+'.webp' and p['sha256'] == digest(read('rendered/'+pid+'.webp')), 'image hash mismatch or raw preview')
                qa = p['terrain_qa'] or {}
                require(q['terrain_qa'] == qa and q['correction_applied'] is True and p['correction_applied'] is True and p['render_variant']=='corrected_world' and qa['complete_iran_correction'] is True and qa['outside_iran_unchanged'] is True and qa['unsupported_iran_cells']==0, 'incomplete terrain correction')
                frames.append({'product':pid,'lead':lead,'sha256':p['sha256']})
            require(any(f['lead']==lead for f in frames), 'no verified precipitation image for lead')
    return {'model':common[0],'domain':common[1],'init_utc':common[2].isoformat(),'leads':sorted(seen),'grid':list(common[3]),'frames':sorted(frames,key=lambda f:(f['lead'],f['product'])),'interval_fingerprints':len(intervals),'publication_ready':False,'status':'verified_staging_evidence_only'}


if __name__ == '__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archives',nargs='+',type=Path)
    args=parser.parse_args()
    print(json.dumps(audit(args.archives),indent=2,allow_nan=False))
