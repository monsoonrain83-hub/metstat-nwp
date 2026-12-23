import json
import hashlib
from datetime import datetime, timezone
import os
import sys
from urllib.error import HTTPError
from urllib.request import urlopen, Request
from seasonal_upload import validate_json, upload, check_live_index
from seasonal_gallery_pack import PARAMETERS, RESULT_PATHS, gallery_needs_rebuild, result_pair_fingerprint
import time

BASE = 'https://wtafkik.ir/online/data/'


def read(name):
    with urlopen(Request(BASE + name, headers={'Cache-Control':'no-cache'}), timeout=90) as r:
        return r.read()

def get(name):
    return json.loads(read(name))


models = get('manifest.json')['models']
run = models['ecmwfseas']['run']
target = [int(run[:4]), int(run[4:6])]
if '--publish-input' in sys.argv:
    data = open('sfc_new/sfc_idx.json','rb').read()
    new = validate_json(data)
    if new['fc']['start'] != target or new['fc'].get('mock') or not new['fc'].get('z'):
        raise ValueError('Actual new SEAS cycle not ready')
    previous = get('sfc/sfc_idx.json').get('fc', {}).get('start')
    if previous and previous > target:
        raise ValueError('Refusing to replace a newer public seasonal run')
    upload(os.environ['MX_HOST'], os.environ['MX_KEY'], 'sfc_idx.json', data)
    # A 200 alone does not prove that the site is serving the new input.
    for attempt in range(3):
        try:
            check_live_index(data, read('sfc/sfc_idx.json?verify=' + hashlib.sha256(data).hexdigest()))
            break
        except (RuntimeError, OSError):
            if attempt == 2: raise
            time.sleep(2)
else:
    index_data = read('sfc/sfc_idx.json')
    inputs = json.loads(index_data)
    source_hash = hashlib.sha256(index_data + read('sfc/era5_iran.json')).hexdigest()
    try:
        gallery = get('sfc/gallery_latest.json')
    except HTTPError as e:
        if e.code != 404: raise
        gallery = {}
    except (ValueError, UnicodeError):
        # A readable but invalid catalog needs a rebuild, not a successful skip.
        gallery = {}
    current = inputs.get('fc',{}).get('start') or [0,0]
    refresh = models['ecmwfseas'].get('status') == 'complete' and current < target
    manual = os.getenv('MANUAL') == 'true'
    if refresh or manual:
        # A manual run or a new official input may precede the daily pair.
        # The already configured renderer computes and validates a current pair.
        build = True
    else:
        try:
            pair = {p: get('sfc/' + RESULT_PATHS[p]) for p in PARAMETERS}
            result_hash = result_pair_fingerprint(pair, inputs['issued'])
        except HTTPError as e:
            if e.code != 404:
                raise
            result_hash = None
        except (ValueError, TypeError, KeyError, AttributeError, OverflowError):
            result_hash = None
        # Missing, mixed-issuance, or incomplete public results cannot make a
        # gallery look current. A transport error is reported, not masked.
        build = gallery_needs_rebuild(gallery, inputs, source_hash, datetime.now(timezone.utc),
                                      result_pair_hash=result_hash)
    with open(os.environ['GITHUB_OUTPUT'],'a') as f:
        print('refresh='+str(refresh).lower(), 'build='+str(build).lower(), sep='\n',file=f)
