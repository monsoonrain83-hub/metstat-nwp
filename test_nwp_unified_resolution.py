import unittest
from io import BytesIO
import json
from datetime import datetime, timedelta, timezone
from nwp_unified_resolution import select_frame_source
from icon_end_gate import inspect_pacc_completion, missing_primary_rain, REGIONS

class UnifiedSourcePolicyTests(unittest.TestCase):
    def setUp(self):
        self.run = datetime(2026, 11, 21, 0, tzinfo=timezone.utc)

    def select(self, m, v, lead, fields, run=None):
        r = run or self.run
        return select_frame_source(m, v, r, r + timedelta(hours=lead),
             lambda domain, var, cycle, valid:
                 (domain, var, int((valid - cycle).total_seconds() / 3600)) in fields)

    def test_ecmwf_240h_highres_then_360h_fallback(self):
        f = {('ecmwf_ifs','precipitation',240),
             ('ecmwf_ifs025','precipitation',240),
             ('ecmwf_ifs025','precipitation',246),
             ('ecmwf_ifs025','precipitation',360)}
        self.assertEqual(self.select('ecmwf','precipitation',240,f).nominal_resolution,'9 km')
        self.assertEqual(self.select('ecmwf','precipitation',246,f).nominal_resolution,'28 km')
        self.assertEqual(self.select('ecmwf','precipitation',360,f).lead_hours,360)
        self.assertIsNone(self.select('ecmwf','precipitation',366,f))

    def test_gfs_upper_level_uses_same_model_coarse_grid(self):
        f={('ncep_gfs025','geopotential_height_200hPa',240)}
        a=self.select('gfs','geopotential_height_200hPa',240,f)
        self.assertEqual(a.domain,'ncep_gfs025')
        self.assertIsNone(self.select('gfs','geopotential_height_300hPa',240,f))

    def test_ecmwf_06_and_18_cycles_do_not_fabricate_360h(self):
        f={('ecmwf_ifs025','temperature_2m',360),
           ('ecmwf_ifs025','temperature_2m',144)}
        for h in (6,18):
            r=self.run.replace(hour=h)
            self.assertIsNone(self.select('ecmwf','temperature_2m',360,f,run=r))
            self.assertIsNotNone(self.select('ecmwf','temperature_2m',144,f,run=r))

    def test_unknown_model_missing_source_and_bad_time(self):
        with self.assertRaises(ValueError):
            self.select('gem','t2m',3,set())
        self.assertIsNone(self.select('gfs','t2m',-3,set()))
        self.assertIsNone(self.select('gfs','t2m',385,set()))
        self.assertIsNone(self.select('gfs','t2m',24,set()))
    def test_reject_off_cycle_before_field_lookup(self):
        for kwargs in (dict(minute=1), dict(second=1), dict(microsecond=1)):
            run = self.run.replace(**kwargs)
            def unavailable(*args):
                self.fail("invalid cycle must not reach reader")
            self.assertIsNone(select_frame_source('ecmwf','t2m',run,
                              run + timedelta(hours=6),unavailable))

    def test_only_boolean_true_confirms_field(self):
        for value in (1, "false", "available", [], {}, None):
            result = select_frame_source('gfs','t2m',self.run,
                       self.run + timedelta(hours=6),lambda *args: value)
            self.assertIsNone(result)
        result = select_frame_source('gfs','t2m',self.run,
                   self.run + timedelta(hours=6),
                   lambda domain,*args: True if domain == 'ncep_gfs025' else "unverified")
        self.assertEqual(result.domain, 'ncep_gfs025')

    def test_timezone_conversion_and_blank_variable(self):
        local = self.run.astimezone(timezone(timedelta(hours=3,minutes=30)))
        a = select_frame_source('ecmwf','t2m',local,
             local+timedelta(hours=12),lambda *args: True)
        self.assertEqual(a.run_utc,self.run)
        with self.assertRaises(ValueError):
            select_frame_source('ecmwf','  ',local,local,lambda *args: True)

R='2026121118'
OLD='2026121112'

def _ifs_inventory(model,run=R,missing=frozenset()):
    start=datetime.strptime(run,'%Y%m%d%H')
    horizon=144 if run.endswith(('06','18')) else 360
    rows=[{'m':model,'r':r,'p':p,'s':h,'v':(start+timedelta(hours=h)).strftime('%Y%m%d%H')}
          for r in REGIONS for p,first in {'pacc':6,'p6':6,'p24':24}.items()
          for h in range(first,horizon+1,6) if (r,p,h) not in missing]
    return {'models':{model:{'run':run,'status':'complete'}},'items':rows}

class IFSCompletionGuardTests(unittest.TestCase):
    def transport(self,catalog):
        return lambda req,timeout:BytesIO(json.dumps(catalog).encode())
    def inspect(self,catalog,model='ecmwf',run=R,regions=REGIONS):
        return inspect_pacc_completion('https://example.invalid',model,run,regions,
                                       get=self.transport(catalog))
    def test_complete_genuine_18z_both_resolutions(self):
        for model in ('ecmwf','ecmwf9'):
            self.assertTrue(self.inspect(_ifs_inventory(model),model)[0])
    def test_short_run_must_not_need_360_hours(self):
        self.assertTrue(self.inspect(_ifs_inventory('ecmwf'))[0])
    def test_exact_12z_does_need_360_hours(self):
        one=_ifs_inventory('ecmwf9',OLD,{('iran','p24',360)})
        self.assertEqual(missing_primary_rain(one,OLD,'ecmwf9')['iran/p24'],[360])
        self.assertFalse(self.inspect(one,'ecmwf9',OLD)[0])
    def test_total_rain_does_not_cover_missing_p6_p24(self):
        missing={('fars','p24',114),('me','p6',60)}
        yes,why=self.inspect(_ifs_inventory('ecmwf',missing=missing))
        self.assertFalse(yes)
        self.assertIn('fars/p24:114',why)
        self.assertIn('me/p6:60',why)
    def test_wrong_cycle_rows_never_count(self):
        c=_ifs_inventory('ecmwf')
        for item in c['items']:
            if item['p']=='p24': item['run']=OLD
        self.assertFalse(self.inspect(c)[0])
        self.assertFalse(self.inspect(_ifs_inventory('ecmwf',OLD))[0])
    def test_wrong_valid_time_duplicate_not_cover_first_gap(self):
        c=_ifs_inventory('ecmwf',missing={('iran','p24',24)})
        x={'m':'ecmwf','r':'iran','p':'p24','s':24,'v':'2026121219'}
        c['items'] += [x,x]
        self.assertEqual(missing_primary_rain(c,R,'ecmwf')['iran/p24'],[24])
    def test_partial_regions_never_sign_global_completion(self):
        self.assertEqual(self.inspect(_ifs_inventory('ecmwf'),regions=('iran',)),(False,'partial regional job'))

    def test_another_shard_cannot_complete_its_siblings(self):
        # The 18Z 28km publication initially had complete totals but moving
        # rainfall maps lagged: p24 capped at 108h, p6 at 54h over some regions.
        gaps = {(r, p, h) for r in REGIONS
                for p, first in (('p6', 60), ('p24', 114))
                for h in range(first, 145, 6)}
        early = _ifs_inventory('ecmwf', missing=gaps)
        self.assertFalse(self.inspect(early)[0])
        self.assertTrue(self.inspect(_ifs_inventory('ecmwf'))[0])


if __name__ == '__main__': unittest.main()
