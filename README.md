# BNG Service Segment — Resync Integration

Integrates the NFMP v3 `triggerResync` API into the BNG Service Segment after PW Port Binding creation to reduce binding mapping time from ~10 minutes to ~2–3 minutes.

## Flow

1. Validate `PW_BINDING_MAPPING_TIMESTAMP` environment variable
2. Create PW Port Binding
3. Call `generic.GenericObject.triggerResync` on the service tunnel instance
4. Wait ~2.5 minutes (configurable) for accelerated mapping

## Environment Variables

| Variable | Description | Default |
|----------|-------------|---------|
| `PW_BINDING_MAPPING_TIMESTAMP` | ISO-8601 UTC timestamp for mapping window validation (required) | — |
| `NFMP_RESYNC_API_URL` | NFMP v3 resync endpoint | `https://server:8443/nfmpv3service/api/v3/request` |
| `BNG_USE_RESYNC` | Enable resync-accelerated mapping (`true`/`false`) | `true` |
| `NFMP_RESYNC_TIMEOUT_SECONDS` | HTTP timeout for resync API | `30` |

## Resync API Payload

```json
{
  "generic.GenericObject.triggerResync": {
    "instanceName": "serviceTunnel:from-SITE_ID-id-17501",
    "resyncSelf": true,
    "resyncChildren": true
  }
}
```

## Usage

```python
import os
from bng import BngServiceSegment

os.environ["PW_BINDING_MAPPING_TIMESTAMP"] = "2026-07-08T16:43:00Z"

segment = BngServiceSegment()
result = segment.execute(site_id="SITE_ID", tunnel_id=17501)
```

## Tests

```bash
python -m unittest discover -s tests -v
```

## Mapping Wait Comparison

| Mode | Wait Time |
|------|-----------|
| Legacy (no resync) | 600 seconds (10 min) |
| With resync | 150 seconds (~2.5 min) |
