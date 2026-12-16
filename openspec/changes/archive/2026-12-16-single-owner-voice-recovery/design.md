## Context

The pinned voice client can still own a WebSocket poller or asynchronous connector after a forced disconnect. Session cleanup removes a server-scoped cache entry. A late leave can also terminate the current voice session.

## Goals / Non-Goals

Keep voice recovery local to a listener and server. Keep normal gateway retries and policy timing intact. Diagnosing the initial transport failure is outside this change.

## Decisions

- Use a five-second monotonic grace period on the same target. Normal handshakes can complete without a second join. A stuck session still reaches the existing forced replacement path. Reconciliation continues to checkpoint unhealthy exposure during the grace period.
- In the Discord adapter, retire pending connection tasks before a forced release. Handle SDK-initiated cleanup and protect the identity of the cached client. Keep the SDK's reconnect support for transient losses and startup handshakes.
- A target change or loss of eligibility takes priority over waiting for recovery.

## Risks / Trade-offs

The pinned SDK does not provide a public way to join its connection tasks. Keep the dependency on task fields in the adapter and exercise actual SDK behavior in offline tests. A persistent outage can add five seconds to the first application retry. Roll back via the prior release if needed.
