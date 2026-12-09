## Why

A delayed detection quote can lose its speaker label after the speaker leaves voice. The receiving listener already knows the server display name while accepting audio.

## What Changes

Carry that name with the bounded in-memory speech and quote data until publication or cleanup.

## Capabilities

### Modified Capabilities

- `contextual-detection-reporting` retains the speaker observed at capture.

## Impact

Discord adapter, segmentation, detection digests and offline regression coverage. No schema migration or additional API calls.
