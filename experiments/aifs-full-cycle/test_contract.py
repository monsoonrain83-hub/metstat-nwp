"""Deterministic full-cycle gate regression checks."""
from datetime import datetime,timedelta,timezone
import unittest
import numpy as np
from contract import cycle,source_ready,classify,PUBLISH_ROWS
from render import strict_delta
T=datetime(2026,12,8,6,tzinfo=timezone.utc); R='2026120806'
class Full(unittest.TestCase):
    def setUp(self):
        self.meta=dict(completed=True,reference_time=T.isoformat(),valid_times=[(T+timedelta(hours=n)).isoformat() for n in range(0,361,6)])
        self.rows={('pacc',6):dict(sha256='a'*64,valid='2026120812'),('pacc',12):dict(sha256='b'*64,valid='2026120818')}
        self.item=dict(m='aifsw',r='world',p='pacc',s=6,g={'sha256':'a'*64},v='2026120812')
        self.catalog=dict(models={'aifsw':{'run':R}},items=[self.item])
    def test_all_required_products(self):
        self.assertEqual(len(PUBLISH_ROWS),177)
        self.assertTrue({('pacc',360),('p6',360),('p24',360)}<=PUBLISH_ROWS)
    def test_exact_source_ready(self):
        self.assertEqual(source_ready(self.meta,T+timedelta(hours=4)),T)
    def test_no_terminal_run(self):
        self.meta['valid_times'].pop()
        self.assertIsNone(source_ready(self.meta,T))
    def test_missing_middle_even_if_last_present(self):
        self.meta['valid_times'].pop(6)
        self.meta['valid_times'].append((T+timedelta(hours=366)).isoformat())
        self.assertIsNone(source_ready(self.meta,T))
    def test_duplicate_source_timestamp(self):
        self.meta['valid_times'].append(self.meta['valid_times'][1])
        self.assertIsNone(source_ready(self.meta,T))
    def test_future_run_not_ready(self):
        self.assertIsNone(source_ready(self.meta,T-timedelta(minutes=1)))
    def test_immutable_review_only(self):
        self.assertEqual(classify(self.catalog,cycle(R),self.rows),'same_cycle_immutable_extension_needs_review')
    def test_never_overwrite_same_cycle_hash(self):
        self.item['g']['sha256']='c'*64
        self.assertEqual(classify(self.catalog,cycle(R),self.rows),'same_cycle_conflict')
    def test_new_cycle_is_not_authorized(self):
        self.catalog['models']['aifsw']['run']='2026120800'
        self.assertEqual(classify(self.catalog,cycle(R),self.rows),'candidate_new_cycle_needs_review')
    def test_no_downgrade(self):
        self.catalog['models']['aifsw']['run']='2026120812'
        self.assertEqual(classify(self.catalog,cycle(R),self.rows),'stale_candidate')
    def test_clip_only_bounded_negative_packing_residuals(self):
        z,n=strict_delta(np.array([.95,2]),np.array([1,1]),.03,.03)
        np.testing.assert_array_equal(z,[0,1]);self.assertEqual(n,1)
        with self.assertRaises(ValueError):strict_delta(np.array([.80,2]),np.array([1,1]),.03,.03)
