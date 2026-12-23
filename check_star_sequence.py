"""Decide whether a NOAA sequence can drive a 10-minute motion extrapolation."""
import argparse
from datetime import datetime,timedelta,timezone
import json
from pathlib import Path

CADENCE=timedelta(minutes=10)
MAX_AGE=timedelta(minutes=30)

def decision(inventory,as_of):
    """Require three complete samples immediately before the latest actual source slot."""
    if as_of.tzinfo is None:
        raise ValueError('explicit timezone required')
    actual={}
    for x in inventory:
        t=datetime.fromisoformat(x['observation'])
        if t.tzinfo is None or t.second or t.microsecond or t.minute%10:
            raise ValueError('observation time is not a canonical ten-minute slot')
        if t in actual:
            raise ValueError('duplicate observation time')
        actual[t]=x
    if not actual:
        return {'ready':False,'reason':'no source frame'}
    latest=max(actual)
    ready_times=[t for t,x in actual.items() if x.get('fc')==0 and
                 x.get('valid_fraction',0)>=0.85 and x.get('iran_box_fraction',0)>=0.95]
    latest_usable=max(ready_times,default=None)
    state={'ready':False,'latest_source':latest.isoformat(),
           'latest_usable':latest_usable.isoformat() if latest_usable else None}
    if latest>as_of:
        return {**state,'reason':'future source timestamp'}
    if latest not in ready_times:
        return {**state,'reason':'latest NOAA frame lacks required regional coverage'}
    if as_of-latest>MAX_AGE:
        return {**state,'reason':'last usable frame is older than 30 minutes'}
    wanted=[latest-i*CADENCE for i in (2,1,0)]
    if any(t not in ready_times for t in wanted):
        return {**state,'reason':'missing ten-minute slot; no motion extrapolation'}
    return {**state,'ready':True,'reason':'three contiguous covered observations',
            'slots':[t.isoformat() for t in wanted]}

if __name__=='__main__':
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument('receipt',type=Path)
    cli.add_argument('--as-of',type=datetime.fromisoformat,default=datetime.now(timezone.utc))
    a=cli.parse_args()
    doc=json.loads(a.receipt.read_text())
    print(json.dumps(decision(doc['observations']+doc.get('rejected',[]),a.as_of),indent=2))
