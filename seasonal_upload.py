"""Strict JSON transport for the existing authenticated sfput endpoint."""
import argparse
import json
import math
import os
import re
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen

def _invalid(value):
    raise ValueError("Nonfinite seasonal JSON")

def _finite(value):
    f=float(value)
    return f if math.isfinite(f) else _invalid(value)

def validate_json(body):
    if not 10 <= len(body) <= 64*1024*1024:
        raise ValueError("Seasonal JSON size rejected")
    obj=json.loads(body,parse_constant=_invalid,parse_float=_finite)
    if not isinstance(obj,dict):
        raise ValueError("Seasonal JSON must be an object")
    return obj

def request_for(host,key,name,body):
    if not re.fullmatch(r"[a-z0-9_]{1,40}\.json",name):
        raise ValueError("Invalid seasonal filename")
    u=urlsplit(host)
    if u.scheme!="https" or not u.hostname or u.username or u.password or u.query or u.fragment:
        raise ValueError("Seasonal uploader requires a configured HTTPS endpoint")
    if not key or any(c in key for c in "\r\n"):
        raise ValueError("Missing or invalid seasonal credential")
    validate_json(body)
    url=host.rstrip("/")+"/nwp_upload.php?"+urlencode({"a":"sfput","name":name})
    return Request(url,data=body,method="POST",headers={
        "Content-Type":"application/json; charset=utf-8",
        "Accept":"application/json","X-Upload-Key":key})

def upload(host,key,name,body,timeout=180,*,open_request=urlopen):
    req=request_for(host,key,name,body)
    try:
        with open_request(req,timeout=timeout) as res:
            result=json.loads(res.read(65536))
            code=res.status
    except HTTPError as e:
        raise RuntimeError(f"Seasonal upload {name} rejected: HTTP {e.code}") from None
    except (URLError, TimeoutError, ValueError, AttributeError):
        raise RuntimeError(f"Seasonal upload {name} could not be verified") from None
    if not (isinstance(result,dict) and result.get("ok") is True and code==200):
        raise RuntimeError(f"Seasonal upload {name} not acknowledged")
    if "bytes" in result and result["bytes"]!=len(body):
        raise RuntimeError(f"Seasonal upload {name} has a length mismatch")
    return code

def check_live_index(candidate,current):
    if current!=candidate:
        raise RuntimeError("Public seasonal index does not match the uploaded bytes")

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("files",nargs="+",type=Path)
    for f in p.parse_args().files:
        status=upload(os.getenv("MX_HOST",""),os.getenv("MX_KEY",""),f.name,f.read_bytes())
        print(f"{f.name}: HTTP {status}")
