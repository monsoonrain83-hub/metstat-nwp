# Legacy run retention (Claude audit, §2.5)

This is an **offline-only** candidate for two captured r119 cPanel uploader revisions. Neither the root `nwp_upload.php` in this repository (an older implementation) nor any workflow or deploy path is changed by this package.

## Confirmed behavior and scope

The old `begin` request prunes the older run before committing a new public catalog. In the real PHP loopback fixture, a metadata error left the old public catalog byte-identical but the image it pointed at became HTTP 404. A failed atomic catalog write also removed the old image.

The candidate changes only the legacy `begin` branch. It keeps normal catalog/status semantics, and prunes only **after successful catalog commit**, with the existing locks held. It considers only matching older legacy archived states; the previous run, newer/future folders, unregistered folders, and archives marked for a different publisher are not removed. If the previous run was still downloading or empty, older runs are left on disk instead of removing a possible last full fallback. This protects on-disk data; it does not redesign the rules selecting a previous run in the UI or label that earlier run newly public. Cold clients get the new catalog; it does not provide a retention guarantee for clients already holding retired old catalog bytes.

The change is not related to a specific weather variable, render, NOAA satellite feed, world-release credential, publisher schedule, or AWS. Unknown/unretired folders and multiple failed cycles may consume extra disk; check capacity rather than manually deleting them.

## Offline proof

Use Python 3.11+ and PHP 8.x CLI. Download the current PHP from the host via authorized file management into a private workspace first. Do not put it or its configuration in Git. The script verifies its SHA-256 against the two reviewed baselines and refuses any other file. `rollback.php` is the exact captured baseline and must remain private.

```sh
python3 test_retention.py /private/nwp_upload.php --php php
python3 prepare.py /private/nwp_upload.php /private/new-retention-candidate
php -l /private/new-retention-candidate/nwp_upload.php
```

The test uses only an isolated local PHP document root and a fresh synthetic key. It covers the original fault, the corrected error path, failed catalog write, a successful rollover, exact previous image bytes, unrelated and non-legacy assets, retry, older cycle rejection, world-namespace protection, and the incomplete-predecessor case. Test both accepted originals independently.

## Release gate

No action in this package writes to a server. For a reviewed rollout, re-download the active uploader; the byte fingerprint must still match an accepted value and the candidate must be built from that value, never the older repository copy. Verify a private byte-identical backup and that there's sufficient free space. Publish only the approved uploader file, in a controlled window with no competing host edit. Compare the public catalog and current and prior representative assets immediately before and after. Do not trigger a production rollover solely to test; observe the next normal publisher execution. Restore the exact backup if the expected responses or assets regress. Other deployment surfaces must remain untouched.
