from datetime import timedelta
from unittest.mock import patch
from urllib.error import HTTPError
import json
import unittest

import world_native_readiness as w

R=w.parse('2026120806')

def catalog(model='arpegew', run=R):
    h=w.end(model,run)
    out={'models':{model:{'run':w.stamp(run),'status':'complete'}},'items':[]}
    for p,l in w.PRODUCTS.items():
        for n in range(l,h+1,6):
            out['items'].append({'m':model,'p':p,'r':'world','v':w.stamp_valid(run,n),'s':n,'x':'webp',
              'g':{'sha256':'c'*64,'interval_start_hours':{'p6':n-6,'p24':n-24,'pacc':0}[p],'interval_end_hours':n}})
    return out

class WorldReadiness(unittest.TestCase):
    def test_live_full_arpege(self):
        x=w.host_state(catalog(),'arpegew')
        self.assertEqual(x['status'],'forecast_coverage_complete')
        self.assertEqual(x['seen'],{'p6':17,'p24':14,'pacc':17})
    def test_green_bad_leads_no_false_complete(self):
        data=catalog(); a=data['items'][-1]; a['v']='2026121318'
        data['items'].append(dict(data['items'][0]))
        self.assertEqual(w.host_state(data,'arpegew')['missing']['pacc'],[102])
    def test_mismatched_provenance_is_rejected(self):
        data=catalog(); data['items'][0]['g']['interval_start_hours']=6
        self.assertEqual(w.host_state(data,'arpegew')['missing']['p6'],[6])
    def test_jma_horizon_depends_on_init(self):
        self.assertEqual(w.host_state(catalog('jmag',R),'jmag')['horizon'],132)
        self.assertEqual(w.host_state(catalog('jmag',w.parse('2026120800')),'jmag')['horizon'],264)
    def test_candidates_no_current_older_or_future(self):
        self.assertEqual([w.stamp(x) for x in w.cycle_candidates(w.parse('2026120812')+timedelta(hours=3),'2026120806')],['2026120812'])
        self.assertEqual(w.cycle_candidates(w.parse('2026120812')+timedelta(hours=1),'2026120806'),[])
    def test_arpege_missing_tail_prevents_candidate(self):
        err=HTTPError('unused',404,'not available',{},None)
        def source(url,method,limit):
            if '073H102H' in url:raise err
            return b'',{'Content-Length':'23001230'}
        with patch.object(w,'fetch',side_effect=source):
            result=w.findings(catalog(),w.parse('2026120812')+timedelta(hours=3),{'models':['arpegew'],'cycle':'2026120812'})
        a=result['models']['arpegew']
        self.assertFalse(result['published'])
        self.assertEqual(a['decision'],'keep_live_forecast')
        self.assertEqual(a['public']['run'],'2026120806')
        self.assertEqual(a['checks'][0]['checks'][-1]['status'],'not_available')
    def test_all_eight_france_source_objects_only_prepare(self):
        with patch.object(w,'fetch',return_value=(b'',{'Content-Length':'23001230'})) as fetch:
            result=w.findings(catalog(),w.parse('2026120812')+timedelta(hours=3),{'models':['arpegew'],'cycle':'2026120812'})
        self.assertEqual(fetch.call_count,8)
        self.assertEqual(result['models']['arpegew']['candidate'],'2026120812')
        self.assertFalse(result['published'])
    def test_france_surface_ready_but_missing_pressure_tail_is_not_ready(self):
        def source(url,method,limit):
            if '/IP1/' in url and '073H102H' in url:
                raise HTTPError(url,404,'not available',{},None)
            return b'',{'Content-Length':'23001230'}
        with patch.object(w,'fetch',side_effect=source):
            entry=w.findings(catalog(),w.parse('2026120812')+timedelta(hours=3),
                             {'models':['arpegew'],'cycle':'2026120812'})['models']['arpegew']
        self.assertIsNone(entry['candidate'])
        self.assertEqual(entry['checks'][0]['checks'][-1]['label'],'IP1 073H102H')

    def jma_latest(self,run,completed=True,drop_tail=False):
        times=[(run+timedelta(hours=h)).isoformat() for h in range(0,w.end('jmag',run)+1,6)]
        if drop_tail:times.pop()
        return json.dumps({'reference_time':run.isoformat(),'completed':completed,'valid_times':times}).encode()

    def test_jma_reads_eligible_ready_provider_run_past_two_clock_slots(self):
        live=w.parse('2026120800')
        delayed=w.parse('2026120812')
        now=w.parse('2026120900')+timedelta(hours=5)
        with patch.object(w,'fetch',return_value=(self.jma_latest(delayed),{})) as get:
            result=w.findings(catalog('jmag',live),now,{'models':['jmag']})
        x=result['models']['jmag']
        get.assert_called_once()
        self.assertEqual(x['candidate'],'2026120812')
        self.assertEqual(x['checks'][0]['run'],'2026120812')
        self.assertFalse(result['published'])

    def test_jma_short_available_cycle_does_not_replace_verified_long_live_cycle(self):
        live=w.parse('2026120800')
        short=w.parse('2026120818')
        now=w.parse('2026120900')+timedelta(hours=5)
        probe=self.jma_latest(short)
        with patch.object(w,'fetch',return_value=(probe,{})):
            x=w.findings(catalog('jmag',live),now,{'models':['jmag']})['models']['jmag']
        self.assertEqual(x['public']['horizon'],264)
        self.assertEqual(x['checks'][0]['horizon'],132)
        self.assertEqual(x['checks'][0]['status'],'ready_for_native_validation')
        self.assertEqual(x['decision'],'preserve_longer_public_forecast')
        self.assertIsNone(x['candidate'])

    def test_jma_short_cycle_is_eligible_with_no_complete_long_live_cycle(self):
        live=w.parse('2026120800')
        short=w.parse('2026120818')
        now=w.parse('2026120900')+timedelta(hours=5)
        incomplete=catalog('jmag',live); incomplete['items'].pop()
        short_live=catalog('jmag',w.parse('2026120806'))
        with patch.object(w,'fetch',return_value=(self.jma_latest(short),{})):
            for data in (incomplete,short_live):
                with self.subTest(data=w.host_state(data,'jmag')):
                    x=w.findings(data,now,{'models':['jmag']})['models']['jmag']
                    self.assertEqual(x['decision'],'prepare_candidate_only')
                    self.assertEqual(x['candidate'],'2026120818')

    def test_jma_does_not_relabel_older_pointer_as_requested_cycle(self):
        live=w.parse('2026120800')
        with patch.object(w,'fetch',return_value=(self.jma_latest(w.parse('2026120812')),{})):
            entry=w.findings(catalog('jmag',live),w.parse('2026120900')+timedelta(hours=5),
                             {'models':['jmag'],'cycle':'2026120818'})['models']['jmag']
        self.assertIsNone(entry['candidate'])

    def test_jma_rejects_missing_terminal_and_does_not_republish_live(self):
        delayed=w.parse('2026120812')
        now=w.parse('2026120900')+timedelta(hours=5)
        for live,raw in ((w.parse('2026120800'),self.jma_latest(delayed,drop_tail=True)),
                         (delayed,self.jma_latest(delayed))):
            with self.subTest(live=live),patch.object(w,'fetch',return_value=(raw,{})):
                self.assertIsNone(w.findings(catalog('jmag',live),now,{'models':['jmag']})['models']['jmag']['candidate'])

    def test_ecmwf_exact_native_index_entry(self):
        a={'domain':'g','class':'ai','type':'fc','stream':'oper','levtype':'sfc',
           'model':'aifs-single','date':'20261208','time':'0600','param':'tp',
           'step':'360','_offset':0,'_length':1234}
        self.assertTrue(w.aifs_record(json.dumps(a).encode(),R,360))
        self.assertFalse(w.aifs_record(json.dumps(dict(a,param='cp')).encode(),R,360))
        self.assertFalse(w.aifs_record(json.dumps(dict(a,time='1200')).encode(),R,360))
        self.assertFalse(w.aifs_record((json.dumps(a)+'\n'+json.dumps(a)).encode(),R,360))
    def test_ecmwf_aifs_identity_wrong_product_not_ready(self):
        row={'domain': 'g', 'date': '20261209', 'time': '1200', 'expver': '0001', 'class': 'ai', 'type': 'fc', 'stream': 'oper', 'levtype': 'sfc', 'step': '6', 'param': 'tp', 'model': 'aifs-single', '_offset': 12955072, '_length': 303058}
        target=w.parse('2026120912')
        self.assertTrue(w.aifs_record(json.dumps(row).encode(),target,6))
        for key,value in (('levtype','pl'),('model','ifs'),('stream','wave'),
                          ('type','an'),('domain','e'),('class','od')):
            with self.subTest(key=key):
                record=json.dumps(dict(row,**{key:value})).encode()
                self.assertFalse(w.aifs_record(record,target,6))
                self.assertTrue(w.aifs_record(record+b'\n'+json.dumps(row).encode(),target,6))

    def test_noaa_exact_operational_interval(self):
        a=b'101:111:d=2026120806:APCP:surface:378-384 hour acc fcst:'
        self.assertTrue(w.aigfs_record(a,R,384))
        self.assertFalse(w.aigfs_record(a.replace(b'378-384',b'0-384'),R,384))
    def test_unexpected_metadata_stops_candidate(self):
        with patch.object(w,'fetch',return_value=(b'<html>Not data</html>',{})):
            self.assertEqual(w.indexed('aifsw',R)[0].status,'unverified')
    def test_provider_403_is_not_model_absence(self):
        ex=HTTPError('unused',403,'authorization uncertain',{},None)
        self.assertEqual(w.error('tail',ex).status,'unverified')

if __name__=='__main__':
    unittest.main()
