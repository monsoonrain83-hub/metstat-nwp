"""Build a date/hour-specific global ERA5 Z500 normal, 1991–2020 inclusive.
Input is an official CDS hourly pressure-level NetCDF download, not an existing
1990–2019 climatology. No host uploads or changes to the legacy regional bank.
"""
import argparse
import calendar
import hashlib
import json
from pathlib import Path
import numpy as np

YEARS = tuple(range(1991, 2021))
G = 9.80665
DATASET = 'reanalysis-era5-pressure-levels'


def expected_times(month, day, hour):
    if not 0 <= hour <= 23:
        raise ValueError('invalid UTC hour')
    dates = [f'{y:04d}-{month:02d}-{day:02d}T{hour:02d}:00:00'
             for y in YEARS if 1 <= month <= 12 and 1 <= day <= calendar.monthrange(y, month)[1]]
    if not dates:
        raise ValueError('invalid calendar date')
    return np.array(dates, dtype='datetime64[s]')


def retrieve(path, month, day, hour):
    import cdsapi
    times = expected_times(month, day, hour)
    if path.exists():
        raise FileExistsError(path)
    cdsapi.Client().retrieve(DATASET, {
        'product_type': ['reanalysis'], 'variable': ['geopotential'],
        'pressure_level': ['500'], 'year': [str(t)[:4] for t in times],
        'month': [f'{month:02d}'], 'day': [f'{day:02d}'], 'time': [f'{hour:02d}:00'],
        'data_format': 'netcdf', 'download_format': 'unarchived',
    }).download(str(path))


def compute(path, month, day, hour):
    import xarray as xr
    expected = expected_times(month, day, hour)
    with xr.open_dataset(path) as ds:
        z = ds['z']
        if z.attrs.get('units') not in ('m**2 s**-2', 'm2 s-2', 'm^2 s^-2', 'm**2 s**-2 '):
            raise ValueError('unknown geopotential units')
        lev = 'pressure_level' if 'pressure_level' in z.coords else 'level'
        if lev not in z.coords or not np.array_equal(np.asarray(z[lev]).reshape(-1), [500]):
            raise ValueError('not exclusively 500 hPa')
        if lev in z.dims:
            z = z.isel({lev: 0}, drop=True)
        t = 'valid_time' if 'valid_time' in z.dims else 'time'
        z = z.transpose(t, 'latitude', 'longitude').sortby(t).sortby('latitude')
        if not np.issubdtype(z[t].dtype, np.datetime64) or not np.array_equal(z[t].values.astype('datetime64[ns]'), expected.astype('datetime64[ns]')):
            raise ValueError('missing, duplicate or wrong reference timestamps')
        z = z.assign_coords(longitude=((z.longitude + 180) % 360) - 180).sortby('longitude')
        lat, lon = z.latitude.values, z.longitude.values
        if lat.shape != (721,) or lon.shape != (1440,) or not np.allclose(lat, np.arange(-90, 90.01, .25), atol=1e-6, rtol=0) or not np.allclose(lon, np.arange(-180, 180, .25), atol=1e-6, rtol=0):
            raise ValueError('not the full 0.25 degree ERA5 grid')
        total = np.zeros((721, 1440), dtype=np.float64)
        for i in range(len(expected)):
            a = np.asarray(z.isel({t:i}).values, dtype=np.float64) / G
            if not np.isfinite(a).all() or a.min() < 3500 or a.max() > 6700:
                raise ValueError('missing or nonphysical Z500 reference field')
            total += a
        return (total / len(expected)).astype(np.float32), lat, lon, expected


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--month', type=int, required=True); p.add_argument('--day', type=int, required=True)
    p.add_argument('--hour', type=int, required=True); p.add_argument('--input', type=Path, required=True)
    p.add_argument('--out', type=Path, required=True); p.add_argument('--retrieve', action='store_true')
    a = p.parse_args()
    if a.out.exists(): raise FileExistsError(a.out)
    if a.retrieve: retrieve(a.input, a.month, a.day, a.hour)
    arr, lat, lon, times = compute(a.input, a.month, a.day, a.hour)
    a.out.mkdir(parents=True, exist_ok=False)
    path = a.out / 'z500_reference.npz'
    np.savez_compressed(path, z500_m=arr, latitude=lat, longitude=lon)
    meta = {'source': 'ERA5', 'dataset': DATASET, 'base_period': '1991-2020',
            'valid_mmdd': f'{a.month:02d}-{a.day:02d}', 'valid_hour_utc': a.hour,
            'temporal_basis': 'hourly', 'sample_count': len(times), 'sample_times': [str(t) for t in times],
            'units': 'm', 'bbox_wgs84': [-180,-90,180,90], 'grid_shape': list(arr.shape),
            'grid_id': 'era5-025-lat-ascending-lon-minus180', 'verified': False,
            'sha256': hashlib.sha256(path.read_bytes()).hexdigest(),
            'note': 'Exact calendar date; Feb 29 uses eight leap years. No smoothing. Source and regridding review required before publication.'}
    (a.out / 'manifest.json').write_text(json.dumps(meta, indent=2), encoding='utf-8')


if __name__ == '__main__': main()
