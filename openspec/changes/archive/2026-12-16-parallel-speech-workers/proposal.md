## Why

A single slow recognition blocks transcription for every speaker. With several speakers the waiting queue can fill and reject newer chunks. Operators need to trade compute and memory use against throughput without changing capture policy or widening the queue.

## What Changes

- Allow two simultaneous local recognition calls by default, configurable from one through eight.
- Keep waiting and in-flight work bounded, including results waiting for an earlier chunk.
- Preserve submission order for detections, quote delivery and replay selection. Cover all pending work in privacy, reporting and shutdown handling.

## Capabilities

### Modified Capabilities

- `local-transcription` gains bounded parallel recognition with ordered processing and operator control.

## Impact

Transcription settings, local Whisper setup, speech pipeline, synthetic evaluation metrics and operator documentation change. No extra service, recording storage, model download or database migration is required.
