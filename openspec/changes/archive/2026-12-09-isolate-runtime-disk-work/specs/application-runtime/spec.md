## ADDED Requirements

### Requirement: Isolated runtime storage

The service SHALL perform SQLite operations and health-file writes on one ordered background worker. Incoming voice frames SHALL consult in-memory privacy state. Restrictive commands SHALL immediately prevent further capture and an enabling command SHALL await successful persistence. Health updates MAY replace superseded pending snapshots and shutdown SHALL drain the final stopped snapshot.

#### Scenario: Storage is stalled

- **WHEN** a transaction or health write stalls
- **THEN** the Discord event loop can continue processing callbacks and applicable opt-outs while durable operations retain their order

#### Scenario: Shut down with pending health work

- **WHEN** a clean shutdown follows an outstanding health update
- **THEN** the last published health snapshot indicates that the service has stopped
