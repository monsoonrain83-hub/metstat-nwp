import json
import hashlib
from datetime import datetime, timezone
import os
import sys
from urllib.error import HTTPError
from urllib.request import urlopen, Request
from seasonal_upload import validate_json, upload, check_live_index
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
    current = inputs.get('fc',{}).get('start') or [0,0]
    refresh = models['ecmwfseas'].get('status') == 'complete' and current < target
    expired = any(datetime.fromisoformat(row['validUntil'].replace('Z','+00:00')) <= datetime.now(timezone.utc) for row in gallery.get('products',{}).get('en',{}).get('prcp',[]))
    build = gallery.get('source_sha256') != source_hash or expired or gallery.get('version') != 1 or refresh or gallery.get('issued') != inputs['issued'] or gallery.get('run') != current or os.getenv('MANUAL') == 'true'
    with open(os.environ['GITHUB_OUTPUT'],'a') as f:
        print('refresh='+str(refresh).lower(), 'build='+str(build).lower(), sep='\n',file=f)
