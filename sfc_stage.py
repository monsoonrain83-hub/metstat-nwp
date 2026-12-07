"""Seasonal bundle checks; no production write operation lives in this module."""
import base64
import hashlib
from io import BytesIO
import json
from pathlib import Path
import re

MAX_BUNDLE_BYTES = 1_000_000_000
MAX_MEMBER_BYTES = 20_000_000
KINDS = frozenset(('c', 'mean', 'skill', *(f'm{i}' for i in range(1, 11))))
INPUTS = ('sfc_idx.json', 'era5_iran.json')


def read_local(directory, name, maximum=MAX_MEMBER_BYTES):
    if Path(name).name != name:
        raise ValueError('Invalid staged filename')
    p = Path(directory) / name
    if not p.is_file() or p.is_symlink():
        raise ValueError(f'Missing or unexpected staged file: {name}')
    with p.open('rb') as fp:
        data = fp.read(maximum + 1)
    if not 0 < len(data) <= maximum:
        raise ValueError(f'Invalid staged file size: {name}')
    return data


def require_offline(stage_dir, upload_host):
    if stage_dir and upload_host:
        raise ValueError('A staged run cannot upload to the public host')


def read_inputs(directory):
    a, b = (read_local(directory, x) for x in INPUTS)
    index, era = map(json.loads, (a, b))
    if index.get('ver') != 1 or not index.get('v') or not index.get('issued'):
        raise ValueError('Missing seasonal index data')
    fc = index.get('fc', {})
    start = fc.get('start', [])
    if (fc.get('mock') or not fc.get('z') or len(start) != 2
            or any(type(x) is not int for x in start)
            or not 2000 <= start[0] <= 2099 or not 1 <= start[1] <= 12):
        raise ValueError('The bundle must contain a real seasonal cycle')
    if era.get('v') != 1 or not era.get('pts') or not era.get('pr') or not era.get('t2'):
        raise ValueError('Missing ERA5 data for both variables')
    return a, b


def verify_bundle(inputs, packs, images, *, expected_cycle, max_bytes=MAX_BUNDLE_BYTES):
    from PIL import Image
    a, b = read_inputs(inputs)
    index = json.loads(a)
    if index['fc']['start'] != list(expected_cycle):
        raise ValueError('Wrong seasonal release cycle')
    source_hash = hashlib.sha256(a + b).hexdigest()
    pointer = read_local(images, 'gallery_latest.json')
    gallery = json.loads(pointer)
    exact_issue = index['issued'].replace('.000Z', 'Z')
    if (gallery.get('version') != 1 or gallery.get('source_sha256') != source_hash
            or gallery.get('run') != list(expected_cycle) or gallery.get('issued') != index['issued']):
        raise ValueError('Gallery does not match its inputs')
    rawpacks = {}
    for par in ('prcp', 'tmean'):
        raw = read_local(packs, f'sfc_result_{par}.json')
        pack = json.loads(raw)
        months = [x.get('t') for x in pack['T']]
        if (pack.get('par') != par or pack.get('issued', '').replace('.000Z', 'Z') != exact_issue
                or len(months) != 5 or any(type(x) is not int for x in months)
                or months != list(range(months[0], months[0] + 5))):
            raise ValueError('Forecast cache is incomplete or belongs to a different issue')
        rawpacks[par] = (raw, months)
    expected = {}
    products = gallery.get('products', {})
    if set(products) != {'fa', 'en'}:
        raise ValueError('Missing language')
    total = len(a) + len(b) + len(pointer) + sum(len(a) for a, _ in rawpacks.values())
    if total > max_bytes:
        raise ValueError('Staged release exceeds its capacity budget')
    count = 0
    for lang, ps in products.items():
        if set(ps) != set(rawpacks):
            raise ValueError('Missing forecast variable')
        for par, rows in ps.items():
            if [r.get('t') for r in rows] != rawpacks[par][1]:
                raise ValueError('Gallery month and cache month disagree')
            for row in rows:
                refs = row['maps']
                if set(refs) != KINDS or len(set(refs.values())) != len(KINDS):
                    raise ValueError('Missing or duplicate map kinds')
                count += len(refs)
                for n in refs.values():
                    if not re.fullmatch(r'g_[a-f0-9]{32}', n):
                        raise ValueError('Invalid asset identifier')
                    if n in expected:
                        raise ValueError('Duplicate map between different products')
                    raw = read_local(images, n + '.json')
                    h = hashlib.sha256(raw).hexdigest()
                    if n != 'g_' + h[:32]:
                        raise ValueError('Image hash does not match the catalogue')
                    data = json.loads(raw)['png']
                    prefix = 'data:image/png;base64,'
                    if not data.startswith(prefix):
                        raise ValueError('Expected a PNG image')
                    with Image.open(BytesIO(base64.b64decode(data.removeprefix(prefix), validate=True))) as im:
                        if im.format != 'PNG' or min(im.size) < 1000 or max(im.size) > 10000:
                            raise ValueError('Unexpected raster format or size')
                        im.verify()
                    total += len(raw)
                    if total > max_bytes:
                        raise ValueError('Staged release exceeds its capacity budget')
                    expected[n] = h
    if count != 260 or len(expected) != 260:
        raise ValueError('A production bundle must contain 260 distinct verified maps')
    return {'run': list(expected_cycle), 'issued': exact_issue, 'bytes': total,
            'maps': count, 'source_sha256': source_hash, 'images': expected}


if __name__ == '__main__':
    import argparse
    p = argparse.ArgumentParser()
    p.add_argument('--inputs', required=True)
    p.add_argument('--packs', required=True)
    p.add_argument('--images', required=True)
    p.add_argument('--year', required=True, type=int)
    p.add_argument('--month', required=True, type=int)
    a = p.parse_args()
    print(json.dumps(verify_bundle(a.inputs, a.packs, a.images, expected_cycle=(a.year, a.month)), indent=2))
