"""NOAA ETOPO 2022 global diagnostic reference.
A strided sample is NOT an averaged DEM, and seabed elevations are not
atmospheric orography. Never deploy this file or overwrite the approved Iran DEM.
"""
import argparse
import hashlib
import json
from pathlib import Path
import numpy as np
import requests
from netCDF4 import Dataset

URL='https://oceanwatch.pifsc.noaa.gov/erddap/griddap/ETOPO_2022_v1_60s.nc'
QUERY='z[0:5:10799][0:5:21599]'
DOI='https://doi.org/10.25921/fd45-gt74'

def require(ok,msg):
    if not ok:raise ValueError(msg)

def inspect(path,out):
    with Dataset(path) as d:
        lat=np.asarray(d.variables['latitude'][:],np.float64)
        lon=np.asarray(d.variables['longitude'][:],np.float64)
        v=d.variables['z']
        require(v.dimensions==('latitude','longitude'),'unexpected DEM axes')
        require(getattr(v,'units','') in ('meters','m'),'unexpected DEM unit')
        require(str(getattr(v,'vert_crs_epsg',''))=='EPSG:3855','unknown vertical datum')
        expected_lat=-90+(np.arange(0,10800,5)+.5)/60
        expected_lon=(np.arange(0,21600,5)+.5)/60
        require(lat.shape==expected_lat.shape and lon.shape==expected_lon.shape,'unexpected coordinate size')
        require(np.allclose(lat,expected_lat,atol=1e-6,rtol=0) and np.allclose(lon,expected_lon,atol=1e-6,rtol=0),'unexpected DEM coordinates')
        z=np.ma.asarray(v[:],dtype=np.float32)
        require(not np.ma.getmaskarray(z).any() and z.shape==(2160,4320),'missing DEM cells')
        z=np.asarray(z)
        require(np.isfinite(z).all() and z.min()>-12000 and z.max()<9500,'unexpected relief values')
    # Normalize the longitude convention without interpolating or altering heights.
    lon=(lon+180)%360-180
    order=np.argsort(lon); lon=lon[order]; z=z[:,order]
    dest=out/'global_relief_sample_5arcmin.npz'
    np.savez_compressed(dest,latitude=lat,longitude=lon,relief_m=z)
    result={'dataset':'NOAA NCEI ETOPO 2022 ice surface 60 arc-second','doi':DOI,'source':URL+'?'+QUERY,
       'source_resolution_arcsec':60,'sample_spacing_arcsec':300,'sampling':'every fifth native cell; not area-average',
       'horizontal_crs':'EPSG:4326','vertical_crs':'EPSG:3855 EGM2008','units':'m','shape':list(z.shape),
       'minimum_m':float(z.min()),'maximum_m':float(z.max()),'finite_fraction':float(np.isfinite(z).mean()),
       'input_sha256':hashlib.sha256(path.read_bytes()).hexdigest(),'output_sha256':hashlib.sha256(dest.read_bytes()).hexdigest(),
       'contains_bathymetry':True,'land_water_mask_verified':False,'publication_ready':False}
    (out/'manifest.json').write_text(json.dumps(result,indent=2,allow_nan=False))
    print(json.dumps(result,indent=2,allow_nan=False))
    return result

def acquire(out):
    out.mkdir(parents=True,exist_ok=False)
    path=out/'source.nc'
    with requests.Session() as s:
        s.trust_env=False
        with s.get(URL+'?'+QUERY,stream=True,timeout=(15,90),allow_redirects=False) as r:
            r.raise_for_status(); require(r.status_code==200,'unexpected HTTP status')
            n=0
            with path.open('xb') as f:
                for chunk in r.iter_content(65536):
                    n+=len(chunk);require(n<=96*1048576,'response exceeds bounded diagnostic budget');f.write(chunk)
    return inspect(path,out)

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--out',type=Path,required=True)
    acquire(p.parse_args().out)
