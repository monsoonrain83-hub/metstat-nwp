import ast, hashlib, os, sys, tempfile, types, unittest
from pathlib import Path
from unittest.mock import patch

code=Path(os.environ.get("IFS_PRODUCER","nwp_maps.py")).read_text()
tree=ast.parse(code)
node=next(n for n in tree.body if isinstance(n,ast.ClassDef) and n.name=='S3Source')
methods=[n for n in node.body if isinstance(n,ast.FunctionDef) and n.name=='_open']
clazz=ast.ClassDef(name='S3Source',bases=[],keywords=[],body=methods,decorator_list=[])
block=ast.fix_missing_locations(ast.Module(body=[clazz],type_ignores=[]))
ns={'os':os};exec(compile(block,'candidate_s3_source','exec'),ns)

class FakeFile:
    def __init__(self, cache, path): self.cache=Path(cache); self.closed=False; self.name=hashlib.sha256(path.encode()).hexdigest()
    def close(self): self.closed=True

class Scenario:
    def __init__(self): self.incoming=b'not-ready'; self.calls=[]
    def open(self,path,blockcache,**__):
        p=Path(blockcache['cache_storage']);p.mkdir(parents=True,exist_ok=True)
        of=FakeFile(p,path);self.calls.append(of);return of
    def reader(self,of):
        m=of.cache/of.name
        if not m.exists(): m.write_bytes(self.incoming)
        if m.read_bytes()!=b'ready': raise ValueError('Not an OM file')
        return object()

class PrivateCache(unittest.TestCase):
    def test_repaired_exact_frame_retries_fresh_and_discards_failed_cache(self):
        with tempfile.TemporaryDirectory() as root, patch.object(tempfile,'tempdir',root):
            flow=Scenario(); cl=ns['S3Source']();cl.dom='ecmwf_ifs'
            with patch.dict(sys.modules,{'fsspec':types.SimpleNamespace(open=flow.open),'omfiles':types.SimpleNamespace(OmFileReader=flow.reader)}):
                with self.assertRaisesRegex(ValueError,'Not an OM file'):cl._open('openmeteo/example.OM')
                self.assertTrue(flow.calls[0].closed)
                self.assertFalse(flow.calls[0].cache.exists())
                flow.incoming=b'ready'
                _,good=cl._open('openmeteo/example.OM')
                self.assertNotEqual(Path(good),flow.calls[0].cache)

    def test_another_grid_does_not_change_its_cache(self):
        with tempfile.TemporaryDirectory() as root, patch.object(tempfile,'tempdir',root):
            flow=Scenario();flow.incoming=b'ready';cl=ns['S3Source']();cl.dom='gfs_global'
            with patch.dict(sys.modules,{'fsspec':types.SimpleNamespace(open=flow.open),'omfiles':types.SimpleNamespace(OmFileReader=flow.reader)}):
                a=cl._open('openmeteo/example.OM')[1]; b=cl._open('openmeteo/other.OM')[1]
                self.assertEqual(a,b); self.assertTrue(a.endswith('/omcache/gfs_global'))

    def test_ecmwf_cache_scope_cannot_delete_another_simultaneous_reader(self):
        with tempfile.TemporaryDirectory() as root, patch.object(tempfile,'tempdir',root):
            flow=Scenario();flow.incoming=b'ready';cl=ns['S3Source']();cl.dom='ecmwf_ifs025'
            with patch.dict(sys.modules,{'fsspec':types.SimpleNamespace(open=flow.open),'omfiles':types.SimpleNamespace(OmFileReader=flow.reader)}):
                _,healthy=cl._open('openmeteo/healthy.OM')
                flow.incoming=b'not-ready'
                with self.assertRaisesRegex(ValueError,'Not an OM file'):cl._open('openmeteo/recovering.OM')
                self.assertTrue(Path(healthy,flow.calls[0].name).is_file())
