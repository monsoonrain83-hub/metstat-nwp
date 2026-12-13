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
