"""Read-only live World verification, with literal file identity and bounded downloads."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, build_opener

from PIL import Image
from world_contract import validate_candidate, public_receipt

BASE = 'https://wtafkik.ir/online/data/world-zoom-v1/'
MAX_BYTES = 8 * 1024 * 1024
WIDTH, HEIGHT = 2880, 1440

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None

def load_https(url):
    with build_opener(NoRedirect()).open(url, timeout=18) as response:
        if response.status != 200 or response.geturl() != url:
            raise ValueError('unexpected HTTP destination or response')
        if response.headers.get_content_type() != 'image/webp':
            raise ValueError('wrong media type')
        size = response.headers.get('Content-Length')
        if size and not 0 < int(size) <= MAX_BYTES:
            raise ValueError('bad response length')
        blob = response.read(MAX_BYTES + 1)
        if size and int(size) != len(blob):
            raise ValueError('incomplete response')
        return blob

def inspect_image(blob, frame):
    if not 0 < len(blob) <= MAX_BYTES:
        raise ValueError('image exceeds byte budget')
    dig = sha256(blob).hexdigest()
    if dig != frame['digest']:
        raise ValueError('public bytes do not match candidate')
    with Image.open(BytesIO(blob)) as image:
        if image.format != 'WEBP' or image.size != (WIDTH, HEIGHT):
            raise ValueError('wrong output geometry or format')
        image.load()
    return dig

def verify(current, candidate, model, now, fetch=load_https):
    out = validate_candidate(current, candidate, model, now)
    series = candidate['models'][model]
    run = series['run']
    start = datetime.strptime(run, '%Y%m%d%H').replace(tzinfo=timezone.utc)

    def check(frame):
        step, param = frame['s'], frame['p']
        valid = (start + timedelta(hours=step)).strftime('%Y%m%d%H')
        url = f'{BASE}{model}/{run}/{param}_{valid}.webp'
        if urlsplit(url).netloc != 'wtafkik.ir':
            raise ValueError('unexpected destination')
        blob = fetch(url)
        digest = inspect_image(blob, frame)
        return dict(model=model, run=run, p=param, s=step, valid=valid,
                    digest=digest, size=[WIDTH, HEIGHT], format='WEBP', bytes=len(blob))

    with ThreadPoolExecutor(max_workers=4) as pool:
        rows = list(pool.map(check, series['frames']))
    verified = public_receipt(model, series, rows, now)
    return {**out, 'verified': verified, 'rows': rows, 'readOnly': True}

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('active', type=Path)
    ap.add_argument('candidate', type=Path)
    ap.add_argument('model', choices=('gfs', 'ecmwf'))
    args = ap.parse_args()
    result = verify(json.loads(args.active.read_bytes()), json.loads(args.candidate.read_bytes()),
                    args.model, datetime.now(timezone.utc))
    print(json.dumps(result, indent=2))

if __name__ == '__main__':
    main()
