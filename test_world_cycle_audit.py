import json
import tempfile
import unittest
from datetime import datetime,timedelta,timezone
from pathlib import Path
from zipfile import ZipFile
from world_cycle_audit import audit,digest
from stage_world_cycle import stage_cycle

RUN=datetime(2026,12,1,6,tzinfo=timezone.utc)
GRID=[1440,721,-180,-90,.25,.25]
DOMAIN='ecmwf_aifs025_single'
QA={'complete_iran_correction':True,'outside_iran_unchanged':True,'unsupported_iran_cells':0}

def fixture(path,lead,run=RUN,missing=False,tamper=False,changed=False):
    e={'schema':1,'boundary_approved':False,'orography_error':None}
    e.update({k:'a'*64 for k in ('boundary_sha256','dem_sha256','orography_sha256','orography_usable_sha256','correction_version_sha256')})
    e['native_intervals']={}
    schedule=[0,6,12,18,24]
    native=list(range(0,lead+1,6))
    pairs=[list(x) for x in zip(native,native[1:])]
    for _,end in pairs:
        t=run+timedelta(hours=end)
        e['native_intervals'][f'precipitation:{end}']={'valid_utc':t.isoformat(),'sha256':('b' if changed and end==6 else 'a')*64,'source_path':f'openmeteo/data_spatial/{DOMAIN}/{run:%Y/%m/%d/%H%M}Z/{t:%Y-%m-%dT%H%M}.om'}
    if missing: del e['native_intervals']['precipitation:6']
    q={'variable':'precipitation','unit':'mm water equivalent','interval_start_hours':0,'interval_end_hours':lead,'native_intervals':pairs,'publication_ready':False,'correction_applied':True,'terrain_qa':QA,'sha256':digest(b'array')}
    s={'model':'aifs','domain':DOMAIN,'init_utc':run.isoformat(),'grid':GRID,'lead_hours':lead,'source_schedule_hours':schedule,'source_metadata_sha256':'a'*64,'boundary_sha256':'a'*64,'source_evidence':e,'publication_ready':False,'products':{'pacc':q}}
    sb=json.dumps(s).encode()
    f={**q,'units':q['unit'],'file':'pacc.webp','sha256':digest(b'image'),'render_variant':'corrected_world'}
    r={'source_manifest_sha256':digest(sb),'model':'aifs','init_utc':s['init_utc'],'lead_hours':lead,'native_grid':GRID,'publication_ready':False,'fields':{'pacc':f}}
    r.update(projection='EPSG:4326',image_order='north_to_south,west_to_east',
             native_cell_bounds=[-180.125,-90.125,179.875,90.125])
    with ZipFile(path,'w') as z:
        z.writestr('stage/manifest.json',sb);z.writestr('rendered/manifest.json',json.dumps(r))
        z.writestr('stage/pacc.npz',b'array');z.writestr('rendered/pacc.webp',b'bad' if tamper else b'image')

class CycleTests(unittest.TestCase):
    def test_two_leads_one_cycle_and_tamper(self):
        with tempfile.TemporaryDirectory() as d:
            a,b=Path(d)/'a.zip',Path(d)/'b.zip'
            fixture(a,6);fixture(b,12)
            result=audit([b,a])
            self.assertEqual(result['leads'],[6,12])
            self.assertEqual(result['interval_fingerprints'],2)
            self.assertFalse(result['publication_ready'])
            with self.assertRaisesRegex(ValueError,'duplicate or invalid lead'):audit([a,a])
            fixture(b,12,run=RUN+timedelta(hours=6))
            with self.assertRaisesRegex(ValueError,'mixed cycle'):audit([a,b])
            fixture(b,12,changed=True)
            with self.assertRaisesRegex(ValueError,'source interval changed'):audit([a,b])
            fixture(b,12,missing=True)
            with self.assertRaisesRegex(ValueError,'missing interval fingerprint'):audit([a,b])
            fixture(b,12,tamper=True)
            with self.assertRaisesRegex(ValueError,'image hash mismatch'):audit([a,b])
    def test_wrong_projection_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            a,b=Path(d)/'a.zip',Path(d)/'b.zip'
            fixture(a,6)
            with ZipFile(a) as source, ZipFile(b,'w') as dest:
                for name in source.namelist():
                    data=source.read(name)
                    if name=='rendered/manifest.json':
                        meta=json.loads(data);meta['projection']='EPSG:3857'
                        data=json.dumps(meta).encode()
                    dest.writestr(name,data)
            with self.assertRaisesRegex(ValueError,'unexpected raster geometry'):
                audit([b])
    def test_invalid_leads_never_create_output(self):
        with tempfile.TemporaryDirectory() as d:
            out=Path(d)/'out'
            for leads in ([],[12,6],[6,6],[1],[390],list(range(6,60,6))):
                with self.assertRaises(ValueError):stage_cycle(out,Path(d)/'boundary.json',leads)
                self.assertFalse(out.exists())

if __name__=='__main__':unittest.main()
