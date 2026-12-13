"""Real loopback requests to PHP; isolated fixtures, no live credentials or site calls."""
from hashlib import sha256
import os
from pathlib import Path
import socket
import subprocess
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import unittest
from urllib.parse import urlsplit
from urllib.request import Request, build_opener

from seasonal_pair_http import NoRedirect, SeasonalPairHTTP
from seasonal_versioned_pack import INDEX, ChangeDetected, encode_manifest
from test_seasonal_pair_guard_php import PHP
from test_seasonal_versioned_pair import NOW, fixture


@unittest.skipUnless(PHP, "Native PHP is required for HTTP integration")
class SeasonalHTTP(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)
        with socket.socket() as reserve:
            reserve.bind(("127.0.0.1", 0))
            self.port = reserve.getsockname()[1]
        router = str(Path(__file__).with_name("tests") / "seasonal_pair_guard_http.php")
        env = {**os.environ, "SFC_TEST_DIRECTORY": tmp.name, "SFC_TEST_NOW": str(int(NOW.timestamp()))}
        p = subprocess.Popen([PHP, "-n", "-S", f"127.0.0.1:{self.port}", router],
                             env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.addCleanup(self.stop, p)
        deadline = monotonic() + 3
        while True:
            try:
                with socket.create_connection(("127.0.0.1", self.port), timeout=0.2):
                    break
            except OSError:
                if monotonic() > deadline or p.poll() is not None:
                    self.fail("Native PHP did not start")
                sleep(0.025)
        self.calls = []
        self.box = self.client()

    @staticmethod
    def stop(p):
        p.terminate()
        try:
            p.wait(timeout=3)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()

    def client(self, key="test-fixture-key"):
        opener = build_opener(NoRedirect()).open

        def local(req, timeout):
            u = urlsplit(req.full_url)
            self.assertEqual((u.scheme, u.hostname), ("https", "fixture.test"))
            self.calls.append((req.get_method(), u.path, u.query, {k.lower(): v for k, v in req.header_items()}))
            url = f"http://127.0.0.1:{self.port}{u.path}?{u.query}"
            return opener(Request(url, data=req.data, method=req.get_method(), headers=dict(req.header_items())),
                          timeout=timeout)

        return SeasonalPairHTTP("https://fixture.test", key, open_request=local)

    def release(self, n=1, minute=2, callback=lambda _m: None):
        return self.box.release(fixture(value=n, minute=minute), NOW, verify_source=callback)

    def first(self):
        m = self.release()
        old = (self.path / INDEX).read_bytes()
        self.assertEqual(old, encode_manifest(m))
        return old

    def test_bootstrap_update_retry_and_exact_preconditions(self):
        old = self.first()
        second = self.release(2, 3)
        self.assertEqual(self.box.read(INDEX), encode_manifest(second))
        writes = [r for r in self.calls if r[0] == "POST"]
        self.assertEqual(len(writes), 6)
        pointers = [r for r in writes if "name=" + INDEX in r[2]]
        self.assertEqual(pointers[0][3]["if-none-match"], "*")
        self.assertEqual(pointers[1][3]["if-match"], '"' + sha256(old).hexdigest() + '"')
        self.assertTrue(all("a=sfc_pair_v1" in r[2] and "key=" not in r[2] for r in writes))
        self.assertTrue(all("x-upload-key" not in r[3] for r in self.calls if r[0] == "GET"))
        self.assertEqual(self.release(2, 3), second)
        self.assertEqual(len([r for r in self.calls if r[0] == "POST"]), 6)

    def test_second_real_post_fails_but_active_pointer_survives(self):
        old = self.first()
        (self.path / ".stop-temperature").touch()
        with self.assertRaisesRegex(RuntimeError, "HTTP 503"):
            self.release(2, 3)
        self.assertEqual(self.box.read(INDEX), old)
        (self.path / ".stop-temperature").unlink()
        self.assertEqual(self.box.read(INDEX), old)
        fresh = self.release(2, 3)
        self.assertEqual(self.box.read(INDEX), encode_manifest(fresh))

    def test_other_real_http_writer_wins_no_retry_switch_back(self):
        self.first()
        checks = 0
        winner = []

        def race(_):
            nonlocal checks
            checks += 1
            if checks == 2:
                winner.append(self.release(8, 4))

        with self.assertRaisesRegex(ChangeDetected, "Another generation"):
            self.release(7, 3, race)
        self.assertEqual(self.box.read(INDEX), encode_manifest(winner[0]))

    def test_legacy_or_unrecognized_server_cannot_receive_a_write(self):
        (self.path / ".no-contract").touch()
        with self.assertRaisesRegex(RuntimeError, "did not confirm"):
            self.release()
        self.assertEqual([r[0] for r in self.calls], ["GET"])
        self.assertFalse((self.path / INDEX).exists())

    def test_bad_receipt_does_not_activate(self):
        old = self.first()
        (self.path / ".wrong-receipt").touch()
        with self.assertRaisesRegex(RuntimeError, "receipt does not match"):
            self.release(2, 3)
        self.assertEqual(self.box.read(INDEX), old)

    def test_invalid_credential_does_not_activate(self):
        self.box = self.client("bad-fixture-key")
        with self.assertRaisesRegex(RuntimeError, "HTTP 403"):
            self.release()
        self.assertFalse((self.path / INDEX).exists())

    def test_invalid_source_does_not_write(self):
        old = self.first()
        self.calls.clear()

        def reject(_):
            raise ChangeDetected("source changed")

        with self.assertRaisesRegex(ChangeDetected, "source changed"):
            self.release(2, 3, reject)
        self.assertFalse(any(r[0] == "POST" for r in self.calls))
        self.assertEqual(self.box.read(INDEX), old)


if __name__ == "__main__":
    unittest.main()
