import unittest
from datetime import datetime, timedelta
from icon_precip_completion import check


def fixture(run, hours, status='complete'):
    start = datetime.strptime(run, '%Y%m%d%H')
    rows = [dict(m='icon', p='pacc', r=r, v=(start+timedelta(hours=h)).strftime('%Y%m%d%H'))
            for r in ['iran','fars','me'] for h in hours]
    return {'models': {'icon': {'run':run, 'status':status}}, 'items':rows}


class Completion(unittest.TestCase):
    def test_fails_false_complete_with_only_42(self):
        c=fixture('2026120800',range(6,43,6))
        o=check(c)
        self.assertTrue(o['false_complete'])
        self.assertEqual(o['missing']['iran'],list(range(48,181,6)))

    def test_catches_missing_middle_with_final_present(self):
        c=fixture('2026120800',range(6,181,6))
        c['items'].remove(dict(m='icon',p='pacc',r='fars',v='2026121000'))
        self.assertEqual(check(c)['missing']['fars'],[48])

    def test_running_does_not_claim_false_complete(self):
        self.assertFalse(check(fixture('2026120800',range(6,43,6),'downloading'))['false_complete'])

    def test_other_run_and_unrelated_frames_do_not_count(self):
        c=fixture('2026120800',[6])
        c['items'].extend([dict(m='icon',p='pacc',r='iran',v='2026120812',run='2026120718'),
                           dict(m='icon',p='p6',r='iran',v='2026120812')])
        self.assertIn(12,check(c)['missing']['iran'])

    def test_good_cycle_caps(self):
        for clock, maxlead in [('00',180),('06',120),('12',180),('18',120)]:
            c=fixture('20261208'+clock,range(6,maxlead+1,6))
            self.assertTrue(check(c)['all_registered'])


if __name__ == '__main__':
    unittest.main()
