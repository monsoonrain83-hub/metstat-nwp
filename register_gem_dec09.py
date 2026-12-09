"""Controlled, expiring one-off append of verified MetStat GEM 12Z rainfall maps."""
from __future__ import annotations
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import time
from urllib.parse import urlsplit

import requests

RID="2026120912"; PREVIOUS="2026120900"
SITE="https://wtafkik.ir/online"
ROOT=f"{SITE}/data/nwp/gem/{RID}"
END=datetime(2026,12,9,18,35,tzinfo=timezone.utc)
REGIONS=("fars","iran","me")
PRODUCTS={"pacc":6,"p6":6,"p24":24}
N=351


def now() -> datetime:
    return datetime.now(timezone.utc)


def guard_window() -> None:
    if now()>=END or os.environ.get("GITHUB_RUN_ATTEMPT")!="1":
        raise RuntimeError("This one-off window is closed or was already attempted")


def get(url: str, limit: int) -> bytes:
    for _ in range(2):
        try:
            with requests.get(url,headers={"Cache-Control":"no-cache"},timeout=(8,21),
                              stream=True,allow_redirects=False) as resp:
                if resp.status_code!=200:
                    raise RuntimeError(f"GET returned {resp.status_code}")
                buf=bytearray()
                for part in resp.iter_content(64*1024):
                    buf.extend(part)
                    if len(buf)>limit:
                        raise RuntimeError("GET exceeded payload limit")
                return bytes(buf)
        except requests.RequestException:
            pass
    raise RuntimeError("GET unavailable")


def catalog() -> dict:
    return json.loads(get(f"{SITE}/model_catalog.php?gem_validation={time.time_ns()}",24_000_000))


def matching_keys(m: dict, field: str) -> set[tuple]:
    return {(x["r"],x["p"],x["s"],x["v"],x.get("x","png"))
            for x in m[field] if x.get("m")=="gem"}


def check_model(m: dict) -> None:
    g=m["models"]["gem"]
    if g["run"]!=RID or g.get("prev",{}).get("run")!=PREVIOUS or g.get("prev",{}).get("status")!="complete":
        raise RuntimeError("Live GEM cycle or fallback changed; no continuation")


def day_records(path: Path) -> list[dict]:
    j=json.loads(path.read_bytes())
    start=datetime.strptime(RID,"%Y%m%d%H")
    want={f"{r}/{p}_{(start+timedelta(hours=t)):%Y%m%d%H}.{'webp' if r=='me' else 'png'}"
          for r in REGIONS for p,first in PRODUCTS.items() for t in range(first,241,6)}
    if len(j)!=N or {x["path"] for x in j}!=want:
        raise RuntimeError("GEM inventory differs from the approved batch")
    for x in j:
        if x["path"]!=f"{x['r']}/{x['p']}_{(start+timedelta(hours=x['s'])):%Y%m%d%H}.{'webp' if x['r']=='me' else 'png'}":
            raise RuntimeError("Filename and forecast metadata do not agree")
        if not re.fullmatch(r"[0-9a-f]{64}",x["sha256"]) or not 1000<x["bytes"]<1_400_000:
            raise RuntimeError("Invalid GEM checksum or size")
    return j


def fetch(x: dict) -> tuple:
    b=get(f"{ROOT}/{x['path']}",x["bytes"]+32)
    if len(b)!=x["bytes"] or sha256(b).hexdigest()!=x["sha256"]:
        raise RuntimeError("Public pre-staged image did not match its verified bytes")
    return x,b


def chunks(files: list[tuple]):
    pending=[];size=0
    for x,b in files:
        if pending and (len(pending)>=12 or size+len(b)>1_400_000):
            yield pending
            pending=[];size=0
        pending.append((x,b));size+=len(b)
    if pending:
        yield pending


def main() -> None:
    guard_window()
    u=urlsplit(os.environ.get("MX_HOST",""))
    if (u.scheme,u.hostname)!=("https","wtafkik.ir") or u.username is not None or not os.environ.get("MX_KEY"):
        raise RuntimeError("Missing approved publisher environment")
    manifest=day_records(Path("gem-dec09-rain-approved.json"))
    before=catalog()
    check_model(before)
    observed=matching_keys(before,"items")
    prev=matching_keys(before,"items_prev")
    if any(x[1] in PRODUCTS for x in observed):
        raise RuntimeError("Rain entries already registered; no overwrite")
    with ThreadPoolExecutor(max_workers=4) as pool:
        files=list(pool.map(fetch,manifest))
    verify=catalog(); check_model(verify)
    if matching_keys(verify,"items")!=observed or matching_keys(verify,"items_prev")!=prev:
        raise RuntimeError("GEM state changed during preflight")
    print(f"Verified {len(files)} original bytes, zero rainfall collisions, prior {len(prev)} rows",flush=True)
    with requests.Session() as session:
        session.headers.update({"X-Upload-Key":os.environ["MX_KEY"]})
        for i,grp in enumerate(chunks(files),1):
            guard_window()
            data={"model":"gem","run":RID,"list":json.dumps([{"file":x["path"],"meta":{"s":x["s"]}} for x,_ in grp])}
            multi=[("png[]",(Path(x["path"]).name,b,"image/webp" if x["path"].endswith(".webp") else "image/png")) for x,b in grp]
            r=session.post(SITE+"/nwp_upload.php",params={"a":"putm"},data=data,files=multi,timeout=(8,38),allow_redirects=False)
            if r.status_code!=200:
                raise RuntimeError(f"Batch {i}: receiver HTTP {r.status_code}; stop without advancing")
            j=r.json()
            if j.get("ok") is not True or j.get("n")!=len(grp) or j.get("bad"):
                raise RuntimeError(f"Batch {i}: receiver did not confirm all images")
            print(f"Accepted batch {i}, {len(grp)} images",flush=True)
            time.sleep(.4)
        guard_window()
        r=session.post(SITE+"/nwp_upload.php",params={"a":"end"},json={"model":"gem","run":RID},timeout=(8,55),allow_redirects=False)
        if r.status_code!=200 or r.json().get("ok") is not True:
            raise RuntimeError("Exact GEM completion receipt not confirmed")
    final=catalog(); check_model(final)
    target={(x["r"],x["p"],x["s"],x["v"],"webp" if x["r"]=="me" else "png") for x in manifest}
    if matching_keys(final,"items")!=observed|target or matching_keys(final,"items_prev")!=prev:
        raise RuntimeError("Public catalog does not match the complete approved GEM delta")
    print(f"VERIFIED PUBLIC GEM {RID}: {len(target)} rainfall maps; previous 00Z unchanged",flush=True)

if __name__=="__main__":
    try:
        main()
    except Exception as exc:
        print("GEM release stopped:",type(exc).__name__,str(exc) if type(exc) is RuntimeError else "",flush=True)
        raise SystemExit(1) from None
