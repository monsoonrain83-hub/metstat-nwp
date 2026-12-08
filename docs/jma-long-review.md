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
