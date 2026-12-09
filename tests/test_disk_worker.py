import asyncio
import json
import sqlite3
import threading
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from discuss.diagnostics import HealthPublisher, write_snapshot
from discuss.discord_adapter import DiscordListener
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
                cfg = pipeline.config
                listener = DiscordListener(cfg.bots[0], cfg, store, pipeline)
                acknowledged = asyncio.Event()
                interaction = SimpleNamespace(
                    guild_id=1,
                    user=SimpleNamespace(id=100),
                    response=SimpleNamespace(
                        is_done=acknowledged.is_set, defer=AsyncMock(side_effect=lambda **kw: acknowledged.set())
                    ),
                    followup=SimpleNamespace(send=AsyncMock()),
                )
                deny = asyncio.create_task(listener.commands.get_command("opt_out").callback(interaction))
                await acknowledged.wait()
                assert not deny.done() and not pipeline.allowed("1", "100")
                interaction.followup.send.assert_not_awaited()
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
        interaction.followup.send.assert_awaited_once()
        await listener.close()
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


def test_final_health_after_temporary_write_failure(tmp_path: Path, monkeypatch) -> None:
    def fail_while_running(root, snapshot):
        if snapshot["running"]:
            raise OSError("test write failure")
        write_snapshot(root, snapshot)

    monkeypatch.setattr("discuss.diagnostics.write_snapshot", fail_while_running)

    async def exercise(store):
        writer = HealthPublisher(store)
        writer.offer({"running": True})
        with pytest.raises(OSError):
            await writer.finish({"running": False})

    with Store.background(tmp_path / "statistics.sqlite3") as store:
        asyncio.run(exercise(store))
    assert not json.loads((tmp_path / "health.json").read_text())["running"]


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
