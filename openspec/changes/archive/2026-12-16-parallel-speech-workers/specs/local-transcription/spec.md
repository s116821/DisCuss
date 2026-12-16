## ADDED Requirements

### Requirement: Configurable parallel recognition with ordered results
The shared speech pipeline SHALL allow one through eight concurrent local recognition calls using `transcription.workers`, defaulting to two when omitted. The model and dispatch limits MUST agree. The waiting queue SHALL keep its independent capacity and overload policy. In-flight chunks, including results waiting for publication, MUST remain bounded by the worker count. Detection storage, replay selection and quote submission SHALL follow admission order.

#### Scenario: Concurrent recognition finishes out of order
- **WHEN** two chunks start under default settings and the second finishes first
- **THEN** neither a third job nor publication of the second result bypasses the still pending first job, and both results are retired in order

#### Scenario: Operator tuning
- **WHEN** the operator configures one worker and restarts
- **THEN** recognition is serial, and configuration rejects worker counts outside the inclusive one to eight range

### Requirement: Safe concurrent job lifecycle
All pending chunks SHALL participate in the report watermark and privacy controls. Failure of one job MUST allow subsequent jobs to progress. Shutdown and cancellation SHALL wait for active native calls.

#### Scenario: Discard during recognition
- **WHEN** speech from a member is discarded while multiple chunks are outstanding and that member opts back in
- **THEN** none of those discarded results produce new detections, replay candidates or quotes

#### Scenario: Failure or cancellation
- **WHEN** a recognition call fails or the pipeline is cancelled with outstanding calls
- **THEN** a failed call frees its slot in turn and cancellation waits for all outstanding calls without publishing cancelled results
