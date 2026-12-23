# Versioned daily monthly forecast pair

This branch is **review only**. It does not modify the existing daily workflow,
its schedule, the public manifest, or active-site files. The separate validation
workflow has no schedule and no host secrets.

- With the reviewed calendar-version renderer installed in an approved staging
  environment, `sfc_daily_pair_review.py --site <approved origin> --out <new path>
  --expected-issuance <ISO UTC>` loads one input snapshot and computes both
  precipitation and temperature. It rejects legacy UI, mock input, different
  issuances or horizons, incomplete members, mismatched means and stale data.
- The index is generated only after both data files have been hashed and
  checked together in a private review directory. This command cannot upload.
- `seasonal_versioned_pack.advance_pair` describes the activation transaction
  tested against isolated storage: write only absent immutable file names,
  read back both bytes, check source identity again, and compare-and-swap the
  single index. If another run advanced the index, or one file is missing or
  corrupt, the previous public selection is not replaced. No cleanup or
  retirement of old files is part of this change.
- A live enablement would need the reviewed front-end asset, a new pair from
  actual current source inputs, production permission, a backup, a retention
  budget, and either a server-side conditional index write or a verified single
  locked writer for every index update. The existing archived `sfput` code
  atomically replaces one named file but is **not** a verified conditional write.
  Do not implement compare-and-swap as GET plus unconditional POST.
- After those prerequisites, review before enabling any daily hosted schedule.
  Leave the existing legacy result filenames intact until the new publisher has
  passed its acceptance period.

## PHP storage adapter under review

`host/seasonal_pair_guard.php` implements the conditional write for PHP 8.1+
and is **not** a standalone HTTP entry point. Add a distinct
`sfc_pair_v1` action on the authenticated upload handler, after the site's
existing auth and raw body limits. Do not modify or disable the current auth.
Recognize only the exact versioned index and reserved asset namespace. Reject
that namespace from existing generic writes (including legacy `sfput`) once the
new action is enabled, so it cannot accidentally bypass this contract. Existing
index names, weekly forecast, satellite files and other uploads keep their paths.

- Use the server-configured seasonal data directory and one fixed lock pathname
  in trusted private storage. Every versioned reader/writer that mutates the
  active index must go through this same lock on a filesystem supporting
  `flock`; neither directory nor lock location comes from request data.
- Pass the existing request's `If-Match` / `If-None-Match` headers to `apply`.
  For creation and content-addressed assets use `If-None-Match: *`; for a
  requested replacement use the prior byte SHA-256 in a quoted `If-Match`
  header. The result includes HTTP status, `ok`, and on success byte hash/size.
- Only move the pointer after both named objects, their exact hashes, method,
  issuance, horizon and age are validated under the lock. Wrong preconditions
  cause 412; previously stored objects and the last good pointer stay intact.
  The browser continues to use the carefully labeled previous pack if the new
  release is incomplete. No cleanup is performed.
- Before integration, review the actual deployed authenticated handler and
  confirm the lock path, filesystem behavior, PHP version, backup and rollback.
  This fixture does **not** prove that the live route has that adapter, or
  authorize switching it on. Do not deploy the CLI test harness.


## Tested HTTP boundary

- The new action must answer the side-effect-free `GET` capability check with
  `{"ok":true,"contract":"seasonal-pair-cas-v1"}` only when conditional writes
  are enabled. Report the same contract marker with successful `POST` receipts.
  The client never falls back to the legacy action and never retries writes on an
  uncertain response. Use only the configured HTTPS origin; redirects fail.
- Public reads use fresh cache keys and no-cache headers. Keep the versioned
  pointer and missing-response cache lifetime short. Activate only after both
  asset bytes match their SHA-256 and the frozen source is still current.
  If readback of the pointer is uncertain after a write, recheck before retrying.
- `SeasonalPairHTTP.release` intentionally has no launcher; the future publisher
  must supply its same-source recheck. Nothing in this branch sends credentials
  or writes to the site in CI. The loopback fixture tests the same
  `host/seasonal_pair_endpoint.php` adapter that the approved host integration
  would call. It is not a replacement upload handler or a deployable entry point.
  Pass the authenticated Boolean from the existing host code, a bounded reader
  for the raw request body, and trusted storage configuration. Keep the
  capability unavailable until the entire contract is enabled.

## Explicit rollback (private operations, not HTTP)

Each valid replacement first saves an owner-only copy and checksum of the
exact preceding pointer bound to the intended new pointer checksum. If the
backup cannot be stored the new pointer is not activated. Both operations
use the same private lock; no public rollback action is exposed.

1. In the approved private host operations context, record the SHA-256 of
   the active pointer as actually served. Run `php seasonal_pair_rollback.php
   STORE_DIR PRIVATE_LOCK ACTIVE_POINTER_SHA256` (no `--commit`). A verified
   dry run returns the exact previous checksum. The active snapshot must
   still match, and both old assets must be verified and under the age cap.
2. On the same active checksum, use `--commit` only for an approved
   incident. It atomically restores only that preceding pointer. It will
   not restore a missing, changed, expired, or already quarantined pair.
   Recheck both public maps and the public pointer after the operation.
   The rejected content pair cannot be reactivated by resubmitting it.
3. First activation has no predecessor; rollback is the separately
   verified old page data path. If the prior version expires, use that
   legacy fallback rather than making an aged pair seem fresh. Leave the
   old reader, legacy data, and private backup intact until an operator has
   independently verified this recovery route on the real host.
4. The PHP rollback entry point belongs outside webroot, alongside a
   trusted library copy. No API key, public HTTP rollback, or change to
   daily NWP loaders is required. Durable recovery is not enabled merely
   by putting this source on GitHub.


## Same-input gallery rebuilds

The catalog now records the validated precipitation/temperature result pair,
separately from the input index and ERA5 fingerprint. It checks both sources
and the result pair immediately before writing immutable images and again before
switching the gallery. A numerical, member, method, or coverage change with the
same issuance triggers a build; a change to the daily build clock alone does
not. An older public index missing this pair identity is rebuilt, not migrated
in place. For the existing locally precomputed pair path, the same files supplied
by the workflow are re-read; the workflow does not substitute a live result.
Never schedule or publish this change merely to
test a candidate; the corrected pair, complete 260-image render, and rollback
have separate release gates.
