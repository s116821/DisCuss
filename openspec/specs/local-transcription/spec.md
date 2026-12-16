# local-transcription Specification

## Purpose
Recognize ephemeral member-attributed speech locally with bounded resource use, reproducible cached models and correct event timing.

## Requirements

### Requirement: Bounded attributed speech chunks
PCM buffers SHALL remain separated by server/channel/member and bounded by bytes, duration and stream count. Silence SHALL segment speech without defining monitoring exposure. Handoff/opt-out/shutdown MUST terminate or discard stale buffers while preserving attribution.

#### Scenario: Overlapping speakers
- **WHEN** two members speak at once
- **THEN** their audio is segmented into independent attributed chunks without speaker mixing

### Requirement: In-process local inference and model lifecycle
Speech inference SHALL run locally within the application process without blocking its asyncio loop. Model setup MUST fetch a pinned revision into an external cache; normal startup MUST load local files only. Missing models, queue overload and cancellation SHALL have bounded predictable behavior.

#### Scenario: Model not prepared
- **WHEN** normal startup cannot find the configured local model
- **THEN** it exits intentionally with setup guidance and makes no implicit model download

### Requirement: Timestamped minimal detection and report fencing
Recognition SHALL preserve per-word timing for minimal tracked detections, discard unrelated speech text/audio and respect current exclusions. Reports MUST wait until captured speech preceding a boundary has been processed or discarded, while idle scheduling remains independent of listener occupancy.

#### Scenario: Inference crosses midnight
- **WHEN** a captured utterance from before midnight finishes inference after the boundary
- **THEN** its detections remain in the correct earlier window before that report snapshot is queued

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
