import asyncio
import json
import sqlite3
import threading
from datetime import UTC, datetime
from pathlib import Path

import pytest

from discuss.diagnostics import HealthPublisher, write_snapshot
from discuss.speech import SpeechPipeline
from discuss.storage import Store
from test_runtime import Transcriber, config, frame, moment


def test_slow_disk_preserves_privacy_order_and_coalesces_health(tmp_path: Path, monkeypatch) -> None:
    path = tmp_path / "statistics.sqlite3"
    entered, release = threading.Event(), threading.Event()
    writes = []

    def slow_health(root, snapshot):
        writes.append((threading.get_ident(), snapshot["sample"]))
        entered.set()
        assert release.wait(5)
        write_snapshot(root, snapshot)

    monkeypatch.setattr("discuss.diagnostics.write_snapshot", slow_health)

    async def exercise(store):
        writer = HealthPublisher(store)
        pipeline = SpeechPipeline(config(), store, Transcriber())
        sink = pipeline.new_sink()
        disk_thread = await store.run(threading.get_ident)
        assert disk_thread != threading.get_ident()
        writer.offer({"sample": 1})
        try:
            async with asyncio.timeout(2):
                while not entered.is_set():
                    await asyncio.sleep(0.001)
                writer.offer({"sample": 2})
                writer.offer({"sample": 3})
                await sink.write(frame(100, moment()))
                assert pipeline.buffered_bytes
                pipeline.discard("1", "100")
                deny = asyncio.create_task(store.set_restriction("1", "100", True, moment()))
                await asyncio.sleep(0)
                assert not deny.done() and not pipeline.allowed("1", "100")
                await sink.write(frame(100, moment()))
                assert not pipeline.buffered_bytes
                allow = asyncio.create_task(store.set_restriction("1", "100", False, moment()))
                await asyncio.sleep(0)
                assert not allow.done() and not pipeline.allowed("1", "100")
                deny_again = asyncio.create_task(store.set_restriction("1", "100", True, moment()))
                await asyncio.sleep(0)
        finally:
            release.set()
        await asyncio.gather(deny, allow, deny_again)
        assert not pipeline.allowed("1", "100")
        await writer.finish({"sample": 4, "running": False})
        assert writes[0] == (disk_thread, 1) and writes[-1] == (disk_thread, 4)
        assert (disk_thread, 2) not in writes
        assert json.loads((tmp_path / "health.json").read_text()) == {"sample": 4, "running": False}
        await pipeline.close()

    with Store.background(path) as store:
        asyncio.run(exercise(store))
    with Store.background(path) as reopened:
        assert reopened.capture_blocked("1", "100")
        external = Store(path)
        external.delete_member("1", "100")
        external.close()
        asyncio.run(reopened.run(reopened.refresh_privacy))
        assert not reopened.capture_blocked("1", "100")


def test_failed_restriction_stays_closed_until_successful_opt_in(tmp_path: Path, monkeypatch) -> None:
    with Store.background(tmp_path / "statistics.sqlite3") as store:
        original = store.set_opt_out

        def fail(*args):
            raise OSError("test write failure")

        monkeypatch.setattr(store, "set_opt_out", fail)
        with pytest.raises(OSError):
            asyncio.run(store.set_restriction("1", "100", True, datetime.now(UTC)))
        assert store.capture_blocked("1", "100")
        with pytest.raises(OSError):
            asyncio.run(store.set_restriction("1", "100", False, datetime.now(UTC)))
        assert store.capture_blocked("1", "100")
        monkeypatch.setattr(store, "set_opt_out", original)
        asyncio.run(store.set_restriction("1", "100", False, datetime.now(UTC)))
        assert not store.capture_blocked("1", "100")


def test_sqlite_writer_stall_allows_frames_and_only_writes_latest_waiting_health(tmp_path: Path, monkeypatch) -> None:
    path = tmp_path / "statistics.sqlite3"
    writes = []

    def record(root, snapshot):
        writes.append(snapshot["sample"])
        write_snapshot(root, snapshot)

    monkeypatch.setattr("discuss.diagnostics.write_snapshot", record)

    async def exercise(store):
        loop = asyncio.get_running_loop()
        entered = asyncio.Event()
        await store.run(store.db.set_trace_callback, lambda sql: loop.call_soon_threadsafe(entered.set))
        writer = HealthPublisher(store)
        pipeline = SpeechPipeline(config(), store, Transcriber())
        sink = pipeline.new_sink()
        locker = sqlite3.connect(path)
        try:
            locker.execute("BEGIN IMMEDIATE")
            change = asyncio.create_task(store.set_restriction("1", "100", True, moment()))
            await asyncio.wait_for(entered.wait(), 2)
            assert not change.done()
            writer.offer({"sample": 1})
            await asyncio.sleep(0)
            writer.offer({"sample": 2})
            assert not writes
            await sink.write(frame(100, moment()))
            assert not pipeline.buffered_bytes
            await sink.write(frame(200, moment()))
            assert pipeline.buffered_bytes
            change.cancel()
        finally:
            locker.close()
        with pytest.raises(asyncio.CancelledError):
            await change
        await writer.finish({"sample": 3})
        assert writes in ([2, 3], [3])
        assert await store.run(store.opted_out, "1", "100")
        await pipeline.close()

    with Store.background(path) as store:
        asyncio.run(exercise(store))
