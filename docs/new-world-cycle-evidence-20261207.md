# MetStat world-model exact-cycle recovery evidence (Dec 7, 2026)

This is staging evidence only. No host configuration, database or live catalog was updated. The field checks are for the exact run shown, not for the latest run at arbitrary time.

| Model | Host state at about 12:28 UTC | Completed source | Exact data checked |
| --- | --- | --- | --- |
| ARPEGE world | Dec 4 06Z, 48 world items | Dec 7 06Z | All 17 six-hour endpoints through +102 directly decoded from Météo-France SP1. Each native cumulative field is finite and nonnegative on the 1440 × 721 grid; exact +102 also has official snow and 2m temperature. |
| JMA GSM world | Dec 4 00Z, 17 items | Dec 6 18Z | 22/22 distinct six-hour Open-Meteo precipitation fields read and finite on 720 × 361 through +132. **21 contain negative values**. Minimum −0.5 mm; +90 has 30,028 negative cells and +132 has 335. Original JMA archive has all 23 six-hour records from 0 to +132, and its exact +132 GRIB header identifies a 0–132 hour accumulation. Reading the exact +126 and +132 native endpoints gave a difference identical to the intermediary (max 0.0 mm disagreement); all 335 negative cells in this one window fit exactly within the 0.5 mm summed endpoint packing uncertainty. All remaining native endpoints were independently acquired and validated in a second pass. All 63 locked-cycle windows through +132 passed their own packing/error bounds: 22 p6, 19 p24, 22 pacc, with signed negatives requiring bounded clipping in 21, 18 and 12 respectively. The [full per-window report](new-world-cycle-jma-packing-2026120618.json) contains source record hashes, bounds and actual disagreements. This authorizes no release and must not be extrapolated to a later run. |
| AIGFS world | Dec 4 06Z, 226 items | Dec 7 06Z | 63/64 Open-Meteo six-hour rain grids through +384 finite and nonnegative. The exact +6 file **has no precipitation child** despite the completed metadata. Official NOAA +6 has the duplicated 0–6 APCP entries (requires byte-identity check) and exact +384 has the valid 378–384 APCP record. The official sequence decoded successfully for **all 64/64** 6-hour leads through +384 with no negative native precipitation; the two +6 records were confirmed bit-identical. The selected +384 record decoded to 1440 × 721, max 81.875 mm, with a successful lossless WebP round-trip. |

Old dated public WebP sample URLs for all three models returned HTTP 200 / image/webp. The corresponding latest dated world URLs (ARPEGE +102 pacc, JMA +132 pacc, AIGFS +384 p6) returned HTTP 404. Treat these as per-URL observations alongside the exact public manifest, not proof about arbitrary paths.

## Producer / source receipts

- NOAA 0–6h GRIB SHA-256 (both duplicate records): `a5be98ad150e082a2e5acc65920b73743be87d4238e6503aabf52eb7f4a656e4`.
- Météo-France +102 cumulative GRIB SHA-256: `7c62052c28d693a6ba1a26d8b95b5e687c93e179edd8a992e7020ee6f28eeb76`.
- JMA comparison native +126 and +132 GRIB SHA-256 respectively: `b5e32116c9e84a1e12ef5b794c2e07a64d1b604bdb7d377386cc0447e0af9746`, `3b04816f897fbb3b91f60f94c61e4b12b09e9d416f2d26c91355274a660ff3ab`.
- NOAA 378–384h GRIB SHA-256: `7f9907eaa57b65cb2d079ad65368f6017311dd820f7c2322366f0f5d19270e9e`.
- Open-Meteo AIGFS +384 canonical little-endian float32 array SHA-256: `3a8f14e634d19004e72749089712c18a31fff702d48e581da5a6c284cb3d5d56`.
- Open-Meteo JMA +132 canonical little-endian float32 array SHA-256: `49984aa63676ba76307795aa304cb2fa4e2041af11cf96a17a81c955f3cf8319`.
- JMA's independent Kyoto RISH archive is comparison only; it is not permission to redistribute the archive or its arrays.
- Exact day/time metadata SHA-256 values sorted via JSON encoding: AIGFS `d3b0e480949733ffb038b15eaaad18fce2ecaae4090b4f3ca4c2332baa847b48`, ARPEGE `ce13e7cef29d0ff0a1239d0d2566c4a5c34f356ef14d6a7cdd1811071927c5bc`, JMA `c12766203cd80ce1b8ecfe7f79fc99cb0e5222153b9e6909dfd071df38d477b9`.

## Release decision

- The historical three-model workflow at `6b7f2e6` builds four leads only, uploads artifacts only, and doesn't run as a main-branch production schedule. The reviewed worker's separate signed policy admits AIFS only; don't weaken the model identity check.
- Do not use the JMA legacy batch route to simulate an atomic release. A localhost rehearsal of the exact captured uploader (SHA-256 `3758f0bd447f10cdf91fde91b8c2aad8fc13a083724b3ffe764c68862b18ff2a`) surfaced only 9 of 54 maps after the first batch and already showed “complete”. The prior 17 maps were preserved, but that is not an atomic publication.
- ARPEGE: stage native 0–end totals and accept increment products only after separately validating their endpoints. AIGFS: use NOAA native APCP 6 h sequence (match exact spans and invalid/duplicate handling) rather than silently filling the missing first span. JMA: compare exact native archive cumulative endpoints with the signed intermediary intervals; prove endpoint packing and cross-source disagreement bounds before clipping or publishing any negative interval. The checked staging helper is `jma_rain_qc.py`. Do not mix cycles or use late grid samples to certify an entire run.
- For each rollout: exact candidate receipt, model-specific trust and identity, current predecessor guard, complete atomic promotion, post-promotion sample URLs, minimum host space and verified retained previous run. Do not write to the legacy live catalog directly.
