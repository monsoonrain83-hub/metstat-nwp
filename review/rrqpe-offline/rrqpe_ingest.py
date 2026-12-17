# -*- coding: utf-8 -*-
"""MetStat — ورود بارش ماهواره‌ای NOAA RRQPE (Enterprise Rain Rate GLB-5) برای خاورمیانه.

منبع: باکت عمومی و ناشناس noaa-enterprise-rainrate-pds (NOAA Open Data، بدون کلید و بدون احراز هویت)
  BLEND/RainRate-Blend-INST/{YYYY}/{MM}/{DD}/{HH}/RRQPE-INST-GLB-5_v1r1_blend_s{YYYYMMDDHHMMSSmmm}_e..._c....nc
  شبکهٔ ۰٫۰۲° ، ۶۵۰۱×۱۸۰۰۰ ، lat = 70 - 0.02*row ، lon = -180 + 0.02*col ؛ متغیر RRQPE (mm/h, scale 0.1) و DQF (۳ = بدون داده)
ساختار فایل‌ها از مستندات ریپوی LibreWXR (AGPL) خوانده شد؛ هیچ کدی از آن کپی نشده است (فقط قالب عمومی داده).

خروجی (پوشهٔ --out):
  manifest.json                        {bounds, frames:[{t, file, fc}], levels, source}
  rr_YYYYMMDDHHMM.png                  فریم مشاهده‌ای (وب‌مرکاتور، رنگ گسسته، شفاف بیرون از بارش)
  nc_YYYYMMDDHHMM.png                  فریم پیش‌بینی ۱۰…۶۰ دقیقه (برون‌یابی حرکت pySTEPS Lucas-Kanade)، اگر pysteps نصب باشد
اجرا:  python3 rrqpe_ingest.py --out site/rrqpe --frames 12
نیاز: numpy, pillow, netCDF4 (یا h5py)؛ اختیاری: pysteps, opencv-python
"""
import argparse, json, math, os, re, sys, tempfile, urllib.request, urllib.parse
import xml.etree.ElementTree as ET
from collections import deque
from datetime import datetime, timedelta, timezone
import numpy as np
from PIL import Image
from pathlib import Path
import rrqpe_public_verify as rr_public
from rrqpe_ops import Crops, MAX_DOWNLOAD, FILE_KEY, OversizeNoaaFile

BUCKET = 'https://noaa-enterprise-rainrate-pds.s3.amazonaws.com'
PREFIX = 'BLEND/RainRate-Blend-INST'
LAT0, RES = 70.0, 0.02
BOX = dict(lon0=25.0, lon1=80.0, lat0=10.0, lat1=60.0)      # خاورمیانه و آسیای غربی/مرکزی
OUT_W = 1100                                               # عرض خروجی (۰٫۰۵° در هر پیکسل)
# رده‌های گسسته (mm/h) و رنگ‌ها — بدون هم‌آمیزی رنگ
LEVELS = [0.1, 0.5, 1, 2, 4, 8, 16, 32, 64]
COLORS = ['#9ad0ff', '#4aa3ff', '#1f6fe0', '#22b14c', '#f2e600', '#ff9a00', '#ff3b30', '#b3009e', '#5b0a6e']


def _hex(c): return tuple(int(c[i:i + 2], 16) for i in (1, 3, 5))


def merc_y(lat): return math.log(math.tan(math.pi / 4 + math.radians(lat) / 2))


def http(url, timeout=60):
    with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'MetStat-rrqpe/1.0'}), timeout=timeout) as r:
        return r.read()


def fetch_official(key):
    request=urllib.request.Request(f'{BUCKET}/{urllib.parse.quote(key)}', headers={'User-Agent':'MetStat-RRQPE/1.0'})
    with urllib.request.build_opener(rr_public.NoRedirect()).open(request,timeout=33) as response:
        data=response.read(MAX_DOWNLOAD+1)
    if len(data)>MAX_DOWNLOAD: raise OversizeNoaaFile('official file exceeds allowed size')
    return data


def list_hour(dt):
    q=urllib.parse.urlencode({'list-type':'2','prefix':f'{PREFIX}/{dt:%Y/%m/%d/%H}/'})
    req=urllib.request.Request(f'{BUCKET}/?{q}',headers={'User-Agent':'MetStat-RRQPE/1.0'})
    with urllib.request.build_opener(rr_public.NoRedirect()).open(req,timeout=10) as r:
        body=r.read(600001)
    if len(body)>600000: raise ValueError('official hourly inventory too large')
    root=ET.fromstring(body)
    if root.tag.rsplit('}',1)[-1]!='ListBucketResult': raise ValueError('unexpected official hourly inventory')
    return [k.text for k in root.findall('.//{*}Key') if k.text and FILE_KEY.fullmatch(k.text)]

def key_time(key):
    m=re.search(r'_s(\d{14})',key)
    t=datetime.strptime(m.group(1),'%Y%m%d%H%M%S').replace(tzinfo=timezone.utc)
    if t.minute%10 or t.second: raise ValueError('not a ten-minute official frame')
    return t

def newest_keys(n,now=None):
    """Read newest complete listing and one predecessor hour, not a stale fallback."""
    now=now or datetime.now(timezone.utc)
    by_time={}
    for h in range(0,n//6+3):
        try: rows=list_hour(now-timedelta(hours=h))
        except (OSError,ValueError,ET.ParseError):
            if h<2: raise RuntimeError('recent official inventory unavailable; no publication') from None
            break
        for k in rows:
            t=key_time(k)
            if t<=now and (t not in by_time or by_time[t]<k): by_time[t]=k
        if h>=1 and len(by_time)>=n: break
    return [(by_time[t],t) for t in sorted(by_time)[-n:]]


def read_crop(path, expected=None):
    """RRQPE (mm/h) برش خاورمیانه روی شبکهٔ ۰٫۰۲°؛ نبود داده → NaN. خروجی: آرایه (ردیف شمالی اول)."""
    r0 = int(round((LAT0 - BOX['lat1']) / RES)); r1 = int(round((LAT0 - BOX['lat0']) / RES))
    c0 = int(round((BOX['lon0'] + 180) / RES)); c1 = int(round((BOX['lon1'] + 180) / RES))
    try:
        import netCDF4
        with netCDF4.Dataset(path) as ds:
            ds.set_auto_maskandscale(False)
            r,flags=ds.variables['RRQPE'],ds.variables['DQF']
            if expected is not None:
                if (getattr(ds,'title','')!='RRQPE_INST_GLB'
                    or getattr(ds,'time_coverage_start','')!=expected.strftime('%Y-%m-%dT%H:%M:%SZ')
                    or tuple(r.shape)!=(6501,18000) or tuple(flags.shape)!=(6501,18000)
                    or str(getattr(r,'units',''))!='mm/h'
                    or abs(float(getattr(r,'scale_factor',0))-0.1)>1e-6):
                    raise ValueError('official metadata, dimensions or timestamp mismatch')
            v = r[r0:r1,c0:c1].astype('float32'); q = flags[r0:r1,c0:c1]
            sc = float(getattr(r,'scale_factor',0.1))
    except ImportError:
        if expected is not None: raise RuntimeError('netCDF4 required for validated host processing')
        import h5py
        with h5py.File(path, 'r') as f:
            v = f['RRQPE'][r0:r1, c0:c1].astype('float32'); q = f['DQF'][r0:r1, c0:c1]
            sc = float(np.atleast_1d(f['RRQPE'].attrs.get('scale_factor', 0.1))[0])
    return np.where(np.isin(q,(0,1,2)) & np.isfinite(v) & (v>=0), v * sc, np.nan).astype('float32')


def to_mercator(a):
    """از شبکهٔ lat/lon به شبکهٔ وب‌مرکاتور (نزدیک‌ترین همسایه — بدون هم‌آمیزی رنگ). a: (ردیف شمالی اول)."""
    h_src, w_src = a.shape
    y0, y1 = merc_y(BOX['lat0']), merc_y(BOX['lat1'])
    H = int(round(OUT_W * (y1 - y0) / math.radians(BOX['lon1'] - BOX['lon0'])))
    ys = y1 - (np.arange(H) + .5) / H * (y1 - y0)                 # از شمال
    lat = np.degrees(2 * np.arctan(np.exp(ys)) - math.pi / 2)
    rows = np.clip(((BOX['lat1'] - lat) / RES).astype(int), 0, h_src - 1)
    cols = np.clip((((np.arange(OUT_W) + .5) / OUT_W * (BOX['lon1'] - BOX['lon0'])) / RES).astype(int), 0, w_src - 1)
    return a[np.ix_(rows, cols)]


def colorize(a):
    rgba = np.zeros(a.shape + (4,), 'uint8'); idx = np.digitize(np.nan_to_num(a, nan=0), LEVELS)   # 0 = زیر آستانه
    for i, c in enumerate(COLORS, 1):
        m = idx == i
        rgba[m] = _hex(c) + (225,)
    rgba[idx > len(COLORS)] = _hex(COLORS[-1]) + (225,)
    rgba[np.isnan(a)] = 0
    return rgba


def _to_db(x):
    d = 10 * np.log10(np.where(np.isfinite(x) & (x >= 0.1), x, np.nan)); return np.where(np.isfinite(d), d, -15.0).astype('float32')


def nowcast(frames, steps=6):
    """frames: فهرست آرایه‌های mm/h (قدیمی→جدید، گام ۱۰ دقیقه). خروجی: steps آرایهٔ پیش‌بینی (برون‌یابی حرکت، بدون ایجاد/نابودی بارش).
    اگر pysteps نصب باشد از Lucas-Kanade آن (BSD-3) استفاده می‌شود؛ وگرنه جریان نوری Farneback در OpenCV (جایگزین)."""
    if len(frames) < 2: return []
    db = np.stack([_to_db(f) for f in frames[-3:]]); out = None
    try:
        from pysteps import motion, nowcasts
        V = motion.get_method('LK')(db); out = nowcasts.get_method('extrapolation')(db[-1], V, steps)
    except Exception:
        try:
            import cv2
            g = lambda d: np.clip((d + 15) / 50 * 255, 0, 255).astype('uint8')
            fl = cv2.calcOpticalFlowFarneback(g(db[-2]), g(db[-1]), None, 0.5, 4, 25, 3, 7, 1.5, 0)   # حرکت از فریم قبل به فریم آخر (px/گام)
            h, w = db[-1].shape; gx, gy = np.meshgrid(np.arange(w, dtype='float32'), np.arange(h, dtype='float32'))
            out = []
            for k in range(1, steps + 1):                                                                # پس‌نگر: مقدار در x-k·v
                out.append(cv2.remap(db[-1], gx - k * fl[..., 0], gy - k * fl[..., 1], cv2.INTER_NEAREST, borderValue=-15.0))
        except Exception as e:
            print('nowcast unavailable:', e, file=sys.stderr); return []
    r = [np.where(o > -14, 10 ** (o / 10), 0).astype('float32') for o in out]
    for x in r: x[x < 0.1] = 0
    return r


def nowcast_input(arrays, times):
    """Optical flow is per 10-minute scan; do not bridge missing scans."""
    if len(arrays) != len(times) or len(times) < 3:
        return []
    step = timedelta(minutes=10)
    if times[-1] - times[-2] != step or times[-2] - times[-3] != step:
        return []
    return [np.nanmean(np.nan_to_num(x, nan=0).reshape(x.shape[0] // 2, 2, x.shape[1] // 2, 2),
                       axis=(1, 3)) for x in arrays[-3:]]


def verify_latest_download(inventory, times):
    if not inventory or not times or times[-1] != max(t for _,t in inventory):
        raise RuntimeError('The newest NOAA observation failed validation; existing public data kept')


def regional_coverage(ar):
    if ar.shape != (2500,2750):
        return False
    covered=np.isfinite(ar)
    return covered.mean()>=.85 and covered[1000:1750,950:1925].mean()>=.95


def observation_guard(frames, now):
    """A nowcast or a new index timestamp must not make old observations live."""
    actual = [f for f in frames if f.get('fc') == 0]
    if not actual:
        raise RuntimeError('RRQPE publication requires at least one observation')
    stamps = [datetime.fromisoformat(f['t']) for f in actual]
    latest = max(stamps)
    if not now - timedelta(minutes=45) <= latest <= now + timedelta(minutes=2):
        raise RuntimeError(f'RRQPE newest observation outside live window: {latest.isoformat()}')
    return actual


def accepted_manifest_frames(manifest, available, now, allow_partial=False):
    actual=observation_guard(manifest['frames'],now)
    if not allow_partial:
        if any(f['file'] not in available for f in actual):
            raise RuntimeError('RRQPE observation upload incomplete; existing manifest left in place')
        return [f for f in manifest['frames'] if f['file'] in available]
    actual=sorted(actual,key=lambda f:datetime.fromisoformat(f['t']))
    if actual[-1]['file'] not in available:
        raise RuntimeError('Latest RRQPE observation upload failed; existing manifest left in place')
    # Retain a contiguous suffix, not a fictitious complete history with hidden gaps.
    kept=[]
    for f in reversed(actual):
        if f['file'] not in available: break
        if kept and datetime.fromisoformat(kept[-1]['t'])-datetime.fromisoformat(f['t'])!=timedelta(minutes=10): break
        kept.append(f)
    kept.reverse()
    # Keep verified observations available even when there are no safe nowcasts.
    forecasts=[f for f in manifest['frames'] if f['fc']==1 and f['file'] in available] if len(kept)>=3 else []
    return kept+forecasts


def finish_publication(post, endpoint, auth, manifest, uploaded, now, allow_partial=False):
    frames=accepted_manifest_frames(manifest,uploaded,now,allow_partial)
    try:
        response = post(endpoint, params={'a':'rrend'}, headers=auth, json=dict(manifest, frames=frames), timeout=60, allow_redirects=False)
    except Exception:
        raise RuntimeError('RRQPE manifest request failed; check public state before retry') from None
    rr_public.assert_access(response.status_code,getattr(response,'content',b''))
    if not 200 <= response.status_code < 300:
        raise RuntimeError(f'RRQPE manifest rejected (HTTP {response.status_code})')
    try:
        receipt = response.json()
    except ValueError:
        raise RuntimeError('RRQPE manifest response is not JSON') from None
    if not isinstance(receipt, dict) or receipt.get('ok') is not True or receipt.get('n') != len(frames):
        raise RuntimeError('RRQPE publisher did not acknowledge all manifest frames')
    return len(frames)


def main(argv=None, metrics=None):
    metrics={} if metrics is None else metrics
    metrics.update(noaa_latest=None,public_before=None,publish_accepted=None,public_verified=None,status='starting')
    ap = argparse.ArgumentParser(); ap.add_argument('--out', required=True); ap.add_argument('--frames', type=int, default=12)
    ap.add_argument('--steps', type=int, default=6); ap.add_argument('--host'); ap.add_argument('--key', default=None)
    ap.add_argument('--cache-dir',type=Path)
    ap.add_argument('--partial-history',action='store_true')
    a = ap.parse_args(argv); os.makedirs(a.out, exist_ok=True)
    a.key=a.key or os.environ.get('RRQPE_UPLOAD_KEY','')
    cache=Crops(a.cache_dir) if a.cache_dir else None
    public_rows=rr_public.published_frames() if a.host else []
    prior=rr_public.observation(public_rows) if a.host else None
    if prior is not None: metrics['public_before']=prior[0].isoformat()
    inventory=newest_keys(a.frames)
    if not inventory: sys.exit('no NOAA inventory; existing public data kept')
    newest=max(t for _,t in inventory)
    metrics['noaa_latest']=newest.isoformat()
    if prior is not None and newest<=prior[0]:
        if newest<prior[0]: sys.exit('official inventory appears older than the public observation')
        rr_public.check(prior,None,datetime.now(timezone.utc))
        metrics.update(public_verified=prior[0].isoformat(),status='already_public')
        print('no new NOAA observation available; existing public frame verified, no publication performed')
        return
    history, times, fr = deque(maxlen=3), [], []
    with tempfile.TemporaryDirectory() as td:
        for k, t in inventory:
            p = os.path.join(td, 'x.nc')
            try:
                if cache is not None:
                    ar=cache.get(k, fetch_official,lambda path:read_crop(path,t),regional_coverage)
                else:
                    Path(p).write_bytes(fetch_official(k))
                    ar=read_crop(p,t)
                    if not regional_coverage(ar): raise ValueError('NOAA frame lacks Iran/regional coverage')
            except Exception as e:
                if t==newest: metrics['newest_rejection']=type(e).__name__
                print('NOAA observation not accepted',t.isoformat(),type(e).__name__,file=sys.stderr)
                continue
            fn = f'rr_{t:%Y%m%d%H%M}.png'
            Image.fromarray(colorize(to_mercator(ar))).save(os.path.join(a.out, fn), optimize=True)
            fr.append(dict(t=t.isoformat(), file=fn, fc=0))
            times.append(t)
            if a.steps > 0:
                history.append(ar)
            del ar
    if cache is not None: metrics.update(cache_hits=cache.hits,downloads=cache.downloads,download_bytes=cache.bytes)
    verify_latest_download(inventory,times)
    # پیش‌بینی روی شبکهٔ ۰٫۰۴° (۲×۲ میانگین) برای سرعت، سپس تکرار به ۰٫۰۲°
    small = nowcast_input(list(history), times[-3:]) if a.steps > 0 else []
    history.clear()
    for i, f in enumerate(nowcast(small, a.steps) if a.steps>0 else [], 1):
        t = times[-1] + timedelta(minutes=10 * i); big = np.kron(f, np.ones((2, 2), 'float32'))
        fn = f'nc_{t:%Y%m%d%H%M}.png'; Image.fromarray(colorize(to_mercator(big))).save(os.path.join(a.out, fn), optimize=True)
        fr.append(dict(t=t.isoformat(), file=fn, fc=1))
    keep = {f['file'] for f in fr}
    for f in os.listdir(a.out):
        if f.endswith('.png') and f not in keep: os.remove(os.path.join(a.out, f))
    json.dump(dict(bounds=BOX, levels=LEVELS, colors=COLORS, frames=fr, updated=datetime.now(timezone.utc).isoformat(),
                   source='NOAA Enterprise Rain Rate (RRQPE GLB-5) — satellite-derived rain rate; nowcast: pySTEPS Lucas-Kanade extrapolation'),
              open(os.path.join(a.out, 'manifest.json'), 'w'), ensure_ascii=False, indent=1)
    print('frames', len(fr))
    metrics.update(staged_latest=times[-1].isoformat(),status='staged_only')
    if a.host:                                               # آپلود روی هاست با همان nwp_upload.php (کلید MX_KEY)
        import requests
        base = f"{a.host.rstrip('/')}/nwp_upload.php"; q = {'X-Upload-Key': a.key}
        man = json.load(open(os.path.join(a.out, 'manifest.json')))
        observation_guard(man['frames'], datetime.now(timezone.utc))
        have=rr_public.reusable_observations(fr,public_rows) if a.partial_history else set()
        metrics['reused_public_frames']=len(have)
        for f in fr:
            if f['file'] in have: continue
            for k in range(3):
                try:
                    with open(os.path.join(a.out, f['file']), 'rb') as fh:
                        r = requests.post(base, params={'a':'rrput'}, headers=q, data={'file': f['file']}, files={'png': (f['file'], fh.read(), 'image/png')}, timeout=35, allow_redirects=False)
                    rr_public.assert_access(r.status_code,getattr(r,'content',b''))
                    if r.ok and r.json().get('ok') is True: have.add(f['file']); break
                except (SystemExit,rr_public.PublicAccessBlocked): raise
                except Exception as e: print('upload retry', f['file'], type(e).__name__, file=sys.stderr)
        n = finish_publication(requests.post, base, q, man, have, datetime.now(timezone.utc),a.partial_history)
        metrics.update(publish_accepted=times[-1].isoformat(),status='post_accepted')
        verified=rr_public.readback(Path(a.out),prior)
        metrics.update(public_verified=verified.isoformat(),status='verified')
        print('PUBLIC NOAA observation verified', verified.isoformat(), n, 'uploaded frames')


if __name__ == '__main__': main()
