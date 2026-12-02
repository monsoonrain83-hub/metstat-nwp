#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""نقشه‌های پیش‌بینی بلندمدت (ماهانه/فصلی): NMME از FTP عمومی CPC → کاشی «خاورمیانه» → هاست.
  NMME realtime anomalies: https://ftp.cpc.ncep.noaa.gov/NMME/realtime_anom/<MODEL>/<YYYYMM0800>/*.nc  (متغیرها prate و tmp2m؛ انومالی)
آزمایشی: ساختار پوشه‌ها با فهرست‌گیری کشف می‌شود و هر خطا فقط همان مدل را کنار می‌گذارد.
اجرا: python lr_maps.py --host https://wtafkik.ir/online --key KEY   |   --mock --host ... (آزمون بدون شبکه)"""
import argparse, io, json, math, os, re, sys, tempfile, time
import numpy as np
from scipy.ndimage import map_coordinates
import nwp_maps as N, styles

BASE = 'https://ftp.cpc.ncep.noaa.gov/NMME/realtime_anom/'
# کلید مدل روی هاست: (نام پوشه در CPC — بدون حساسیت به حروف، برچسب فارسی, نام لاتین)
MODELS = {
    'nmme':    ('ENSMEAN', 'NMME میانگین چندمدلی', 'NMME ensemble mean'),
    'cfsv2':   ('CFSv2', 'CFSv2 (NOAA)', 'CFSv2'),
    # r113: CCSM4 از تولید حذف شد (درخواست کاربر)
    'gemnemo': ('GEM5_NEMO', 'GEM5-NEMO (ECCC)', 'GEM5-NEMO'),
    'nasa':    ('NASA', 'NASA GEOS-S2S', 'NASA GEOS-S2S'),
    'gfdl':    ('GFDL', 'GFDL SPEAR', 'GFDL SPEAR'),
    'cancm':   ('CanCM4i', 'CanCM4i (ECCC)', 'CanCM4i'),
}
VARS = {'prate': ('lrpa', 'انومالی بارش ماهانه (میلی‌متر در روز)', 'mm/d', 'pr', 'lrpa', 86400.0), 'tmp2m': ('lrta', 'انومالی دمای ۲ متری ماهانه (°C)', '°C', 'tp', 'lrta', 1.0)}
LON = np.float32(N.ME_EXT[0]) + (np.arange(N.MEW) + 0.5) / N.PXD
LAT = np.float32(N.ME_EXT[3]) - (np.arange(N.MEH) + 0.5) / N.PXD
LON2, LAT2 = np.meshgrid(LON, LAT)
log = N.log

def get(url, binary=False):
    import requests
    r = requests.get(url, timeout=120, headers={'User-Agent': 'MetStat-lr/1.0'}); r.raise_for_status()
    return r.content if binary else r.text

def links(url):
    return [h for h in re.findall(r'href="([^"?#]+)"', get(url)) if not h.startswith(('/', 'http', '..'))]

def find_dir(key):
    names = links(BASE); key = key.lower()
    c = [n for n in names if n.endswith('/') and key in n.lower()]
    return BASE + (sorted(c, key=len)[0]) if c else None

def regrid(arr, lon, lat):
    """میدان lat/lon منظم → شبکهٔ کاشی (درون‌یابی مکعبی؛ رنگ‌ها بعداً گسسته می‌شوند)"""
    lon = np.asarray(lon, float) % 360; lat = np.asarray(lat, float)
    o = np.argsort(lon); lon, arr = lon[o], arr[:, o]
    if lat[0] > lat[-1]: lat, arr = lat[::-1], arr[::-1]
    arr = np.ma.filled(np.ma.masked_invalid(arr).astype(float), np.nan)
    ix = np.interp(LON2 % 360, lon, np.arange(len(lon))); iy = np.interp(LAT2, lat, np.arange(len(lat)))
    a = np.where(np.isfinite(arr), arr, np.nanmean(arr))
    return map_coordinates(a, [iy, ix], order=3, mode='nearest').astype(np.float32)

def decode_target_months(values, units, calendar, year, month):
    """Decode CPC relative lead months or absolute CF target dates.
    Reject unknown axes and implausible future months rather than guessing.
    """
    from datetime import datetime
    import netCDF4
    t = np.ma.asarray(values, dtype=float).ravel()
    if np.ma.getmaskarray(t).any() or not np.isfinite(t).all() or not len(t):
        raise ValueError('invalid NMME target coordinate')
    units = str(units or '').strip().lower()
    if ' since ' in units:
        m = re.fullmatch(r'months? since (\\d{4})-(\\d{2})-(\\d{2})(?:[ T]00:00:00(?:\\.0+)?(?: ?(?:utc|z))?)?',units)
        if m:
            y0,m0,d0=map(int,m.groups())
            datetime(y0,m0,d0)
            if d0 != 1: raise ValueError('month origin must be first day')
            # The target is an absolute month coordinate; a fractional
            # midpoint belongs to the corresponding calendar month.
            offs=[(y0-year)*12+m0-month+math.floor(x+1e-8) for x in t]
        else:
            dates=netCDF4.num2date(t,units,calendar=calendar or 'standard')
            offs=[(d.year-year)*12+d.month-month for d in dates]
    else:
        if units not in ('','month','months','month(s)','months after initialization','months after initial time'):
            raise ValueError('unverified target units: '+units)
        # Only small relative leads qualify; absolute values without units
        # cannot be inferred or rounded into fictitious forecasts.
        if np.any(t<0) or np.any(t>=13):
            raise ValueError('unverified absolute NMME target coordinate')
        offs=[math.floor(x+1e-8) for x in t]
    if any(x<0 or x>12 for x in offs) or offs!=sorted(set(offs)):
        raise ValueError('NMME target months outside forecast horizon or duplicate')
    return offs


def read_nc(path, vname, year, month):
    """خروجی: data(lead,lat,lon), lon, lat, offs(ماه‌های پس از آغاز اجرا), units
    فایل‌های CPC/NMME متغیر دادهٔ عمومی «fcst» دارند (ابعاد: initial_time, ensmem, target, lat, lon)."""
    import netCDF4
    ds = netCDF4.Dataset(path); vs = ds.variables
    low = {k.lower(): k for k in vs}
    lonk = next(low[k] for k in ('lon', 'longitude', 'x') if k in low); latk = next(low[k] for k in ('lat', 'latitude', 'y') if k in low)
    coord = {lonk, latk} | {k for k in vs if k.lower() in ('target', 'ensmem', 'initial_time', 'time', 'lead', 'level', 'member')}
    key = next((k for k in vs if vname in k.lower() and k not in coord), None) or low.get('fcst')
    if not key:
        c = [k for k in vs if k not in coord and len(vs[k].dimensions) >= 3]
        key = c[0] if c else None
    if not key: raise RuntimeError(f'متغیر داده در فایل نیست ({list(vs)})')
    v = vs[key]; dims = [d.lower() for d in v.dimensions]; units = str(getattr(v, 'units', ''))
    raw = np.ma.filled(np.ma.asarray(v[:]).astype(float), np.nan)
    raw[np.abs(raw) > 1e15] = np.nan
    fv = getattr(v, 'missing_value', None)
    if fv is not None:
        try: raw[raw == float(np.ravel(fv)[0])] = np.nan
        except Exception: pass
    isl = lambda d: d in ('lat', 'latitude', 'y'); iso = lambda d: d in ('lon', 'longitude', 'x')
    tk = next((d for d in dims if d in ('target', 'lead')), None)
    for ax in range(len(dims) - 1, -1, -1):              # حذف محورهای اضافه
        d = dims[ax]
        if d == tk or isl(d) or iso(d): continue
        raw = np.nanmean(raw, axis=ax) if d in ('ensmem', 'member') else np.take(raw, -1 if d in ('initial_time', 'time') else 0, axis=ax)
        dims.pop(ax)
    if tk is None: raw = raw[None]; dims = ['target'] + dims; tk = 'target'
    data = np.transpose(raw, [dims.index(tk), next(i for i, d in enumerate(dims) if isl(d)), next(i for i, d in enumerate(dims) if iso(d))])
    lon = np.array(vs[lonk][:], float); lat = np.array(vs[latk][:], float)
    tn = next((k for k in vs if k.lower() == tk), None)
    if not tn or len(vs[tn][:].ravel()) != data.shape[0]:
        ds.close()
        raise ValueError('missing target month coordinate')
    try:
        offs=decode_target_months(vs[tn][:],getattr(vs[tn],'units',''),
                                  getattr(vs[tn],'calendar','standard'),year,month)
    except Exception:
        ds.close()
        raise
    log(f'  nc: var={key} dims={v.dimensions} units="{units}" shape={tuple(data.shape)} offs={offs[:4]}..')
    ds.close(); return data, lon, lat, offs, units

MAX_AGE_DAYS = 75   # r193: NMME ماهانه است (انتشار حدود روز ۸–۱۰)؛ قدیمی‌تر از این یعنی پوشهٔ مدل در CPC دیگر به‌روز نمی‌شود (مثل CanCM4i/GEM5-NEMO که روی ۲۰۲۴-۰۶-۰۸ مانده‌اند)

def too_old(run, now=None, max_days=None):
    """run = «YYYYMMDDHH»؛ True اگر از max_days روز (پیش‌فرض MAX_AGE_DAYS) قدیمی‌تر باشد."""
    from datetime import datetime, timezone
    now = now or datetime.now(timezone.utc)
    try: t = datetime.strptime(str(run)[:8], '%Y%m%d').replace(tzinfo=timezone.utc)
    except ValueError: return False
    return (now - t).days > (max_days or MAX_AGE_DAYS)

def month_add(y, m, k): m += k; return y + (m - 1) // 12, (m - 1) % 12 + 1

def anomaly_file(files, variable, ym, model_key, folder):
    """Select exact model, variable, month and anomaly; never use first match."""
    prefix='NMME' if model_key=='nmme' else folder
    name=re.compile(re.escape(prefix)+r'\.'+re.escape(variable)+r'\.'+
                    re.escape(ym)+r'(?:\.[A-Za-z0-9_-]+)*\.anom\.nc',re.I)
    hits=sorted(set(f for f in files if name.fullmatch(f)))
    if len(hits)!=1:
        raise ValueError('missing or ambiguous exact anomaly file: '+model_key+'/'+variable)
    return hits[0]


def run_model(up, mkey, init_dirs, a):
    folder, label, en = MODELS[mkey]; d = find_dir(folder)
    if not d: log(f'  ✗ {mkey}: پوشه‌ای شبیه {folder} در CPC نیست'); return 0
    subs = sorted(x for x in links(d) if re.fullmatch(r'\d{8,10}/', x)); 
    if not subs: log(f'  ✗ {mkey}: پوشهٔ اجرا نیست'); return 0
    sub = subs[-1]; ym = sub[:6]; y0, m0 = int(ym[:4]), int(ym[4:6]); run = sub[:8] + '00' if len(sub) >= 9 else ym + '0800'
    if too_old(run): log(f'  ✗ {mkey}: آخرین اجرای CPC ({run}) قدیمی‌تر از {MAX_AGE_DAYS} روز است؛ منبع متوقف شده و دوباره آپلود نمی‌شود'); return 0   # r193
    files = [f for f in links(d + sub) if f.endswith('.nc')]
    made = 0; started = False
    for vn, (pid, fa, unit, cat, sc, mul) in VARS.items():
        try:
            selected=anomaly_file(files,vn,ym,mkey,folder)
        except ValueError as exc:
            log(f'  ✗ {mkey}: {exc}'); continue
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, 'x.nc'); open(p, 'wb').write(get(d + sub + selected, True))
            data, lon, lat, offs, units = read_nc(p, vn, y0, m0)
            m_ = mul if (vn != 'prate' or not units or re.search(r'(s-1|/s|s\^-1)', units.replace(' ', ''), re.I)) else 1.0
        if not started:
            up.call('begin', js={'model': mkey, 'run': run, 'name': mkey.upper(), 'label': label, 'info': dict(tclass='monthly', res='1°', cyc='ماهانه', prov='NOAA CPC / NMME'),
                                 'cats': [dict(id=i, fa=f, o=o) for i, f, o in N.CATS],
                                 'scales': {k: dict(c=styles.SC[k]['colors'], e=[None if abs(x) == math.inf else x for x in styles.SC[k]['edges']], lo=True, hi=True) for k in ('lrta', 'lrpa')},
                                 'params': {v[0]: dict(fa=v[1], unit=v[2], cat=v[3], o=90 + i, sc=v[4], mu=v[2], alt='', me=1, ln=0) for i, v in enumerate(VARS.values())}}); started = True
        for k in range(min(len(data), 9)):
            y, m = month_add(y0, m0, offs[k]); valid = f'{y}{m:02d}0100'
            f = regrid(data[k] * m_, lon, lat)
            if not np.isfinite(f).any(): continue
            dat, _ = N.render_me(None, f, sc)
            up.put(mkey, run, f'me/{pid}_{valid}.webp', dat, dict(s=offs[k])); made += 1
    if started: up.wait(); up.call('end', js={'model': mkey, 'run': run}); log(f'✓ {mkey} {run}: {made} نقشه')
    return made

def main():
    ap = argparse.ArgumentParser(); ap.add_argument('--host'); ap.add_argument('--key', default=''); ap.add_argument('--out'); ap.add_argument('--models', default=','.join(MODELS)); ap.add_argument('--mock', action='store_true')
    a = ap.parse_args(); up = N.Uploader(a.host, a.key, a.out); tot = 0
    if a.mock:
        global get, links, find_dir, read_nc
        rng = np.random.default_rng(1); la = np.arange(-89.5, 90); lo = np.arange(0.5, 360)
        def read_nc(path, vn, year, month): return rng.normal(0, 1.2 if vn == 'tmp2m' else 1.5e-5 if vn == 'prate' else 1, (7, 180, 360)).astype(np.float32), lo, la, list(range(7)), 'kg m-2 s-1'
        find_dir = lambda k: BASE + k + '/'
        links = lambda u: (['202610/'] if False else []) or (['2026100800/'] if u.endswith('/') and u.count('/') < 7 else ['NMME.prate.202610.ENSMEAN.anom.nc','NMME.tmp2m.202610.ENSMEAN.anom.nc'])
        get = lambda u, b=False: b'x'
        a.models = 'nmme'
    for mk in a.models.split(','):
        try: tot += run_model(up, mk, None, a)
        except Exception as e: log(f'✗ {mk}: {type(e).__name__}: {e}')
    log(f'پایان: {tot} نقشه'); sys.exit(0)

if __name__ == '__main__': main()
,re.I)
    hits=sorted(set(f for f in files if name.fullmatch(f)))
    if len(hits)!=1:
        raise ValueError('missing or ambiguous exact anomaly file: '+model_key+'/'+variable)
    return hits[0]


def run_model(up, mkey, init_dirs, a):
    folder, label, en = MODELS[mkey]; d = find_dir(folder)
    if not d: log(f'  ✗ {mkey}: پوشه‌ای شبیه {folder} در CPC نیست'); return 0
    subs = sorted(x for x in links(d) if re.fullmatch(r'\d{8,10}/', x)); 
    if not subs: log(f'  ✗ {mkey}: پوشهٔ اجرا نیست'); return 0
    sub = subs[-1]; ym = sub[:6]; y0, m0 = int(ym[:4]), int(ym[4:6]); run = sub[:8] + '00' if len(sub) >= 9 else ym + '0800'
    if too_old(run): log(f'  ✗ {mkey}: آخرین اجرای CPC ({run}) قدیمی‌تر از {MAX_AGE_DAYS} روز است؛ منبع متوقف شده و دوباره آپلود نمی‌شود'); return 0   # r193
    files = [f for f in links(d + sub) if f.endswith('.nc')]
    made = 0; started = False
    for vn, (pid, fa, unit, cat, sc, mul) in VARS.items():
        fs = [f for f in files if vn in f.lower()]
        if not fs: log(f'  ✗ {mkey}: فایل {vn} نیست'); continue
        with tempfile.TemporaryDirectory() as td:
            p = os.path.join(td, 'x.nc'); open(p, 'wb').write(get(d + sub + fs[0], True))
            data, lon, lat, offs, units = read_nc(p, vn, y0, m0)
            m_ = mul if (vn != 'prate' or not units or re.search(r'(s-1|/s|s\^-1)', units.replace(' ', ''), re.I)) else 1.0
        if not started:
            up.call('begin', js={'model': mkey, 'run': run, 'name': mkey.upper(), 'label': label, 'info': dict(tclass='monthly', res='1°', cyc='ماهانه', prov='NOAA CPC / NMME'),
                                 'cats': [dict(id=i, fa=f, o=o) for i, f, o in N.CATS],
                                 'scales': {k: dict(c=styles.SC[k]['colors'], e=[None if abs(x) == math.inf else x for x in styles.SC[k]['edges']], lo=True, hi=True) for k in ('lrta', 'lrpa')},
                                 'params': {v[0]: dict(fa=v[1], unit=v[2], cat=v[3], o=90 + i, sc=v[4], mu=v[2], alt='', me=1, ln=0) for i, v in enumerate(VARS.values())}}); started = True
        for k in range(min(len(data), 9)):
            y, m = month_add(y0, m0, offs[k]); valid = f'{y}{m:02d}0100'
            f = regrid(data[k] * m_, lon, lat)
            if not np.isfinite(f).any(): continue
            dat, _ = N.render_me(None, f, sc)
            up.put(mkey, run, f'me/{pid}_{valid}.webp', dat, dict(s=offs[k])); made += 1
    if started: up.wait(); up.call('end', js={'model': mkey, 'run': run}); log(f'✓ {mkey} {run}: {made} نقشه')
    return made

def main():
    ap = argparse.ArgumentParser(); ap.add_argument('--host'); ap.add_argument('--key', default=''); ap.add_argument('--out'); ap.add_argument('--models', default=','.join(MODELS)); ap.add_argument('--mock', action='store_true')
    a = ap.parse_args(); up = N.Uploader(a.host, a.key, a.out); tot = 0
    if a.mock:
        global get, links, find_dir, read_nc
        rng = np.random.default_rng(1); la = np.arange(-89.5, 90); lo = np.arange(0.5, 360)
        def read_nc(path, vn, year, month): return rng.normal(0, 1.2 if vn == 'tmp2m' else 1.5e-5 if vn == 'prate' else 1, (7, 180, 360)).astype(np.float32), lo, la, list(range(7)), 'kg m-2 s-1'
        find_dir = lambda k: BASE + k + '/'
        links = lambda u: (['202610/'] if False else []) or (['2026100800/'] if u.endswith('/') and u.count('/') < 7 else ['prate.nc', 'tmp2m.nc'])
        get = lambda u, b=False: b'x'
        a.models = 'nmme'
    for mk in a.models.split(','):
        try: tot += run_model(up, mk, None, a)
        except Exception as e: log(f'✗ {mk}: {type(e).__name__}: {e}')
    log(f'پایان: {tot} نقشه'); sys.exit(0)

if __name__ == '__main__': main()
