"""Scoped GEM publication scheduler, no network at import time, no forced run.
Uses immutable reviewed browser bank. Production integration must pin exact
reader/geo/extra revisions and activate only after host and UI are ready.
"""
from __future__ import annotations
import base64,hashlib,json,os,re,time
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit
from dataclasses import dataclass
from gem_pending_contract import Product
from gem_snow_atomic_client import AtomicSnowClient,CAPABILITY
from gem_snow_render_job import build

def active(run,env=None):
    v=(os.environ if env is None else env).get('NWP_GEM_SNOW_ATOMIC_FROM','')
    return isinstance(v,str) and len(v)==10 and v.isdigit() and v[-2:] in ('00','12') and run>=v

@dataclass
class Work:
    attempts:int=0
    due:float=0
    state:str='pending'
    verified_version:str|None=None

class Runtime:
    def __init__(self,module,eng,st,points,crc,client,*,clock=time.monotonic,max_attempts=5):
        self.module=module;self.eng=eng;self.st=st;self.points=points;self.crc=crc;self.client=client;self.clock=clock;self.max_attempts=max_attempts;self.rows={}
        self.expected=set();self.run=st.run.strftime('%Y%m%d%H')
        if st.model!='gem' or eng.a.mock or eng.sink_only or not points or module.id_points.crc16(points)!=crc:raise ValueError('strict GEM runtime admission')
    def schedule(self,key):
        if key.run!=self.run:raise ValueError('cross-run')
        self.rows.setdefault(key,Work(due=self.clock()))
    def matrix(self, leads, shard):
        for h in sorted(set(leads)):
            for pid,P in self.module.PARAMS.items():
                if P.get('var')!='snow' or 'gem' not in P['models'] or not shard(pid):continue
                for region in self.eng.regions:
                    if region not in ('me','iran','fars'):continue
                    try:k=Product(self.run,int(h),pid,region)
                    except ValueError:continue
                    yield k
    def discover(self,native_leads,shard):
        """Native official product matrix; repeated discovery preserves pending keys."""
        self.expected=set(self.matrix(range(1,241),shard))
        for k in self.matrix(native_leads,shard):self.schedule(k)
    def work(self,limit=4,budget_s=25):
        if not self.client.cap:return 0
        start=self.clock();progress=0
        for key,w in sorted(self.rows.items(),key=lambda kv:(kv[1].due,kv[0])):
            if limit<=0 or self.clock()-start>=budget_s:break
            if w.state!='pending' or w.due>self.clock():continue
            limit-=1;w.attempts+=1
            try:
                payload=build(self.module,self.eng,self.st,self.eng.regions[key.region],key,id_pts=self.points,crc=self.crc)
                receipt=self.client.publish(payload) if payload is not None else None
            except Exception:receipt=None
            if receipt is not None:
                w.state='verified';w.verified_version=receipt.sv;self.st.have.add(key.paths[0]);progress+=1
            else:
                w.state='withheld' if w.attempts>=self.max_attempts else 'pending';w.due=self.clock()+min(600,30*2**(w.attempts-1))
        return progress
    def complete(self):
        target=self.expected or set(self.rows)
        return bool(target) and all(k in self.rows and self.rows[k].state=='verified' for k in target)
    def counts(self):return {s:sum(w.state==s for w in self.rows.values()) for s in ('pending','verified','withheld')}

def exact_reader_pin(html,meta):
    """Fail closed unless one active root reader script has the exact pin.
    This checks identity, not JS contents; browser SRI verifies downloaded bytes.
    Never treat a detached attribute, comment or inline text as active script.
    """
    sha=meta.get('reader_sha256');asset=meta.get('reader_asset');sri=meta.get('reader_sri')
    if not isinstance(sha,str) or not re.fullmatch(r'[a-f0-9]{64}',sha):return False
    if not isinstance(asset,str) or not re.fullmatch(r'ms_online_[a-z0-9_]+_'+sha[:16]+r'\.js',asset):return False
    if sri!='sha256-'+base64.b64encode(bytes.fromhex(sha)).decode('ascii'):return False
    class ReaderTags(HTMLParser):
        def __init__(self):super().__init__(convert_charrefs=True);self.scripts=[];self.inert=[]
        def handle_starttag(self,tag,attrs):
            if tag in ('template','noscript'):self.inert.append(tag)
            if tag!='script' or self.inert:return
            entries=[v for k,v in attrs if k=='src']
            # Detect any reader-lookalike path, including external URLs, alternate
            # root paths, and duplicate src attributes; these must be rejected.
            if any(isinstance(v,str) and '/ms_online_' in '/'+urlsplit(v).path.lstrip('/') for v in entries):self.scripts.append(attrs)
        def handle_endtag(self,tag):
            if self.inert and self.inert[-1]==tag:self.inert.pop()
        def handle_startendtag(self,tag,attrs):
            self.handle_starttag(tag,attrs);self.handle_endtag(tag)
    try:
        p=ReaderTags();p.feed(html.decode('utf-8','strict'));p.close()
        if len(p.scripts)!=1:return False
        a=p.scripts[0];d=dict(a)
        if len(d)!=len(a):return False
        return d.get('src')=='/'+asset and d.get('integrity')==sri and d.get('crossorigin')=='anonymous' and 'nomodule' not in d and d.get('type','').lower() in ('','text/javascript','application/javascript','module')
    except (ValueError,UnicodeError,TypeError,AttributeError):return False

def load_pinned_bank(module,host,*,get,bank_path):
    """Fetch only exact public same-origin reader inputs via producer's existing host.
    Refuse mismatched bytes or inactive reader SRI, never change non-GEM ID_PTS.
    Uses injected GET; tests offline; no fallback to a guessed point bank.
    """
    meta=json.loads(Path(bank_path).read_bytes());p=urlsplit(host)
    if p.scheme!='https' or not p.netloc or p.username is not None or p.query or p.fragment:return None
    base=f'{p.scheme}://{p.netloc}'
    for route,digest in [('/online/data/geo.json',meta['geo_sha256']),('/data/geo_extra.json',meta['extra_sha256'])]:
        try:r=get(base+route,timeout=(10,25),allow_redirects=False)
        except Exception:return None
        if r.status_code!=200 or hashlib.sha256(r.content).hexdigest()!=digest:return None
    try:r=get(base+'/',timeout=(10,25),allow_redirects=False)
    except Exception:return None
    if r.status_code!=200 or not exact_reader_pin(r.content,meta):return None
    pts=meta['points'];crc=meta['crc']
    if len(pts)!=meta['count'] or module.id_points.crc16(pts)!=crc:return None
    return pts,crc
