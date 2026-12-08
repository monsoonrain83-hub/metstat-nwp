from io import BytesIO
from urllib.error import HTTPError
import unittest
from seasonal_upload import request_for,upload,check_live_index,validate_json

BODY=b'{"g0":[1950,1],"fc":{"start":[2026,12],"z":[1.2]}}'
HOST="https://example.test/online"
KEY="dummy-test-credential"

class Response(BytesIO): status=200

class Transport(unittest.TestCase):
    def test_raw_json_not_form(self):
        req=request_for(HOST,KEY,"sfc_idx.json",BODY)
        self.assertEqual(req.get_header("Content-type"),"application/json; charset=utf-8")
        self.assertEqual(req.get_header("X-upload-key"),KEY)
        self.assertNotIn(KEY,req.full_url)
        self.assertEqual(req.data,BODY)
    def test_success(self):
        self.assertEqual(upload(HOST,KEY,"sfc_idx.json",BODY,open_request=lambda *_a,**_k:Response(b'{"ok":true}')),200)
    def test_missing_ok(self):
        with self.assertRaisesRegex(RuntimeError,"not acknowledged"):
            upload(HOST,KEY,"sfc_idx.json",BODY,open_request=lambda *_a,**_k:Response(b'{"ok":false}'))
    def test_length_mismatch(self):
        with self.assertRaisesRegex(RuntimeError,"length mismatch"):
            upload(HOST,KEY,"sfc_idx.json",BODY,open_request=lambda *_a,**_k:Response(b'{"ok":true,"bytes":5}'))
    def test_http_400_without_body_or_key_in_error(self):
        def respond(req,**kw): raise HTTPError(req.full_url,400,"bad field",None,BytesIO(KEY.encode()))
        with self.assertRaisesRegex(RuntimeError,"HTTP 400") as ctx:
            upload(HOST,KEY,"sfc_idx.json",BODY,open_request=respond)
        self.assertNotIn(KEY,str(ctx.exception))
    def test_malformed_or_nonfinite_json(self):
        for raw in (b'{"fc":{"z":[NaN]}}',b'{"fc":{"z":[1e999]}}',b'{"bad_json":**}'):
            with self.assertRaises(ValueError):validate_json(raw)
    def test_reject_query_in_endpoint(self):
        with self.assertRaises(ValueError):request_for(HOST+"?redirect=1",KEY,"sfc_idx.json",BODY)
    def test_outdated_public_response(self):
        check_live_index(BODY,BODY)
        with self.assertRaisesRegex(RuntimeError,"does not match"):
            check_live_index(BODY,BODY.replace(b"2026,12",b"2026,11"))
