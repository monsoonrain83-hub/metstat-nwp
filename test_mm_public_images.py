from copy import deepcopy
from io import BytesIO
import unittest

from PIL import Image

from mm_public_images import audit
from test_mm_reconcile import CAT, RUN, JOBS


def png():
    out = BytesIO()
    Image.new("RGB", (101, 101), "red").save(out, "PNG")
    return out.getvalue()


class PublicImagesTest(unittest.TestCase):
    def test_public_ok_is_not_host_end_permission(self):
        urls = []
        def read(url):
            urls.append(url)
            return png()
        r = audit("2026120700", CAT, RUN, JOBS, read)
        self.assertTrue(r["terminal_public_pass"])
        self.assertFalse(r["host_end_authorized"])
        self.assertEqual(len(set(urls)), 12)

    def test_html_or_wrong_hash_does_not_pass(self):
        self.assertFalse(audit("2026120700", CAT, RUN, JOBS, lambda url: b"<html>")["terminal_public_pass"])
        c = deepcopy(CAT)
        for it in c["items"]:
            it["g"] = {"sha256": "0"*64}
        self.assertFalse(audit("2026120700", c, RUN, JOBS, lambda url: png())["terminal_public_pass"])

    def test_wrong_cycle_never_requests_images(self):
        urls = []
        r = audit("2026120712", CAT, RUN, JOBS, urls.append)
        self.assertFalse(r["terminal_public_pass"])
        self.assertFalse(urls)
