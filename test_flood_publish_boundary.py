"""Run the pending publisher on deterministic source fixtures, no external calls."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parent
STUB=r'''
import datetime as dt
import os
import time
time.sleep=lambda sec: print(f'fixture slept {sec}s',flush=True)
class RequestException(Exception): pass
class Payload:
    def __init__(self, params): self.params=params
    problem=os.environ.get("TEST_FAIL")
    status_code=429 if problem in ("quota","minute") else 200
    headers={}
    text=('{"reason":"Minutely API request limit exceeded. Please try again in one minute."}' if problem=="minute"
          else '{"reason":"Daily API request limit exceeded. Please try again tomorrow."}')
    def json(self):
        base=dt.datetime.fromisoformat(self.params["start_hour"])
        end=dt.datetime.fromisoformat(self.params["end_hour"])
        assert (end-base)==dt.timedelta(hours=119) and self.params["timezone"]=="UTC"
        if os.environ.get("TEST_FAIL")=="wrong_hour": base+=dt.timedelta(hours=1)
        times=[(base+dt.timedelta(hours=i)).isoformat(timespec="minutes") for i in range(120)]
        values=[0.0]*120
        values[-1]=float(os.environ.get("TEST_RAIN","18"))
        if os.environ.get("TEST_FAIL")=="gap": times[30]=times[29]
        if os.environ.get("TEST_FAIL")=="missing": values[30]=None
        return {"utc_offset_seconds":0,"hourly_units":{"precipitation":"mm"},"hourly":{"time":times,"precipitation":values}}
def get(*args,**kwargs):
    print("fixture HTTP call",flush=True)
    return Payload(kwargs["params"])
'''

class PublishBoundary(unittest.TestCase):
    def invoke(self, problem=None):
        with tempfile.TemporaryDirectory() as raw:
            d=Path(raw)
            (d/'requests.py').write_text(STUB,encoding='utf-8')
            (d/'data/static').mkdir(parents=True)
            (d/'data/static/flood_basins_site.json').write_text(json.dumps({'b':[{'i':1,'x':52.2,'y':31.2,'cn':90}]}),encoding='utf-8')
            (d/'data/flood').mkdir()
            prev=d/'data/flood/forecast_latest.json'
            old=b'{"sentinel":"known good"}'
            prev.write_bytes(old)
            e=dict(os.environ,PYTHONPATH=str(d),TEST_FAIL=problem or '')
            run=subprocess.run([sys.executable,str(ROOT/'flood_forecast.py')],env=e,cwd=d,capture_output=True,timeout=12)
            return run,prev.read_bytes(),old

    def test_complete_run_replaces_one_real_whole_manifest(self):
        run,b,old=self.invoke()
        self.assertEqual(run.returncode,0,run.stderr.decode())
        self.assertNotEqual(b,old)
        j=json.loads(b)
        self.assertEqual(j['models']['ecmwf']['hp'][0][0],0)
        self.assertEqual(j['models']['gfs']['P']['6'],[180])
        self.assertEqual(j['models']['gfs']['T']['6'],[114])

    def test_both_degraded_source_modes_preserve_identical_publication(self):
        for problem in ('missing','gap','wrong_hour'):
            with self.subTest(problem=problem):
                run,b,old=self.invoke(problem)
                self.assertNotEqual(run.returncode,0)
                self.assertEqual(b,old)
                self.assertIn(b'previous publication left untouched', run.stderr)

    def test_daily_limit_stops_on_first_429_without_touching_the_feed(self):
        run,b,old=self.invoke('quota')
        self.assertNotEqual(run.returncode,0)
        self.assertEqual(b,old)
        self.assertEqual(run.stdout.count(b'fixture HTTP call'),1)
        self.assertIn(b'daily quota exhausted',run.stderr)

    def test_minute_limit_waits_then_stops_without_overwriting(self):
        run,b,old=self.invoke('minute')
        self.assertNotEqual(run.returncode,0)
        self.assertEqual(b,old)
        self.assertEqual(run.stdout.count(b'fixture HTTP call'),2)
        self.assertIn(b'fixture slept 65s',run.stdout)
        self.assertIn(b'previous publication left untouched',run.stderr)

if __name__=='__main__': unittest.main(verbosity=2)
