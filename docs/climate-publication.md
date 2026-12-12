# MetStat climate-operations review candidate

This directory does not submit data, change cron, run GitHub Actions, sign in, or write to the host.

## Public freshness sidecar

Run the standard-library Python process:
```sh
python scripts/build_climate_source_status.py --output metstat_source_status.json
python -m unittest discover -s tests -p 'test_climate_*.py'
```

The optional browser path is `/online/data/idx/metstat_source_status.json` on MetStat, with schema 1. Only exact, finite, cross-checked observation periods or verified ensemble initialization dates are considered data freshness. Per-index producer `upd` is retained as separate source catalog metadata, not substituted with the global catalog timestamp. A valid upstream response alone does not establish a valid host observation. Method identity is checked separately where the producer can fall back. Do not enable any live read-through proxy or publish the sidecar from this review directory without coordinating the existing publication/rollback workflow. The `--catalog`/ `--series-dir` options can rerun the check on downloaded snapshots without a second host read; the exact primary series are still retrieved to avoid inferred release dates.

`on_time` is a technical status for a source period that matches and is within conservative monitoring tolerances (2 days for daily, 2 months for monthly), not an official publish schedule or a guarantee. `source_not_updated` is a monitor flag, not an accusation or a reconstructed due date. `source_unconfirmed` remains correct for a derived series without a comparable exact upstream or when a host data file could not be validated. `archive` is an explicit display policy for OMI and PDO/PSL, not an automatic labeling of any delayed series. `cron_utc` describes existing GitHub configuration, not observed start times or data targets. No invented release dates, no fallback source substitution, no AWS.

Primary evidence:
- [NOAA PSL OMI](https://psl.noaa.gov/mjo/mjoindex/) and [BoM RMM](https://www.bom.gov.au/climate/mjo/) are distinct, daily products.
- [NOAA CPC ensemble files](https://ftp.cpc.ncep.noaa.gov/cwlinks/) contain per-member forecast leads and valid time. Each candidate run requires all 31 unique members at every lead 0–15.
- [NOAA NCEI ERSSTv5 PDO data](https://www.ncei.noaa.gov/pub/data/cmb/ersst/v5/index/ersst.v5.pdo.dat) and [NOAA PSL climate indices](https://psl.noaa.gov/data/climateindices/) are separate products.
- [MetStat source catalogue](https://wtafkik.ir/online/data/idx/index.json) and named same-origin series are de-identified public readings.

## Staged publisher corrections

`climate-publication-review.diff` is a unified diff for six existing Python files. Nothing in it changes a workflow, cron, authentication requirements, or scientific data values. The protected host contract remains explicit HTTP 200 + JSON boolean `ok:true`. OMI and analog MJO keep separate labels/sources; monthly, GEFS, ECMWF and MJO clients no longer count missing acknowledgements as complete. XRO checks both of its series and a final acknowledgment. XRO retries bounded transient reads of the same official PSL ERSSTv5 file; no estimated stale substitute. Partial publication in existing per-item server routines is still possible; this candidate does not make the server atomic or recover old runs. No credentials are included.

```sh
python -m unittest discover -s tests -p 'test_climate_*.py'
```

Generate the compact NOAA supplemental data with `python scripts/build_climate_extra_series.py --out metstat_extra_series.json` (requires lxml). This does not upload the file or start a workflow.
