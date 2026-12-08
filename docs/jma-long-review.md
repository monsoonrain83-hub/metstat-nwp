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
