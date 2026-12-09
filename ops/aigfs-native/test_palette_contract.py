import hashlib
import json
import shutil
import unittest

from palette_contract import encode_scales, object_parts, reviewed_digests

SCALES = {
    'pr_h24': {'c': ['#f0f0f0','#b4d7ff'], 'e': [0.1, 0.5], 'lo': 0, 'hi': 0.5},
    'temp': {'c': ['#ff46f8','#f627eb'], 'e': [37.33, 38.67], 'lo': -54, 'hi': 52},
    'z500a': {'c': ['#4d3d90','#534497'], 'e': [-40, -30], 'lo': -40, 'hi': 40},
}

@unittest.skipUnless(shutil.which('php'), 'PHP CLI unavailable')
class TestPaletteContract(unittest.TestCase):
    def catalog(self, profile, scales=SCALES):
        body = encode_scales(scales, profile)
        return ('{"items":[{"scales":{"temp":7}}],"scales":{'+
                ','.join(json.dumps(k)+':'+v for k,v in body.items())+'}}').encode()

    def test_real_float_profiles_distinct(self):
        for precision in (-1,17):
            b = self.catalog(precision)
            pk, result = reviewed_digests(b, SCALES)
            self.assertEqual(pk, precision)
            self.assertEqual(result['pr_h24'],
                             hashlib.sha256(encode_scales(SCALES,precision)['pr_h24'].encode()).hexdigest())
        self.assertNotEqual(reviewed_digests(self.catalog(-1),SCALES)[1]['temp'],
                            reviewed_digests(self.catalog(17),SCALES)[1]['temp'])

    def test_abort_when_range_differs(self):
        wrong = {**SCALES, 'temp': {**SCALES['temp'], 'hi': 53}}
        with self.assertRaisesRegex(ValueError,'disagrees'):
            reviewed_digests(self.catalog(17),wrong)

    def test_abort_when_profile_ambiguous(self):
        integer = {'c': ['#ffffff'], 'e': [1], 'lo': 0, 'hi': 1}
        b = self.catalog(17, {'temp':integer, 'pr_h24':integer})
        with self.assertRaisesRegex(ValueError,'ambiguous'):
            reviewed_digests(b,{})

    def test_raw_scales_ignore_nested_spoof(self):
        self.assertEqual(object_parts('{"items":[{"scales":{"bad":true}}],"scales":{"ok":2}}')
                          ['scales'], '{"ok":2}')
        with self.assertRaisesRegex(ValueError,'duplicate'):
            object_parts('{"scales":{},"scales":{}}')

if __name__=='__main__':
    unittest.main()
