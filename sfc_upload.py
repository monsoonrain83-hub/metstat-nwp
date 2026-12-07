"""Private transport shared by the seasonal publishers."""
import argparse
import json
import os
from pathlib import Path
import re
import urllib.error
import urllib.parse
import urllib.request

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None

def put(host, key, name, data, timeout=180):
    if not re.fullmatch(r"[a-z0-9_]{1,40}\.json", name):
        raise ValueError("Invalid seasonal filename")
    origin = urllib.parse.urlsplit(host)
    if origin.scheme != "https" or not origin.hostname or origin.username is not None or origin.query or origin.fragment:
        raise ValueError("Invalid HTTPS upload destination")
    if not key:
        raise ValueError("Missing seasonal upload key")
    url = host.rstrip("/") + "/nwp_upload.php?" + urllib.parse.urlencode({"a":"sfput", "name":name})
    request = urllib.request.Request(url, data=data, method="POST", headers={
        "Content-Type":"application/json; charset=utf-8", "X-Upload-Key":key,
    })
    try:
        with urllib.request.build_opener(NoRedirect()).open(request, timeout=timeout) as response:
            status = response.status
            try:
                reply = json.loads(response.read(1025))
            except (ValueError, UnicodeError):
                return status, "invalid_receipt"
            if status != 200 or not isinstance(reply, dict) or reply.get("ok") is not True:
                return status, "invalid_receipt"
            if type(reply.get("bytes")) is not int or reply["bytes"] != len(data):
                return status, "invalid_receipt"
            return status, "accepted"
    except urllib.error.HTTPError as error:
        return error.code, "http_rejected"
    except (TimeoutError, OSError):
        return 0, "transport_failure"

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("files", nargs="+", type=Path)
    failures = 0
    for path in parser.parse_args().files:
        status, result = put(os.environ["MX_HOST"], os.environ["MX_KEY"], path.name, path.read_bytes())
        print(path.name, status, result)
        failures += result != "accepted"
    return int(bool(failures))

if __name__ == "__main__":
    raise SystemExit(main())
