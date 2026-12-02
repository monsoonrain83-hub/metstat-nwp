import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from publication_stage_audit import audit_model

def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

class StageAuditTest(unittest.TestCase):
    def test_missing_and_tampered_artifacts_fail_closed(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            self.assertFalse(audit_model(root,'aifs')['publication_ready'])
            base=root/'phase50-aifs'; stage=base/'stage'; render=base/'rendered'
            stage.mkdir(parents=True); render.mkdir()
            npz=stage/'p6.npz'; npz.write_bytes(b'fixture')
            sm=stage/'manifest.json'
            qa={'complete_iran_correction':True,'outside_iran_unchanged':True}
            native={'sha256':sha(npz),'interval_start_hours':18,'interval_end_hours':24,'correction_applied':True}
            s={'model':'aifs','publication_ready':False,'init_utc':'2026-12-01T00:00:00+00:00',
               'lead_hours':24,'grid':[1440,721,-180,-90,.25,.25],'products':{'p6':native}}
            sm.write_text(json.dumps(s))
            image=render/'p6.webp'; image.write_bytes(b'fixture')
            item={'file':'p6.webp','sha256':sha(image),'interval_start_hours':18,'interval_end_hours':24,
                  'publication_ready':False,'correction_applied':True,'terrain_qa':qa}
            (render/'manifest.json').write_text(json.dumps({'model':'aifs','publication_ready':False,
                'init_utc':s['init_utc'],'lead_hours':24,'native_grid':s['grid'],
                'source_manifest_sha256':sha(sm),'fields':{'p6':item}}))
            row=audit_model(root,'aifs')
            self.assertEqual(row['status'],'verified_staging_images')
            self.assertTrue(row['products']['p6']['iran_correction_complete'])
            self.assertFalse(row['publication_ready'])
            image.write_bytes(b'tampered')
            self.assertEqual(audit_model(root,'aifs')['status'],'missing_or_invalid')

if __name__=='__main__': unittest.main()
