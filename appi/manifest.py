"""Pure APPI integration contract. No network, no production code or mutation."""
from datetime import datetime,timedelta,timezone
from copy import deepcopy
import numpy as np
ECMWF=('ecmwf','ecmwf9')
VIEWS={'iran':(43.,64.,24.5,40.),'me':(20.,80.,8.,50.),'eu':(-14.,80.,8.,64.)}
PARAMETERS={
 'appiper72':{'fa':'ماندگاری آلودگی ذرات طی سه روز','en':'Consecutive PM reference days within 72h','unit':'روز','sc':'appi_persist','source':'CAMS','kind':'appi','win':'72'},
 'appiaq24':{'fa':'شاخص ترکیبی نسبت آلاینده‌ها به راهنمای WHO','en':'Combined WHO guideline ratio','unit':'×','sc':'appi_guideline','source':'CAMS','kind':'appi','win':'24'},
 'appipm24':{'fa':'پیش‌بینی ذرات معلق ۲۴ساعته','en':'CAMS PM24 reference','unit':'','sc':'appi_pmref','source':'CAMS','kind':'appi','win':'24'},
 'appidust24':{'fa':'گردوخاک ۲۴ساعته','en':'CAMS dust mass 24h','unit':'µg/m³','sc':'appi_dust','source':'CAMS','kind':'appi','win':'24'},
 'appimet24':{'fa':'پتانسیل هواشناسی تجمع آلودگی ۲۴ساعته','en':'Meteorological pollution-retention diagnostic 24h','unit':'','sc':'appi_met','source':'IFS','kind':'appi','win':'24'},
}
def register(existing):
    """Add only APPI IDs and only to IFS; never mutate the existing registry."""
    result=deepcopy(existing)
    for k,v in PARAMETERS.items():
        if k in result: raise ValueError('ID collision: '+k)
        result[k]=dict(v,models=list(ECMWF))
    return result
def visible_parameters(registry,model):
    return {k:v for k,v in registry.items() if model in v.get('models',[])}

def parse(ts):
    d=datetime.fromisoformat(ts.replace('Z','+00:00'))
    if d.tzinfo is None or d.utcoffset()!=timedelta(0) or d.minute or d.second or d.microsecond:raise ValueError('UTC required')
    return d
def validate_windows(ifs,cams,duration_h=24):
    """Require both sources to carry independent cycle and same complete valid window."""
    if duration_h not in (24,72):raise ValueError('unsupported duration')
    for label,x in (('IFS',ifs),('CAMS',cams)):
        c=parse(x['cycle']);t=[parse(a) for a in x['times']]
        cad=x['cadence_h']
        if label=='CAMS':
            if cad!=3 or c.hour not in (0,12):raise ValueError('CAMS cadence/cycle')
            horizon=120
        else:
            if cad not in (3,6) or c.hour not in (0,6,12,18):raise ValueError('IFS cadence/cycle')
            horizon=144 if c.hour in (6,18) else 360
        if len(t)<2 or t[0]<c or t[-1]-c>timedelta(hours=horizon) or (t[0]-c)%timedelta(hours=cad)!=timedelta(0) or t[-1]-t[0]!=timedelta(hours=duration_h):
            raise ValueError('invalid source/window')
        if len(t)<2 or any(b-a!=timedelta(hours=x['cadence_h']) for a,b in zip(t,t[1:])):
            raise ValueError('noncontiguous native cadence')
    if (parse(ifs['times'][0]),parse(ifs['times'][-1]))!=(parse(cams['times'][0]),parse(cams['times'][-1])):
        raise ValueError('different valid 24h windows')
    if ifs['resolution'] not in (.1,.25) or cams['resolution']!=.4:
        raise ValueError('unsupported or mislabelled source resolution')
    return {'valid_start':ifs['times'][0],'valid_end':ifs['times'][-1],
            'ifs_cycle':ifs['cycle'],'cams_cycle':cams['cycle'],
            'weather_resolution':ifs['resolution'],'composition_resolution':cams['resolution'],'duration_h':duration_h,'ifs_cadence_h':ifs['cadence_h'],'cams_cadence_h':cams['cadence_h']}
def publishable_metadata(model,parameter,window,view,*,calibrated=False):
    if model not in ECMWF or parameter not in PARAMETERS or view not in VIEWS:
        raise ValueError('out of scope')
    if parameter=='appimet24' and not calibrated:
        raise ValueError('unvalidated meteorological severity must not publish to health alert')
    p=PARAMETERS[parameter]
    if window.get('weather_resolution')!=(.1 if model=='ecmwf9' else .25) or window.get('composition_resolution')!=.4:raise ValueError('model resolution mismatch')
    if window.get('duration_h')!=int(p['win']):raise ValueError('parameter window mismatch')
    meta=dict(window,parameter=parameter,model=model,view=view,coverage_bbox=VIEWS[view],
              source_resolution=window['composition_resolution'] if p['source']=='CAMS' else window['weather_resolution'],
              warning_type='model forecast reference, not official alert',source=p['source'])
    return meta
