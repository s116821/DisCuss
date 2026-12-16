## ADDED Requirements

### Requirement: Exclusive voice recovery
Each listener SHALL give an interrupted connection to the selected channel a bounded opportunity to recover without competing joins. Monitoring MUST remain subject to capture readiness. Replacement MUST retire pending voice recovery tasks before joining and a retired client MUST NOT evict its successor. Changing or clearing the selected channel MUST bypass the recovery wait.

#### Scenario: Brief loss on the selected channel
- **WHEN** a listener reconnects to the selected channel within five seconds of observing the interruption
- **THEN** the coordinator keeps its receiver and performs no forced leave or second join

#### Scenario: A handshake stalls
- **WHEN** the selected connection remains interrupted for five seconds
- **THEN** the coordinator can replace it after retiring old recovery tasks and the old timeout cannot disconnect the replacement

#### Scenario: Listening policy changes during recovery
- **WHEN** the selected target changes or becomes ineligible during recovery
- **THEN** reconciliation releases the previous assignment immediately without waiting out the grace period
