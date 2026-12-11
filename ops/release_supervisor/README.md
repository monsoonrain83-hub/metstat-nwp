# MetStat release reconciliation (review-only)
This proposal separates public freshness, source maturity, expected map coverage, image verification, and worker recovery. A complete prior run and a green Actions job are not proof of current published weather. Monthly and seasonal sources are reconciled against their exact confirmed issuance, not forced to release daily.

From the repository root, run:

```sh
PYTHONPATH=.:ops/release_supervisor python -m unittest discover -s ops/release_supervisor -p 'test_*.py' -v
PYTHONPATH=. python ops/release_supervisor/release_supervisor.py --catalog public-catalog.json --observed source-witnesses.json --worker-history verified-actions.json --output supervisor-review.json
```

Inputs:
- Public site catalog: the actual delivered run; validation uses the model’s own latest valid hour and does not join archived items into it.
- Source witnesses: independent exact cycle checks by model; mark the horizon complete only when each required source field has been checked. File-existence headers are insufficient. Public image results are recorded separately and must be for the catalog's exact cycle.
- Worker history: use current authorized Actions states. If unavailable, or if an applicable workflow is already active, do not queue a duplicate. A deployment path absent from the verified registry is a blocker, not an invitation to activate a preview job.

The SQLite stage queue coalesces repeated model/cycle requests and provides one staging lease per producer workflow. A timed-out lease needs fresh evidence before a retry; no second writer starts behind an unverified lease. Only the newest exact cycle received is planned per model. Do not point the SQLite queue at shared hosting or use it as a writer lock for multiple machines without reviewing the deployment environment.

No workflow, cron, OIDC claims, live data, hosting configuration, or publishing step changes in this draft. A later reviewed live integration must connect one authorized producer, reuse production locks, validate the whole release, snapshot the currently working run, atomically promote a matched candidate, and then verify public images and numerical layers. It must report blocked source, interrupted processing, and failed publication separately.
