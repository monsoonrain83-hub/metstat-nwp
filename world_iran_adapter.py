"""Bridge global physical rasters to the existing Iran elevation engine.

No changes to the legacy physics. No host writes. Inputs must already have
verified geolocation, units, source/run identity and precipitation interval.
Return world native-grid field plus the high-resolution Iran field separately;
the former cannot resolve all subgrid redistribution. A coarse boundary is
for staging only, never proof of a production national mask.
"""
from types import SimpleNamespace
import numpy as np
from scipy.ndimage import distance_transform_edt, map_coordinates
from matplotlib.path import Path
from world_core_products import checked, merge_iran_correction

VARIABLES = ('temperature_2m', 'precipitation', 'snowfall_water_equivalent')


def polygon_mask(lon, lat, polygons):
    lon, lat = np.broadcast_arrays(lon, lat)
    pts = np.column_stack((lon.ravel(), lat.ravel()))
    mask = np.zeros(len(pts), dtype=bool)
    for rings in polygons:
        if not rings:
            raise ValueError('empty polygon')
        result = np.ones(len(pts), bool)
        for j, ring in enumerate(rings):
            ring = np.asarray(ring, dtype=float)
            if (ring.ndim != 2 or ring.shape[1] != 2 or len(ring) < 4
                or not np.isfinite(ring).all() or not np.array_equal(ring[0],ring[-1])
                or np.any((ring[:,0]<43)|(ring[:,0]>64)|(ring[:,1]<24)|(ring[:,1]>41))):
                raise ValueError('invalid Iran polygon ring')
            shape = Path(ring)
            # Matplotlib leaves points exactly on the boundary undefined. For
            # exterior rings use the intersection of two tolerance directions;
            # for holes exclude both the interior and ambiguous edge.
            a = shape.contains_points(pts, radius=1e-8)
            b = shape.contains_points(pts, radius=-1e-8)
            result &= (a & b) if j == 0 else ~(a | b)
        mask |= result
    return mask.reshape(lon.shape)


def sample_coastal_cell_adjustments(samples, local_mask, lon, lat, dx, dy,
                                    region_lon, region_lat, adjustment, support):
    """Recover a missing center only from valid Iran DEM points in its cell.

    This is native-grid aggregation of already computed legacy adjustments,
    not DEM filling, nearest-neighbor extrapolation or a change of coefficients.
    All other center samples remain byte-for-byte unchanged.
    """
    samples=samples.copy()
    diagnostics=[]
    for j,i in zip(*np.nonzero(local_mask & ~np.isfinite(samples))):
        x,y=float(lon[j,i]),float(lat[j,i])
        footprint=((region_lon>=x-dx/2)&(region_lon<x+dx/2)&
                   (region_lat>=y-dy/2)&(region_lat<y+dy/2))
        good=footprint & support & np.isfinite(adjustment)
        if not good.any():continue
        weights=np.cos(np.deg2rad(region_lat[good].astype(np.float64)))
        value=float(np.average(adjustment[good].astype(np.float64),weights=weights))
        samples[j,i]=value
        diagnostics.append({'lon':x,'lat':y,'support_pixels':int(good.sum()),
                            'footprint_pixels':int(footprint.sum()),
                            'support_fraction':float(good.sum()/footprint.sum()),
                            'adjustment':value})
    return samples,diagnostics


def correct_iran(identity, variable, native, orography, polygons, region=None, allow_partial=False):
    import nwp_maps as N
    if variable not in VARIABLES:
        raise ValueError('unsupported correction variable')
    limits = (-110,65) if variable == 'temperature_2m' else (0,None)
    native = checked(native, identity.shape, *limits)
    raw_oro = np.asarray(orography,dtype=np.float32)
    # Match existing regional sea-reference convention ONLY for the exact
    # documented -999 water flag, not arbitrary negative land elevations.
    # This is an approximation for mixed coastal/lake cells, not native height.
    water = raw_oro == -999
    oro = checked(np.where(water,0,raw_oro), identity.shape, -500, 9000)
    nx,ny,lo,la,dx,dy = identity.grid
    # A fresh region per source/grid avoids cached indices/factors from another grid.
    R = N.Region('iran') if region is None else region
    R._idx = {}
    R.dem = np.asarray(R.dem,dtype=np.float32).copy()
    if R.dem.shape != R.lon.shape or R.dem.shape != R.lat.shape:
        raise ValueError('Iran DEM geometry mismatch')
    if (np.nanmin(R.lon) < lo or np.nanmax(R.lon) > lo+(nx-1)*dx
        or np.nanmin(R.lat) < la or np.nanmax(R.lat) > la+(ny-1)*dy):
        raise ValueError('source does not cover Iran DEM')
    inside = polygon_mask(R.lon,R.lat,polygons)
    # Keep the original legacy DEM footprint, smoothing and taper. Cropping
    # the DEM before lapse/precip_factor changes both physics near boundaries.
    support = np.isfinite(R.dem)
    iran_support = support & inside
    if not iran_support.any() or np.any((R.dem[support]<-500)|(R.dem[support]>9000)):
        raise ValueError('missing or invalid Iran DEM')
    R.taper = np.clip(distance_transform_edt(support)/25.0,0,1).astype(np.float32)
    # No smooth-DEM fallback or conversion of unknown missing elevations.
    src = SimpleNamespace(dom=identity.domain,lo0=lo,la0=la,dx=dx,dy=dy,i0=0,j0=0,hsurf=lambda:oro)
    st = SimpleNamespace(srcs={'main':src})
    interp_oro = R.interp(src,oro)
    if not np.isfinite(interp_oro[support]).all():
        raise ValueError('missing source orography over Iran')
    # Bind the actual unmodified Engine methods without initializing uploader.
    engine = object.__new__(N.Engine)
    base = R.interp(src,native)
    if variable == 'temperature_2m':
        corrected = engine.lapse(st,R,lambda:native)
        adjustment = corrected - base
    else:
        adjustment = engine.precip_factor(st,R)
        corrected = base * adjustment
    if np.any(~np.isfinite(corrected[support & np.isfinite(base)])):
        raise ValueError('incomplete corrected Iran field')
    # The regional raster is intentionally masked; no correction beyond Iran.
    corrected = np.where(iran_support & np.isfinite(base), corrected, np.nan).astype(np.float32)
    # Map Iran values back to the *same* native world grid. Outside unchanged.
    xs = np.flatnonzero((lo+np.arange(nx)*dx>=43)&(lo+np.arange(nx)*dx<=64))
    ys = np.flatnonzero((la+np.arange(ny)*dy>=24)&(la+np.arange(ny)*dy<=41))
    LON,LAT = np.meshgrid(lo+xs*dx,la+ys*dy)
    local_mask = polygon_mask(LON,LAT,polygons)
    ax,bx,ay,by = R.geo
    coords = np.array([ay+by*LAT-N.FY0,ax+bx*LON-N.FX0])
    finite = support & np.isfinite(adjustment)
    weights = map_coordinates(finite.astype(np.float32),coords,order=1,mode='constant',cval=0,prefilter=False)
    samples = map_coordinates(np.where(finite,adjustment,0),coords,order=1,mode='constant',cval=0,prefilter=False)
    samples = np.divide(samples,weights,out=np.full_like(samples,np.nan),where=weights>1e-6)
    samples,coastal_qa=sample_coastal_cell_adjustments(
        samples,local_mask,LON,LAT,dx,dy,R.lon,R.lat,adjustment,iran_support)
    mask = np.zeros(identity.shape,bool)
    mask[np.ix_(ys,xs)] = local_mask
    values = np.full(identity.shape,np.nan,np.float32)
    raw_local = native[np.ix_(ys,xs)]
    values[np.ix_(ys,xs)] = raw_local + samples if variable == 'temperature_2m' else raw_local * samples
    missing = mask & np.isfinite(native) & ~np.isfinite(values)
    if missing.any() and allow_partial:
        # An explicitly incomplete staging raster, not a corrected product.
        # Missing cells inside Iran remain NaN rather than uncorrected values.
        supported = mask & ~missing
        world = merge_iran_correction(identity,variable,native,values,supported)
        world[missing] = np.nan
    else:
        world = merge_iran_correction(identity,variable,native,values,mask)
    # Apply only the sampled correction, not a twice-interpolated forecast.
    # Multiplicative precipitation correction preserves native zero exactly.
    # Record coordinates and local DEM support for each omitted cell, rather
    # than hiding disagreements between the country polygon and DEM footprint.
    iy,ix = np.nonzero(missing)
    unsupported = []
    for j,i in zip(iy,ix):
        x,y = lo+i*dx,la+j*dy
        xi,yi = ax+bx*x-N.FX0,ay+by*y-N.FY0
        why = 'outside_dem_extent' if not (0<=xi<=R.dem.shape[1]-1 and 0<=yi<=R.dem.shape[0]-1) else 'no_supported_dem_or_adjustment_neighbor'
        unsupported.append({'lon':round(float(x),6),'lat':round(float(y),6),'reason':why})
    a = native[mask]; b = world[mask]
    good = np.isfinite(a)&np.isfinite(b)
    if not good.any(): raise ValueError('no corrected native Iran cells')
    weights_area = np.cos(np.deg2rad(la+np.nonzero(mask)[0]*dy))[good]
    qa = {'correction_scope':'iran_only','outside_iran_unchanged':bool(np.array_equal(world[~mask],native[~mask],equal_nan=True)),
          'native_iran_cells':int(mask.sum()),'dem_supported_pixels':int(iran_support.sum()),'legacy_dem_support_pixels':int(support.sum()),'legacy_dem_mask_preserved':True,
          'coastal_cell_aggregation_count':len(coastal_qa),
          'coastal_cell_aggregation':coastal_qa,
          'unsupported_iran_cells':int(missing.sum()),'unsupported_cells_sample':unsupported[:200],
          'unsupported_cells_truncated':len(unsupported)>200,'complete_iran_correction':not bool(missing.any()),
          'native_iran_coverage_fraction':float(good.sum()/max(1,np.isfinite(a).sum())),
          'water_reference_policy':'documented -999 water marker mapped to 0 m as in legacy; coastal approximation',
          'water_flag_cells_in_iran':int((water&mask).sum()),
          'max_abs_change':float(np.max(np.abs(b[good]-a[good]))),
          'area_weighted_native_sum':float(np.sum(a[good]*weights_area)),
          'area_weighted_corrected_sum':float(np.sum(b[good]*weights_area)),
          'mass_conservation_verified':False,'publication_ready':False}
    return world, corrected, qa
