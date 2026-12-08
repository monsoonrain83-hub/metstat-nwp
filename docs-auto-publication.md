# MetStat model publishing: source-ready scheduling
The AIFS publisher is the first production adapter. GitHub checks the source
and live MetStat catalog at minutes 12, 32 and 52 UTC. A new cycle has to be
completed in Open-Meteo, expose every boundary 0/6/12/18/24, and have exact-cycle
official ECMWF precipitation records at 6/12/18/24 before it can start the
existing pinned, authenticated and independently verifying worker. Already
published and older cycles are skipped. A visible but partial same cycle is
not overwritten by this scheduler. An unavailable source or host read fails the gate closed and is visible as an error, not
permission to publish. The worker continues to publish only its approved
nine products; this change does not expand its horizon.

No FTP, host cron, new publisher credential or new upload endpoint is created.
The wrapper and the pinned worker both serialize runs so an active release
is not cancelled. A push runs only the gate and regression tests. Scheduled
publication is best-effort: GitHub may delay cron events; first verified
public availability is the operational measure.

For other models, reuse this contract only after each model has an authorized,
cycle-specific writer, provider-ready signal, and immutable/idempotent retry.
Do not start the entire NWP matrix or use an existing publisher to overwrite
maps as a fallback. Weekly and seasonal workflows keep their present watchdogs.

References:
- https://github.com/open-meteo/open-data#updates-to-real-time-weather-forecasts
- https://github.com/ecmwf/ecmwf-opendata
- https://docs.github.com/en/actions/concepts/workflows-and-actions/concurrency

An authorized AIFS worker reporting success is not treated as proof of publication:
a separate read-only job checks the new or superseding cycle and all nine
approved catalog rows. It does not change the pinned publisher or authorize
overwriting a partially published cycle. It does not independently decode
the nine maps; it checks the publicly listed products.

The independent hourly world source lag audit compares completed Open-Meteo
metadata with the MetStat catalog for ARPEGE, JMA, and AIGFS. It reports
newer source metadata, stale/unready source, and probe errors separately.
It is read-only, does not certify native fields, and never dispatches a publisher.
