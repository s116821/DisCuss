# Verification

Offline tests hold a SQLite write lock and stall the health writer while accepting synthetic voice frames. They verify immediate opt-out, continued processing for other speakers, FIFO privacy changes, failure handling, cancellation, persisted preferences on reopen, external deletion and the final health snapshot. The delayed-quote regression uses the runtime worker through transcription, publication and retry.

The Windows suite passed all 188 tests. Ruff lint and formatting, ty and strict OpenSpec validation passed. Existing tests cover statistics, opt-out, playback, quote history, report receipts and recovery.
