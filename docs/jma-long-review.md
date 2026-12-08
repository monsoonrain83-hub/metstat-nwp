# JMA long-cycle isolated preflight

Use the paired original JMA and Open-Meteo data for the same model run.
Keep source references for comparison only and do not redistribute original
archive inputs. This command never contacts production:

```sh
python jma_long_preflight.py --run 2026120712 --lead 264 --inputs REFERENCE_DIR --output EMPTY_DESTINATION
```

For each six-hour lead, the input directory contains `om-HHH.om`,
`ref-HHH.grib2`, and `ref-HHH.json` (the file SHA-256 and evidence kind).
Lead 000 also requires the Open-Meteo file. The original precipitation GRIB2
must contain a model-start cumulative field matching init date/time, validity,
0.5-degree global grid, and encoding metadata. An extracted single-field
GRIB2 is allowed when validated byte-for-byte against the decoded message in
the complete original object. The same-run precipitation increments, running
sums, and 24h rolling sums are checked before exposing any preview directory.

Diagnostic result for December 7, 2026 12Z: 44 six-hour and 44 running
accumulation maps through +264, 41 rolling 24-hour maps, and 45 raw T2m
previews. The 129 precipitation windows all meet their independently calculated
packing bounds (maximum difference 0.05 mm for six-hour; 0.20 mm for 24-hour;
1.75 mm for running sums over eleven days). Separate original-source spot
checks at +6 and +264 matched temperature within 0.024°C and the absolute
Z500 conversion (Open-Meteo raw times 9.80665) within 4.904 m. The spot checks
do not clear the full set of T2m/Z500, anomalies, terrain correction, or hosting.

The result is not deployable from this tool. Public promotion still needs the
full approved product set, independent anomaly and terrain checks, and an
all-or-nothing release rehearsal with exact predecessor retention.

## December 8, 2026 00Z production handoff

The main MetStat catalogue still reports `jmag` 2026120400, 17 files, and
cumulative precipitation only through +36 h. Do not replace or label that
run complete based on a partial upload. The exact December 8 Open-Meteo
source has all 45 expected valid times through +264 h. The prior paired
check qualified all 129 rainfall windows (maximum 0.05 mm for 6 h, 0.20 mm
for 24 h, 1.65 mm for run accumulation). New ERA5 500 hPa normals for
December 8 12Z and December 9 00Z each use all 30 matching UTC slots from
1991–2020. These are science inputs, not evidence of website publication.

A fresh original-archive recheck returned HTTP 503, so the new temperature
and height field set was not cleared against the original producer. Keep the
existing run online. Before swapping the active cycle, verify the remaining
same-cycle parameters, test exact live palette and Iran-only terrain bounds,
and stage a complete, hash-matched set with single-step promotion and the
current run available as predecessor. A standalone HTML preview is not a
publication result.


## Later verification: December 8, 2026 at 12:08 UTC

The above handoff described the pre-publication snapshot. The 00Z cycle was
subsequently published through a separate, authenticated reviewed release path,
not through either raw preview command. The official catalogue lists 156 JMA
images for December 8 00Z. All 156 decoded at their recorded hashes; the December
4 predecessor still has 17 listed images. The global precipitation and surface
temperature fields were terrain-adjusted on the native half-degree grid in Iran.

The main site's Fars zoom still lacked the matching high-resolution Iran
display raster for that cycle. A separate set of 149 precipitation and surface
temperature overlays was built from the verified numerical fields and DEM.
Local mobile and desktop regressions verified the overlay in Fars and Iran;
the tested world view is byte-identical. This is NOT a receipt for installation
of the regional overlays on the live host. The native input remains 0.5 degrees.

### Inspect a later run without release permissions

```sh
python -m unittest -q test_jma_schedule_guard
python jma_schedule_guard.py --metadata LATEST_JSON --catalog CATALOG_JSON --lock PRIVATE_LOCK
```

The guard discards older/current cycles and verifies complete exact 6-hour
boundaries (264 h at 00/12, 132 h at 06/18) plus the required variables. A
`stage_exact_cycle` decision admits independent checks only. It never calls
a writer, replaces the live run, or activates a schedule. Final publication
requires verified data, Iran overlay coverage, permission, and the atomic
release path. On the real 12:20 UTC metadata and public catalogue this reported
`no_new_cycle`.


## Regional display deployed: December 8, 2026 at 12:31 UTC

The exact-run JMA `2026120800` Iran layer is now active on the existing
[MetStat models page](https://wtafkik.ir/monitoring-forecast/weather-models/online-maps).
The scoped deployment verified the existing page checksum and contained 149
terrain-adjusted Iran rainfall/temperature display assets. An independent
HTTPS check matched every asset's checksum and confirmed the public catalogue
still had 156 world entries for the same run, retaining the prior run. The
actual Fars cumulative precipitation +264 hour view showed the regional
terrain layer in the browser. The native grid is still 0.5 degrees; this
installation does not enable recurring publication for later cycles.
