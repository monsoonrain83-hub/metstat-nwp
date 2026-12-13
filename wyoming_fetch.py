#!/usr/bin/env python3
"""r130 — سونداژ مشاهده‌ای (رادیوسوند) ایستگاه‌های ایران از دانشگاه وایومینگ.
هر اجرا: برای هر ایستگاه، ۴ نوبت آخر (۰۰ و ۱۲ UTC در ۲ روز اخیر) را می‌گیرد، متن جدول را (بدون HTML) نگه می‌دارد
نسخهٔ منتشرشده را با دریافت تازه ادغام می‌کند تا نبود موقت داده، سونداژ معتبر را حذف نکند.
استفاده:  python wyoming_fetch.py --host https://wtafkik.ir/online --key KEY      (بدون --host فقط در پوشهٔ out می‌نویسد)
"""
import argparse, html, json, re, sys, time, datetime as dt
import requests

STATIONS = [  # WMO id, فارسی, English  (ایستگاه‌هایی که داده نداشته باشند خودکار حذف می‌شوند)
    ('40745', 'مشهد', 'Mashhad'), ('40754', 'تهران', 'Tehran'), ('40706', 'تبریز', 'Tabriz'), ('40766', 'کرمانشاه', 'Kermanshah'),
    ('40800', 'اصفهان', 'Isfahan'), ('40811', 'اهواز', 'Ahvaz'), ('40848', 'شیراز', 'Shiraz'), ('40856', 'زاهدان', 'Zahedan'),
    ('40858', 'بوشهر', 'Bushehr'), ('40875', 'بندرعباس', 'Bandar Abbas'), ('40809', 'بیرجند', 'Birjand'), ('40718', 'ارومیه', 'Urmia'),
]
URL = 'https://weather.uwyo.edu/cgi-bin/sounding'

def table_text(page: str):
    """متن جدول سونداژ را از اولین <pre> بیرون می‌کشد؛ نبود داده → None."""
    m = re.search(r'<pre[^>]*>(.*?)</pre>', page, re.S | re.I)
    if not m: return None
    t = html.unescape(re.sub(r'<[^>]+>', '', m.group(1))).strip('\n')
    if not valid_table(t): return None
    return t

def valid_table(text):
    return (isinstance(text, str) and 'PRES' in text
            and sum(bool(re.match(r'^\s*\d{3,4}\.\d', ln)) for ln in text.splitlines()) >= 8
            and 200 <= len(text.encode('utf-8')) <= 40000)

URL_NEW = 'https://weather.uwyo.edu/wsgi/sounding'
DIAG = {}   # r138: دلیل شکست هر ایستگاه (برای لاگ)

def _get(s, url, params):
    try:
        r = s.get(url, params=params, timeout=40)
        return r.status_code, r.text
    except requests.RequestException as e:
        return -1, str(e)

def fetch_one(s, stn, when):
    """r138: نشانی جدید دانشگاه وایومینگ (wsgi) با چند منبع، سپس نشانی قدیمی (cgi-bin). دلیل شکست در DIAG ثبت می‌شود."""
    tries = []
    for src in ('UNKNOWN', 'BUFR', 'TEMP'):
        tries.append((URL_NEW, dict(datetime=when.strftime('%Y-%m-%d %H:00:00'), id=stn, src=src, type='TEXT:LIST')))
    for reg in ('naconf', 'mideast'):
        tries.append((URL, dict(region=reg, TYPE='TEXT:LIST', YEAR=when.year, MONTH=when.month, FROM=f'{when.day:02d}{when.hour:02d}', TO=f'{when.day:02d}{when.hour:02d}', STNM=stn)))
    for url, q in tries:
        code, txt = _get(s, url, q)
        if code == 200:
            tx = table_text(txt)
            if tx: return tx
            DIAG.setdefault(stn, f'{url.split("/")[-1]} {q.get("src") or q.get("region")}: 200 بدون جدول — «{re.sub(chr(10)," ",re.sub("<[^>]+>"," ",txt))[:90].strip()}»')
        else:
            DIAG.setdefault(stn, f'{url.split("/")[-1]} {q.get("src") or q.get("region")}: HTTP {code}')
        time.sleep(1.0)
    return None

STAMP = '%Y-%m-%d %HZ'
GENERATED = '%Y-%m-%d %H:%MZ'
CADENCE = dt.timedelta(hours=12)
SOURCE_GRACE = dt.timedelta(minutes=90)

def source_slots(now, days=2):
    # The workflow starts at 01:40/13:40 UTC. Use actual minutes so it
    # probes the intended 00Z/12Z slot; a missing report is not a publication.
    cutoff = now - SOURCE_GRACE
    newest = cutoff.replace(hour=(cutoff.hour // 12)*12, minute=0, second=0, microsecond=0)
    return [newest - i*CADENCE for i in range(min(4, 2*(days+1)))]

def run(days=2, only=None):
    now = dt.datetime.now(dt.timezone.utc).replace(second=0, microsecond=0)
    times = source_slots(now, days)
    s = requests.Session(); s.headers['User-Agent'] = 'MetStat-sounding/1.0 (wtafkik.ir)'
    out = []
    for stn, fa, en in STATIONS:
        if only and stn not in only: continue
        runs = []
        for t in times:
            tx = fetch_one(s, stn, t)
            if tx: runs.append({'t': t.strftime(STAMP), 'f': f'{stn}_{t:%Y%m%d%H}.txt', 'txt': tx})
            time.sleep(1.0)
        print(f'{stn} {en}: {len(runs)} sounding(s)' + ('' if runs else '  ← ' + DIAG.get(stn, '')))
        if runs: out.append({'id': stn, 'fa': fa, 'en': en, 'runs': runs})
    return {'v': 1, 'generated': now.strftime(GENERATED), 'stations': out}

def parse_timestamp(value, fmt):
    if not isinstance(value, str):
        raise ValueError('invalid timestamp')
    t = dt.datetime.strptime(value, fmt).replace(tzinfo=dt.timezone.utc)
    if t.strftime(fmt) != value:
        raise ValueError('noncanonical timestamp')
    return t

def snapshot_rows(document, fetched=False):
    """Index and check the existing version-1 host format."""
    if not isinstance(document, dict) or document.get('v') != 1:
        raise ValueError('invalid snapshot version')
    generated = parse_timestamp(document.get('generated'), GENERATED)
    stations = document.get('stations')
    if not isinstance(stations, list) or len(stations) > 60:
        raise ValueError('invalid station inventory')
    names = {}
    rows = {}
    for s in stations:
        sid = s.get('id') if isinstance(s, dict) else None
        if not isinstance(sid, str) or not re.fullmatch(r'[0-9]{5}', sid) or sid in names:
            raise ValueError('invalid or duplicate station')
        if not all(isinstance(s.get(k), str) and len(s[k]) <= 40 for k in ('fa', 'en')):
            raise ValueError('invalid station names')
        names[sid] = {k: s[k] for k in ('id', 'fa', 'en')}
        runs = s.get('runs')
        if not isinstance(runs, list) or not 1 <= len(runs) <= 8:
            raise ValueError('invalid observations')
        for r in runs:
            t = parse_timestamp(r.get('t') if isinstance(r, dict) else None, STAMP)
            filename = f'{sid}_{t:%Y%m%d%H}.txt'
            if (r.get('f') != filename or t.hour not in (0, 12) or t > generated
                    or (sid, t) in rows):
                raise ValueError('invalid or duplicate observation identity')
            if fetched and not valid_table(r.get('txt')):
                raise ValueError(f'invalid newly fetched profile {filename}')
            rows[sid, t] = r
    return generated, names, rows

def merge_snapshot(public, candidate, read_profile):
    """Return a replacement snapshot only after assembling every retained report."""
    current_stamp, old_names, old = snapshot_rows(public)
    new_stamp, new_names, new = snapshot_rows(candidate, fetched=True)
    if new_stamp < current_stamp:
        raise ValueError('candidate predates the live catalogue')
    if not new:
        return None, 0
    if any(t not in source_slots(new_stamp) for _, t in new):
        raise ValueError('fresh observations outside the source window')
    newest = max(t for _, t in old.keys() | new.keys())
    oldest = newest - 3*CADENCE
    merged = {}
    retained = 0
    changed = False
    for sid, t in sorted(old.keys() | new.keys(), key=lambda k: (k[0], -k[1].timestamp())):
        if t < oldest:
            continue
        key = sid, t
        if key in new:
            row = new[key]
            if key not in old or read_profile(row['f']) != row['txt']:
                changed = True
        else:
            row = dict(old[key])
            row['txt'] = read_profile(row['f'])
            if not valid_table(row['txt']):
                raise ValueError(f'invalid published profile {row["f"]}')
            retained += 1
        if sid not in merged:
            merged[sid] = {**(new_names.get(sid) or old_names[sid]), 'runs': []}
        merged[sid]['runs'].append(row)
    if not changed:
        return None, retained
    if len(merged) > 60:
        raise ValueError('merged snapshot exceeds host station limit')
    return {'v': 1, 'generated': candidate['generated'], 'stations': list(merged.values())}, retained

def read_public(host, path, limit, absent=None):
    url = host.rstrip('/') + '/data/soundings/' + path
    # Public reads never carry the upload credential and never follow redirects.
    with requests.get(url, headers={'Cache-Control': 'no-cache'}, timeout=(8, 15),
                      allow_redirects=False, stream=True) as response:
        if response.status_code == 404 and absent is not None:
            return absent
        if response.status_code != 200:
            raise ValueError(f'{path}: HTTP {response.status_code}')
        data = bytearray()
        for part in response.iter_content(chunk_size=8192):
            data.extend(part)
            if len(data) > limit:
                raise ValueError(f'{path}: oversized')
    return data.decode('utf-8')

def publish(host, key, candidate):
    # A missing index is not assumed to be a clean installation: a reconfigured
    # or failing public route must not silently cause a destructive replacement.
    def live_index():
        return json.loads(read_public(host, 'index.json', 512000))

    def profile(name):
        # A missing report can be repaired only if this same identity was fetched.
        return read_public(host, name, 40000, absent='')

    current = live_index()
    replacement, retained = merge_snapshot(current, candidate, profile)
    if replacement is None:
        print('No changed observations; published snapshot kept')
        return 0
    if live_index() != current:
        raise ValueError('the published snapshot changed; retry after the active publisher')
    response = requests.post(host.rstrip('/') + '/nwp_upload.php?a=sndput', json=replacement,
                             headers={'X-Upload-Key': key}, timeout=120, allow_redirects=False)
    if response.status_code != 200 or not isinstance(result := response.json(), dict) or result.get('ok') is not True:
        raise ValueError(f'upload not confirmed: HTTP {response.status_code}')
    if result.get('stations') != len(replacement['stations']):
        raise ValueError('upload station count not confirmed')
    print(f'Published {len(replacement["stations"])} stations; retained {retained} in-window reports')
    return 0

def main():
    ap = argparse.ArgumentParser(); ap.add_argument('--host', default=''); ap.add_argument('--key', default=''); ap.add_argument('--out', default='soundings.json'); ap.add_argument('--only', default='')
    a = ap.parse_args()
    subset = set(filter(None, a.only.split(',')))
    if a.host and subset:
        ap.error('--only is local-only; a subset may not replace the site catalogue')
    J = run(only=subset)
    with open(a.out, 'w', encoding='utf-8') as output:
        json.dump(J, output, ensure_ascii=False)
    if not J['stations']:
        print('هیچ سونداژی دریافت نشد؛ آپلود انجام نشد')
        return 2 if a.host else 0
    if a.host:
        try:
            return publish(a.host, a.key, J)
        except (ValueError, requests.RequestException) as error:
            print(f'Sounding publication not confirmed: {error}', file=sys.stderr)
            return 2
    return 0

if __name__ == '__main__': sys.exit(main())
