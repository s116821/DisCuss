## Why

A voice WebSocket failure can start both a library reconnect and an application reassignment. A stale poller can disconnect its successor each time the handshake timeout expires.

## What Changes

- Allow the existing client a short, bounded interval to recover in place.
- Retire a superseded client's recovery tasks before starting another connection.

## Capabilities

### Modified Capabilities

- `application-runtime` covers voice ownership during recovery and policy changes.

## Impact

The listener adapter and coordinator change. Gateway startup, monitoring eligibility and speech storage keep their existing behavior.
