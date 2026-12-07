import io,json,sys,urllib.error,urllib.parse,unittest
from unittest.mock import patch
from sfc_upload import put
class Transport(unittest.TestCase):
 def setUp(self):
  self.host='https://test-host.invalid'
  self.key='test-value-only'
  self.data='{"region":"فارس"}'.encode()
  self.name='sfc_result_prcp.json'
 def test_exact_names_and_transport(self):
  for name in ('sfc_result_prcp.json','sfc_result_tmean.json','sfc_idx.json','era5_iran.json','gallery_latest.json','g_'+'a'*32+'.json'):
   with self.subTest(name=name),patch('urllib.request.build_opener') as make:
    r=make.return_value.open.return_value.__enter__.return_value
    r.status=200;r.read.return_value=json.dumps({'ok':True,'bytes':len(self.data)}).encode()
    self.assertEqual(put(self.host,self.key,name,self.data),(200,'accepted'))
    req=make.return_value.open.call_args.args[0]
    self.assertEqual(req.data,self.data)
    self.assertEqual(req.get_header('X-upload-key'),self.key)
    self.assertEqual(req.get_header('Content-type'),'application/json; charset=utf-8')
    self.assertEqual(urllib.parse.parse_qs(urllib.parse.urlsplit(req.full_url).query),{'a':['sfput'],'name':[name]})
    self.assertIsNone(make.call_args.args[0].redirect_request(None))
    r.read.assert_called_once_with(1025)
 def test_invalid_receipts(self):
  for body in (b'<html>login</html>',b'{"ok":false}',b'{"ok":true}',b'[]',b'{"ok":true,"bytes":true}',b'{"ok":true,"bytes":999}'):
   with self.subTest(body=body),patch('urllib.request.build_opener') as make:
    r=make.return_value.open.return_value.__enter__.return_value
    r.status=200;r.read.return_value=body
    self.assertEqual(put(self.host,self.key,self.name,self.data),(200,'invalid_receipt'))
 def test_failure_does_not_read_server_details(self):
  for code in (301,307,400,403,413,429,500,507):
   with self.subTest(code=code),patch('urllib.request.build_opener') as make:
    make.return_value.open.side_effect=urllib.error.HTTPError(self.host,code,'failure',{},io.BytesIO(b'internal details'))
    self.assertEqual(put(self.host,self.key,self.name,self.data),(code,'http_rejected'))
 def test_bad_args_never_open(self):
  for host,key,name in (('http://test-host.invalid',self.key,self.name),(self.host,'',self.name),(self.host,self.key,'../config.json'),('https://test-host.invalid?x=1',self.key,self.name)):
   with self.subTest(host=host,name=name),patch('urllib.request.build_opener') as make:
    with self.assertRaises(ValueError):put(host,key,name,self.data)
    make.assert_not_called()
 def test_transport_timeout(self):
  with patch('urllib.request.build_opener') as make:
   make.return_value.open.side_effect=TimeoutError()
   self.assertEqual(put(self.host,self.key,self.name,self.data),(0,'transport_failure'))
if __name__=='__main__':unittest.main(verbosity=2)
