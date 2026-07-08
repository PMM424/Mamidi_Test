# Mamidi_Test

## BNG Service Segment PW binding resync

This repository contains a small Python implementation for the BNG Service
Segment flow that creates a PW Port Binding and then immediately triggers the
NFMP resync API:

```json
{
  "generic.GenericObject.triggerResync": {
    "instanceName": "serviceTunnel:from-SITE_ID-id-17501",
    "resyncSelf": true,
    "resyncChildren": true
  }
}
```

The resync endpoint defaults to:

```text
https://server:8443/nfmpv3service/api/v3/request
```

After resync, PW binding mapping polling uses a 180-second timeout, reducing the
previous 10-minute style wait to approximately 2-3 minutes.

### Timestamp configuration

Set `BNG_SERVICE_MAPPING_TIMESTAMP` before creating a PW Port Binding. The value
must be either:

- an ISO-8601 timestamp with timezone, for example `2026-07-08T16:43:00Z`
- Unix epoch seconds, for example `1783538580`

### Running tests

```bash
PYTHONPATH=src python3 -m unittest discover -s tests
```
