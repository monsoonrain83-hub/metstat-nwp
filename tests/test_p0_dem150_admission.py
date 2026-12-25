"""No network: exact PNG marker validation, fresh-run and resume admission."""
import io,json,unittest
from types import SimpleNamespace as Obj
from PIL import Image
from test_p0_dem150_scope import module,BASE

def png(rid='2026122600',valid='2026122603',gate='dem150-canary-v1',dem='dem150-v1',**patch):
    fields=dict(r=rid,t=valid,m='ECMWF 28km',p='t2m',g='fars',dg=gate,dv=dem);fields.update(patch)
    x=json.dumps(fields,separators=(',',':')).encode();x=b'MS2'+len(x).to_bytes(2,'big')+x
    im=Image.new('RGB',(760,760),'white');px=im.load()
    for i,n in enumerate(n for b in x for n in (b>>4,b&15)):
        px[i%760,758+i//760]=(16*n+8,0x3c,(16*n+8)^0xa5)
    f=io.BytesIO();im.save(f,format='PNG');return f.getvalue()
class Admission(unittest.TestCase):
    def setUp(self):
        self.m=module(**BASE);self.st=Obj(model='ecmwf',run='2026122600');self.region=Obj(key='fars',_dem150=object());self.host='https://wtafkik.ir/online';self.calls=[];self.log=[]
    def get(self,u):
        self.calls.append(u);v=u[-14:-4];return png(valid=v)
    def admit(self,have=None,**kw):
        x=dict(st=self.st,region=self.region,host=self.host,reply={'run':'2026122600','have':have or []},force=False,log=self.log.append,getter=self.get);x.update(kw);return self.m.admit_hosted(**x)
    def test_fresh(self):
        self.assertTrue(self.admit(['iran/t2m_2026122603.png','fars/p6_2026122606.png']));self.assertFalse(self.calls)
    def test_old_or_ambiguous(self):
        for kw in (dict(force=True),dict(host='https://not-wtafkik.ir/online'),dict(reply={}),dict(reply={'run':'2026122518','have':[]}),dict(reply={'run':'2026122600','have':None}),dict(reply={'run':'2026122600','have':[1]}),dict(region=None),dict(st=Obj(model='ecmwf9',run='2026122600')),dict(st=Obj(model='ecmwf',run='2026122518'))):
            self.assertFalse(self.admit(**kw))
        self.assertFalse(self.admit(['fars/t2m_bad.png']));self.assertFalse(self.calls)
    def test_resume(self):
        self.assertTrue(self.admit(['fars/t2m_2026122603.png','fars/t2m_2026122606.png','fars/t2m_2026122609.png']));self.assertEqual(len(self.calls),2)
        self.assertTrue(self.calls[0].endswith('2026122603.png'));self.assertTrue(self.calls[1].endswith('2026122609.png'))
    def test_legacy_and_corrupt(self):
        for bad in (b'not PNG',png(gate=None),png(valid='2026122512'),png(rid='2026122518'),png(p='t2mr'),png(m='ICON'),png(dem='unknown')):
            self.assertFalse(self.admit(['fars/t2m_2026122603.png'],getter=lambda u,b=bad:b))
        self.assertTrue(self.admit(['fars/t2m_2026122603.png'],getter=lambda u:png(dem=None))) # admitted fallback metadata, not applied
    def test_scope_zero_network(self):
        self.m=module(TEMP_MODELS='ecmwf',REGIONS='fars',TEMP_PRODUCTS='t2m');self.assertFalse(self.admit());self.assertFalse(self.calls)
    def test_disallowed_st(self):
        self.st._dem150_canary_allowed=False;self.assertFalse(self.m.active(self.st,self.region,'temp','t2m'))
if __name__=='__main__':unittest.main()
