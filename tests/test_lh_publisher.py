import ast
import io
import unittest
from pathlib import Path
from types import SimpleNamespace

import numpy as np
from PIL import Image
import hl_centers as hl


def make_method():
    path = Path(__file__).resolve().parents[1] / 'nwp_maps.py'
    tree = ast.parse(path.read_text())
    nodes = [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == 'make']
    assert len(nodes) == 1
    scope = dict(np=np, z500_clim_at=lambda *_: 5700,
                 z_clim_at=lambda *a: {850: 1450, 700: 2900}[a[-1]],
                 slp_clim_at=lambda *_: 1010)
    exec(compile(ast.Module(body=nodes, type_ignores=[]), str(path), 'exec'), scope)
    return scope['make']


class Centers(unittest.TestCase):
    def test_metadata_preserves_anomaly_and_uses_actual_contour(self):
        make = make_method()
        R = SimpleNamespace(key='me', interp=lambda _, a, order: a)
        st = SimpleNamespace(model='gfs', srcs={'main':SimpleNamespace(hsurf=lambda: np.array([[2000, 0]]))})
        inputs = dict(geopotential_height_500hPa=np.array([[5560, 5870]]),
                      geopotential_height_850hPa=np.array([[1350, 1550]]),
                      geopotential_height_700hPa=np.array([[2800, 3000]]),
                      pressure_msl=np.array([[990, 1020]]))
        for pid, kind, anomaly, absolute in [
            ('z500a', 500, [[-14, 17]], [[556, 587]]),
            ('z850a', 850, [[np.nan, 10]], [[np.nan, 155]]),
            ('z700a', 700, [[-10, 10]], [[280, 300]]),
            ('mslpa', 'msl', [[-20, 10]], [[990, 1020]]),
        ]:
            a, extra = make(None, {'kind':'inst'}, pid, st, {'main':inputs}, R, None, 6, 6)
            self.assertEqual(extra['hl'][0], kind)
            self.assertIs(extra['hl'][1], extra['cont'])
            np.testing.assert_allclose(a, anomaly)
            np.testing.assert_allclose(extra['cont'], absolute)

    def test_europe_2m_temperature_is_native_and_explicitly_enabled(self):
        source=Path(__file__).resolve().parents[1]/'nwp_maps.py'
        tree=ast.parse(source.read_text(encoding='utf-8'))
        node=next(n for n in tree.body if isinstance(n,ast.Assign) and any(isinstance(k,ast.Name) and k.id=='EU_PIDS' for k in n.targets))
        self.assertTrue({'t2m','t2mr'}.issubset(ast.literal_eval(node.value)))
        make=make_method()
        R=SimpleNamespace(key='eu',interp=lambda _,a,order:a)
        st=SimpleNamespace(model='ecmwf', srcs={'main':object()})
        d={'main': {'temperature_2m':np.array([[-6.,8.],[14.,25.]])}}
        for pid in ['t2m','t2mr']:
            value,extra=make(None, {'kind':'inst'},pid,st,d,R,None,0,0)
            np.testing.assert_array_equal(value,d['main']['temperature_2m'])
            self.assertEqual(extra,{})
        self.assertIsNone(make(None, {'kind':'inst'},'t2m',st,{'main':{}},R,None,0,0))

    def test_valid_centres_exported_with_expected_colors_and_transparency(self):
        y, x = np.mgrid[:360,:480]
        a = 1010 - 18*np.exp(-((x-114)**2+(y-180)**2)/1450) + 22*np.exp(-((x-351)**2+(y-180)**2)/1450)
        cs = hl.find_centers(a, 'msl', pxd=12)
        marks = {t:xx for t,xx,*_ in cs}
        self.assertLess(abs(marks['L']-114), 10)
        self.assertLess(abs(marks['H']-351), 10)
        rgba = np.asarray(Image.open(io.BytesIO(hl.encode_layer(cs,480,360))).convert('RGBA'))
        for value in hl.COL.values():
            self.assertTrue(np.any(np.all(rgba==value, axis=-1)))
        self.assertTrue(np.any(rgba[...,3]==0))
        a[120:250,67:166] = np.nan
        a[40,40] = np.inf
        cs = hl.find_centers(a, 'msl', pxd=12)
        self.assertFalse(any(t=='L' and 67<xx<166 for t,xx,*_ in cs))
        self.assertTrue(any(t=='H' and abs(xx-351)<10 for t,xx,*_ in cs))
        self.assertEqual(hl.find_centers(np.full((30,30), np.inf), 'msl'), [])


if __name__=='__main__':
    unittest.main(verbosity=2)
