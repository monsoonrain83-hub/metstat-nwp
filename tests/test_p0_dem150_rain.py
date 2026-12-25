import unittest
import numpy as np
from dem150_conservation import project
class Guards(unittest.TestCase):
    def setUp(self):
        self.lon=np.linspace(1.1,1.9,40);self.lat=np.linspace(1.9,1.1,40)
        self.base=np.ones((40,40),np.float32);self.mask=np.ones((40,40),bool);self.mask[:3]=False
        self.initial=self.base.copy();self.initial[self.mask]=1.1
        self.kw=dict(dx=.25,dy=.25,lo0=0.,la0=0.,source_shape=(16,16))
    def call(self,**changes):return project(self.base,self.initial,self.mask,self.lon,self.lat,**(self.kw|changes))
    def test_fail_closed_limits(self):
        for changes in [{'maxiter':601},{'eps':.001},{'max_overlap':1_000_001},{'max_coeff':4_000_001},{'max_overlap':1},{'source_shape':(2,2)},{'source_shape':(5000,5000)},{'dx':.01}]:
            with self.subTest(changes=changes):self.assertRaises(ValueError,self.call,**changes)
    def test_fail_closed_arrays(self):
        for bad in [np.nan,0.,-1.]:
            self.initial[4,4]=bad
            with self.subTest(bad=bad):self.assertRaises(ValueError,self.call)
        self.initial[4,4]=1.1;self.initial[0,0]=1.2;self.assertRaises(ValueError,self.call)
    def test_geometry_and_outside(self):
        out,m,_=self.call();self.assertLessEqual(m['float32_residual_max'],1e-4);self.assertTrue(np.array_equal(out[~self.mask],self.base[~self.mask]));self.assertGreater(out.min(),0)
        self.lon[2]+=.001;self.assertRaises(ValueError,self.call)
    def test_float32_residual_guard(self):
        with self.assertRaises(ValueError):self.call(maxiter=1,eps=1e-9)
    def test_fortran_input(self):
        self.initial[self.mask]=1+np.random.default_rng(2).uniform(-.2,.2,int(self.mask.sum())).astype(np.float32)
        self.base=np.asfortranarray(self.base);self.initial=np.asfortranarray(self.initial)
        out,m,_=self.call();self.assertTrue(out.flags.c_contiguous);self.assertTrue(np.array_equal(out[~self.mask],self.base[~self.mask]));self.assertGreater(m['retained_fraction'],0)

from types import SimpleNamespace as Obj
from test_p0_dem150_scope import module
class Pair(unittest.TestCase):
    def test_finite_pair_and_scope(self):
        m=module(RAIN_MODELS='ecmwf',REGIONS='fars')
        src=Obj(dom='ecmwf_ifs025',i0=0,j0=0,i1=6,j1=6)
        st=Obj(model='ecmwf',srcs={'main':src})
        ij=np.array([[[1.1,1.1],[2.9,2.9]],[[1.1,2.9],[1.1,2.9]]]);r=Obj(key='fars',_dem150=object(),idx=lambda s:ij)
        p=np.ones((6,6),np.float32);s=p*.5
        self.assertTrue(m.rain_pair_ready(st,r,p,s))
        s[5,5]=2.;self.assertTrue(m.rain_pair_ready(st,r,p,s)) # irrelevant donor outside full output
        s[2,2]=2.;self.assertFalse(m.rain_pair_ready(st,r,p,s))
        s[2,2]=np.nan;self.assertFalse(m.rain_pair_ready(st,r,p,s))
        s[2,2]=.5;p[2,2]=-.1;self.assertFalse(m.rain_pair_ready(st,r,p,s))
        p[2,2]=1.;st.srcs['hires']=src;self.assertFalse(m.rain_pair_ready(st,r,p,s))
        del st.srcs['hires'];r.key='iran';self.assertFalse(m.rain_pair_ready(st,r,p,s))
    def test_default_products_off(self):
        m=module(RAIN_MODELS='ecmwf',REGIONS='fars');self.assertFalse(m.RAIN_PRODUCTS)

if __name__=='__main__':unittest.main()
