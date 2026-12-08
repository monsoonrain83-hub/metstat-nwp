#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Audit actual published model files; do not mistake a green action or a fresh 'run' for coverage."""
from collections import defaultdict
from datetime import datetime, timedelta, timezone
import json, argparse, os, sys
from urllib.request import Request, urlopen

UTC=timezone.utc
URL='https://wtafkik.ir/online/data/manifest.json'
# Required number of actually published map files per variable in the *current* host run.
RULES={
 'ecwk':(72,{'wta':4,'wpa':4},'wk.yml'),
 'cfswk':(72,{'wta':4,'wpa':4},'wk.yml'),
 'iri':(90*24,{'tpp':2,'tpt':2},'wk.yml'),
 'ec46c':(96,{'p24':45,'ptot':45,'t2m':45},'ec46.yml'),
 'ec46m':(96,{'p24':45,'ptot':45,'t2m':45},'ec46.yml'),
 'ecmwfseas':(50*24,{'lrpa':6,'lrta':6},'seas5.yml'),
 'ecmwfseass':(50*24,{'lrpa':4,'lrta':4},'seas5.yml'),
 'ecwkabs':(96,{'wp7':6,'wtm':6},'ec46.yml'),
}
def parse_run(s):
 try:return datetime.strptime(str(s),'%Y%m%d%H').replace(tzinfo=UTC)
 except ValueError:return None
# Exact published leads for active EC46 and SEAS5 products.
LEADS = {
 'ec46c': range(24, 1081, 24), 'ec46m': range(24, 1081, 24),
 'ecwkabs': range(168, 1009, 168), 'ecmwfseas': range(6), 'ecmwfseass': range(4),
}
SEAS_MODELS = {'ecmwfseas','ecmwfseass'}

def expected_valid(model, dt, lead):
 if model in SEAS_MODELS:
  ym = dt.year*12 + dt.month - 1 + lead
  return f'{ym//12:04d}{ym%12+1:02d}0100'
 return (dt + timedelta(hours=lead)).strftime('%Y%m%d%H')

def coverage(man, model):
 """Count only distinct, currently published ME products with valid lead/date pairs."""
 _, variables, _ = RULES[model]
 info = (man.get('models') or {}).get(model) or {}
 dt = parse_run(info.get('run'))
 valid = defaultdict(set)
 for item in man.get('items') or []:
  if not isinstance(item, dict) or item.get('m') != model or item.get('r') != 'me':
   continue
  if item.get('run') is not None and str(item['run']) != str(info.get('run')):
   continue
  lead, stamp, param = item.get('s'), item.get('v'), item.get('p')
  if type(lead) is not int or lead < 0 or param not in variables or not parse_run(stamp):
   continue
  if model in LEADS and (lead not in LEADS[model] or dt is None or str(stamp) != expected_valid(model, dt, lead)):
   continue
  valid[param].add(lead)
 missing = {p:sorted(set(LEADS[model])-valid[p]) for p in variables} if model in LEADS else {}
 counts = {p:len(valid[p]) for p in variables}
 return counts, {p:ls for p,ls in missing.items() if ls}

def complete_run(man, model):
 info = (man.get('models') or {}).get(model) or {}
 counts, missing = coverage(man, model)
 if (info.get('status') == 'complete' and parse_run(info.get('run')) and not missing
     and all(counts[p]>=n for p,n in RULES[model][1].items())):
  return info['run']
 return None

def audit(man,now=None):
 if not isinstance(man,dict) or not isinstance(man.get('models'),dict) or not man['models'] or not isinstance(man.get('items'),list):
  raise ValueError('invalid publication manifest; refusing automatic retries')
 now=now or datetime.now(UTC);models=man['models']
 result={};flows=set()
 for m,(max_age,variables,wf) in RULES.items():
  obj=models.get(m) or {};run=obj.get('run');dt=parse_run(run)
  age=None if dt is None else round((now-dt).total_seconds()/3600,1)
  counter, missing=coverage(man,m)
  gaps={v:[counter[v],required] for v,required in variables.items() if counter[v]<required}
  problems=[]
  if not obj:problems.append('model_missing')
  if not dt:problems.append('run_missing')
  elif age<0:problems.append('future_run')
  elif age>max_age:problems.append('stale_run')
  if obj and obj.get('status')!='complete':problems.append('not_complete')
  if gaps:problems.append('products_missing')
  if problems and 'future_run' not in problems:flows.add(wf)
  result[m]={'run':run,'status':obj.get('status','missing'),'done':obj.get('done',0),
     'age_hours':age,'variable_counts':{v:counter[v] for v in variables},
     'required_counts':variables,'gaps':gaps,'missing_leads':missing,'problems':problems}
 return {'checked_utc':now.isoformat(),'healthy':not any(x['problems'] for x in result.values()),'models':result,
   'suggested_workflow_dispatches':sorted(flows)}
def fetch(url=URL):
 req=Request(url,headers={'Cache-Control':'no-cache','Pragma':'no-cache','User-Agent':'MetStat-model-freshness/1.0'})
 with urlopen(req,timeout=90) as f:return json.load(f)
def main():
 p=argparse.ArgumentParser();p.add_argument('--url',default=URL);p.add_argument('--report',default='model_freshness_report.json')
 a=p.parse_args()
 try:summary=audit(fetch(a.url))
 except Exception as e:
  print('MODEL_MANIFEST_FETCH_ERROR',type(e).__name__,str(e)[:300],flush=True)
  return 3
 with open(a.report,'w',encoding='utf8') as f:json.dump(summary,f,ensure_ascii=False,indent=2)
 for model,x in summary['models'].items():
  print(f'{model}: run={x["run"]} age_h={x["age_hours"]} published={x["done"]} gaps={x["gaps"]} problems={x["problems"]}',flush=True)
 print('NEEDS_WORKFLOWS',','.join(summary['suggested_workflow_dispatches']),flush=True)
 output=os.environ.get('GITHUB_OUTPUT')
 if output:
  with open(output,'a') as f:
   print('workflow_names='+','.join(summary['suggested_workflow_dispatches']),file=f)
   print('healthy='+str(summary['healthy']).lower(),file=f)
 return 0
if __name__=='__main__':sys.exit(main())
