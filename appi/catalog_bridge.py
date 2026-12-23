"""Local fixture catalog merge. Never advances runs, deletes previous data, or writes production."""
from copy import deepcopy
from pathlib import Path
import hashlib,re
from manifest import ECMWF,PARAMETERS,VIEWS,parse,validate_windows,publishable_metadata
from datetime import timedelta
def validated_entry(e):
    model,p,view=e['model'],e['parameter'],e['view']
    if model not in ECMWF or p not in PARAMETERS or view not in VIEWS or p=='appimet24':raise ValueError('scope/unvalidated')
    if not re.fullmatch(r'[a-z0-9]{1,10}',p):raise ValueError('legacy param ID')
    duration=int(PARAMETERS[p]['win']);start,end=map(parse,(e['valid_start'],e['valid_end']))
    def series(cycle,cad,res):
        if not isinstance(cad,int) or cad not in (3,6):raise ValueError('cadence')
        return {'cycle':cycle,'cadence_h':cad,'resolution':res,'times':[(start+timedelta(hours=i)).isoformat() for i in range(0,duration+1,cad)]}
    w=validate_windows(series(e['ifs_cycle'],e['ifs_cadence_h'],e['weather_resolution']),
                       series(e['cams_cycle'],e['cams_cadence_h'],e['composition_resolution']),duration)
    q=publishable_metadata(model,p,w,view)
    if end!=parse(q['valid_end']) or e['source']!=q['source'] or e['source_resolution']!=q['source_resolution'] or tuple(e['coverage_bbox'])!=VIEWS[view] or e['duration_h']!=duration:
        raise ValueError('source/date/coverage mismatch')
    run=parse(e['ifs_cycle']).strftime('%Y%m%d%H');ts=end.strftime('%Y%m%d%H')
    lead=int((end-parse(e['ifs_cycle'])).total_seconds()/3600)
    return model,p,view,run,ts,lead
def merge_fixture(catalog,entries,files):
    c=deepcopy(catalog);known={p['id'] for p in c['params']};expected=set();extra=[]
    for e in entries:
        model,p,view,run,ts,lead=validated_entry(e)
        current=c['models'].get(model,{}).get('run')
        if run!=current:raise ValueError('existing weather run mismatch')
        f=f'data/nwp/{model}/{run}/{view}/{p}_{ts}.'+('webp' if view=='me' else 'png')
        if f not in files:raise ValueError('missing actual map file')
        b=Path(files[f]).read_bytes()
        if len(b)!=e.get('file_bytes') or hashlib.sha256(b).hexdigest()!=e.get('file_sha256'):raise ValueError('map identity mismatch')
        if f in expected:raise ValueError('duplicate APPI map')
        expected.add(f)
        if p not in known:
            q=PARAMETERS[p];c['params'].append({'id':p,'fa':q['fa'],'unit':q['unit'],'cat':'sc','sc':q['sc'],'o':1000+len(known)})
            known.add(p)
        extra.append({'f':f,'r':view,'m':model,'p':p,'s':lead,'v':ts,'run':run,'appi':deepcopy(e)})
    c['items']=[x for x in c['items'] if x['f'] not in expected]+extra
    return c
def visible_in_model_region(c,model,region):
    visible={x['p'] for x in c['items'] if x['m']==model and x['r']==region and x['run']==c['models'].get(model,{}).get('run')}
    return [p for p in c['params'] if p['id'] in visible and (p['id'] not in PARAMETERS or model in ECMWF)]
