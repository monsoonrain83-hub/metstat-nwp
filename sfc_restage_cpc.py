"""Rebuild a verified December input snapshot, with no access to a live writer."""
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
import sys

from sfc_build import parse_tele

INDEX_SHA = 'b8d80cb898671772b6058b1633f98b766c8d74dc7c3f6ebb9940bf344a5e6c6c'
ERA_SHA = '87a003fb44ea86a1d0d3ffe37947032754085fdaeb6efa6a1fccc00ca4c8c862'
NOAA_SHA = 'f20bfc60c89678df5845eb13428893cb1b22d8d58a1c878cc1dad6d700e38b1e'
EXPECTED = {
    'NAO': ('NAO', 0), 'EA': ('EA', 0), 'WP': ('WP', 76),
    'ep/np': ('EP/NP', 76), 'PNA': ('PNA', 76), 'EAWR': ('EA/WR', 75),
    'SCAND': ('SCA', 769), 'POL': ('POL', 923),
}


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def require_digest(raw, expected):
    if sha(raw) != expected:
        raise ValueError('Source snapshot differs from the one audited')


def restage(previous, noaa, target, *, now=None):
    index_raw = (previous / 'sfc_idx.json').read_bytes()
    era = (previous / 'era5_iran.json').read_bytes()
    noaa_raw = noaa.read_bytes()
    for data, expected in ((index_raw, INDEX_SHA), (era, ERA_SHA), (noaa_raw, NOAA_SHA)):
        require_digest(data, expected)
    idx = json.loads(index_raw)
    if idx['fc']['start'] != [2026, 12] or idx['fc'].get('mock'):
        raise ValueError('Only the real December snapshot is accepted')
    original_issue = idx['issued']
    digest_fc = sha(json.dumps(idx['fc'], sort_keys=True).encode())
    for label, (column, expected) in EXPECTED.items():
        old = idx['v'][label]
        corrected = parse_tele(noaa_raw.decode(), column, len(old))
        if sum(x != y for x, y in zip(old, corrected, strict=True)) != expected:
            raise ValueError(f'Unexpected audit result: {label}')
        idx['v'][label] = corrected
    if idx['v']['POL'][922] != -1.53:
        raise ValueError('Incorrect observed POL for Nov 2026')
    now = (now or datetime.now(timezone.utc)).isoformat(timespec='seconds').replace('+00:00', 'Z')
    if now <= original_issue:
        raise ValueError('The rebuilt package must have a later revision timestamp')
    idx['issued'] = now
    corrected = json.dumps(idx, ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode()
    target.mkdir(exist_ok=False)
    (target / 'sfc_idx.json').write_bytes(corrected)
    (target / 'era5_iran.json').write_bytes(era)
    proof = {'run': idx['fc']['start'], 'prior_issue': original_issue, 'issued': now,
             'original_C3S_forecast_sha256': digest_fc, 'source_sha256': sha(corrected + era),
             'noaa_sha256': NOAA_SHA, 'monthly_values_corrected': sum(n for _, n in EXPECTED.values()),
             'observed_pol_nov_2026': -1.53}
    (target / 'cpc-source-proof.json').write_text(json.dumps(proof, indent=2) + '\n')
    return proof


if __name__ == '__main__':
    print(json.dumps(restage(*(Path(a) for a in sys.argv[1:])), indent=2))
