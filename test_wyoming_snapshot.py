import copy
import datetime as dt
import json
import unittest
from unittest.mock import Mock, patch

import wyoming_fetch as w

BODY = '   PRES   HGHT   TEMP\n' + '\n'.join(
    f'  {1000-i*30:.1f}   {850+i*80}.0   {20-i}.0' for i in range(12)
)
TIMES = ['2026-12-13 00Z', '2026-12-12 12Z', '2026-12-12 00Z',
         '2026-12-11 12Z', '2026-12-11 00Z']


def observation(station, t, txt=None):
    time = w.parse_timestamp(t, w.STAMP)
    row = {'t': t, 'f': f'{station}_{time:%Y%m%d%H}.txt'}
    if txt is not None:
        row['txt'] = txt
    return row


def station(sid, *rows):
    return {'id': sid, 'fa': 'ایستگاه', 'en': 'Station', 'runs': list(rows)}


def snapshot(*stations, generated='2026-12-13 02:00Z'):
    return {'v': 1, 'generated': generated, 'stations': list(stations)}


def table(rows):
    return {r['f']: r['txt'] for s in rows['stations'] for r in s['runs']}


class SoundingSnapshot(unittest.TestCase):
    def setUp(self):
        self.home = 'https://example.invalid/online'
        self.prev = snapshot(
            station('40706', observation('40706', TIMES[1])),
            station('40848', observation('40848', TIMES[2])),
            station('40856', observation('40856', TIMES[4])),
        )
        self.fresh = snapshot(station('40706', observation('40706', TIMES[0], BODY)),
                              generated='2026-12-13 02:10Z')

    def test_source_includes_00z_and_12z_on_schedule(self):
        for hour, wanted in [(1, 0), (13, 12)]:
            with self.subTest(hour=hour):
                now = dt.datetime(2026, 12, 13, hour, 40, tzinfo=dt.timezone.utc)
                slots = w.source_slots(now)
                self.assertEqual(len(slots), 4)
                self.assertEqual(slots[0].replace(hour=hour, minute=40), now)
                self.assertEqual(slots[0].hour, wanted)

    def test_source_before_grace_includes_prior_day(self):
        now = dt.datetime(2026, 12, 13, 1, 29, tzinfo=dt.timezone.utc)
        self.assertEqual(w.source_slots(now)[0].strftime(w.STAMP), TIMES[1])

    def test_partial_feed_adds_new_and_keeps_old_in_window(self):
        merged, retained = w.merge_snapshot(self.prev, self.fresh, lambda _: BODY)
        self.assertEqual(retained, 2)
        self.assertEqual(set(table(merged)),
                         {'40706_2026121300.txt', '40706_2026121212.txt', '40848_2026121200.txt'})
        self.assertTrue(all(text == BODY for text in table(merged).values()))

    def test_missing_new_slot_does_not_remove_old_or_advance_timestamp(self):
        prev = snapshot(station('40706', observation('40706', TIMES[1])),
                        station('40856', observation('40856', TIMES[4])))
        same = snapshot(station('40706', observation('40706', TIMES[1], BODY)),
                        generated='2026-12-13 02:10Z')
        self.assertEqual(w.merge_snapshot(prev, same, lambda _: BODY), (None, 1))

    def test_changed_report_with_same_identity_is_published(self):
        current = snapshot(station('40706', observation('40706', TIMES[0])))
        replacement, retained = w.merge_snapshot(current, self.fresh, lambda _: BODY + ' original')
        self.assertEqual(retained, 0)
        self.assertEqual(table(replacement), {'40706_2026121300.txt': BODY})

    def test_if_disk_file_missing_only_same_fresh_identity_can_replace(self):
        current = snapshot(station('40706', observation('40706', TIMES[0])))
        replacement, _ = w.merge_snapshot(current, self.fresh, lambda _: '')
        self.assertEqual(table(replacement), {'40706_2026121300.txt': BODY})
        with self.assertRaisesRegex(ValueError, 'published profile'):
            w.merge_snapshot(self.prev, self.fresh, lambda _: '')

    def test_bad_identity_and_future_fresh_measurement_refuse(self):
        for change in [
            {'f': '40800_2026121300.txt'},
            {'t': '2026-12-13 12Z', 'f': '40706_2026121312.txt'},
        ]:
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, 'identity'):
                bad = copy.deepcopy(self.fresh)
                bad['stations'][0]['runs'][0].update(change)
                w.merge_snapshot(self.prev, bad, lambda _: BODY)

    def test_stale_candidate_refused(self):
        latest = copy.deepcopy(self.prev)
        latest['generated'] = '2026-12-13 03:00Z'
        with self.assertRaisesRegex(ValueError, 'predates'):
            w.merge_snapshot(latest, self.fresh, lambda _: BODY)

    def test_no_candidate_never_changes_publication(self):
        self.assertEqual(w.merge_snapshot(self.prev, snapshot(), Mock(side_effect=AssertionError)),
                         (None, 0))

    def test_read_conflict_prevents_post(self):
        changed = copy.deepcopy(self.prev)
        changed['generated'] = '2026-12-13 02:05Z'
        with patch.object(w, 'read_public', side_effect=[json.dumps(self.prev), BODY, BODY, json.dumps(changed)]), patch.object(w.requests, 'post') as post:
            with self.assertRaisesRegex(ValueError, 'snapshot changed'):
                w.publish(self.home, 'test-only', self.fresh)
            post.assert_not_called()

    def test_missing_catalogue_refuses_replacement(self):
        with patch.object(w, 'read_public', side_effect=ValueError('index.json: HTTP 404')), patch.object(w.requests, 'post') as post:
            with self.assertRaisesRegex(ValueError, '404'):
                w.publish(self.home, 'test-only', self.fresh)
            post.assert_not_called()

    def test_push_payload_respects_legacy_host_and_requires_receipt(self):
        response = Mock(status_code=200)
        response.json.return_value = {'ok': True, 'stations': 2}
        values = [json.dumps(self.prev), BODY, BODY, json.dumps(self.prev)]
        with patch.object(w, 'read_public', side_effect=values), patch.object(w.requests, 'post', return_value=response) as post:
            self.assertEqual(w.publish(self.home, 'test-only', self.fresh), 0)
            post.assert_called_once()
            sent = post.call_args.kwargs['json']
            self.assertEqual(set(sent), {'v', 'generated', 'stations'})
            self.assertEqual(set(table(sent)),
                             {'40706_2026121300.txt', '40706_2026121212.txt', '40848_2026121200.txt'})
        response.json.return_value = {'ok': True, 'stations': 1}
        with patch.object(w, 'read_public', side_effect=values), patch.object(w.requests, 'post', return_value=response):
            with self.assertRaisesRegex(ValueError, 'station count'):
                w.publish(self.home, 'test-only', self.fresh)

    def test_public_requests_are_bounded_and_uncredentialed(self):
        response = Mock(status_code=200)
        response.iter_content.return_value = [b'abc', b'def']
        ctx = Mock()
        ctx.__enter__ = Mock(return_value=response)
        ctx.__exit__ = Mock(return_value=None)
        with patch.object(w.requests, 'get', return_value=ctx) as get:
            with self.assertRaisesRegex(ValueError, 'oversized'):
                w.read_public(self.home, 'index.json', 5)
            self.assertEqual(get.call_args.kwargs['headers'], {'Cache-Control': 'no-cache'})
            self.assertIs(get.call_args.kwargs['allow_redirects'], False)

    def test_station_subset_stays_local(self):
        with patch('sys.argv', ['wyoming_fetch.py', '--host', self.home, '--only', '40706']), patch.object(w, 'run') as run:
            with self.assertRaises(SystemExit):
                w.main()
            run.assert_not_called()
