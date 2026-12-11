"""Offline checks for the HRES9 catalogue-to-public-frame completion decision."""
from datetime import datetime, timedelta
from email.message import Message
from http.client import IncompleteRead
from io import BytesIO
import json
import struct
from unittest import TestCase
from urllib.error import HTTPError

from icon_end_gate import REGIONS, inspect_pacc_completion

HOST = "https://publisher.invalid/online"
RUN = "2026121018"
PNG = b"\x89PNG\r\n\x1a\n" + struct.pack(">I4sII", 13, b"IHDR", 760, 760) + bytes(16)
WEBP = b"RIFF" + struct.pack("<I", 1000) + b"WEBPVP8X" + bytes(24)


class ImageResponse(BytesIO):
    def __init__(self, url, ext):
        super().__init__(WEBP if ext == "webp" else PNG)
        self.url = url
        self.status = 206
        self.headers = Message()
        self.headers["Content-Type"] = "image/" + ext
        self.headers["Content-Range"] = "bytes 0-31/1000"

    def geturl(self):
        return self.url


class Hres9EndGate(TestCase):
    def setUp(self):
        start = datetime.strptime(RUN, "%Y%m%d%H")
        self.catalog = {"models": {"ecmwf9": {"run": RUN}}, "items": [
            {"m": "ecmwf9", "r": region, "p": product, "s": lead,
             "v": (start + timedelta(hours=lead)).strftime("%Y%m%d%H")}
            for region in ("iran", "fars", "me")
            for product, first in (("p6", 6), ("p24", 24), ("pacc", 6))
            for lead in range(first, 145, 6)]}
        self.images = []
        self.problem = None

    def reply(self, request, *, timeout):
        url = request.full_url
        if url.endswith("/model_catalog.php"):
            return BytesIO(json.dumps(self.catalog).encode())
        self.images.append((url, request.get_header("Range"), timeout))
        if url.endswith("/fars/p24_2026121618.png") and self.problem:
            raise self.problem
        return ImageResponse(url, url.rsplit(".", 1)[1])

    def check(self):
        return inspect_pacc_completion(HOST, "ecmwf9", RUN, REGIONS, get=self.reply)

    def test_exact_nine_public_tail_frames(self):
        self.assertTrue(self.check()[0])
        expected = {
            f"{HOST}/data/nwp/ecmwf9/{RUN}/{region}/{product}_2026121618.{ext}"
            for region, ext in (("iran", "png"), ("fars", "png"), ("me", "webp"))
            for product in ("p6", "p24", "pacc")}
        self.assertEqual(set(self.images), {(url, "bytes=0-31", 4) for url in expected})
        self.assertEqual(len(self.images), 9)

    def test_missing_file_holds_complete_then_retry_uses_same_cycle(self):
        self.problem = HTTPError(HOST, 404, "missing", {}, None)
        self.assertEqual(self.check(), (False, "final image check not verified: fars/p24"))
        self.problem = IncompleteRead(b"", 32)
        self.assertFalse(self.check()[0])
        self.problem = None
        self.assertTrue(self.check()[0])

    def test_incomplete_catalog_does_not_contact_images(self):
        self.catalog["items"].pop()
        self.assertFalse(self.check()[0])
        self.assertEqual(self.images, [])
