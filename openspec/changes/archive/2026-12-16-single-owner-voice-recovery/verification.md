# Verification

Six offline cases use the pinned SDK and receiver with simulated transport, gateway and decoder operations. A synthetic 1006 and a separate pending connector both lost the replacement session with the previous client. A paused server update could also start new connection work after release. The fixed client completed retirement before each replacement, which remained registered and capture-ready through timeout and duplicate leave callbacks.

An interrupted initial join releases the sink and retries after the usual ten seconds. Cancelling the application releases the sink and propagates cancellation. Clearing the gateway voice cache before reassignment leaves only one receiver active and produces no leave request from the retired client.

The coordinator tests cover a transient recovery, unhealthy monitoring checkpoints, a fresh five-second deadline, a stuck session, retry logging, removal of the target and sink disposal. These tests do not identify the original network fault or simulate a live Discord server.
