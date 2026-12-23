# Protected daily seasonal pair

The paired job reads the same source bytes once for the scientific renderer,
then confirms six exact file digests after rendering and before activation:
site shell, selected executable, climate Atlas, real forecast index, ERA5, and
MJO. Both parameters are built in the same isolated browser context. Timestamp
equality alone is not enough: a replacement file with the same issue timestamp
still invalidates the transaction. Both outputs must pass the independent
numerical and content-addressing contract before publication.

The review branch does not run this workflow on push. If reviewed and merged,
the schedule by default only previews; it cannot access the production key or
write production data. After the exact host and renderer release clear review,
a maintainer can authorize production with a protected environment, the pinned
approved SHA, and explicit SFC_PAIR_AUTOPUBLISH / SFC_PAIR_PUBLISH_APPROVED
settings (both enabled). Use the existing account's configured authorization
scope without placing a raw key in a repo, log, file upload, or URL. Do not
activate the new production secrets until the TLS and first-party endpoint
reachability on the actual runner have been checked. Retain the old public
pair and pending generator until the new daily run is verified.

To reproduce the isolated acceptance snapshot, run the tests with the
production-inputs, science, ship, reader, and daily sibling directories.
The PHP end-to-end test has no production credentials or host traffic; it uses
a disposable copy of the current publisher and the exact current production
filename layout. Verify the actual browser runner and gallery separately;
neither follows from a successful PHP/numerical integration test.
