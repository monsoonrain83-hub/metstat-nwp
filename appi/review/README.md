# APPI 0.25-degree scoped producer and bounded lossless diagnostics codec (review only)

Base pinned to exact scheduler commit `63759ab1321cfd5ab7ce07726514c0a330a75223`. Main was observed advancing to `60611f70...` for station ingestion only; all four source blobs still match the pinned base. No workflow changes, no release, no credentials. This branch documents a reviewed candidate; do not upload historical maps or merge blindly.

## Changes

- `appi/ci_plan.py`: explicit model scope with exact current-run 30-map completeness gate. Legacy default both-model gate remains.
- `appi/ci_runner.py`: independent 0.25 readiness, no 0.1 HEAD for that scope, exact local bundle scope/source/hash validation before upload. When one aligned model is already complete, only the missing scope is built, avoiding immutable tile collisions. Existing publication and no-ambiguous-write-retry behavior remains.
- `appi/auto_appi.py` and `appi/build_run.py`: explicit output model scope; native IFS 0.25 and CAMS 0.4 retained. Lossless per-field gzip is opt-in (`--compress-native`); legacy raw fields unchanged by default. Diagnostic assets bounded to 8,000,000 bytes and raw field decode to 2,000,000 bytes. Dust separate; no fabricated 9km grids; uncalibrated weather severity excludes official health alert.
- `appi/review/diagnostics-reader.mjs`: standalone browser reader transfer candidate. Old raw format remains compatible. New gzip fields must be decoded by this upgraded reader, not the old reader. Verify SHA, expected raw dimensions and incremental expansion bounds before interpreting values.

## Release order (not performed)

1. Verify existing live reader exact bytes, install cache-busted new reader, test old raw and actual compressed diagnostics in browser. Existing reader is expected at old SHA256 in provenance; do not overwrite a different variant.
2. Verify current native official IFS 0.25 data and CAMS exact run/window. Use explicit `--model ecmwf --compress-native` only after review + reader verification and within existing APPI release gates. Never use 0.25 for 9km. Missing 0.1 can later run separately with existing source requirements. No parallel publishing.
3. Test actual current sidecar, raster hashes, source labels and base weather manifest preservation. The previous actual fixture dated 2026-12-23 12Z is validation evidence, not a current release.

## Evidence
See `provenance.json`. Historical prior real 275 GRIB and 25 CAMS objects yielded exactly 30 real tiles matching previous hashes; 10,183,894-byte wide diagnostics compressed losslessly to 3,358,687 bytes. PHP8.3 WASM prior host-candidate contract accepts model-scoped archive without altering NWP manifest or 9km namespace. Browser tests decode raw and compressed fields byte-identically, reject overflow, truncated stream, unknown codec and integrity mismatches. This does not prove current host code or live current-run source availability.

`qa/` contains exact previously executed historical test scripts as archived text; they reference the original real-data fixture workspace and are not automatically run from this repository. Source receipts, historical ZIP and catalog are identified by SHA256 only, not uploaded to avoid stale-data confusion.

## Second adjudication (review-only, supersedes earlier runner/standalone reader)

The earlier standalone reader is preserved only as historical evidence. The actual deployed core did not include it; use the exact integrated reader source in `appi_diagnostics_core.js` and content-addressed release receipt in `second-review-receipt.json`. The latest integrated UI candidate is based on the exact active world archive and current root index, not the old APPI bundle. The new integrated source and actual offline Chromium tests preserve ordinary weather/menus and the original click exact-value path.

Reviewed runner revision `ci_runner.py` requires explicit operator-approved live reader asset and exact SHA256/SRI before compressed publication, rechecks immediately before write, and fails closed for gzip without codec policy. No hardcoded historical identity; existing workflow can supply approved nonsecret configuration after verified reader installation. Cache is subject to strict decoded byte reservations, bounded concurrent requests and stale inspector cancellation. Actual full dual 60 and each single scope 30 archive tests prove existing descriptor set is output-scope correct. No model/resolution relabel, no cap weakening, no live host or production trigger in this branch.

See `second-review-delta.md` and `qa/test_second_runner.py.txt`, `qa/test_second_browser.cjs.txt` for exact tested changes. Do not merge all historical archived tests into automatic CI or publish old fixtures. The reviewed production files are the four files under appi/ only. Root should independently verify exact live reader first and selectively commit producer files plus existing workflow configuration; no new schedule.
