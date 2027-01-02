"""Scoped GEM publication scheduler, no network at import time, no forced run.
Uses immutable reviewed browser bank. Production integration must pin exact
reader/geo/extra revisions and activate only after host and UI are ready.
"""
from __future__ import annotations
import base64,hashlib,json,os,re,time,queue,sys,threading
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit
from dataclasses import dataclass
from gem_pending_contract import Product
from gem_snow_atomic_client import AtomicSnowClient,CAPABILITY
from gem_snow_render_job import build

# Optional telemetry only. One bounded per-process worker; never waits on the
# output sink from a model thread. Raw writes avoid BufferedWriter shutdown
# locks when the CI pipe is blocked. No global stdout flags or handlers change.
_NATIVE_DIAG_QUEUE=queue.Queue(maxsize=32)
_NATIVE_DIAG_START=threading.Lock()
_NATIVE_DIAG_STARTED=False
_NATIVE_DIAG_FIXED=frozenset((
    'native exact-run/grid unavailable','not GEM','not official GEM source',
    'official grid marked bad','official directory absent',
    'official directory contract differs','ordinary grid absent',
    'official discovery disabled: configuration','official discovery disabled: circuit open',
    'official discovery exception','no official metadata','official metadata absent:','no verified official leads:'))
_NATIVE_DIAG_COUNT=re.compile(r'(?:list|head)_http_(?:200|401|403|404|429|[1-5]xx|invalid)|(?:list|head)_exception|list_empty|cycle_dirs|lead_dirs|run_identity_absent|verified_leads')
_NATIVE_DIAG_FIELDS=frozenset(('lo0','la0','dx','dy','i0','i1','j0','j1'))

def native_reason_safe(reason):
    # Only fixed reason vocabulary and bounded numeric evidence can be logged.
    # URLs, arbitrary exception messages, credentials and unknown keys drop.
    fallback='native exact-run/grid unavailable'
    if type(reason) is not str or len(reason)>400:return fallback
    if reason in _NATIVE_DIAG_FIXED:return reason
    for prefix in ('official metadata absent: ','no verified official leads: '):
        if reason.startswith(prefix):
            data=reason[len(prefix):]
            if not data:return prefix.rstrip()
            keys=set()
            for item in data.split(','):
                key,sep,value=item.partition('=')
                if not sep or key in keys or not _NATIVE_DIAG_COUNT.fullmatch(key) or not re.fullmatch(r'[0-9]{1,10}',value):return fallback
                keys.add(key)
            return reason
    if reason.startswith('grid fields differ: '):
        fields=reason[20:].split(',')
        if fields and len(fields)==len(set(fields)) and set(fields)<=_NATIVE_DIAG_FIELDS:return reason
    if re.fullmatch(r'official reference time differs: expected [0-9]{10}, actual (?:[0-9]{10}|unknown)',reason):return reason
    return fallback

def _native_diag_raw_write(data):
    # No calls to print/flush/log callback, no retry of a short/broken write.
    os.write(sys.stdout.fileno(),data)

def _native_diag_worker():
    while True:
        data=_NATIVE_DIAG_QUEUE.get()
        try:_native_diag_raw_write(data)
        except Exception:pass
        finally:_NATIVE_DIAG_QUEUE.task_done()

def native_admission_log(run,phase,reason):
    global _NATIVE_DIAG_STARTED
    try:
        run=run if isinstance(run,str) and re.fullmatch(r'[0-9]{10}|unknown',run) else 'unknown'
        phase=phase if phase in ('early','after','discover') else 'discover'
        reason=native_reason_safe(reason)
        stamp=time.strftime('%H:%M:%S ',time.gmtime())
        data=(f'{stamp}  GEM snow {run} [{phase}]: native unavailable: {reason}\n').encode('ascii')
        if len(data)>512:return
        if not _NATIVE_DIAG_STARTED:
            if not _NATIVE_DIAG_START.acquire(blocking=False):return
            try:
                if not _NATIVE_DIAG_STARTED:
                    # Mark attempted before start; a failure disables only telemetry.
                    _NATIVE_DIAG_STARTED=True
                    threading.Thread(target=_native_diag_worker,name='gem-native-diagnostic',daemon=True).start()
            finally:_NATIVE_DIAG_START.release()
        _NATIVE_DIAG_QUEUE.put_nowait(data)
    except Exception:pass

def active(run,env=None):
    v=(os.environ if env is None else env).get('NWP_GEM_SNOW_ATOMIC_FROM','')
    return isinstance(v,str) and len(v)==10 and v.isdigit() and v[-2:] in ('00','12') and run>=v

@dataclass
class Work:
    attempts:int=0
    due:float=0
    state:str='pending'
    verified_version:str|None=None
    recovery_rounds:int=0
    reason:str='' 

class Runtime:
    def __init__(self,module,eng,st,points,crc,client,*,clock=time.monotonic,max_attempts=5):
        self.module=module;self.eng=eng;self.st=st;self.points=points;self.crc=crc;self.client=client;self.clock=clock;self.max_attempts=max_attempts;self.rows={}
        self.expected=set();self.blocked_until=0.;self.run=st.run.strftime('%Y%m%d%H')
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
        native = {h for h in native_leads if type(h) is int and 0 <= h <= 240}
        for k in self.matrix(native,shard):
            if all(h in native for h in k.leads): self.schedule(k)
    def work(self,limit=4,budget_s=25,report=None):
        # Only stable, high-value first frames are promoted. Remaining rows stay FIFO.
        def order(kv):
            key,w=kv
            rank = 0 if key.lead == 24 and key.pid == 'snow24' else 1 if key.lead == 24 and key.pid == 'snowacc' else 2
            region = ('me','iran','fars').index(key.region)
            return (rank, region if rank < 2 else 0, w.due, key)
        if not self.client.cap or self.clock()<self.blocked_until:return 0
        start=self.clock();progress=0
        for key,w in sorted(self.rows.items(),key=order):
            if limit<=0 or self.clock()-start>=budget_s:break
            if w.due>self.clock():continue
            if w.state=='cooldown':
                w.state='pending';w.attempts=0
            if w.state!='pending':continue
            limit-=1;w.attempts+=1
            reason='native/render withheld';capacity_hold=False
            try:
                payload=build(self.module,self.eng,self.st,self.eng.regions[key.region],key,id_pts=self.points,crc=self.crc)
                receipt=self.client.publish(payload) if payload is not None else None
                if payload is not None:
                    capacity_hold=getattr(self.client,'capacity_hold',False) is True
                    if receipt is None: reason='atomic '+getattr(self.client,'last_reason','unverified')
            except Exception as e:
                receipt=None;reason='exception '+type(e).__name__
            if receipt is not None:
                w.state='verified';w.verified_version=receipt.sv;self.st.have.add(key.paths[0]);progress+=1
                if report: report(key,w,'verified '+receipt.sv[:12])
                if capacity_hold:
                    self.blocked_until=self.clock()+600
                    break
            elif capacity_hold:
                # Quota denial is not a defective frame. Preserve the retry budget.
                w.attempts-=1;w.reason='atomic capacity hold';w.due=self.clock()+600
                self.blocked_until=w.due
                if report:report(key,w,w.reason)
                break
            else:
                w.reason=reason
                transient=reason in ('atomic status transport','atomic status not acknowledged','atomic commit not reconciled','atomic CAS attempt limit','atomic committed version unverified')
                hard=reason in ('atomic existing version mismatch','atomic existing version readback','atomic status identity','atomic status version invalid','atomic capability or expected version')
                if hard:
                    w.state='withheld';w.due=float('inf')
                elif w.attempts>=self.max_attempts:
                    if transient and w.recovery_rounds<2:
                        w.recovery_rounds+=1;w.state='cooldown';w.due=self.clock()+600
                    else:w.state='withheld';w.due=float('inf')
                else:
                    w.state='pending';w.due=self.clock()+min(600,30*2**(w.attempts-1))
                if report and (w.attempts==1 or w.state in ('withheld','cooldown')):report(key,w,reason)
                if transient:
                    # Shared host refusal/uncertainty: do not burn attempts on every remaining frame.
                    self.blocked_until=self.clock()+300
                    break
        return progress
    def complete(self):
        target=self.expected or set(self.rows)
        return bool(target) and all(k in self.rows and self.rows[k].state=='verified' for k in target)
    def counts(self):return {s:sum(w.state==s for w in self.rows.values()) for s in ('pending','verified','withheld','cooldown')}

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

def approved_reader_pins(meta, bank_path):
    """A repo-pinned compatibility manifest, never a host-controlled allowlist.
    Strict single-reader admission remains the default for other consumers.
    """
    canonical=lambda v:json.dumps(v,sort_keys=True,separators=(',',':'),ensure_ascii=True).encode('ascii')
    expected=meta.get('reader_compat_sha256')
    if not isinstance(expected,str) or not re.fullmatch(r'[a-f0-9]{64}',expected):raise ValueError('compat manifest pin')
    path=Path(bank_path).parent/'gem_reader_compat.json'
    if path.is_symlink():raise ValueError('compat symlink')
    with path.open('rb') as f:b=f.read(16385)
    if len(b)>16384 or hashlib.sha256(b).hexdigest()!=expected:raise ValueError('compat manifest hash')
    c=json.loads(b);pts=meta['points']
    if set(c)!= {'schema','count','crc','points_sha256','geo_sha256','extra_sha256','readers'} or c['schema']!='gem-snow-reader-compat-v1' or c['count']!=meta['count'] or c['crc']!=meta['crc'] or c['points_sha256']!=hashlib.sha256(canonical(pts)).hexdigest() or any(c[k]!=meta[k] for k in ('geo_sha256','extra_sha256')):raise ValueError('compat bank identity')
    readers=c['readers'];keys=('reader_asset','reader_sha256','reader_sri')
    if not isinstance(readers,list) or not 1<=len(readers)<=3 or any(not isinstance(x,dict) or set(x)!=set(keys) for x in readers):raise ValueError('compat reader list')
    if len({x['reader_asset'] for x in readers})!=len(readers) or {k:meta[k] for k in keys} not in readers:raise ValueError('compat primary pin')
    for x in readers:
        h=x['reader_sha256']
        if not isinstance(h,str) or not re.fullmatch(r'[a-f0-9]{64}',h) or not isinstance(x['reader_asset'],str) or not re.fullmatch(r'ms_online_[a-z0-9_]+_'+h[:16]+r'\.js',x['reader_asset']) or x['reader_sri']!='sha256-'+base64.b64encode(bytes.fromhex(h)).decode('ascii'):raise ValueError('compat reader identity')
    return readers

def load_pinned_bank(module,host,*,get,bank_path,report=None,allow_compatible=False):
    """Fetch only exact public same-origin reader inputs via producer's existing host.
    Refuse mismatched bytes or inactive reader SRI, never change non-GEM ID_PTS.
    Uses injected GET; tests offline; no fallback to a guessed point bank.
    """
    def fail(code):
        if report: report(code)
        return None
    meta=json.loads(Path(bank_path).read_bytes());p=urlsplit(host)
    if p.scheme!='https' or not p.netloc or p.username is not None or p.query or p.fragment:return fail('host identity')
    base=f'{p.scheme}://{p.netloc}'
    for label,route,digest in [('geo','/online/data/geo.json',meta['geo_sha256']),('extra','/data/geo_extra.json',meta['extra_sha256'])]:
        try:r=get(base+route,timeout=(10,25),allow_redirects=False)
        except Exception as e:return fail(label+' transport '+type(e).__name__)
        if r.status_code!=200:return fail(label+' HTTP '+str(r.status_code))
        if hashlib.sha256(r.content).hexdigest()!=digest:return fail(label+' hash mismatch')
    try:r=get(base+'/',timeout=(10,25),allow_redirects=False)
    except Exception as e:return fail('root transport '+type(e).__name__)
    if r.status_code!=200:return fail('root HTTP '+str(r.status_code))
    # A checked-in manifest permits either exact pre-approved immutable reader.
    # No dynamic trust in root HTML or mutable remote list. Unknown root stays HOLD.
    if allow_compatible and 'reader_compat_sha256' in meta:
        try:pins=approved_reader_pins(meta,bank_path)
        except (ValueError,TypeError,KeyError,OSError):return fail('reader compatibility manifest invalid')
        if sum(exact_reader_pin(r.content,p) for p in pins)!=1:return fail('reader pin mismatch')
    elif not exact_reader_pin(r.content,meta):return fail('reader pin mismatch')
    pts=meta['points'];crc=meta['crc']
    if len(pts)!=meta['count'] or module.id_points.crc16(pts)!=crc:return fail('point bank identity')
    return pts,crc

def tick(module,eng,st,shard,log,*,phase,limit=4,budget_s=25):
    """Independently service native GEM snow before and after ordinary map history.
    Admission failures are throttled and visible; no alternate source/transport.
    """
    run=st.run.strftime('%Y%m%d%H')
    if st.model!='gem' or eng.a.mock or eng.sink_only or not eng.up.host or not active(run):
        return 0,False
    now=time.monotonic()
    def diag(code):
        prior=getattr(st,'gem_snow_diag',None)
        if prior is None or prior[0]!=code or now-prior[1]>=300:
            log(f'  GEM snow {run} [{phase}]: {code}')
            st.gem_snow_diag=(code,now)
    native=getattr(st,'gem_snow_src',None)
    if native is None or not module.gem_bind_native_source(st,native):
        reason=native_reason_safe((module.gem_native_admission_reason(st,native) if native is not None else getattr(st,'gem_snow_admission_reason',None)) or 'native exact-run/grid unavailable')
        code='native unavailable: '+reason
        prior=getattr(st,'gem_snow_diag',None)
        if prior is None or prior[0]!=code or now-prior[1]>=300:
            st.gem_snow_diag=(code,now)
            native_admission_log(run,phase,reason)
        return 0,False
    if CAPABILITY not in eng.up.gem_caps:
        diag('host atomic capability missing');return 0,False
    rt=getattr(st,'gem_atomic_runtime',None)
    if now>=getattr(st,'gem_bank_next',0):
        st.gem_bank_next=now+300
        try:
            b=load_pinned_bank(module,eng.up.host,get=eng.up._sess().get,bank_path=Path(module.HERE)/'gem_snow_bank_pin.json',report=diag,allow_compatible=True)
            if b is not None:
                if rt is None:
                    st.gem_atomic_runtime=rt=Runtime(module,eng,st,*b,AtomicSnowClient(eng.up.gem_call_once,eng.up.gem_caps,attempt_limit=1))
                    diag(f'atomic admitted, bank {len(b[0])}, CRC {b[1]}')
                elif b!=(rt.points,rt.crc):
                    raise ValueError('point bank changed')
                st.gem_bank_verified=True
            else:st.gem_bank_verified=False
        except Exception as e:
            diag('admission exception '+type(e).__name__);st.gem_bank_verified=False
    if rt is None or not getattr(st,'gem_bank_verified',False):return 0,False
    rt.discover(native._steps,shard)
    def report(key,w,reason):
        log(f'  GEM snow {run} {key.region}/{key.pid} +{key.lead}h attempt {w.attempts}: {reason}')
    # No generic source timeouts during this dedicated bounded pass. Restore even if rendering raises.
    previous=getattr(native,'_gem_runtime_bounded',False)
    native._gem_runtime_bounded=True
    try:
        count=rt.work(limit=limit,budget_s=budget_s,report=report)
    finally:
        native._gem_runtime_bounded=previous
    if now>=getattr(st,'gem_snow_counts_next',0) or count:
        st.gem_snow_counts_next=now+300
        log(f'  GEM snow {run} [{phase}]: native {len(native._steps)} leads, {rt.counts()}')
    return count, max(native._steps or {0:0})>=240 and rt.complete()
