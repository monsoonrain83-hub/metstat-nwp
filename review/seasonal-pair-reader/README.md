# Coordinated seasonal pair reader/publisher (isolated review)

This change is not currently active on the host. Do not upload the candidate
bundle or the pinned PHP by itself. The date/provenance display from the
published clock-only release remains untouched.

1. Reproduce the pinned science candidate using `../seasonal-calendar` as
   described there. For the pinned local review layout, copy this directory
   as `reader/` alongside `science/`, `ship/`, `production-inputs/` and
   `nwp_upload.live.php`. Build the JavaScript with
   `python reader/build_reader_candidate.py`.
2. Run both real-snapshot JavaScript suites:
   `node --test reader/test_pair_reader.cjs reader/test_app_candidate.cjs`.
   The two files are checked against one index and a local hash of the
   exact bytes. The old pair is used only as a complete, explicitly labeled
   fallback. Incomplete or mixed input cannot trigger invisible training in
   a default guest browser; explicit regional and existing producer modes stay
   separate. The legacy daily producer sets `SF.noPre` before loading,
   so it continues to generate the same legacy method and names. The reviewed
   pair generator alone additionally sets `SF.reviewCalendar` before loading.
3. `python reader/build_host_review.py` transforms only the previously read
   host source with its pinned SHA. The integration mounts the distinct
   `sfc_pair_v1` action at `/online/nwp_upload.php`; the capability GET is
   read-only. POST uses the current trusted key with header-only authentication
   and the narrow conditional namespace. Host configuration and legacy action
   semantics remain unchanged. Put the two reviewed PHP libraries in
   `online/sfc_pair_lib/` only as part of the approved staged deployment.
   The shared lock uses the verified outside-webroot rollback directory.
4. Run `test_exact_host_review.py` with `PHP_BIN`, `METSTAT_SFC_HOST_LIB`
   (repository host libraries), and the repository on PYTHONPATH. This binds a
   local fixture server, uses no real credentials, activates the two real
   versioned numerical packs in a disposable directory, proves legacy writes
   and routes still work, and proves the old host cannot claim the new contract.
5. Do a coordinated release only when current index, ERA5, Atlas and MJO
   source revisions match the reviewed pair, the staged current UI and PHP each
   have an outside-webroot rollback, and the daily publishing contract is
   ready. A single manual pair would expire in 40 hours and is not a durable
   production rollout. Preview current and previous modes before enabling.
   The gallery of image assets is a separate publication and must not reuse
   old duplicates.
