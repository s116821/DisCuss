# Verification

Offline Windows checks passed on the speech change before stack integration. Ruff lint and formatting, ty, strict OpenSpec validation and 197 pytest cases passed. The suite covers limits, arrivals during inference, out-of-order completion, attribution, first-curse selection, earlier report boundaries, queue overload, privacy, invalid configuration, restart requirements, failed jobs, cancellation and shutdown. A backend stub verifies that the configured worker count reaches Whisper. Snapshot tests verify the configured limit and in-flight count.

## Synthetic CPU comparison

Two fresh Python processes used the pinned faster-whisper-small model on CPU with int8 and two CPU threads per worker. Each ran the speech pipeline and temporary SQLite store with the generated 5.189-second repeated-zira fixture attributed separately to each speaker. Each process warmed up with two chunks and timed three batches of four simultaneous submissions through processing. Both settings processed 14 chunks with zero drops or failures.

| Workers | Batch times in seconds | Median seconds | Peak working set |
| --- | --- | --- | --- |
| 1 | 10.272, 10.829, 12.251 | 10.829 | 708 MiB |
| 2 | 8.405, 7.623, 7.266 | 7.623 | 708 MiB |

Peak process working set includes model load and rounds to the nearest MiB. This short synthetic comparison cannot predict sustained throughput, speech accuracy, live Discord behavior, GPU performance or memory savings under other loads.
