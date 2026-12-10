"""Hermetic contract tests for the partially successful global matrix."""
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import unittest
from PIL import Image
from pack_global_products import MODEL_LICENSE, SOURCE_RESOLUTION
from rehearse_world_release import NoFreshCycle, rehearse

DOMAINS = dict(ecmwf='ecmwf_ifs025', gem='cmc_gem_gdps', gfs='ncep_gfs025',
               icon='dwd_icon', ukmo='ukmo_global_deterministic_10km')
OLD = ('2026-12-07T12:00:00Z','2026-12-08T12:00:00Z')
NEW = ('2026-12-10T12:00:00Z','2026-12-11T12:00:00Z')
FILE = '2026121112'

class RecoveryContract(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        top=Path(tmp.name)
        self.art=top/'input'; self.art.mkdir()
        self.old=top/'previous'; self.old.mkdir()
        self.out=top/'output'; self.meta={}
        for m,domain in DOMAINS.items():
            folder=self.old/m; folder.mkdir()
            raster=folder/'t2m.webp'
            Image.effect_noise((720,361),35).convert('RGB').save(raster,quality=75)
            field=dict(file=m+'/t2m.webp',logical_model=m,field_source_domain=domain,
                       nominal_resolution=SOURCE_RESOLUTION[domain],units='°C',lead_hours=24,
                       init_utc=OLD[0],valid_utc=OLD[1],width=720,height=361,
                       source_grid=[720,361],source_grid_origin=[-180,-90],
                       source_grid_spacing=[.5,.5],finite_fraction=1.,sha256=sha256(raster.read_bytes()).hexdigest())
            self.meta[m]=dict(model=m,schema=2,mock=False,full_globe=True,source_license=MODEL_LICENSE[m],
                             projection='EPSG:4326 equirectangular',bbox_wgs84=[-180,-90,180,90],
                             init_utc=OLD[0],valid_utc=OLD[1],fields=dict(t2m=field))
        (self.old/'catalog.json').write_text(json.dumps(dict(schema=1,mock=False,complete=True,models=self.meta)))
    def artifact(self,m,attempt=2):
        folder=self.art/f'world-{m}-42-{attempt}'; folder.mkdir()
        name=f'{m}_t2m_{FILE}.webp'
        (folder/name).write_bytes((self.old/m/'t2m.webp').read_bytes())
        data=deepcopy(self.meta[m]); data.update(init_utc=NEW[0],valid_utc=NEW[1])
        data['fields']['t2m'].update(file=name,init_utc=NEW[0],valid_utc=NEW[1])
        (folder/'manifest.json').write_text(json.dumps(data))
    def test_latest_verified_siblings_without_relabeling_retained_icon(self):
        for m in set(DOMAINS)-{'icon'}: self.artifact(m)
        c=rehearse(self.art,self.old,self.out,42,attempt=2)
        self.assertEqual(c['retained_models'],['icon'])
        self.assertEqual(c['models']['icon']['init_utc'],OLD[0])
        self.assertEqual(c['models']['gfs']['init_utc'],NEW[0])
        self.assertEqual((self.old/'icon/t2m.webp').read_bytes(),(self.out/'icon/t2m.webp').read_bytes())
    def test_matrix_success_demands_every_artifact(self):
        self.artifact('gfs')
        with self.assertRaisesRegex(ValueError,'successful matrix artifacts are missing'):
            rehearse(self.art,self.old,self.out,42,attempt=2,require_all=True)
        self.assertFalse(self.out.exists())
    def test_cannot_mix_attempts(self):
        self.artifact('gfs',attempt=1)
        with self.assertRaisesRegex(ValueError,'unexpected artifact'):
            rehearse(self.art,self.old,self.out,42,attempt=2)
    def test_no_fresh_artifacts_remains_unchanged(self):
        with self.assertRaises(NoFreshCycle):
            rehearse(self.art,self.old,self.out,42,attempt=2)
        self.assertFalse(self.out.exists())

if __name__=='__main__':
    unittest.main()
