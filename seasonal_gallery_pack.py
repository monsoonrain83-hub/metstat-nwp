"""Checks for same-issuance seasonal gallery inputs and complete outputs."""
from datetime import datetime
from hashlib import sha256
import json
import re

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
    if len(rows)!=expected_months or any(not isinstance(r.get("maps"), dict) or set(r["maps"])!=set(kinds) for r in rows):
        raise ValueError("Incomplete seasonal map set")
    images=[im for r in rows for im in r["maps"].values()]
    if any(not isinstance(im, str) for im in images) or len(set(images))!=len(images):
        raise ValueError("Duplicate seasonal maps across different views")

# The published catalog is a promise about distinct labeled products, not just
# a list of URLs that happen to return 200.

GALLERY_KINDS = ('c', 'mean', 'skill', *(f'm{i}' for i in range(1, 11)))
LANGUAGES = ('fa', 'en')
PARAMETERS = ('prcp', 'tmean')
MAP_NAME = re.compile(r'g_[a-f0-9]{32}')

RESULT_PATHS = {p: f"sfc_result_{p}.json" for p in PARAMETERS}

def result_pair_fingerprint(packs, issued):
    """Identify what maps are based on without rebuilding on a clock-only refresh."""
    if set(packs) != set(PARAMETERS):
        raise ValueError("Both seasonal results are required")
    clean = {}
    months = None
    for par in PARAMETERS:
        item = packs[par]
        validate_pack(item, par, issued)
        axis = [row["t"] for row in item["T"]]
        if months is not None and months != axis:
            raise ValueError("Precipitation and temperature cover different months")
        months = axis
        # A scheduled replay can only change the daily build time. Keep all
        # other provenance, members, values, locations and validity in the hash.
        clean[par] = {k: v for k, v in item.items() if k != "built"}
    blob = json.dumps(clean, sort_keys=True, ensure_ascii=False,
                      separators=(",", ":"), allow_nan=False).encode("utf-8")
    return sha256(b"metstat:seasonal-gallery-result-pair:v1\0" + blob).hexdigest()

def verify_gallery_inputs(read_source, read_result, source_hash, result_hash, issued):
    actual_source = sha256(read_source()).hexdigest()
    if actual_source != source_hash:
        raise RuntimeError("Forecast inputs changed; leaving the live gallery pointer unchanged")
    pairs = {par: json.loads(read_result(RESULT_PATHS[par])) for par in PARAMETERS}
    if result_pair_fingerprint(pairs, issued) != result_hash:
        raise RuntimeError("Forecast results changed; leaving the live gallery pointer unchanged")

def utc_instant(value):
    if not isinstance(value, str):
        raise ValueError('Expected a calendar timestamp')
    t = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if t.tzinfo is None:
        raise ValueError('Expected a timezone')
    return t

def validate_gallery(catalog, *, now=None):
    if not isinstance(catalog, dict) or catalog.get('version') != 1 or catalog.get('image_contract') != 1:
        raise ValueError('Unsupported seasonal gallery')
    built = utc_instant(catalog.get('built'))
    issued = utc_instant(catalog.get('issued'))
    if issued > built or now is not None and built > now:
        raise ValueError('Seasonal gallery publication clock is inconsistent')
    source = catalog.get('source_sha256')
    if not isinstance(source, str) or not re.fullmatch(r'[a-f0-9]{64}', source):
        raise ValueError('Missing seasonal source fingerprint')
    pair = catalog.get('result_pair_sha256')
    if not isinstance(pair, str) or not re.fullmatch(r'[a-f0-9]{64}', pair):
        raise ValueError('Missing seasonal result-pair fingerprint')
    run = catalog.get('run')
    if (not isinstance(run, list) or len(run) != 2 or
        any(type(x) is not int for x in run) or not (1900 <= run[0] <= 2200 and 1 <= run[1] <= 12)):
        raise ValueError('Invalid seasonal source cycle')
    products = catalog.get('products')
    if not isinstance(products, dict) or set(products) != set(LANGUAGES):
        raise ValueError('Missing seasonal gallery language')
    months = None
    names = set()
    for language in LANGUAGES:
        sets = products[language]
        if not isinstance(sets, dict) or set(sets) != set(PARAMETERS):
            raise ValueError('Missing seasonal gallery parameter')
        for parameter in PARAMETERS:
            rows = sets[parameter]
            if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
                raise ValueError('Invalid seasonal month list')
            times = [r.get('t') for r in rows]
            if len(times) != 5 or any(type(t) is not int for t in times) or times != sorted(set(times)):
                raise ValueError('Expected five distinct ordered seasonal months')
            expiries = [utc_instant(r.get('validUntil')) for r in rows]
            if expiries != sorted(set(expiries)) or now is not None and any(t <= now for t in expiries):
                raise ValueError('Seasonal gallery contains expired or unordered months')
            axis = list(zip(times, expiries))
            if months is not None and axis != months:
                raise ValueError('Seasonal month windows disagree between products')
            months = axis
            validate_rendered_images(rows, GALLERY_KINDS, 5)
            for r in rows:
                if not isinstance(r.get('label'), str) or not r['label'].strip():
                    raise ValueError('Seasonal month label is missing')
                for name in r['maps'].values():
                    if not isinstance(name, str) or not MAP_NAME.fullmatch(name):
                        raise ValueError('Invalid seasonal map reference')
                    if name in names:
                        raise ValueError('Seasonal gallery reuses a labeled map')
                    names.add(name)
    return names

def gallery_needs_rebuild(gallery, inputs, source_hash, now, *, result_pair_hash, refresh=False, manual=False):
    if refresh or manual:
        return True
    try:
        validate_gallery(gallery, now=now)
        return (gallery['source_sha256'] != source_hash or gallery['result_pair_sha256'] != result_pair_hash
                or gallery['issued'] != inputs['issued']
                or gallery['run'] != inputs['fc']['start'])
    except (ValueError, TypeError, KeyError, OverflowError):
        return True
