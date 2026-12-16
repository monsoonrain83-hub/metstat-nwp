"""Offline release safety check. No upload, scheduler or public writes."""
from datetime import datetime,timezone,timedelta
from pathlib import Path
import re
from collections import defaultdict
REGION={'projection':'EPSG:4326 equirectangular','bbox':[-180,-90,180,90],'size':[2880,1440]}
MODEL_NAMES={'ecmwf','gfs'}
HEX=re.compile(r'^[a-f0-9]{64}$')
PARAM=re.compile(r'^[a-z][a-z0-9]{0,20}$')
def _run(x,now):
    if not isinstance(x,str) or not re.fullmatch(r'20\d{8}',x):raise ValueError('run syntax')
    t=datetime.strptime(x,'%Y%m%d%H').replace(tzinfo=timezone.utc)
    if t.hour not in (0,6,12,18) or t>now or t.strftime('%Y%m%d%H')!=x:raise ValueError('run time')
    return t
def _frames(x,now):
    t=_run(x.get('run'),now)
    if x.get('resolutionDegrees')!=.25 or not x.get('source') or not isinstance(x.get('frames'),list) or not x['frames']:raise ValueError('forecast series contract')
    d={}
    leads=defaultdict(set)
    for r in x['frames']:
        p,s,h=r.get('p'),r.get('s'),r.get('digest')
        if type(p) is not str or not PARAM.fullmatch(p) or type(s) is not int or s%6 or not 0<=s<=360 or not isinstance(h,str) or not HEX.fullmatch(h) or (p,s) in d:raise ValueError('invalid frame')
        leads[p].add(s);d[p,s]=h
    timetable={tuple(sorted(s)) for s in leads.values()}
    if len(timetable)!=1:raise ValueError('nonuniform product grid')
    steps=timetable.pop()
    if not {'z500','z850'}<=leads.keys() or tuple(range(steps[0],steps[-1]+1,6))!=steps:raise ValueError('missing core coverage')
    return t,d
def inspect_manifest(d,now):
    if d.get('schema')!=1 or d.get('region')!='world' or d.get('geometry')!=REGION or set(d.get('models',{}))!=MODEL_NAMES:raise ValueError('wrong model catalogue')
    for x in d['models'].values():
        when,_=_frames(x,now)
        if x.get('previous'):
            old,_=_frames(x['previous'],now)
            if old>=when or x['previous'].get('previous') is not None:raise ValueError('wrong archive order')
    return d
def validate_candidate(current,candidate,model,now):
    inspect_manifest(current,now);inspect_manifest(candidate,now)
    if model not in MODEL_NAMES:raise ValueError('invalid scope')
    for m in MODEL_NAMES-{model}:
        if current['models'][m]!=candidate['models'][m]:raise ValueError('unrelated model changed')
    old=current['models'][model];new=candidate['models'][model]
    oldrun,baseline=_frames(old,now);newrun,frames=_frames(new,now)
    if newrun<=oldrun:raise ValueError('not a fresh cycle')
    if newrun-oldrun>timedelta(days=2):raise ValueError('unexpected cycle gap')
    if not baseline.keys()<=frames.keys():raise ValueError('published parameter or lead lost')
    expected={k:v for k,v in old.items() if k!='previous'}
    if new.get('previous')!=expected:raise ValueError('archive does not exactly match last public run')
    return dict(model=model,old=old['run'],new=new['run'],images=len(frames),retained=len(baseline))
def public_receipt(model,series,item_results,now):
    t,frames=_frames(series,now)
    wanted={(p,s):(t+timedelta(hours=s)).strftime('%Y%m%d%H') for p,s in frames}
    seen=set()
    for item in item_results:
        k=(item.get('p'),item.get('s'))
        if k in seen or k not in wanted or item.get('model')!=model or item.get('run')!=series['run'] or item.get('valid')!=wanted[k] or item.get('digest')!=frames[k] or item.get('size')!=[2880,1440] or item.get('format')!='WEBP':
            raise ValueError('public receipt identity or bytes mismatch')
        seen.add(k)
    if seen!=wanted.keys():raise ValueError('public checks incomplete')
    return len(seen)
