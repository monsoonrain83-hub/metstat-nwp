from pathlib import Path
from types import SimpleNamespace as Obj
from unittest.mock import Mock
import ast,unittest
H=Path(__file__).resolve().parents[1]
def extract(name, definitions, g=None):
    out=dict(g or {})
    t=ast.parse((H/name).read_text())
    exec(compile(ast.Module([f for f in t.body if isinstance(f,ast.FunctionDef) and f.name in definitions],[]),'<local ack fixtures>','exec'),out)
    return out
class E(Exception):pass
class Test(unittest.TestCase):
    def setUp(self):
        self.log=Mock()
        self.env=extract("indices.py",{"post","publish_period","index_end_ack"}, {"json":__import__('json'),"time":Obj(sleep=lambda q:None),"log":self.log})
        self.a=Obj(host="https://example.invalid/online",key="fake-secret")
    def mock(self,status,doc):
        return Obj(post=Mock(return_value=Obj(status_code=status,json=lambda:doc)),RequestException=E)
    def test_put_exact_ack(self):
        for code,doc,success in [(200,{"ok":True},True),(200,{"ok":1},False),(202,{"ok":True},False),(200,{},False),(200,[],False)]:
            r=self.mock(code,doc)
            self.assertIs(self.env["publish_period"](self.a,"test","y3",b"png",{},r,b'{}'),success)
            self.assertEqual(r.post.call_count,1 if success else 4)
    def test_end_safe_failure(self):
        for code,doc,ok in [(200,{"ok":True},True),(200,{"ok":1},False),(409,{"ok":True},False),(200,[],False)]:
            r=self.mock(code,doc)
            self.assertIs(self.env["index_end_ack"](self.a,r),ok)
            self.assertNotIn(self.a.key,r.post.call_args.args[0])
        self.assertIs(self.env["index_end_ack"](self.a,Obj(post=Mock(side_effect=E(self.a.key)),RequestException=E)),False)
    def test_dry_run_not_network(self):
        self.a.host=None;r= self.mock(200,{})
        self.assertIs(self.env["publish_period"](self.a,"test","y3",b"png",{},r,b'{}'),True)
        self.assertIs(self.env["index_end_ack"](self.a,r),True);r.post.assert_not_called()
    def test_forecast_clients_check_every_batch_and_close(self):
        for f in ["ecmwf_indices.py","mjo_fc.py"]:
            text=(H/f).read_text()
            self.assertIn("if not IX.publish_period(",text)
            self.assertIn("if not IX.index_end_ack(",text)
            self.assertNotIn("idxend&key=",text)
if __name__=="__main__":unittest.main()
