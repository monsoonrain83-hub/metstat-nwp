"""Exercise guarded daily release against exact PHP with fixture credentials."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from test_exact_host_review import HostReview as _ServerFixture
from test_sfc_daily_release import BODIES, FILES, RENDER, SITE, SOURCE_PATHS, T0
from seasonal_versioned_pack import ChangeDetected, INDEX
from sfc_daily_release import run_daily


class HostDaily(unittest.TestCase):
    def setUp(self):
        # Reuse the exact-host test server; never route to a production hostname.
        server = _ServerFixture("test_current_route_roundtrip_for_the_two_actual_packs")
        self.addCleanup(server.doCleanups)
        server.setUp()
        self.server = server
        self.bodies = dict(BODIES)
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.stage = Path(tmp.name)

    def release(self, dirname, raws=FILES):
        return run_daily(
            origin=SITE, renderer_hash=RENDER, out=self.stage/dirname,
            read=lambda name, cap: self.bodies[name],
            render=lambda *_: raws, publisher=self.server.client, now=lambda:T0,
        )

    def test_daily_activates_actual_pair_and_preserves_it_on_same_issue_drift(self):
        first=self.release('day1')
        self.assertTrue(first['published'])
        previous=self.server.client.read(INDEX)
        self.assertEqual(previous,(self.stage/'day1'/INDEX).read_bytes())
        immutable=self.server.client.write_immutable

        def change_source(name,raw):
            result=immutable(name,raw)
            self.bodies[SOURCE_PATHS[1]]+=b' '
            return result

        self.server.client.write_immutable=change_source
        changed={p:raw+b' ' for p,raw in FILES.items()}
        with self.assertRaisesRegex(ChangeDetected,'inputs changed'):
            self.release('racing-day2',changed)
        self.assertEqual(self.server.client.read(INDEX),previous)


if __name__=='__main__':
    unittest.main()
