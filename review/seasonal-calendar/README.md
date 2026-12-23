# Seasonal calendar A/B (review, no publication)

This is an offline scientific regression for the exact December 13 seasonal
clock bundle (SHA pinned in the builder). It uses the actual host snapshots:
seasonal input indices, Atlas, MJO, ERA5 and both currently published numerical
packs. It refuses unrelated versions. Nothing here authenticates, runs an
external workflow or writes to the host.

Copy this folder as `science/` in a clean review directory. Place the retained
clock bundle in sibling `ship/` and exact read-only snapshots in sibling
`production-inputs/` (filenames in the scripts). Use Python 3 and Node with ICU:

```sh
python science/build_candidate.py
node science/replay.cjs ship/ms_seasonal_source_clock_d99b20c25c1ea422.js baseline
node science/replay.cjs science/candidate-review-only.js corrected
python science/compare.py
python science/attribution.py
node science/replay.cjs science/precip-only.js precip-only
node science/replay.cjs science/calendar-only.js calendar-only
python science/analyze_attribution.py
```

The original producer converts Copernicus monthly-average daily rain rates to
mm per Gregorian month. Converting back to equivalent daily rate, then
integrating only shared days, preserves monthly total units. When an overlapping
Gregorian monthly total is missing, the Persian monthly rainfall total remains
missing rather than being invented. The calculation assumes uniform
distribution within Gregorian months, not observed daily timing. Temperature
and indices remain weighted means. Atlas station totals already on the Persian
calendar are not converted again; the shared Atlas page code remains unchanged.

Independent ICU checks cover 924 Persian calendar first days; 920 whole months
preserve a constant rate. The old run reproduces 4,099 live precipitation rows
exactly on all tested numeric map fields with display-only separators normalized.
The candidate has the same five forecast months, matching points, 10 members,
bounded precipitation anomalies, and both valid packs. Largest sensitivity at a
Fars station changed the control anomaly by 23.9 mm but its member mean by 1 mm;
the unit-only ablation reproduced that control change. These differences are not
an observed skill gain or loss.

The review candidate deliberately rejects legacy packs. Do **not** install it
as-is or use its output to overwrite legacy files; that would force browser
recomputation or mix methods. Hook up and test the conditional versioned data
reader and allowed publisher jointly, preserve rollback, and render/verify the
distinct gallery assets before switching their public index.
