"""HTTP adapter for explicit, reviewed seasonal-pair activation; no CLI or scheduler."""
import json
import re
from hashlib import sha256
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import uuid4

from seasonal_versioned_pack import INDEX, ChangeDetected, advance_pair

ACTION = "sfc_pair_v1"
CONTRACT = "seasonal-pair-cas-v1"
PACK = re.compile(r"sfcov1_(?:prcp|tmean)_[0-9a-f]{20}\.json")
PUBLIC = "/online/data/sfc/"


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        # Neither the request credential nor conditional write may be forwarded.
        return None


class SeasonalPairHTTP:
    def __init__(self, origin, key, *, timeout=40, upload_path="/nwp_upload.php", open_request=None):
        site = urlsplit(origin)
        if (site.scheme != "https" or not site.hostname or site.username or site.password
                or site.path not in ("", "/") or site.query or site.fragment):
            raise ValueError("Seasonal pair requires a configured HTTPS origin")
        if not key or any(not 33 <= ord(c) <= 126 for c in key):
            raise ValueError("Missing or invalid seasonal upload credential")
        if upload_path not in ("/nwp_upload.php", "/online/nwp_upload.php"):
            raise ValueError("Invalid seasonal upload path")
        self.origin = origin.rstrip("/")
        self._upload_path = upload_path
        self._key = key
        self._open = open_request or build_opener(NoRedirect()).open
        self.timeout = timeout

    @staticmethod
    def _limit(name):
        if name == INDEX:
            return 12000
        if PACK.fullmatch(name):
            return 10 * 1024 * 1024
        raise ValueError("Unsupported seasonal pair file")

    def _endpoint(self, **extra):
        return self.origin + self._upload_path + "?" + urlencode({"a": ACTION, **extra})

    def _request(self, req, limit, allowed_errors=()):
        try:
            with self._open(req, timeout=self.timeout) as res:
                if res.status != 200:
                    raise RuntimeError(f"Unexpected seasonal HTTP status {res.status}")
                raw = res.read(limit + 1)
                if len(raw) > limit:
                    raise RuntimeError("Seasonal response exceeds size contract")
                return 200, raw
        except HTTPError as e:
            with e:
                if e.code in allowed_errors:
                    return e.code, b""
                raise RuntimeError(f"Seasonal request rejected: HTTP {e.code}") from None
        except (URLError, OSError):
            raise RuntimeError("Seasonal request could not be verified; recheck before retrying") from None

    @staticmethod
    def _ack(raw):
        try:
            result = json.loads(raw)
        except (ValueError, UnicodeError):
            raise RuntimeError("Invalid seasonal contract response") from None
        if not isinstance(result, dict) or result.get("contract") != CONTRACT or result.get("ok") is not True:
            raise RuntimeError("Server did not confirm the conditional seasonal contract")
        return result

    def require_contract(self):
        req = Request(self._endpoint(capability="1", probe=uuid4().hex),
                      headers={"Accept": "application/json", "Cache-Control": "no-cache"})
        self._ack(self._request(req, 2048)[1])

    def read(self, name):
        # A cached 404/read from before the write is not a valid readback.
        url = self.origin + PUBLIC + name + "?pair_check=" + uuid4().hex
        code, raw = self._request(Request(url, headers={
            "Accept": "application/json", "Cache-Control": "no-cache, no-store",
        }), self._limit(name), allowed_errors=(404,))
        return None if code == 404 else raw

    def _write(self, name, body, previous, *, can_conflict):
        limit = self._limit(name)
        if not 10 <= len(body) <= limit:
            raise ValueError("Seasonal request exceeds size contract")
        condition = ({"If-None-Match": "*"} if previous is None
                     else {"If-Match": '"' + sha256(previous).hexdigest() + '"'})
        request = Request(self._endpoint(name=name), data=body, method="POST", headers={
            "Content-Type": "application/json; charset=utf-8", "Accept": "application/json",
            "X-Upload-Key": self._key, **condition
        })
        status, raw = self._request(request, 2048, allowed_errors=(412,))
        if status == 412:
            if can_conflict:
                return False
            # A conforming server may answer 412 to an identical create race.
            if self.read(name) == body:
                return True
            raise ChangeDetected("Immutable seasonal file could not be confirmed")
        ack = self._ack(raw)
        if ack.get("sha256") != sha256(body).hexdigest() or ack.get("bytes") != len(body):
            raise RuntimeError("Server receipt does not match the submitted seasonal bytes")
        return True

    def write_immutable(self, name, body):
        if not PACK.fullmatch(name):
            raise ValueError("Expected a versioned immutable forecast pack")
        return self._write(name, body, None, can_conflict=False)

    def compare_and_swap(self, name, previous, body):
        if name != INDEX:
            raise ValueError("Expected the single versioned seasonal pointer")
        return self._write(name, body, previous, can_conflict=True)

    def release(self, raw, now, *, verify_source):
        # The legacy sfput action is never called: it may ignore preconditions.
        self.require_contract()
        return advance_pair(raw, now, read=self.read, write_immutable=self.write_immutable,
                            compare_and_swap=self.compare_and_swap, verify_source=verify_source)
