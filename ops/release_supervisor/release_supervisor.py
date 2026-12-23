"""Fail-closed deployment planner. Never triggers a workflow or modifies production.

Run age is not a delivery check: verify the exact offered source cycle, coverage calculation,
and actual public content independently. For an existing worker, a reviewed wiring change can
consume the stage plan without creating a blind parallel cron.
"""
from datetime import datetime,timedelta,timezone
from pathlib import Path
from collections import defaultdict
from hashlib import sha256
import argparse,json,math,re
import model_freshness as lf
UTC=timezone.utc
REGIONAL={'ecmwf':'nwp.yml','ecmwf9':'nwp.yml','gfs':'nwp.yml','gfs25':'nwp.yml','icon':'nwp.yml','ukmo':'nwp.yml','gem':'nwp.yml','mm':'nwp.yml'}
# Currently verified main-branch release paths only. Registering a source is
# not permission to repurpose a preview workflow as a publisher.
PATHS=dict(REGIONAL, aifsw='aifs-reviewed-production.yml',ecwk='wk.yml',cfswk='wk.yml',
 ecwkabs='ec46.yml',ec46c='ec46.yml',ec46m='ec46.yml',cfsv2='nwp-extra.yml',nasa='nwp-extra.yml',
 nmme='nwp-extra.yml',ecmwfseas='seas5.yml',ecmwfseass='seas5.yml',iri='wk.yml',cfsc='ens.yml',cfsm='ens.yml',ecenm='ens.yml')
NO_VERIFIED_ACTIVE_PATH={'aigfsw','jmag','arpegew','aifs','arpege','cfsvtwo','cfsvtwos','nmmes','nasas','ecmwfs','cancm','gemnemo'}
LAGS={'aifsw':12,'aigfsw':12,'arpegew':12,'jmag':18,'mm':15,'ecmwf9':12,'ukmo':28,'gem':26}
TERMINAL={'aifsw':360,'aigfsw':384,'arpegew':102,'jmag':264}
FLAGS={'active','queued','waiting','requested','pending','in_progress'}
PRODUCT_START={'p6':6,'p24':24,'pacc':6}
def cycle(s):
 if not isinstance(s,str) or not re.fullmatch(r'20\d{8}',s):return None
 try:return datetime.strptime(s,'%Y%m%d%H').replace(tzinfo=UTC)
 except ValueError:return None
def identity_keys(snapshot):
 assert isinstance(snapshot,dict) and isinstance(snapshot['models'],dict) and isinstance(snapshot['items'],list)
 q={}
 for row in snapshot['items']:
  if not isinstance(row,dict):continue
  m,r,p,s,v=row.get('m'),row.get('r'),row.get('p'),row.get('s'),row.get('v')
  model=snapshot['models'].get(m)
  if not isinstance(model,dict) or r not in ('world','me','fars','iran','eu') or not isinstance(p,str):continue
  run=cycle(model.get('run'));valid=cycle(v)
  if not run or not valid or type(s) is not int or s<0:continue
  if row.get('run') is not None and row.get('run')!=model.get('run'):continue
  if m in TERMINAL or m in REGIONAL:
   if valid!=run+timedelta(hours=s):continue
  if m in lf.LEADS:
   if s not in lf.LEADS[m] or lf.expected_valid(m,run,s)!=v:continue
  q.setdefault(m,{}).setdefault(r,{}).setdefault(p,set()).add(s)
 return q
def period(model,doc):
 p=(doc.get('info') or {}).get('tclass','unknown')
 if model in ('cfsc','cfsm','ecenm'):return 'ensemble'
 if model in ('ec46m','ec46c'):return 'extended_daily' # 45-day horizon, daily initialization
 if model in ('ecwk','ecwkabs','cfswk'):return 'weekly'
 if model in ('ecmwfseas','ecmwfseass','iri','ecmwfs','cfsvtwos','nmmes','nasas'):return 'seasonal'
 if p in ('weekly','seasonal','monthly','daily','ensemble'):return p
 return 'daily' if model in TERMINAL or model in REGIONAL else 'unclassified'
def gapset(m,row,by):
 if m not in TERMINAL:return None
 h=TERMINAL[m]
 if m=='jmag' and cycle(row.get('run')) and cycle(row['run']).hour in (6,18):h=132
 return {p:sorted(set(range(s,h+1,6))-by.get('world',{}).get(p,set())) for p,s in PRODUCT_START.items()}
def dispatchable(catalog,evidence,ledger,now=None):
 """Produce explicit next action(s); never execute them. Process history is a required guard."""
 now=now or datetime.now(UTC)
 q=identity_keys(catalog)
 long=lf.audit(catalog,now)['models']
 report={}
 claims=[]
 for m,row in sorted(catalog['models'].items()):
  y=cycle(row.get('run'))
  cls=period(m,row)
  age=(now-y).total_seconds()/3600 if y else None
  witness=evidence.get(m) or {}
  spec=cycle(witness.get('cycle'))
  source_ready=spec is not None and spec<=now and witness.get('source_verified') is True and witness.get('horizon_complete') is True
  anticipated=(PATHS.get(m) is not None)
  tests=witness.get('public_frames')
  wanted=bool(isinstance(tests,dict) and tests.get('expected',0) and tests.get('valid')==tests.get('expected')
              and tests.get('cycle')==row.get('run'))
  gaps=gapset(m,row,q.get(m,{}))
  if gaps is None and m in long:gaps=long[m]['missing_leads'] or long[m]['gaps']
  if m in NO_VERIFIED_ACTIVE_PATH and age is not None and age>45*24:st='unmaintained_or_unverified_schedule'
  elif row.get('status')=='complete' and gaps and any(gaps.values()):st='coverage_gap'
  elif age is not None and age<0:st='bad_public_clock'
  elif (age is not None and cls=='daily' and age>LAGS.get(m,23)) or (m in long and 'stale_run' in long[m]['problems']):
   st='stale_on_site'
  elif m in ('nasa','cfsv2','nmme') and age is not None and age>45*24:
   st='stale_on_site'
  elif row.get('status')!='complete':st='cycle_not_completed_on_site'
  elif source_ready and y is not None and spec>y:st='newer_due_cycle_not_live'
  elif source_ready and spec==y and wanted:st='latest_verified_on_site'
  else:st='published_availability_not_proven_latest'
  if m in NO_VERIFIED_ACTIVE_PATH and (st!='latest_verified_on_site'):
   act='verify_or_restore_publisher_route'
  elif source_ready and (not y or spec>y) and anticipated:
   act='stage_exact_cycle'
   claims.append((PATHS[m],m,witness['cycle']))
  elif not source_ready:act='check_exact_source_for_this_period'
  elif row.get('status')!='complete' or (gaps and any(gaps.values())):act='repair_same_cycle_without_overwriting_good_frames'
  elif not wanted:act='verify_public_frames'
  else:act='no_change'
  report[m]={'period':cls,'current':row.get('run'),'age_hours':round(age,2) if age is not None else None,'live_status':st,
           'has_verified_producer_route':anticipated,'registered':row.get('done'),'gap_leads':gaps,
           'on_site_tested':wanted,'source_candidate':witness.get('cycle'),'verified_source_complete':source_ready,
           'next':act}
 routes=defaultdict(list)
 for wf,m,c in claims:routes[wf].append({'model':m,'cycle':c})
 actions=[]
 for wf,targets in sorted(routes.items()):
  history=ledger.get(wf)
  seen=bool(isinstance(history,dict) and history.get('state') is not None)
  if not seen: action='hold_until_worker_history_verified'
  elif history['state'] in FLAGS:action='hold_existing_worker'
  elif history['state'] not in ('failure','success','cancelled','completed','disabled'):action='hold_until_worker_history_verified'
  elif any(t in (history.get('planned_keys') or []) for t in [f"{x['model']}:{x['cycle']}" for x in targets]):
   action='hold_same_cycle_already_in_queue'
  else:action='candidate_stage_only'
  actions.append(dict(workflow=wf,action=action,targets=targets,live_action=False))
 return {'checked_utc':now.isoformat(),'model_count':len(report),'periods':sorted({x['period'] for x in report.values()}),
         'public_changed':False,'production_dispatches':[], 'models':report,'stage_plan':actions}
def main():
 p=argparse.ArgumentParser(description=__doc__)
 p.add_argument('--catalog',type=Path,required=True);p.add_argument('--observed',type=Path);p.add_argument('--worker-history',type=Path);p.add_argument('--now')
 p.add_argument('--output',type=Path,required=True)
 a=p.parse_args()
 def read(p):return json.loads(p.read_bytes()) if p else {}
 now=datetime.fromisoformat(a.now).astimezone(UTC) if a.now else datetime.now(UTC)
 proof=dispatchable(read(a.catalog),read(a.observed),read(a.worker_history),now)
 a.output.write_text(json.dumps(proof,indent=2)+'\n')
 for k,v in proof['models'].items():print(k,v['period'],v['current'],v['live_status'],v['next'])
if __name__=='__main__':main()
