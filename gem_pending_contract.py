"""Pure review-only contract for exact-run GEM snow repair/publication.

No imports from production, no network, filesystem or publisher action.
Integration MUST bind source admissions to verified MscGemSource metadata and
replace only a verified, exact-version manifest under the live uploader lock.
"""
from __future__ import annotations
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
import math
import hashlib
import json
import re
from typing import Mapping

UTC = timezone.utc
RUN = re.compile(r"^[0-9]{10}$")
SHA = re.compile(r"^[0-9a-f]{64}$")
SPEC = {"s1": (1,1,72), "s3": (3,3,144), "s6": (6,6,240),
        "snow24": (24,6,240), "s48": (48,24,240), "s120": (120,24,240),
        "snowacc": (0,6,240)}
REGIONS = frozenset(("iran","fars","me","eu"))
def run_dt(run: str) -> datetime:
    if not isinstance(run,str) or not RUN.fullmatch(run):
        raise ValueError("invalid exact run")
    dt = datetime.strptime(run,"%Y%m%d%H").replace(tzinfo=UTC)
    if dt.hour not in (0,12):
        raise ValueError("GEM native runs must be 00/12 UTC")
    return dt

def is_sha(s: object) -> bool:
    return isinstance(s,str) and SHA.fullmatch(s) is not None

@dataclass(frozen=True, order=True)
class Product:
    run: str
    lead: int
    pid: str
    region: str
    def __post_init__(self):
        d = run_dt(self.run)
        if type(self.lead) is not int or self.lead <= 0:
            raise ValueError("lead must be positive integer hours")
        if self.region not in REGIONS:
            raise ValueError("region outside GEM snow contract")
        raw = self.pid.endswith("r")
        base = self.pid[:-1] if raw else self.pid
        if base not in SPEC or raw and self.region not in ("me","eu"):
            raise ValueError("unsupported GEM snow output")
        # In deployed Engine EU_PIDS excludes snowfall; do not invent EU rows.
        if self.region == "eu":
            raise ValueError("EU snow not admitted by current product matrix")
        h,e,last = SPEC[base]
        if self.lead < h or self.lead > last:
            raise ValueError("lead outside product window")
        end = d + timedelta(hours=self.lead)
        if (h >= 48 and end.hour != 6) or (h < 48 and self.lead % e):
            raise ValueError("lead not on product cadence")
    @property
    def window(self) -> int:
        return SPEC[self.pid.removesuffix("r")][0]
    @property
    def leads(self) -> tuple[int,...]:
        h = self.window
        return (self.lead,) if h == 0 or self.lead == h else (self.lead-h,self.lead)
    @property
    def valid(self) -> str:
        return (run_dt(self.run)+timedelta(hours=self.lead)).strftime("%Y%m%d%H")
    @property
    def paths(self) -> tuple[str,...]:
        ext = "webp" if self.region=="me" else "png"
        raster = f"{self.region}/{self.pid}_{self.valid}.{ext}"
        return (raster, f"me/{self.pid}V_{self.valid}.webp") if self.region=="me" else (raster,)

@dataclass(frozen=True)
class NativeAdmission:
    """A trusted adapter constructs this from verified native ECCC discovery.
    `verified_native` is a caller result, not inferred from an OM URL, temp HEAD,
    stale listing, or mere isinstance. It is NOT proof of snow availability.
    """
    run: str
    source: object = field(compare=False, repr=False)
    verified_native: bool
    advertised_leads: frozenset[int]
    def __post_init__(self):
        run_dt(self.run)
        if any(type(x) is not int or not 0<=x<=240 for x in self.advertised_leads):
            raise ValueError("invalid native discovery lead")

class ExactRunBinding:
    """Keep native source separate from rain/OM; refresh without resetting run."""
    def __init__(self, run: str):
        run_dt(run)
        self.run = run
        self.current: NativeAdmission|None = None
    def refresh(self, candidate: NativeAdmission|None) -> bool:
        if candidate is None or candidate.run!=self.run or candidate.verified_native is not True or candidate.source is None:
            return False              # Keep exact prior admission during transient discovery failure
        self.current = candidate     # Fresh object/step metadata, never replace rain source
        return True
    def source(self):
        return None if self.current is None else self.current.source

@dataclass(frozen=True)
class EndpointProof:
    """Hashes of *raw* matching ECCC GRIBs after verified decode/pair checks.
    Step 0 is implicit zero by convention and is not downloaded.
    For rolling windows adapter also verifies delta snow <= delta precipitation.
    """
    run: str
    lead: int
    snow_sha256: str
    precip_sha256: str
    def __post_init__(self):
        run_dt(self.run)
        if type(self.lead) is not int or not 0 < self.lead <= 240:
            raise ValueError("bad endpoint lead")
        if not is_sha(self.snow_sha256) or not is_sha(self.precip_sha256):
            raise ValueError("missing raw provenance")

@dataclass(frozen=True)
class PreparedCommit:
    """Freeze the actual staged science/bytes before attempting publication.
    The producer revision covers the exact renderer, DEM and ID point-bank
    policy (adapter must bind the full version, not only the source algorithm).
    """
    product: Product
    prior_manifest_sha: str
    producer_revision_sha: str
    staged: tuple[tuple[str,str],...]
    endpoint_proofs: tuple[EndpointProof,...]
    def __post_init__(self):
        if not is_sha(self.prior_manifest_sha) or not is_sha(self.producer_revision_sha):
            raise ValueError("unknown manifest or producer version")
        if tuple(sorted(self.staged))!=self.staged or len(self.staged)!=len(self.product.paths) or set(dict(self.staged))!=set(self.product.paths) or not all(is_sha(v) for _,v in self.staged):
            raise ValueError("staged output pair incomplete")
        if tuple(p.lead for p in self.endpoint_proofs)!=self.product.leads or any(p.run!=self.product.run for p in self.endpoint_proofs):
            raise ValueError("source endpoint provenance incomplete")
    @property
    def version(self) -> str:
        k=self.product
        obj={"model":"gem","run":k.run,"lead":k.lead,"p":k.pid,"r":k.region,
             "producer":self.producer_revision_sha,"staged":self.staged,
             "endpoints":[(p.lead,p.snow_sha256,p.precip_sha256) for p in self.endpoint_proofs]}
        return hashlib.sha256(json.dumps(obj,sort_keys=True,separators=(",",":")).encode()).hexdigest()

@dataclass(frozen=True)
class CommitReceipt:
    product: Product
    version: str
    expected_prior_manifest_sha: str
    actual_prior_manifest_sha: str
    manifest_sha: str
    # Expected staged and subsequently readback hashes use the same exact path set.
    staged: Mapping[str,str]
    readback: Mapping[str,str]
    endpoint_proofs: tuple[EndpointProof,...]
    # Verified by trusted uploader integration, not by an enqueue or HTTP 200.
    atomic_cas_verified: bool
    def valid(self, key: Product) -> bool:
        return (self.product==key and isinstance(self.version,str) and is_sha(self.version)
            and self.atomic_cas_verified is True
            and is_sha(self.expected_prior_manifest_sha)
            and self.actual_prior_manifest_sha==self.expected_prior_manifest_sha
            and is_sha(self.manifest_sha) and self.manifest_sha!=self.actual_prior_manifest_sha
            and set(self.staged)==set(self.readback)==set(key.paths)
            and all(is_sha(v) for v in self.staged.values())
            and dict(self.staged)==dict(self.readback)
            and tuple(sorted(p.lead for p in self.endpoint_proofs))==key.leads
            and all(p.run==key.run for p in self.endpoint_proofs))

@dataclass
class Pending:
    state: str = "pending"
    attempts: int = 0
    due: float = 0.0
    lease_until: float = 0.0
    ticket: int = 0
    reason: str = ""
    prepared: PreparedCommit|None = None

class PendingTracker:
    """No Engine.step callbacks; driver uses only exact snow render + stage/commit.
    Monotonic seconds injected by caller. Claims bounded, leases and retry budget
    prevent busy loops; terminal missing remains explicitly withheld.
    """
    def __init__(self, run: str, *, max_attempts: int=5, base_delay: float=30, max_delay: float=600, lease: float=300):
        run_dt(run)
        if type(max_attempts) is not int or max_attempts<1 or any(not math.isfinite(x) or x<=0 for x in (base_delay,max_delay,lease)) or max_delay<base_delay:
            raise ValueError("invalid retry budget")
        self.run=run
        self.max_attempts=max_attempts; self.base_delay=base_delay; self.max_delay=max_delay; self.lease=lease
        self.items: dict[Product,Pending]={}
    def schedule(self, key: Product, now: float) -> None:
        if key.run!=self.run: raise ValueError("cross-run pending output")
        if not math.isfinite(now): raise ValueError("invalid clock")
        self.items.setdefault(key,Pending(due=now))  # duplicate schedule cannot unresolve or reset retry
    def _retry(self, item: Pending, now: float, reason: str) -> None:
        item.reason=reason
        item.prepared=None
        item.state="withheld" if item.attempts>=self.max_attempts else "pending"
        item.due=now+min(self.max_delay,self.base_delay*2**min(20,item.attempts-1))
    def claim_due(self, *, now: float, limit: int=4) -> list[tuple[Product,int]]:
        if type(limit) is not int or limit<1 or not math.isfinite(now): raise ValueError("invalid claim bounds")
        for item in self.items.values():
            if item.state=="claimed" and item.lease_until<=now:
                self._retry(item,now,"lease expired; reconcile commit first")
        live=sum(item.state=="claimed" for item in self.items.values())
        available=max(0,limit-live)
        eligible=sorted((item.due,k) for k,item in self.items.items() if item.state=="pending" and item.due<=now)[:available]
        result=[]
        for _,k in eligible:
            p=self.items[k];p.state="claimed";p.attempts+=1;p.ticket+=1;p.lease_until=now+self.lease
            result.append((k,p.ticket))
        return result
    def _claimed(self,key: Product,ticket: int,now: float) -> Pending|None:
        p=self.items.get(key)
        if p is None or p.state!="claimed" or p.ticket!=ticket or p.lease_until<=now:
            return None
        return p
    def fail(self,key: Product,ticket: int, *, now: float, reason: str) -> bool:
        p=self._claimed(key,ticket,now)
        if p is None: return False
        self._retry(p,now,reason); return True
    def prepare(self,key: Product,ticket: int, *, now: float, plan: PreparedCommit) -> bool:
        p=self._claimed(key,ticket,now)
        if p is None or plan.product!=key:return False
        if p.prepared is not None:return p.prepared==plan # no mid-ticket plan substitution
        p.prepared=plan;return True
    def commit(self,key: Product,ticket: int, *, now: float, receipt: CommitReceipt) -> bool:
        p=self._claimed(key,ticket,now)
        if p is None:return False
        plan=p.prepared
        if (plan is None or not receipt.valid(key) or receipt.version!=plan.version
            or receipt.expected_prior_manifest_sha!=plan.prior_manifest_sha
            or dict(receipt.staged)!=dict(plan.staged)
            or receipt.endpoint_proofs!=plan.endpoint_proofs):
            self._retry(p,now,"atomic CAS, pair, or endpoint proof incomplete")
            return False
        p.state="verified";p.reason="";return True
    def counts(self) -> dict[str,int]:
        return {s:sum(p.state==s for p in self.items.values()) for s in ("pending","claimed","verified","withheld")}
    def snow_complete(self, expected: set[Product]) -> bool:
        return bool(expected) and all(k.run==self.run and k in self.items and self.items[k].state=="verified" for k in expected)
