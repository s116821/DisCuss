## Context

SpeechPipeline accepts attributed PCM on the event loop. A local model runs outside that loop. The previous consumer awaited both inference and publication for one chunk at a time. Concurrent inference must preserve the effects of the existing submission order, especially first-curse selection.

## Goals / Non-Goals

Increase recognition concurrency while bounding queue and result retention. Keep existing capture eligibility, overload policy and ordered SQLite operations. Hardware tuning, an unbounded executor backlog, cross-process inference and queue size changes are out of scope.

## Decisions

- Configure the thread pool and shared faster-whisper model with the same worker count. Use the existing restart boundary for transcription configuration.
- Dispatch waiting chunks in FIFO order into at most that many outstanding jobs. A completed result retains its slot until the oldest job can commit. Keep dispatch responsive when another speaker submits a chunk while earlier inference is running. Process all publication steps on the event loop in submission order and await the existing storage worker.
- Track the original chunk and discard state per job. Keep all outstanding capture timestamps in the report watermark and suppress stale results after exclusions or reloads. A failed job retires in sequence. Wait for native calls to return on cancellation and shutdown.

## Risks / Trade-offs

Slow earlier chunks can delay publication and eventually halt dispatch. Counting completed jobs against the worker limit bounds this cost. More concurrent inference can increase CPU pressure and memory use. Operators can return to one worker by configuration and restart.
