import unittest
import numpy as np
from lr_maps import decode_target_months, anomaly_file

class TargetTests(unittest.TestCase):
    def test_relative(self):
        self.assertEqual(decode_target_months([.5,1.5,2.5],'months','standard',2026,11),[0,1,2])
    def test_absolute(self):
        self.assertEqual(decode_target_months([802.5,803.5,804.5],'months since 1960-01-01','360_day',2026,11),[0,1,2])
    def test_absolute_gregorian_nonpadded_origin(self):
        self.assertEqual(decode_target_months([802.5,803.5],'months since 1960-1-1','standard',2026,11),[0,1])
    def test_real_cpc_shifted_origin(self):
        units='months since 1960-01-02 21:00:00'
        self.assertEqual(decode_target_months(list(range(802,814)),units,'standard',2026,11),list(range(12)))
        with self.assertRaises(ValueError):
            decode_target_months([802.99],units,'standard',2026,11)
    def test_cf_days(self):
        self.assertEqual(decode_target_months([0,30,61],'days since 2026-11-01','standard',2026,11),[0,1,2])
    def test_reject(self):
        for values,unit in [([802.5],''),([.5,.5],'months'),([900.5],'months since 1960-01-01'),([.5],'unknown'),([-1.5],'months')]:
            with self.assertRaises(ValueError):
                decode_target_months(values,unit,'standard',2026,11)

class FileSelectionTests(unittest.TestCase):
    def test_ensemble_not_single_model_or_absolute(self):
        names=['CanESM5.prate.202611.ENSMEAN.anom.nc','NMME.prate.202611.ENSMEAN.fcst.nc','NMME.prate.202611.ENSMEAN.anom.nc']
        self.assertEqual(anomaly_file(names,'prate','202611','nmme','ENSMEAN'),names[-1])
        with self.assertRaises(ValueError):
            anomaly_file(names[:-1],'prate','202611','nmme','ENSMEAN')
        with self.assertRaises(ValueError):
            anomaly_file(names+['NMME.prate.202611.anom.nc'],'prate','202611','nmme','ENSMEAN')
