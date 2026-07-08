# Mamidi_Test

## BNG Service Segment — PW Port Binding & Resync Integration

This repository contains the **BNG Service Segment** module that:

1. Creates a PseudoWire (PW) Port Binding on the NFM-P v3 platform.
2. **Immediately triggers a resync** via the NFM-P v3 API after the binding is
   created, reducing the PW binding mapping propagation time from **~10 minutes**
   to approximately **2–3 minutes**.

---

## Project layout

```
bng_service/
    __init__.py          # Public package exports
    bng_service.py       # Core service: PW Port Binding + resync

tests/
    test_bng_service.py  # 10 tests (4 positive, 6 negative)

requirements.txt
```

---

## Environment variables

| Variable | Required | Description |
|---|---|---|
| `BNG_SERVER_URL` | No | Base URL of the NFM-P v3 server. Default: `https://server:8443` |
| `BNG_VERIFY_TLS` | No | Set to `false` to skip TLS cert verification (dev only). Default: `true` |
| `PW_BINDING_TIMESTAMP` | **Yes** (at runtime) | ISO-8601 UTC timestamp recording when the PW Port Binding was created. Validated before every resync. Must be within the last 10 minutes. |

---

## Resync API

After PW Port Binding creation the service calls:

```
POST https://<BNG_SERVER_URL>/nfmpv3service/api/v3/request
Content-Type: application/json

{
    "generic.GenericObject.triggerResync": {
        "instanceName": "serviceTunnel:from-<SITE_ID>-id-17501",
        "resyncSelf": true,
        "resyncChildren": true
    }
}
```

---

## Quick start

```bash
pip install -r requirements.txt

# Run all tests
pytest tests/ -v
```

### Example usage

```python
import os
from bng_service import create_pw_port_binding

os.environ["BNG_SERVER_URL"] = "https://server:8443"
os.environ["PW_BINDING_TIMESTAMP"] = "2026-07-08T14:30:00Z"

result = create_pw_port_binding(
    site_id="SITE_A",
    port_details={"portId": "eth0", "vlan": 100},
)
print(result["binding"])   # binding creation response
print(result["resync"])    # resync API response
```

---

## Test coverage

| # | Test | Type | Area |
|---|---|---|---|
| 1 | `test_trigger_resync_success` | **Positive** | Correct payload, 200 OK |
| 2 | `test_create_pw_port_binding_success` | **Positive** | Full flow: binding + resync |
| 3 | `test_validate_timestamp_valid_recent` | **Positive** | Recent UTC timestamp accepted |
| 4 | `test_validate_timestamp_valid_with_timezone_offset` | **Positive** | Non-UTC (+05:30) normalised and accepted |
| 5 | `test_trigger_resync_http_error` | **Negative** | HTTP 500 → `ResyncError` |
| 6 | `test_create_pw_port_binding_binding_failure` | **Negative** | HTTP 4xx on binding → `PWPortBindingError`; resync not called |
| 7 | `test_validate_timestamp_missing` | **Negative** | Missing env var → `InvalidBindingTimestampError` |
| 8 | `test_validate_timestamp_stale` | **Negative** | 15-min-old timestamp → `InvalidBindingTimestampError` |
| 9 | `test_validate_timestamp_malformed` | **Negative** | Non-parseable string → `InvalidBindingTimestampError` |
| 10 | `test_validate_timestamp_future` | **Negative** | Future timestamp → `InvalidBindingTimestampError` |
