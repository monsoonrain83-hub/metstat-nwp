# Exact AIFS +360 review pipeline

Read-only acquisition and isolated render for ECMWF AIFS Single 0.25°.
These scripts never publish, send credentials, write the MetStat catalog, edit
OIDC, or change the production worker. The existing pinned production workflow
continues to ship nine maps to +24 until a separately reviewed installation
supports the complete manifest. Do not simply broaden its existing approval.

1. From public exact ECMWF index and GRIB range endpoints, run
   `python fetch.py 2026120806 native_2026120806`.
2. With Python 3.12, numpy, scipy, matplotlib, Pillow, omfiles, requests and
   ecCodes available, render with the captured catalog and the actual legacy
   Iran modules/DEM/outline and matching orography. For this workspace:
   ```sh
   python render.py 2026120806 native_2026120806 candidate_2026120806 \
     --legacy ../metstat_model_scope/arpege_stage --catalog catalog.json \
     --orog ../metstat_model_scope/full_horizon/night_12z/next18/ecmwf_aifs025_single.orog
   python contract.py candidate_2026120806 catalog.json
   python -m unittest test_contract -v
   ```
3. Preserve evidence and forward it only for an authorized, separately
   validated atomic deployment. Re-check the live state immediately before
   promotion. Never replace an already published same-cycle raster with
   different bytes, automatically create a host approval, or re-publish an old
   cycle over a newer one.

The contract requires all 60 cumulative and 60 six-hour rain maps, plus all
57 rolling 24-hour maps, including each product's +360 terminal. Independent
48-/120-hour and temperature maps use actual native fields when ready. Negative
endpoint residuals are clipped only inside the combined declared packing-error
envelope. Unknown and missing values are not filled. Map bounds remain native
0.25° globally; the auxiliary Iran display is a fine DEM correction, not a
finer-resolution ECMWF forecast.

Source: [ECMWF Open Data, CC BY 4.0](https://www.ecmwf.int/en/forecasts/datasets/open-data).
Attribution in product: ECMWF Open Data. Modified by MetStat for Iran-only
terrain effects; render-only palettes do not modify numerical fields.

## Verify an authorized rollout without writing

After activation via the separately approved publisher, check the complete
active forecast and the immediately previous run. Pass the exact review ZIP
rather than inferring success from a run label or the first available images.

```sh
python verify_public_release.py /path/to/AIFS-REVIEW-ONLY.zip YYYYMMDDHH PREVIOUS_YYYYMMDDHH
python -m unittest test_verify_public_release -v
```

The verifier accepts only the exact active cycle, a retained complete previous
cycle, every reviewed global WebP, and each matching Iran correction asset.
It streams bounded public reads with four workers, rechecks the active
catalogue after reading the images, and exits nonzero on a partial or stale run.
It has no credentials, writes no site data and cannot activate the release.
