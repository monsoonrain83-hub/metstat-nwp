"""Durable deduplicated work queue. Local stage / validation only; never dispatches or publishes."""
import sqlite3,re
from datetime import datetime,timedelta,timezone
from pathlib import Path
from contextlib import contextmanager
from release_supervisor import cycle,PATHS
CREATE="""CREATE TABLE IF NOT EXISTS jobs(
 workflow TEXT NOT NULL, model TEXT NOT NULL, cycle TEXT NOT NULL,
 state TEXT NOT NULL CHECK(state IN ('waiting','leased','validated','hold','recheck')),
 owner TEXT, lease TEXT, attempts INTEGER NOT NULL DEFAULT 0, next_try TEXT,
 PRIMARY KEY(model,cycle));"""
def ts(t):
 if t.tzinfo is None:raise ValueError('UTC witness required')
 return t.astimezone(timezone.utc).isoformat()
@contextmanager
def lock(path):
 c=sqlite3.connect(path,timeout=10,isolation_level=None)
 try:
  c.execute(CREATE);c.execute('BEGIN IMMEDIATE')
  yield c
  c.execute('COMMIT')
 except BaseException:
  if c.in_transaction:c.execute('ROLLBACK')
  raise
 finally:c.close()
def accept_stage_plan(path,plan):
 if plan.get('production_dispatches')!=[] or plan.get('public_changed') is not False:raise ValueError('not a review-only plan')
 with lock(path) as c:
  for wf in plan['stage_plan']:
   rf=wf['workflow']
   if wf['action']!='candidate_stage_only' or wf.get('live_action') is not False:continue
   for t in wf['targets']:
    if PATHS.get(t['model'])!=rf or not cycle(t['cycle']):raise ValueError('no verified route for exact model')
    c.execute("INSERT OR IGNORE INTO jobs(workflow,model,cycle,state) VALUES (?,?,?,'waiting')",(rf,t['model'],t['cycle']))
def lease_one(path,workflow,who,now):
 if not isinstance(who,str) or not re.fullmatch(r'[a-zA-Z0-9_-]{2,80}',who):raise ValueError('invalid worker')
 n=ts(now)
 with lock(path) as c:
  if c.execute("SELECT 1 FROM jobs WHERE workflow=? AND state='leased' AND lease>?",(workflow,n)).fetchone():return None
  c.execute("UPDATE jobs SET state='recheck',owner=NULL,lease=NULL,next_try=? WHERE workflow=? AND state='leased' AND lease<=?",(n,workflow,n))
  z=c.execute("""SELECT model,cycle,attempts FROM jobs WHERE workflow=? AND state='waiting' AND (next_try IS NULL OR next_try<=?)
    ORDER BY cycle DESC LIMIT 1""",(workflow,n)).fetchone()
  if z is None:return None
  model,run,tr=z
  e=ts(now+timedelta(minutes=20))
  c.execute("UPDATE jobs SET state='leased',owner=?,lease=?,attempts=attempts+1 WHERE model=? AND cycle=?",(who,e,model,run))
  return dict(workflow=workflow, model=model, cycle=run, worker=who, mode='validate_not_publish', attempts=tr+1)
def finish(path,job,outcome,now):
 if job.get('mode')!='validate_not_publish' or outcome not in ('validated','hold','recheck'):raise ValueError('publish is not a stage outcome')
 with lock(path) as c:
  k=tuple(job[i] for i in ('model','cycle','worker'))
  q=c.execute("UPDATE jobs SET state=?,owner=NULL,lease=NULL,next_try=? WHERE model=? AND cycle=? AND owner=? AND lease>?",
     (outcome,ts(now+timedelta(minutes=30)) if outcome=='recheck' else None,*k,ts(now)))
  if q.rowcount!=1:raise ValueError('expired or unrelated stage lease')
