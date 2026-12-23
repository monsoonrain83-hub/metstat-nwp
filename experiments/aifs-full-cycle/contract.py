"""Read-only full-cycle qualification for a future reviewed AIFS publisher."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timedelta,timezone
from hashlib import sha256
from pathlib import Path
import json,re,sys

LEADS=set(range(6,361,6))
PUBLISH_ROWS={('pacc',h) for h in LEADS}|{('p6',h) for h in LEADS}|{('p24',h) for h in LEADS if h>=24}
SOURCE='https://openmeteo.s3.amazonaws.com/data_spatial/ecmwf_aifs025_single/latest.json'

def cycle(v):
    if not isinstance(v,str) or not re.fullmatch(r'\d{10}',v):raise ValueError('invalid cycle')
    t=datetime.strptime(v,'%Y%m%d%H').replace(tzinfo=timezone.utc)
    if t.hour%6:raise ValueError('invalid run hour')
    return t

def dt(s):
    t=datetime.fromisoformat(s)
    if t.tzinfo is None:raise ValueError('source timestamp must include a zone')
    return t.astimezone(timezone.utc)

def source_ready(meta,now):
    if not meta.get('completed') is True:return None
    run=dt(meta['reference_time'])
    if run!=cycle(run.strftime('%Y%m%d%H')) or not timedelta(0)<=now-run<=timedelta(hours=36):return None
    times=meta['valid_times']
    if not isinstance(times,list) or not 61<=len(times)<=500:return None
    valid={dt(t) for t in times}
    if len(valid)!=len(times) or not {run+timedelta(hours=n) for n in {0,*LEADS}}<=valid:return None
    return run

def evidence(path,required=PUBLISH_ROWS):
    data=json.loads((path/'evidence.json').read_bytes())
    run=cycle(data['run'])
    if data.get('published') or not data.get('local_review_only') or data['model']!='aifsw':raise ValueError('wrong staging context')
    rows={}
    for f in data['frames']:
        h,p=f['lead'],f['product']; k=(p,h)
        if k in rows:raise ValueError('duplicate row')
        if h not in ({0}|LEADS) or f['valid']!=(run+timedelta(hours=h)).strftime('%Y%m%d%H'):raise ValueError('invalid lead identity')
        span={'p6':6,'p24':24,'p48':48,'p120':120,'pacc':h,'t2m':0}[p]
        if (f['interval_start_hours'],f['interval_end_hours'])!=(h-span,h) or h-span<0:raise ValueError('invalid interval identity')
        s=f['source_messages']
        if [x['lead'] for x in s]!=([h-span,h] if span and h>span else [h]):raise ValueError('wrong source endpoints')
        if any(x['init']!=data['run'] or x['interval_end_hours']!=x['lead'] or not re.fullmatch(r'[a-f0-9]{64}',x['native_sha256'])
               or (p=='t2m' and (x['short_name'],x['step_type'],x['units'],x['interval_start_hours'])!=('2t','instant','K',h))
               or (p!='t2m' and (x['short_name'],x['step_type'],x['units'],x['interval_start_hours'])!=('tp','accum','kg m**-2',0))
               for x in s):raise ValueError('wrong source record identity')
        if f['file']!=f"{p}_{f['valid']}.webp" or f.get('finite_fraction')!=1.0 or f.get('outside_iran_exact') is not True:raise ValueError('unsafe raster metadata')
        for directory,sha,wh in [('world',f['sha256'],(1440,721)),('iran',f['iran_sha256'],(756,613))]:
            b=(path/directory/f['file']).read_bytes()
            if len(b)<25 or b[:4]!=b'RIFF' or b[8:16]!=b'WEBPVP8L' or b[20]!=47 or len(b)!=int.from_bytes(b[4:8],'little')+8 or sha256(b).hexdigest()!=sha:
                raise ValueError('wrong raster bytes')
            v=int.from_bytes(b[21:25],'little')
            if ((v&0x3fff)+1,((v>>14)&0x3fff)+1)!=wh:raise ValueError('wrong raster dimensions')
        rows[k]=f
    if required-rows.keys():raise ValueError('incomplete required verified rows: '+repr(sorted(required-rows.keys())))
    return run,rows

def classify(catalog,run,rows):
    """Never authorize a change; separate new run, immutably extendable, conflict."""
    visible=catalog.get('models',{}).get('aifsw',{}).get('run')
    if visible is not None and cycle(visible)>run:return 'stale_candidate'
    if visible!=run.strftime('%Y%m%d%H'):return 'candidate_new_cycle_needs_review'
    found={}
    for i in catalog['items']:
        if i.get('m')!='aifsw' or i.get('r')!='world':continue
        if i.get('run',visible)!=visible:return 'same_cycle_conflict'
        k=(i['p'],i['s']); h=(i.get('g') or {}).get('sha256')
        if k in found or k not in rows or rows[k]['sha256']!=h or rows[k]['valid']!=i['v']:return 'same_cycle_conflict'
        found[k]=h
    return 'same_cycle_exact_noop' if set(found)==set(rows) else 'same_cycle_immutable_extension_needs_review'

if __name__=='__main__':
    t,rows=evidence(Path(sys.argv[1]))
    c=json.loads(Path(sys.argv[2]).read_bytes())
    print(json.dumps(dict(cycle=t.strftime('%Y%m%d%H'),strict_required_frames=len(PUBLISH_ROWS),
          all_verified_frames=len(rows),read_only_result=classify(c,t,rows),publish_authorized=False)))
