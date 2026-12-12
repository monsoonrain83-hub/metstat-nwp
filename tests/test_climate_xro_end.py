import ast, unittest
from pathlib import Path
from unittest.mock import Mock
from types import SimpleNamespace
tree=ast.parse((Path(__file__).resolve().parents[1]/'xro_forecast.py').read_text())
defs=[v for v in tree.body if isinstance(v,ast.FunctionDef) and v.name=='confirm_xro_publication']
g={'OUT':{'nino':('nino34_xro',),'iod':('dmi_xro',)}}
exec(compile(ast.Module(body=defs,type_ignores=[]),'<fixture>','exec'),g)
fn=g['confirm_xro_publication']; a=SimpleNamespace(host='https://example.invalid/online',key='fixture')
expected={'nino34_xro','dmi_xro'}
def rep(code,value):return SimpleNamespace(status_code=code,json=lambda:value)
class Test(unittest.TestCase):
 def test_partial_does_not_finalize(self):
  for sent in [set(),{'dmi_xro'},{'nino34_xro','other'}]:
   req=SimpleNamespace(post=Mock())
   self.assertFalse(fn(a,sent,req)[0]);req.post.assert_not_called()
 def test_complete(self):
  req=SimpleNamespace(post=Mock(return_value=rep(200,{'ok':True})))
  self.assertTrue(fn(a,expected,req)[0]); self.assertEqual(req.post.call_args.args[0],a.host+'/nwp_upload.php?a=idxend')
 def test_exact_success(self):
  for code,val in [(409,{'ok':True}),(200,{'ok':False}),(200,{'ok':1}),(200,[])]:
   req=SimpleNamespace(post=Mock(return_value=rep(code,val)))
   self.assertFalse(fn(a,expected,req)[0])
 def test_does_not_echo_secrets_in_exceptions(self):
  req=SimpleNamespace(post=Mock(side_effect=ValueError(a.key)))
  ok,msg=fn(a,expected,req);self.assertFalse(ok);self.assertNotIn(a.key,msg)
if __name__=='__main__':unittest.main(verbosity=2)
