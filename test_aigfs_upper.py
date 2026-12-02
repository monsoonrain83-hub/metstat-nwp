import unittest
from official_aigfs_upper import z500_range
class IndexTests(unittest.TestCase):
    def test_exact_record(self):
        text='1:0:d=2026120200:HGT:400 mb:24 hour fcst:\n2:200:d=2026120200:HGT:500 mb:24 hour fcst:\n3:450:d=2026120200:HGT:600 mb:24 hour fcst:'
        self.assertEqual(z500_range(text),(200,449))
        with self.assertRaises(ValueError):z500_range(text.replace('500 mb','700 mb'))
        with self.assertRaises(ValueError):z500_range(text.replace('400 mb','500 mb'))
