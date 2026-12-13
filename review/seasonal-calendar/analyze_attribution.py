"""Explain largest changes while separating unit and calendar effects."""
import json, math
from pathlib import Path

HERE=Path(__file__).resolve().parent

def index(file: Path) -> dict:
    """Compare isolated runs using normalized labels and exact physical coordinates."""
    x=json.loads(file.read_text(encoding='utf-8'))
    rows={}
    for month in x['T']:
        for p in month['pts']:
            name=p['name'].replace('٫','.') if p['src']=='era' else p['name']
            k=month['t'],p['src'],name,p['lat'],p['lon']
            assert k not in rows
            rows[k]=p
    return rows

def main() -> None:
    """Compare baseline, unit-only, calendar-only, and full science."""
    labels=['baseline','precip-only','calendar-only','corrected']
    packs={k:index(HERE/f'{k}.prcp.json') for k in labels}
    deployed=index(HERE.parent/'production-inputs'/'sfc_result_prcp.json')
    old=packs['baseline']
    assert old.keys()==deployed.keys()
    assert all(all(row[f]==deployed[k][f] for f in ['c','mean','skill','mu','sd','mem'])
               for k,row in old.items())
    out={}
    for k in labels[1:]:
        a=packs[k]
        assert a.keys()==old.keys()
        field='c'
        deltas=sorted((abs(a[key][field]-old[key][field]) for key in old))
        out[k]={'p90':round(deltas[math.ceil(.9*len(deltas))-1],3),'max':round(deltas[-1],3)}
    far=max(old.keys(),key=lambda k: abs(packs['corrected'][k]['c']-old[k]['c']))
    out['most_sensitive_control_point']={'identity':far,'controls':{k:packs[k][far]['c'] for k in labels},
      'means':{k:packs[k][far]['mean'] for k in labels}}
    out['physical_baseline_matches_existing']=len(old)
    (HERE/'attribution_receipt.json').write_text(json.dumps(out,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(out,ensure_ascii=False,indent=2))

if __name__=='__main__':
    main()
