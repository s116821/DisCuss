"""Atomic metadata-only local health snapshots, never credentials or speech."""

from __future__ import annotations

import asyncio
import json
import os
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from threading import Lock

from .coordinator import Coordinator
from .storage import Store


def health_snapshot(coordinator: Coordinator, *, running: bool = True) -> dict:
    pipeline = coordinator.pipeline
    return {
        "updated_at": datetime.now(UTC).isoformat(),
        "running": running,
        "speech_ready": pipeline.ready and running,
        "queue_depth": len(pipeline.queue),
        "speech_workers": pipeline.config.transcription.workers,
        "in_flight_chunks": pipeline.in_flight,
        "oldest_capture_age_seconds": round(pipeline.oldest_capture_age_seconds, 2),
        "last_inference_seconds": round(pipeline.last_inference_seconds, 2),
        "playback_started": pipeline.playback.played,
        "playback_skipped": pipeline.playback.skipped,
        "playback_failures": pipeline.playback.failures,
        "buffered_bytes": pipeline.buffered_bytes,
        "processed_chunks": pipeline.processed,
        "dropped_chunks": pipeline.dropped,
        "speech_failures": pipeline.failures,
        "detection_pending_instances": len(pipeline.detection_feed.pending),
        "detection_pending_bytes": pipeline.detection_feed.pending_bytes,
        "detection_dropped": pipeline.detection_feed.dropped,
        "detection_expired": pipeline.detection_feed.expired,
        "detection_delivery_failures": pipeline.detection_feed.failures,
        "servers": [
            {
                "server_id": server.server_id,
                "mode": server.mode,
                "playback_enabled": server.playback.enabled,
                "disabled": coordinator.store.capture_blocked(server.server_id),
                "listeners": [
                    {
                        "identity": name,
                        "channel_id": worker.current_channel(server.server_id),
                        "connected": worker.connected(server.server_id) and running,
                        "capture_ready": worker.capture_ready(server.server_id) and running,
                    }
                    for name, worker in coordinator.listeners.items()
                ],
            }
            for server in coordinator.config.servers
        ],
    }


def write_snapshot(root: Path, snapshot: dict) -> None:
    descriptor, temporary = tempfile.mkstemp(prefix=".health-", dir=root)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            json.dump(snapshot, stream, indent=2)
        os.replace(temporary, root / "health.json")
    finally:
        Path(temporary).unlink(missing_ok=True)


class HealthPublisher:
    def __init__(self, store: Store) -> None:
        self.store = store
        self._lock = Lock()
        self.pending: dict | None = None
        self.task: asyncio.Task[None] | None = None

    def offer(self, snapshot: dict) -> None:
        with self._lock:
            self.pending = snapshot
        if self.task is None or self.task.done():
            if self.task is not None:
                self.task.result()
            self.task = asyncio.create_task(self._flush())

    async def _flush(self) -> None:
        while True:
            await self.store.run(self._write_latest)
            with self._lock:
                if self.pending is None:
                    return

    def _write_latest(self) -> None:
        with self._lock:
            snapshot, self.pending = self.pending, None
        assert snapshot is not None
        write_snapshot(self.store.path.parent, snapshot)

    async def finish(self, snapshot: dict) -> None:
        try:
            if self.task is not None:
                await self.task
        finally:
            await self.store.run(write_snapshot, self.store.path.parent, snapshot)
