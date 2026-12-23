# RRQPE isolated validation
This draft adds only an offline QA workflow. It does not replace or trigger the
metstat-rrqpe publisher, change its schedule, read repository secrets, contact
NOAA or wtafkik.ir, or write to the host. GitHub installs public binary Python
dependencies before testing. The test processes have an audit hook that rejects
network socket events.

Python 3.12:
    python -m pip install --only-binary=:all: -r requirements-offline.txt
    python safe_unit_tests.py
    python validate_offline.py

The last command constructs correctly shaped synthetic NetCDF4 observations,
checks two overlapping staging windows, checks the cache reuse and byte-for-byte
continuity, and requires the production publication fields to remain null.
This only verifies processing and safety controls, not actual freshness.
