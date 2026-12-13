"""Execute the PHP storage contract in disposable directories; no HTTP or credentials."""
import concurrent.futures
from datetime import datetime,timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from seasonal_versioned_pack import INDEX,build,encode_manifest
from test_seasonal_versioned_pair import NOW,fixture

PHP=os.environ.get('PHP_BIN') or shutil.which('php')
SCRIPT=Path(__file__).with_name('tests')/'seasonal_pair_guard_cli.php'

@unittest.skipUnless(PHP,'Native PHP is required for real filesystem locking')
class Guard(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir=Path(self.tmp.name)/'store'
        self.dir.mkdir()
    def post(self,name,body,match=None,none=None):
        c=subprocess.run([PHP,'-n',str(SCRIPT),str(self.dir),name,match or '-',none or '-',str(int(NOW.timestamp()))],
                         input=body,check=True,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=8)
        return json.loads(c.stdout)
    def put(self,files):
        for n,b in files.items():
            self.assertEqual(self.post(n,b,none='*')['status'],200)
    def plan(self,v=1,minute=2):
        return build(fixture(value=v,minute=minute),NOW)
    def tag(self):
        return f'"{sha256((self.dir/INDEX).read_bytes()).hexdigest()}"'
    def install(self,v=1,minute=2):
        data,m=self.plan(v,minute)
        self.put(data)
        ok=self.post(INDEX,encode_manifest(m),none='*')
        self.assertEqual(ok['status'],200,ok)
        return data,m
    def test_unconditional_index_never_changes_an_existing_or_empty_store(self):
        f,m=self.plan(); self.put(f)
        self.assertEqual(self.post(INDEX,encode_manifest(m))['status'],428)
        self.assertFalse((self.dir/INDEX).exists())
    def test_missing_second_file_never_switches_pointer(self):
        self.install()
        expected=self.tag()
        new,m=self.plan(2,3)
        a=next(n for n in new if n.startswith('sfcov1_prcp_'))
        self.put({a:new[a]})
        self.assertEqual(self.post(INDEX,encode_manifest(m),match=expected)['status'],422)
        self.assertEqual(self.tag(),expected)
    def test_conflict_when_two_real_php_processes_try_same_expected_pointer(self):
        first,_=self.install()
        before=self.tag()
        p2,m2=self.plan(2,3);p3,m3=self.plan(3,4)
        self.put(p2|p3)
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            responses=list(pool.map(lambda m:self.post(INDEX,encode_manifest(m),match=before),(m2,m3)))
        self.assertEqual(sorted(r['status'] for r in responses),[200,412])
        actual=json.loads((self.dir/INDEX).read_bytes())
        self.assertTrue(actual in [m2,m3])
        self.assertEqual({x for x in first if (self.dir/x).exists()},set(first))
    def test_millisecond_rollback_is_rejected_even_with_the_current_pointer(self):
        def packs(value, milliseconds):
            data={}
            for k,b in fixture(value=value,minute=5).items():
                p=json.loads(b);p['built']=NOW.replace(minute=5,microsecond=milliseconds*1000).isoformat()
                data[k]=json.dumps(p).encode()
            return build(data,NOW)
        a,ma=packs(3,900); z,mz=packs(2,100)
        self.put(a|z)
        self.assertEqual(self.post(INDEX,encode_manifest(ma),none='*')['status'],200)
        before=self.tag()
        self.assertEqual(self.post(INDEX,encode_manifest(mz),match=before)['code'],'generation-rollback')
        self.assertEqual(self.tag(),before)
    def test_idempotent_write_retains_immutable_object_and_pointer(self):
        data,old=self.install()
        n=min(data)
        self.assertEqual(self.post(n,data[n],none='*')['code'],'identical-pack')
        self.assertEqual(self.post(INDEX,encode_manifest(old),match=self.tag())['code'],'identical-pointer')
        self.assertEqual(self.post(INDEX,encode_manifest(old),none='*')['status'],412)
    def test_new_issuance_cannot_reference_another_issuance_files(self):
        data,m=self.install()
        before=self.tag()
        m['issued']='2026-12-09T00:00:00+00:00'
        self.assertEqual(self.post(INDEX,encode_manifest(m),match=before)['status'],422)
        self.assertEqual(self.tag(),before)
    def test_malformed_period_leaves_the_pointer_intact(self):
        self.install();before=self.tag()
        data,m=self.plan(3,4);self.put(data)
        m['months'][0]=999
        self.assertEqual(self.post(INDEX,encode_manifest(m),match=before)['status'],422)
        self.assertEqual(self.tag(),before)
    def test_legacy_names_are_not_part_of_this_guard(self):
        self.assertEqual(self.post('sfc_idx.json',b'{"fixture":true}',none='*')['code'],'invalid-scope')
        self.assertFalse((self.dir/'sfc_idx.json').exists())

if __name__=='__main__':unittest.main()
