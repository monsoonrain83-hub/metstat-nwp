"""Read-back check for the official RRQPE files, not a publisher or trigger."""
from datetime import datetime,timedelta,timezone
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler,Request,build_opener
import json,re,time
from PIL import Image
ROOT="https://wtafkik.ir/online/data/rrqpe/"
class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs): return None

class PublicAccessBlocked(RuntimeError):
    """Stop immediately on a challenge or access denial; don't retry around it."""

def is_challenge(content):
    if not isinstance(content,bytes): return False
    marker=content[:16384].lower()
    return b'bitninja' in marker and (b'captcha' in marker or b'anti-robot validation' in marker)

def assert_access(code,content=b''):
    if code in (401,403,429) or is_challenge(content):
        raise PublicAccessBlocked("public host requires permission or verification")

def observation(frames):
    rows=[]
    for f in frames:
        if type(f.get("fc")) is not int or f["fc"]!=0: continue
        t=f.get("t")
        if not isinstance(t,str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:[0-5]0:00(?:Z|\+00:00)",t): raise ValueError("invalid observed frame time")
        t=datetime.fromisoformat(t.replace("Z","+00:00"))
        if f.get("file")!=f"rr_{t:%Y%m%d%H%M}.png": raise ValueError("observation file and timestamp disagree")
        rows.append((t,f["file"]))
    if not rows: raise ValueError("no valid observation in manifest")
    return max(rows)

def get(name,cap):
    if not re.fullmatch(r'manifest\.json|rr_\d{12}\.png',name): raise ValueError("unexpected verification file")
    u=ROOT+name+'?rrcheck='+str(time.time_ns())
    req=Request(u,headers={"Cache-Control":"no-cache","User-Agent":"MetStat-RRQPE-readback"})
    try:
        with build_opener(NoRedirect()).open(req,timeout=8) as f:
            data=f.read(cap+1)
    except HTTPError as err:
        assert_access(err.code)
        raise
    assert_access(200,data)
    if len(data)>cap: raise ValueError("unexpected verification response size")
    return data

def published_frames(read=get):
    return json.loads(read('manifest.json',262144))['frames']

def public(read=get):
    return observation(published_frames(read))

def reusable_observations(staged, previous):
    # Only observations are immutable, not forecasts generated from different runs.
    existing=set()
    for f in previous:
        try:
            t,name=observation([f])
            existing.add((t,name))
        except (ValueError,KeyError,TypeError):
            pass
    reusable=set()
    for f in staged:
        try:
            if observation([f]) in existing: reusable.add(f['file'])
        except (ValueError,KeyError,TypeError):
            pass
    return reusable

def check(local, expected_hash, now, read=get):
    t,name=local
    if not now-timedelta(minutes=45)<=t<=now:
        raise ValueError("expected observation is outside live window")
    if public(read)!=(t,name):
        raise ValueError("public manifest does not reference this run's latest observation")
    b=read(name,4_000_000)
    with Image.open(BytesIO(b)) as im:
        if im.format!="PNG" or im.size!=(1100,1308) or im.mode!="RGBA":
            raise ValueError("public observation does not match the PNG contract")
        im.load()
    if expected_hash is not None and expected_hash!=sha256(b).hexdigest():
        raise ValueError("served PNG differs from this run's image")
    return t
def readback(out, prior=None, read=get, sleep=time.sleep):
    staged=json.loads((out/'manifest.json').read_text())
    latest=observation(staged['frames'])
    if prior is not None and latest<=prior:
        raise ValueError("this run did not produce a newer observation")
    digest=sha256((out/latest[1]).read_bytes()).hexdigest()
    for i in range(3):
        try:return check(latest,digest,datetime.now(timezone.utc),read)
        except (OSError,ValueError,KeyError,TypeError):
            if i==2: raise
            sleep(3)
