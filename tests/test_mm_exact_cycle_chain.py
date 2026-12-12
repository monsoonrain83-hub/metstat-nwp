"""No network: drive actual cycle selection and original MM blend with simulated data."""
from io import BytesIO
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch
import unittest
from PIL import Image
import numpy as np
from mm_maps import MMCombiner
from test_mm_exact_cycle import ns,A,B,C,record

class Chain(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        models=['ecmwf','gfs']; model_table={m:dict(name=m,label=m,prov='fixture',hz=384) for m in models}
        override=patch.dict(ns,{'MODELS':model_table}); override.start(); self.addCleanup(override.stop)
        e=ns['Engine'].__new__(ns['Engine']); self.eng=e
        e.state={}; e.sink_only=True; e.regions={'iran':object()}
        e.a=SimpleNamespace(horizon=0,max_steps=0)
        self.events=[]; self.images={}; self.trace=[]
        def call(action,js=None):
            self.trace.append((action,js['model'],js['run']))
            return {'ok':True,'run':js['run'],'have':[]}
        def put(model,run,name,content,meta):
            self.trace.append(('put',model,run))
            self.images[(run,name)]=(content,meta)
        e.up=SimpleNamespace(host=None,call=call,put=put,wait=lambda:None)
        p=dict(models=models,fa='بارش',en='24 h Rain',ord=0,unit='mm',cat='rain',sc='rain',kind='win',h=24)
        def render(region,field,sc,title,vt,run,model,unit,metadata,**kw):
            self.events.append((metadata['r'],metadata['p'],unit,field.copy()))
            stream=BytesIO(); Image.fromarray(np.round(field*3).astype(np.uint8)).save(stream,'PNG'); return stream.getvalue()
        nm=SimpleNamespace(PARAMS={'p24':p},MODELS=model_table,log=lambda *a:None,
                           CATS=[],scales_payload=lambda:{},styles=SimpleNamespace(SC={'rain':{'edges':[0,1]}}),
                           edges_txt=lambda a:'0,1',render=render)
        e.mm=MMCombiner(nm,e,tmp.name)
        self.value={'ecmwf':7.0,'gfs':19.0}; self.inputs={}
        e.pick_dom=lambda m:(SimpleNamespace(exists=lambda *a:True),self.inputs[m])
        def step(st,i,vt,vts):
            data=np.full((2,2),self.value[st.source_id],np.float32)
            e.mm.sink(st.source_id,'iran','p24',st.run,vt,data,{})
            return 0
        def state(mkey,run,srcs): return SimpleNamespace(run=run,srcs=srcs,done_i=-1,source_id=mkey)
        override=patch.dict(ns,{'RunState':state}); override.start(); self.addCleanup(override.stop)
        e.step=step
    def test_prior_12z_decodes_three_products_after_gfs_18z_arrives(self):
        self.inputs={'ecmwf':[record(A,[24])],'gfs':[record(B,[24]),record(A,[24])]}
        self.eng.tick('ecmwf'); self.eng.mm.tick(final=True)
        self.assertFalse(self.images) # No blend until both mandatory exact-cycle sources.
        self.eng.tick('gfs'); self.eng.mm.tick(final=True)
        self.assertEqual({(k[0],v[1]['v']) for k,v in self.images.items()},{('2026121112','2026121212')})
        self.assertEqual({v[1]['s'] for v in self.images.values()},{24})
        self.assertEqual({p for _,p,_,_ in self.events},{'p24','p24mx','p24mn'})
        f={p:field for _,p,unit,field in self.events if unit=='mm'}
        self.assertTrue(np.all(f['p24mx']==19.))
        self.assertTrue(np.all(f['p24mn']==7.))
        self.assertTrue(np.all((f['p24']>7.)&(f['p24']<19.)))
        for data,meta in self.images.values():
            with Image.open(BytesIO(data)) as pic:
                pic.load()
                self.assertEqual((pic.format,pic.size),('PNG',(2,2)))
        self.assertIn(('sync','mm','2026121112'),self.trace)
    def test_equal_valid_time_does_not_mix_different_cycles(self):
        self.inputs={'ecmwf':[record(A,[24])],'gfs':[record(B,[18])]}
        self.eng.tick('ecmwf'); self.eng.tick('gfs'); self.eng.mm.tick(final=True)
        self.assertFalse(self.trace)
        self.inputs['gfs']=[record(C,[12])]
        self.eng.tick('gfs'); self.eng.mm.tick(final=True)
        self.assertFalse(self.trace) # Both fields valid Dec 12 12Z, but different initialization.
