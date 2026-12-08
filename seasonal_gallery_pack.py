"""Checks for same-issuance seasonal gallery inputs and complete outputs."""
from datetime import datetime

def validate_pack(pack, parameter, issued):
    def instant(s):
        return datetime.fromisoformat(s.replace("Z","+00:00"))
    if pack.get("ver")!=3 or pack.get("par")!=parameter or not pack.get("issued") or instant(pack["issued"])!=instant(issued):
        raise ValueError(f"Stale or mismatched forecast pack: {parameter}")
    rows=pack.get("T") or []
    times=[r.get("t") for r in rows]
    if (len(rows)!=5 or any(type(t) is not int for t in times) or
        times!=sorted(set(times)) or not all(isinstance(r.get("pts"),list) and r["pts"] for r in rows)):
        raise ValueError(f"Incomplete forecast pack: {parameter}")

def validate_rendered_images(rows, kinds, expected_months):
    if len(rows)!=expected_months or any(set(r.get("maps",{}))!=set(kinds) for r in rows):
        raise ValueError("Incomplete seasonal map set")
    images=[im for r in rows for im in r["maps"].values()]
    if len(set(images))!=len(images):
        raise ValueError("Duplicate seasonal maps across different views")
