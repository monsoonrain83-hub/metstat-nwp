# World catalogue release contract (verification only)

The live World catalogue is schema 1, region world, EPSG:4326 and 2880×1440 WebP.
This offline verifier checks candidate cycle isolation, preservation of the active prior cycle,
lead coverage, and an independently downloaded, decoded public receipt.
It does not fetch or upload, invoke another workflow, start cron, write a live catalogue,
make any change to the current publisher, or authorize moving artifacts.
Run `cd world_release_guard && python -m unittest -v` from the repository root.
Only GFS and ECMWF are supported, matching the currently verified live World catalogue.
The next step is a separately reviewed connection to the versioned World writer,
including a scoped writer lock, baseline compare-and-swap, host quota, and rollback.
