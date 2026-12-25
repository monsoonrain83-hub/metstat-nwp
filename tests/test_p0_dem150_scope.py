"""Fail-closed production-scope contract; never touch the publisher/network."""
import importlib.util
import os
import unittest
from datetime import datetime, timezone, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

KEYS=('TEMP_MODELS','RAIN_MODELS','REGIONS','TEMP_PRODUCTS','TEMP_RUN_FROM')
BASE=dict(TEMP_MODELS='ecmwf',REGIONS='fars',TEMP_PRODUCTS='t2m',TEMP_RUN_FROM='2026122600')
MODULE=Path(__file__).resolve().parents[1]/'dem150_candidate.py'

def module(**values):
    env={k:v for k,v in os.environ.items() if k not in {'METSTAT_DEM150_'+x for x in KEYS}}
    env.update({'METSTAT_DEM150_'+k:v for k,v in values.items()})
    with patch.dict(os.environ,env,clear=True):
        spec=importlib.util.spec_from_file_location('_dem150_scope_contract',MODULE)
        obj=importlib.util.module_from_spec(spec);spec.loader.exec_module(obj)
        return obj

def state(run,model='ecmwf'):return SimpleNamespace(run=run,model=model)
def area(key='fars',asset=True):return SimpleNamespace(key=key,_dem150=object() if asset else None)

class Scope(unittest.TestCase):
    def test_default_disabled(self):
        m=module();self.assertFalse(m.active(state('2026122600'),area(),'temp','t2m'))
    def test_run_cutoff(self):
        m=module(**BASE)
        cases=[('2026122518',False),('2026122600',True),('2026122606',True),('2026130100',False),('2026-12-26',False),(None,False),(datetime(2026,12,26,0,tzinfo=timezone.utc),True),(datetime(2026,12,26,0),False),(datetime(2026,12,26,3,30,tzinfo=timezone(timedelta(hours=3,minutes=30))),True),(datetime(2026,12,26,0,30,tzinfo=timezone.utc),False)]
        for r,exp in cases:
            with self.subTest(r=r):self.assertEqual(m.active(state(r),area(),'temp','t2m'),exp)
    def test_scope(self):
        m=module(**BASE);s=state('2026122600')
        for p in ('t2mr','tmin','tmax','tanom',None):self.assertFalse(m.active(s,area(),'temp',p))
        for a in (area('iran'),area('eu'),area('me'),area(asset=False)):self.assertFalse(m.active(s,a,'temp','t2m'))
        for model in ('gfs','ecmwf9','icon','gem','ukmo'):self.assertFalse(m.active(state(s.run,model),area(),'temp','t2m'))
        self.assertFalse(m.active(s,area(),'rain'))
    def test_invalid_flags_fail_closed(self):
        for bad in ('bad','2026023000','2026122624','20261226'):
            m=module(**(BASE|{'TEMP_RUN_FROM':bad}));self.assertFalse(m.active(state('2027010100'),area(),'temp','t2m'))
        m=module(**(BASE|{'TEMP_PRODUCTS':'t2m,error'}));self.assertFalse(m.active(state('2026122600'),area(),'temp','t2m'))

if __name__=='__main__':unittest.main()
