#!/usr/bin/env python3
"""Read-only remote acquisition, local staging only. Never upload or render a production map."""
import argparse, hashlib, json
from datetime import datetime, timezone, timedelta
from pathlib import Path
import numpy as np
import nwp_maps as N
from global_nwp_stage import cycle_candidates, resolve_cycle, valid_candidates, validate_global_geometry

# Grid definitions from open-meteo/open-meteo 7e8b503de7c68c1a3ab1573470dc5a8363d25542:
# MeteoFrance/MeteoFranceDomain.swift, JMA/JmaDownloader.swift, CMA/CmaDomain.swift,
# Ecmwf/EcmwfDomain.swift, GfsGraphCast/GfsGraphCastDomain.swift.
SOURCES = {
    "arpege": ("meteofrance_arpege_world025", (1440,721,-90,-180,.25,.25)),
    "jma": ("jma_gsm", (720,361,-90,-180,.5,.5)),
    "cma": ("cma_grapes_global", (2880,1440,-89.9375,-180,.125,.125)),
    "aifs": ("ecmwf_aifs025_single", (1440,721,-90,-180,.25,.25)),
    "aigfs": ("ncep_aigfs025", (1440,721,-90,-180,.25,.25)),
    "graphcast": ("ncep_gfs_graphcast025", (1440,721,-90,-180,.25,.25)),
}
# Preserve the true model ID and grid: never infer an unavailable field from another model.
from global_nwp_stage import DOMAINS
for model, domain in DOMAINS.items():
    if domain in N.GRIDS:
        SOURCES[model] = (domain, N.GRIDS[domain])
LEGACY_MODELS = frozenset(("ecmwf", "gfs", "icon", "gem", "ukmo"))
NEW_MODELS = frozenset(("aifs", "aigfs", "arpege", "jma"))
SOURCES = {model: source for model, source in SOURCES.items() if model in LEGACY_MODELS | NEW_MODELS}
NEW_NATIVE_FIELDS = ("temperature_2m", "precipitation", "geopotential_height_500hPa")
LEGACY_PROBE_FIELDS = NEW_NATIVE_FIELDS + ("snowfall_water_equivalent", "pressure_msl")
CLIMATOLOGY_PERIOD = "1991-2020"
# The source documents precipitation/snowfall as backward sums. Keep individual
# interval samples raw until native time boundaries and coverage are established.
LIMITS = {"temperature_2m": (-110, 65), "precipitation": (0, None),
          "snowfall_water_equivalent": (0, None), "geopotential_height_500hPa": (3500, 6700),
          "pressure_msl": (800, 1150), "source_orography": (-500, 9000)}

def field_stats(source, field, values):
    a = np.asarray(validate_global_geometry(source, values), dtype=np.float32)
    finite = np.isfinite(a)
    if np.isinf(a).any() or float(finite.mean()) < .98:
        raise ValueError("insufficient finite coverage")
    good = a[finite]
    lo, hi = LIMITS[field]
    if float(good.min()) < lo or (hi is not None and float(good.max()) > hi):
        extra = ""
        if field in ("precipitation", "snowfall_water_equivalent"):
            negative = good[good < 0]
            extra = (f", negative_cells={negative.size}, "
                     f"negative_fraction={negative.size/good.size:.8f}, "
                     f"negative_sum_mm={float(negative.sum(dtype=np.float64)):.8g}")
        raise ValueError(f"physical range or units require verification: min={float(good.min()):.6g}, max={float(good.max()):.6g}"+extra)
    return a, {"shape": list(a.shape), "finite_fraction": float(finite.mean()),
               "min": float(good.min()), "max": float(good.max())}

def raw_orography(source):
    # Do not call legacy hsurf(), whose sentinel replacement can conceal missing data.
    import shutil
    reader, cache = source._open(f"openmeteo/data/{source.dom}/static/HSURF.om")
    try:
        node = reader if reader.is_array else reader.get_child_by_index(0)
        if tuple(node.shape) != (source.ny, source.nx):
            raise ValueError(f"orography grid mismatch: actual {tuple(node.shape)}, expected {(source.ny,source.nx)}")
        return np.asarray(node[:, :], dtype=np.float32)
    finally:
        try: reader.close()
        finally: shutil.rmtree(cache, ignore_errors=True)

def orography_stats(source, values):
    """Iran-only correction does not require valid elevation at every ocean cell.

    Out-of-range or nonfinite elevations are unavailable, never converted to
    zero. Preserve valid below-sea-level land elevations. Actual interpolation
    coverage over the verified Iran mask is separately checked by the adapter.
    """
    a=np.asarray(validate_global_geometry(source,values),dtype=np.float32)
    water=(a == -999)
    valid=np.isfinite(a)&(a>=-500)&(a<=9000)
    # Pinned Open-Meteo ElevationLsmGenerator.swift: -999 marks water cells.
    # Preserve the flag in the raw staging array. Never replace other invalid elevations.
    usable=valid|water
    lo=source.lo0+np.arange(source.nx)*source.dx
    la=source.la0+np.arange(source.ny)*source.dy
    vicinity=(lo[None,:]>=43)&(lo[None,:]<=64)&(la[:,None]>=24)&(la[:,None]<=41)
    if not vicinity.any() or not np.any(usable&vicinity):
        raise ValueError('no physically valid source elevations in Iran vicinity')
    good=a[valid]
    stats={'shape':list(a.shape),'finite_fraction':float(valid.mean()),
           'iran_vicinity_valid_fraction':float(valid[vicinity].mean()),
           'water_flag_cells':int(water.sum()),'iran_vicinity_water_flags':int((water&vicinity).sum()),
           'invalid_cells':int((~usable).sum()),'min':float(good.min()),'max':float(good.max()),
           'invalid_policy':'NaN except documented -999 water flag; preserve flag until correction'}
    return np.where(usable,a,np.nan).astype(np.float32),stats

UTC = timezone.utc

def acquire(model, out, lead=24, max_age=24):
    import s3fs
    if not 0 <= lead <= 240 or not 1 <= max_age <= 48:
        raise ValueError("lead 0..240 h, max age 1..48 h")
    dom, grid = SOURCES[model]
    fields = LEGACY_PROBE_FIELDS if model in LEGACY_MODELS else NEW_NATIVE_FIELDS
    # Isolated CLI process; do not change the production registry.
    N.GRIDS[dom] = grid
    src = N.S3Source(dom, s3fs.S3FileSystem(anon=True, default_block_size=262144))
    src.i0=src.j0=0; src.i1=src.nx; src.j1=src.ny
    now=datetime.now(UTC)
    for meta in cycle_candidates(src):
        run=resolve_cycle(meta)
        if not timedelta(0) <= now-run <= timedelta(hours=max_age):
            continue
        for valid in valid_candidates(meta,run,lead):
            if not src.exists(run,valid):
                continue
            raw=src.read(run,valid,list(fields))
            accepted={}; stats={}; unavailable={}
            for field in fields:
                if field not in raw:
                    unavailable[field]="missing native field"
                    continue
                try:
                    accepted[field],stats[field]=field_stats(src,field,raw[field])
                except ValueError as exc:
                    unavailable[field]=str(exc)
            if not accepted:
                continue
            try:
                accepted["source_orography"],stats["source_orography"]=orography_stats(src,raw_orography(src))
            except Exception as exc:
                unavailable["source_orography"]=type(exc).__name__ + (": "+str(exc)[:180] if isinstance(exc,ValueError) else "")
            out=Path(out)
            out.mkdir(parents=True,exist_ok=False)
            data=out/"fields.npz"
            np.savez_compressed(data,**accepted)
            manifest={
                "model":model,"domain":dom,"init_utc":run.isoformat(),
                "valid_utc":valid.isoformat(),"lead_hours":lead,
                "grid_nx_ny_lat0_lon0_dx_dy":grid,
                "latitude_order":"south_to_north",
                "longitude_order":"west_to_east",
                "geometry_basis":"pinned upstream grid definition; actual orientation not independently verified",
                "source":src.tpath(run,valid),
                "source_license":"Open-Meteo data; review model-specific attribution and terms before publication",
                "fields":stats,
                "unavailable":unavailable,
                "correction_domain":"iran_only",
                "correction_fields":["temperature_2m", "precipitation"] + (["snowfall_water_equivalent"] if model in LEGACY_MODELS else []),
                "outside_iran":"native_model_no_elevation_correction",
                "climatology_period":CLIMATOLOGY_PERIOD,
                "required_for_correction":["verified Iran DEM and Iran boundary mask", "native interval boundaries", "grid orientation"],
                "required_for_z500_anomaly":["ERA5 1991-2020 matched valid-time climatology"],
                "correction_applied":False,
                "sha256":hashlib.sha256(data.read_bytes()).hexdigest(),
                "status":"raw_staging_only",
                "publication_ready":False,
                "warnings":["Units and geographic orientation require independent source validation; values are not converted.","No production palettes or host upload."],
            }
            (out/"manifest.json").write_text(json.dumps(manifest,indent=2),encoding="utf-8")
            return manifest
    raise RuntimeError("No fresh exact-lead field passed shape and finite coverage gates")

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--model",required=True,choices=sorted(SOURCES))
    p.add_argument("--out",required=True,type=Path)
    p.add_argument("--lead",type=int,default=24)
    p.add_argument("--max-age",type=int,default=24)
    a=p.parse_args()
    print(json.dumps(acquire(a.model,a.out,a.lead,a.max_age),indent=2))
