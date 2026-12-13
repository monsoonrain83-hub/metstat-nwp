import copy
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
import tempfile
import unittest

from seasonal_gallery_pack import (GALLERY_KINDS, gallery_needs_rebuild,
                                   result_pair_fingerprint, validate_gallery, verify_gallery_inputs)
from sfc_gallery import commit_gallery

NOW = datetime(2026, 12, 13, tzinfo=timezone.utc)
SOURCE = {'issued':'2026-12-08T05:11:24Z','fc':{'start':[2026,12]}}
SOURCE_SHA = '1'*64
FIXTURE_PAIR_SHA = '2'*64

def bundle(root=None):
    products = {}
    for lang in ('fa', 'en'):
        products[lang] = {}
        for par in ('prcp', 'tmean'):
            rows = []
            for i in range(5):
                date = i + 1
                month = {'t': 1053+i, 'label':f'{lang}-{par}-{date}',
                         'validUntil':f'2027-{date:02d}-05T00:00:00Z', 'maps':{}}
                for kind in GALLERY_KINDS:
                    record = json.dumps({'png':'test-payload', 'lang':lang, 'par':par,
                                         't':1053+i, 'kind':kind}).encode()
                    name = 'g_' + hashlib.sha256(record).hexdigest()[:32]
                    if root is not None:
                        (root/(name+'.json')).write_bytes(record)
                    month['maps'][kind] = name
                rows.append(month)
            products[lang][par] = rows
    return {'version':1, 'image_contract':1, 'run':[2026,12], 'source_sha256':SOURCE_SHA, 'result_pair_sha256':FIXTURE_PAIR_SHA,
            'issued':SOURCE['issued'], 'built':'2026-12-12T21:19:10Z', 'products':products}

class Contract(unittest.TestCase):
    def test_accept_complete(self):
        c = bundle()
        self.assertEqual(260, len(validate_gallery(c, now=NOW)))
        self.assertFalse(gallery_needs_rebuild(c, SOURCE, SOURCE_SHA, NOW, result_pair_hash=FIXTURE_PAIR_SHA))

    def test_duplicate_live_shape_triggers_build_even_when_every_timestamp_matches(self):
        c = bundle()
        for s in c['products'].values():
            for rows in s.values():
                same = rows[0]['maps']['c']
                for r in rows:
                    r['maps'] = dict.fromkeys(GALLERY_KINDS, same)
        with self.assertRaisesRegex(ValueError, 'Duplicate'):
            validate_gallery(c, now=NOW)
        self.assertTrue(gallery_needs_rebuild(c, SOURCE, SOURCE_SHA, NOW, result_pair_hash=FIXTURE_PAIR_SHA))

    def test_expired_missing_malformed_and_cross_language(self):
        cases = []
        for n in range(8):
            c=bundle()
            r = c['products']['fa']['prcp'][0]
            if n==0: del r['maps']['mean']
            if n==1: r['t'] -= 1
            if n==2: r['validUntil'] = '2026-01-01T12:00:00Z'
            if n==3: r['maps']['c'] = [r['maps']['c']]
            if n==4: del c['image_contract']
            if n==5: r['maps'] = None
            if n==6: c['products']['en']['tmean'][0]['maps']['c'] = r['maps']['c']
            if n==7: c['built'] = '???'
            cases.append(c)
        self.assertTrue(all(gallery_needs_rebuild(c, SOURCE, SOURCE_SHA, NOW, result_pair_hash=FIXTURE_PAIR_SHA) for c in cases))

    def test_never_switch_before_complete_preflight(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); c = bundle(root)
            target = root / (next(iter(validate_gallery(c)))+'.json')
            target.write_text('{}')
            published = []
            with self.assertRaisesRegex(ValueError, 'content address'):
                commit_gallery(root, c, lambda:None, lambda name,x:published.append(name))
            self.assertFalse(published)

    def test_never_switch_if_any_image_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); c = bundle(root)
            published=[]
            def simulated_host(name, data):
                if len(published) == 5: raise OSError('fixture network error')
                published.append(name)
            with self.assertRaises(OSError):
                commit_gallery(root, c, lambda:None, simulated_host)
            self.assertEqual(5, len(published))
            self.assertNotIn('gallery_latest.json', published)

    def test_never_switch_if_source_changes_during_upload(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); c = bundle(root)
            published=[]
            def verify():
                if published: raise RuntimeError('fixture source advanced')
            with self.assertRaisesRegex(RuntimeError, 'source advanced'):
                commit_gallery(root, c, verify, lambda name,x:published.append(name))
            self.assertEqual(260, len(published))
            self.assertNotIn('gallery_latest.json', published)

    def test_complete_gallery_without_matching_result_pair_must_rebuild(self):
        c = bundle()
        self.assertTrue(gallery_needs_rebuild(c, SOURCE, SOURCE_SHA, NOW, result_pair_hash='3'*64))
        del c['result_pair_sha256']
        self.assertTrue(gallery_needs_rebuild(c, SOURCE, SOURCE_SHA, NOW, result_pair_hash=FIXTURE_PAIR_SHA))

    @staticmethod
    def result_pair():
        return {p: dict(ver=3, par=p, issued=SOURCE['issued'], built='2026-12-12T21:00:00Z',
                        method="current", T=[dict(t=1053+i, pts=[[35.2, 54.2, 2.5]]) for i in range(5)])
                for p in ('prcp','tmean')}

    def test_clock_only_change_does_not_rebuild_but_real_values_or_method_do(self):
        pair = self.result_pair()
        expected = result_pair_fingerprint(pair, SOURCE['issued'])
        pair['tmean']['built'] = '2026-12-13T01:00:00Z'
        self.assertEqual(expected, result_pair_fingerprint(pair, SOURCE['issued']))
        pair['tmean']['method'] = 'corrected'
        self.assertNotEqual(expected, result_pair_fingerprint(pair, SOURCE['issued']))
        pair['tmean']['method'] = 'current'
        pair['prcp']['T'][2]['pts'][0][-1] = -2.5
        self.assertNotEqual(expected, result_pair_fingerprint(pair, SOURCE['issued']))

    def test_mixed_issuance_or_horizon_is_not_a_pair(self):
        pair = self.result_pair()
        pair['tmean']['T'] = [dict(t=x['t']+1, pts=x['pts']) for x in pair['tmean']['T']]
        with self.assertRaisesRegex(ValueError, 'different months'):
            result_pair_fingerprint(pair, SOURCE['issued'])
        pair = self.result_pair()
        pair['tmean']['issued'] = '2026-12-10T00:00:00Z'
        with self.assertRaisesRegex(ValueError, 'mismatched'):
            result_pair_fingerprint(pair, SOURCE['issued'])
        del pair['tmean']
        with self.assertRaisesRegex(ValueError, 'Both'):
            result_pair_fingerprint(pair, SOURCE['issued'])

    def test_real_pair_change_with_inputs_unchanged_preserves_previous_gallery(self):
        with tempfile.TemporaryDirectory() as tmp:
            pair = self.result_pair()
            root = Path(tmp)
            c = bundle(root)
            c['result_pair_sha256'] = result_pair_fingerprint(pair, SOURCE['issued'])
            read_source = lambda: b"frozen forecast inputs"
            verified = lambda: verify_gallery_inputs(
                read_source, lambda name: json.dumps(pair[name.removeprefix('sfc_result_').removesuffix('.json')]).encode(),
                hashlib.sha256(read_source()).hexdigest(), c['result_pair_sha256'], SOURCE['issued'])
            published = []
            def write(name, data):
                published.append(name)
                if len(published) == 2:
                    pair['tmean']['T'][2]['pts'][0][-1] = 8.5
            with self.assertRaisesRegex(RuntimeError, 'Forecast results changed'):
                commit_gallery(root, c, verified, write)
            self.assertEqual(260, len(published))
            self.assertNotIn('gallery_latest.json', published)

    def test_missing_public_pair_cannot_mark_gallery_current(self):
        self.assertTrue(gallery_needs_rebuild(bundle(), SOURCE, SOURCE_SHA, NOW, result_pair_hash=None))

    def test_260_verified_objects_then_catalog(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); c = bundle(root)
            published=[]
            commit_gallery(root, c, lambda:None, lambda name,x:published.append(name))
            self.assertEqual(261, len(set(published)))
            self.assertEqual('gallery_latest.json', published[-1])

if __name__ == '__main__':
    unittest.main()
