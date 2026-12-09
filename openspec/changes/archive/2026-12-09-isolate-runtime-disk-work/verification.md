# Verification

Offline tests hold a SQLite write lock and stall the health writer while accepting synthetic voice frames. They verify immediate opt-out, continued processing for other speakers, FIFO privacy changes, failure handling, cancellation, persisted preferences on reopen, external deletion and the final health snapshot. The delayed-quote regression uses the runtime worker through transcription, publication and retry.

Post-push review added coverage for quotes expiring during a slow validation and for acknowledging an opt-out while its commit is blocked. The final stopped snapshot is attempted even after a prior health-write failure. Ruff lint and formatting, ty and strict OpenSpec validation passed. Existing tests cover statistics, opt-out, playback, quote history, report receipts and recovery.
