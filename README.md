# Mamidi_Test

## BNG Service Segment - PW Port Binding Resync Integration

This adds NFM-P `triggerResync` integration to the BNG Service Segment PW
(pseudowire) port binding workflow, and reduces the post-creation mapping
wait from the historical ~10 minutes down to ~2-3 minutes.

### What it does

After a PW port binding is created, `BngServiceSegment.create_pw_port_binding(...)`:

1. Builds the resync `instanceName` as `serviceTunnel:from-<SITE_ID>-id-<binding_id>`.
2. Calls the NFM-P v3 resync API:

   ```
   POST https://server:8443/nfmpv3service/api/v3/request
   {
       "generic.GenericObject.triggerResync": {
           "instanceName": "serviceTunnel:from-SITE_ID-id-17501",
           "resyncSelf": true,
           "resyncChildren": true
       }
   }
   ```

3. Waits for the binding to be mapped, bounded by a configurable window that
   is validated to stay within 2-3 minutes (120-180s), instead of the
   previous fixed 10-minute (600s) wait.

### Configuration (environment variables)

| Variable | Default | Purpose |
| --- | --- | --- |
| `BNG_RESYNC_API_URL` | `https://server:8443/nfmpv3service/api/v3/request` | Resync API endpoint |
| `BNG_RESYNC_TIMEOUT_SECONDS` | `30` | HTTP timeout for the resync call |
| `BNG_RESYNC_VERIFY_SSL` | `true` | Whether to verify TLS certs on the resync call |
| `BNG_PW_BINDING_MAPPING_WAIT_SECONDS` | `150` | Max time to wait for binding mapping; must be 120-180 (2-3 min) |
| `BNG_PW_BINDING_POLL_INTERVAL_SECONDS` | `10` | Poll interval while waiting for mapping |
| `BNG_PW_BINDING_TIMESTAMP` | _(unset)_ | Optional ISO-8601 override for a binding's `created_at`; validated for format and clock skew before use, falling back to the current time if invalid |

### Running the tests

```bash
pip install -r requirements.txt
python -m pytest -q
# or, dependency-free:
python -m unittest discover -s tests -v
```

Test coverage includes 2 positive and 2 negative cases each for: timestamp
validation, the resync API client, the service segment binding/mapping
workflow, and configuration (including the 2-3 minute wait band).

