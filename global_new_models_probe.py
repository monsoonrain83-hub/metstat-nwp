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
FIELDS = ("temperature_2m", "pressure_msl", "geopotential_height_500hPa")
UTC = timezone.utc

def acquire(model, out, lead=24, max_age=24):
    import s3fs
    if not 0 <= lead <= 240 or not 1 <= max_age <= 48:
        raise ValueError("lead 0..240 h, max age 1..48 h")
    dom, grid = SOURCES[model]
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
            raw=src.read(run,valid,list(FIELDS))
            accepted={}
            for field in FIELDS:
                if field not in raw: continue
                try:
                    a=validate_global_geometry(src,raw[field])
                    if float(np.isfinite(a).mean()) < .98: continue
                except ValueError:
                    continue
                accepted[field]=np.asarray(a,dtype=np.float32)
            if not accepted: continue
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
                "fields":{k:{"shape":list(v.shape),"finite_fraction":float(np.isfinite(v).mean())} for k,v in accepted.items()},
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
