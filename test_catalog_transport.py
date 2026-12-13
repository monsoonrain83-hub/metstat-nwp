import gzip,io
import unittest
from unittest.mock import patch
from icon_end_gate import CatalogTooLarge, read_coverage_catalog

def encoded(body):
    f=io.BytesIO(body)
    f.headers={'Content-Encoding':'gzip'}
    return f

class TestTransport(unittest.TestCase):
    def test_catalogue_becomes_same_json_with_compression(self):
        payload=b'{"products":[1,2,3]}'
        self.assertEqual(read_coverage_catalog(io.BytesIO(payload)),
                         read_coverage_catalog(encoded(gzip.compress(payload))))

    def test_with_size_limit_cannot_consume_larger_decoded_body(self):
        payload=b'{"test":"'+b'a'*4096+b'"}'
        with patch("icon_end_gate.MAX_MANIFEST",128), self.assertRaises(CatalogTooLarge):
            read_coverage_catalog(encoded(gzip.compress(payload)))

    def test_corrupt_response_is_not_a_complete_catalogue(self):
        with self.assertRaises(OSError):
            read_coverage_catalog(encoded(b'response is not a gzip stream'))
