"""Bounded GEM-only atomic commit client. Local review; no auto publication.
Transport is injected; existing uploader auth and timeout policy are not changed.
Never fall back to generic put/putm. State CAS is refreshed after conflicts;
immutable staged payloads are reconciled after lost replies before any retry.
"""
from __future__ import annotations
import hashlib,json
from dataclasses import dataclass
from typing import Callable,Mapping
from gem_pending_contract import Product,EndpointProof,PreparedCommit,is_sha

CAPABILITY='gem-snow-atomic-v1'
STATUS='gemSnowStatus'
COMMIT='gemSnowCommit'

class CapacityHold(Exception):
    """Typed HTTP 507 from the exact GEM transaction transport."""

def digest(data:bytes)->str:return hashlib.sha256(data).hexdigest()

@dataclass(frozen=True)
class Payload:
    product:Product
    producer_revision_sha:str
    raster:bytes
    value:bytes|None
    endpoints:tuple[EndpointProof,...]
    def __post_init__(self):
        if not self.raster or (self.product.region=='me') != bool(self.value):raise ValueError('exact raster/value payload required')
        # Validate exact paths, proofs, hashes and producer revision before any call.
        self.plan('0'*64)
    @property
    def bytes_by_path(self):
        return dict(zip(self.product.paths,(self.raster,self.value) if self.value is not None else (self.raster,)))
    @property
    def hashes(self):return {p:digest(b) for p,b in self.bytes_by_path.items()}
    def plan(self,state_sha):
        # The existing PreparedCommit field is named prior_manifest_sha; host CAS
        # is now against the authoritative per-model current/retained state bytes.
        return PreparedCommit(self.product,state_sha,self.producer_revision_sha,tuple(sorted(self.hashes.items())),self.endpoints)
    @property
    def sv(self):return self.plan('0'*64).version
    @property
    def selector(self):
        k=self.product;return dict(model='gem',run=k.run,region=k.region,pid=k.pid,lead=k.lead)

@dataclass(frozen=True)
class VerifiedPublication:
    product:Product
    sv:str
    state_sha256:str
    manifest_sha256:str
    readback:Mapping[str,str]
    reconciled:bool

class AtomicSnowClient:
    def __init__(self,call:Callable,capabilities,*,attempt_limit=3):
        if type(attempt_limit) is not int or not 1<=attempt_limit<=5:raise ValueError('bounded attempts')
        self.call=call;self.cap=CAPABILITY in (capabilities or []);self.limit=attempt_limit;self.last_reason='not attempted';self.capacity_hold=False
    def _status(self,p):
        try:r=self.call(STATUS,js=p.selector)
        except CapacityHold:self.capacity_hold=True;self.last_reason='capacity hold';return None
        except Exception:self.last_reason='status transport';return None
        if not isinstance(r,dict) or r.get('ok') is not True or not is_sha(r.get('state_sha256')):self.last_reason='status not acknowledged';return None
        if any(r.get(k)!=v for k,v in p.selector.items() if k!='model') or r.get('valid')!=p.product.valid:self.last_reason='status identity';return None
        if r.get('sv') is not None and not is_sha(r.get('sv')):self.last_reason='status version invalid';return None
        return r
    def _verify_status(self,p,r,reconciled):
        if not r or r.get('sv')!=p.sv or r.get('manifest_sv')!=p.sv or r.get('manifest_verified') is not True or r.get('readback_verified') is not True or not is_sha(r.get('manifest_sha256')) or r.get('readback')!=p.hashes:return None
        return VerifiedPublication(p.product,p.sv,r['state_sha256'],r['manifest_sha256'],dict(p.hashes),reconciled)
    def publish(self,p:Payload, *, expected_existing_sv=None):
        """Returns VerifiedPublication only after a fresh status readback, else None.
        No capability means no network call. Lost ACK is never interpreted as fail
        until authoritative status was fetched; absent status cannot authorize put.
        Caller schedules bounded later retry instead of stepping cumulative state.
        """
        self.last_reason='unverified';self.capacity_hold=False
        if not self.cap or (expected_existing_sv is not None and not is_sha(expected_existing_sv)):self.last_reason='capability or expected version';return None
        for i in range(self.limit):
            old=self._status(p)
            if old is None:return None
            already=self._verify_status(p,old,True)
            if already:return already
            # Reconcile only a lagging catalog with verified immutable version bytes.
            # Corrupt or incomplete same-version bytes must never be overwritten.
            if old.get('sv')==p.sv:
                if old.get('readback_verified') is not True or old.get('readback')!=p.hashes:self.last_reason='existing version readback';return None
                baseline_sv=p.sv
            elif old.get('sv')!=expected_existing_sv:self.last_reason='existing version mismatch';return None
            else:baseline_sv=expected_existing_sv
            plan=p.plan(old['state_sha256'])
            proof=[dict(lead=e.lead,snow_sha256=e.snow_sha256,precip_sha256=e.precip_sha256) for e in p.endpoints]
            d=dict(p.selector);d['lead']=str(d['lead']);d.update(expected_state_sha256=old['state_sha256'],expected_existing_sv=baseline_sv or '',producer_revision_sha=p.producer_revision_sha,expected_version=plan.version,proof_json=json.dumps(proof,separators=(',',':')),raster_sha256=p.hashes[p.product.paths[0]])
            f={'raster':(p.product.paths[0].split('/')[-1],p.raster,'image/webp' if p.product.region=='me' else 'image/png')}
            if p.value is not None:
                d['value_sha256']=p.hashes[p.product.paths[1]];f['value']=(p.product.paths[1].split('/')[-1],p.value,'image/webp')
            try:r=self.call(COMMIT,data=d,files=f)
            except CapacityHold:r=None;self.capacity_hold=True
            except Exception:r=None
            # Never trust an ACK in isolation. An independent exact readback follows
            # success, conflict or lost reply. This also prevents a retry after commit.
            new=self._status(p)
            verified=self._verify_status(p,new,not isinstance(r,dict) or r.get('ok') is not True)
            if verified:return verified
            if self.capacity_hold:self.last_reason='capacity hold';return None
            if new is None:return None
            if new.get('sv')==p.sv:self.last_reason='committed version unverified';return None
            # Unacknowledged or invalid ACK with stable state: yield to outer bounded
            # pending queue, not repeated immediate submissions. CAS conflict may retry
            # using new preflight if state actually moved and product not changed.
            if new['state_sha256']==old['state_sha256'] or new.get('sv')!=old.get('sv'):self.last_reason='commit not reconciled';return None
        self.last_reason='CAS attempt limit'
        return None
