# Running DisCuss

## Boot-time connection recovery

The Windows task starts at boot under LOCAL SERVICE; Linux uses systemd. A host reporting network availability can still have unavailable DNS or Discord access. DNS, socket/network reachability, timeouts and ordinary transport disconnects retry in the same process until connectivity returns, with delays of 1, 2, 4, 8, 16 and then at most 30 seconds. Only connectivity failures bypass the five-attempt limit. SDK sessions close and reopen between outer attempts, each with a fresh verified TLS context loading current system trust; normal established-gateway reconnect remains SDK-managed. Certificate and hostname verification stay enabled.

Certificate/TLS verification, HTTP server/rate-limit, payload, gateway discovery/protocol and other non-connectivity startup failures still exhaust a five-failure budget and stop with a runtime error. Connectivity failures neither consume nor reset that budget; reaching gateway readiness resets it. Invalid credentials, privileged-intent authorization errors, permanent HTTP request failures and non-reconnectable gateway setup codes stop the affected identity intentionally without retrying. Fix those settings and restart; other healthy identities continue. Unexpected code faults still surface for bounded OS crash supervision. Stop requests cancel a pending connection/backoff. A running task alone is not evidence of Discord readiness: check gateway/voice readiness and fresh health snapshots.

The application owns one Python process, a shared SQLite store and one local Whisper model with [configurable speech workers](configuration.md#speech-workers). Each separately authorized bot identity owns its own gateway/voice connections. One identity can join one channel per server, with independent assignments across servers. Fixed mode needs distinct bot applications for simultaneous channels within the same server. Do not use user tokens.

Development requires `uv sync --locked --all-groups --extra runtime`. Linux additionally needs the distribution's `libopus0` package. The runtime pins `discord-voice-reception==1.0.0` from PyPI with hashed locked distributions. Its receiver source is identical to the previously used immutable development commit. discord.py 2.7.1 handles gateway/DAVE sessions; the receiver handles attributed bounded audio delivery. See qualification-status.md for live MLS/DAVE acceptance evidence.

## Voice connection recovery

If the selected voice channel stays the same, the coordinator gives the current session five seconds to reconnect. It keeps checking capture readiness during that interval. After the deadline it retires outstanding connection attempts before replacing the client. A change in listening policy or loss of eligibility bypasses the wait. Voice recovery works independently of gateway startup retries.

## Protected setup

Copy config.example.json outside the checkout, restrict it to the operator/service account, replace placeholder bot tokens, add decimal server/channel IDs and explicitly acknowledge the visible processing notice. On Linux use mode 0600. Windows requires private NTFS ACLs (no broad Users, Authenticated Users or Everyone read access). State paths are relative to the config's directory unless absolute. Keep state/model cache outside versioned code.

Follow [Discord application setup](discord-setup.md) to configure **Installation → Default Install Settings → Guild Install** with `bot` and `applications.commands`, including **Speak** for playback. Verify the installed bot's server role and category/channel overrides: View Channel/Connect for reception, Speak for replay, View Channel/Send Messages for each text destination, and Read Message History for quote lookup. Administrator and privileged Message Content/Server Members intents are unnecessary. Configure primary_bot explicitly: only that identity registers server-scoped `/discuss` commands, publishes the notice and delivers reports. An unavailable primary notice channel prevents listening.

```sh
uv run --extra runtime discuss --config /protected/config.json doctor
uv run --extra runtime discuss --config /protected/config.json model-setup
uv run --extra runtime discuss --config /protected/config.json doctor --runtime
uv run --extra runtime discuss --config /protected/config.json run
uv run --extra runtime discuss status --state-dir /protected/state
```

`model-setup --state-dir PATH` also works before credentials are supplied. It explicitly downloads a pinned Systran/faster-whisper-small revision, checks required files and records SHA-256 hashes. Normal startup never downloads models or sends speech to a cloud service. CPU int8 with two workers and two CPU threads per worker is the default. Operators manage CUDA setup. Model cache is not bundled in application archives.

Setup failures stop with an intentional success exit for service supervision; `doctor` gives exit 2. This prevents missing credentials/model/permissions from creating restart loops. Transient runtime failures use exit 1. Runtime status includes snapshot age: a snapshot older than 30 seconds is stale, even if it last said running. Logs contain generic setup/health failures, never tokens, PCM or transcripts. Optional `--log-file PATH` must appear before the subcommand and have private ACLs. The service rotates its file log automatically at 5 MiB with three backups. See [logging](logging.md) for native logs and retention.

## Listening and speech

Head Hunt draws once every configured interval (default 600 seconds). It sums eligible human affinities by channel and uses weighted roulette; ordered preferred members interpolate from maximum to minimum affinity, all others use the default. Bots, opted-out/excluded members and inaccessible/full/empty channels are ineligible. Zero eligible weight idles. Membership updates checkpoint exposure but do not trigger a new draw. A repeat winner keeps its connection. Fixed mode uses the same coordinator, health, speech and report path.

Policy changes reload in the same process, including detection/leaderboard destinations and playback intervals. Reload releases/reconciles voice assignments, republishes the processing notice and clears pending excerpts and captured replay clips. Preserve private ACLs and validate a candidate before replacement; see [editing a running installation](configuration.md#editing-a-running-installation). Changing enabled identities, tokens, any transcription setting (including worker count) or the state directory requires a restart. Invalid edits stop safely and leave a generic diagnostic. Admin disable is durable across restart and cannot override config/privacy restrictions. Gateway/voice failures retry independently; one server or identity does not hold another's voice handshake. Report timers continue while a voice handshake awaits completion.

PCM and transcripts exist only in memory. Each member/channel has an amplitude VAD buffer with silence/max-duration limits. RTP gaps insert bounded silence to preserve word offsets, handoffs split buffers, concealed packets cannot begin speech, and inference/admission buffers have caps. Noise, names, accents and hallucinations can produce false counts. Exposure closes when receive/inference admission is unhealthy. Silence while healthy counts.

By default, two workers transcribe chunks concurrently. For a gaming or everyday PC, [use one worker](configuration.md#speech-workers) to reduce CPU contention. Results retain a worker slot until the service processes them in queue order, so later results cannot overtake earlier replay or quote candidates. Word offsets select calendar windows. Reports wait for all pending earlier speech, including completed results awaiting their turn. Shutdown drops waiting chunks, waits for active native calls and releases identities and state. Recognition runs entirely in process.

## Commands and privacy

`/discuss standings` selects day/week/month/year (week default) and shows total/rate summaries. `/discuss words` requires selecting a member by name and is the only per-word breakdown. [`/discuss quotes`](quote-history.md) searches that member's published detection reports using dates or time-only bounds such as `14:30-05:00`. Replies are ephemeral, paginated, and disable mentions. Member/channel/server/bot names identify Discord output; missing entities use neutral labels. `opt_out` stops only your future collection and discards pending speech/excerpt buffers and uncaptured playback selections; an already captured replay clip remains scheduled. `opt_in` clears your preference subject to server policy. There is no `delete_self` command: opt-out/in preserves collected results and posted reports, subject to normal retention and operator maintenance. An administrator can use `monitoring` and `status`; unauthorized requests cannot alter monitoring. Previously published messages and external backups need operator cleanup. See [privacy](privacy.md) and [statistics](statistics.md) for retention, reporting ambiguity and deletion limits.

## Evidence and limits

The October 2026 measurements predate parallel transcription. The neutral synthetic Windows CPU fixture in benchmarks/windows-synthetic-2026-10-13.json contains no user audio/transcript. With two CPU threads it transcribed 6.03 seconds in 2.80–3.29 seconds, about 650 MiB peak RSS, one process and no child inference processes. A real local backend run through segmentation/storage produced two custom phrase detections across three chunks with zero drops/failures. This is one reproducible offline fixture, not an accent/capacity or Discord acceptance claim. Generate your own benchmark with `uv run --extra runtime python scripts/benchmark_speech.py --help`; never record other members to build fixtures.

Official references: [discord.py voice API](https://discordpy.readthedocs.io/en/stable/api.html#voice), [faster-whisper](https://github.com/SYSTRAN/faster-whisper), [pinned model](https://huggingface.co/Systran/faster-whisper-small/tree/536b0662742c02347bc0e980a01041f333bce120), [Discord Developer Policy](https://support-dev.discord.com/hc/en-us/articles/8563934450327-Discord-Developer-Policy). Operators are responsible for permission/notice compliance and authorized server deployment.

## Diagnosing delayed reports

`/discuss status` and the metadata-only `state/health.json` show speech queue depth, oldest capture age and last inference duration, plus replay counts/failures. The snapshot also shows `speech_workers` (configured capacity) and `in_flight_chunks` (running or awaiting publication). Slow CPU inference, a busy queue and the configured detection reporting interval can delay reports. The ordinary immediate feed does not add a minute-long timer. A high oldest-capture age alongside long inference time indicates recognition backlog. If `dropped_chunks` rises, some audio was skipped before recognition. `detection_dropped` counts losses in the separate quote feed after recognition. Diagnostics omit audio and transcripts.
