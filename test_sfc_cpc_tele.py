import unittest

from sfc_build import parse_tele

# Selected official NOAA CPC rows. Adjacent fixed-width fields are intentional.
HEADER = 'yyyy mm   NAO   EA    WP   EP/NP  PNA  EA/WR  SCA   TNH   POL  PT    Expl. Var.'
JAN = '1950  1   0.56 -2.71 -1.69  0.91 -3.65  2.29  0.78  0.55 -0.71-99.90   86.0'
MAR = '1950  3  -0.78  0.82 -0.38 -0.02 -0.06 -1.80 -0.22-99.90  0.78-99.90   54.3'
DEC = '1950 12  -1.03 -2.48  0.07-99.90 -0.28 -2.31  0.77 -0.94  0.74-99.90   89.4'
NOV2026 = '2026 11   0.07  1.31  1.64 -0.03  2.30  0.71 -0.79-99.90 -1.53-99.90   82.0'


class TestCpcTele(unittest.TestCase):
    def test_adjacent_values_never_shift_columns(self):
        table = '\n'.join((HEADER, JAN, MAR, DEC, NOV2026))
        self.assertEqual(parse_tele(table, 'POL', 924)[922], -1.53)
        self.assertEqual(parse_tele(table, 'POL', 12)[0], -0.71)
        self.assertEqual(parse_tele(table, 'POL', 12)[2], 0.78)
        self.assertEqual(parse_tele(table, 'POL', 12)[11], 0.74)
        self.assertEqual(parse_tele(table, 'WP', 12)[11], 0.07)
        self.assertEqual(parse_tele(table, 'PNA', 12)[11], -0.28)
        self.assertEqual(parse_tele(table, 'SCA', 12)[2], -0.22)

    def test_declared_missing_is_none_and_never_variance(self):
        table = '\n'.join((HEADER, MAR, DEC))
        self.assertIsNone(parse_tele(table, 'TNH', 12)[2])
        self.assertIsNone(parse_tele(table, 'EP/NP', 12)[11])
        self.assertIsNone(parse_tele(table, 'PT', 12)[2])
        self.assertIsNone(parse_tele(table, 'POL', 12)[1])

    def test_malformed_or_duplicate_rows_abort(self):
        for broken in (MAR[:40], MAR.replace('1950  3', '1950 13'),
                       MAR[:20] + 'x' + MAR[21:], MAR + '\n' + MAR):
            with self.subTest(broken=broken), self.assertRaises(ValueError):
                parse_tele(HEADER + '\n' + broken, 'POL', 12)
        with self.assertRaises(ValueError):
            parse_tele('changed header\n' + MAR, 'POL', 12)


if __name__ == '__main__':
    unittest.main()
