from xro_realtime import _download_ersst, ERSST_URL
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from types import SimpleNamespace
class Timeout(Exception): pass
class ConnectionError(Exception): pass
class ChunkedEncodingError(Exception): pass
requests=SimpleNamespace(exceptions=SimpleNamespace(Timeout=Timeout,ConnectionError=ConnectionError,ChunkedEncodingError=ChunkedEncodingError))
from unittest.mock import Mock
GOOD=b'CDF\x02'+b'12345678'
class Reply:
    def __init__(self,status,body=b'',headers=None): self.status_code=status;self.body=body;self.headers=headers or {}
    def __enter__(self): return self
    def __exit__(self,*a): pass
    def iter_content(self,chunk_size):return iter((self.body[:4],self.body[4:]))
class Test(unittest.TestCase):
    def run_case(self,outcomes,expected_calls,error=None,**opts):
        with TemporaryDirectory() as d:
            target=Path(d)/'sst.nc'; get=Mock(side_effect=outcomes); client=Mock(get=get,exceptions=requests.exceptions); delay=Mock()
            if error:
                with self.assertRaisesRegex(*error):
                    _download_ersst(target,client,sleeps=delay,**opts)
                self.assertFalse(target.exists())
            else:
                _download_ersst(target,client,sleeps=delay,**opts)
                self.assertEqual(target.read_bytes(),GOOD)
            self.assertEqual(get.call_count,expected_calls)
            self.assertFalse(target.with_suffix('.nc.part').exists())
            self.assertTrue(all(c.args==(ERSST_URL,) and c.kwargs['stream'] for c in get.call_args_list))
    def test_real_504_then_valid(self): self.run_case([Reply(504),Reply(200,GOOD)],2)
    def test_timeout_then_valid(self): self.run_case([requests.exceptions.Timeout('test'),Reply(200,GOOD)],2)
    def test_transient_exhaustion(self): self.run_case([Reply(504)]*3,3,(RuntimeError,'3 attempts'))
    def test_hard_fail(self): self.run_case([Reply(404)],1,(ValueError,'404'))
    def test_proxy_html(self): self.run_case([Reply(200,b'<html>error')],1,(ValueError,'non-NetCDF'))
    def test_short_truncated(self): self.run_case([Reply(200,GOOD,{'Content-Length':'100'})]*3,3,(RuntimeError,'incomplete'))
    def test_partial_confusion(self): self.run_case([Reply(206,GOOD)],1,(ValueError,'complete 200'))
    def test_cap(self): self.run_case([Reply(200,GOOD)],1,(ValueError,'size limit'),max_bytes=8)
if __name__=='__main__':unittest.main(verbosity=2)
