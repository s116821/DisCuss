"""Exercise parallel recognition offline with individually gated native calls."""

import asyncio
import json
import threading
from contextlib import asynccontextmanager, closing
from datetime import timedelta
from pathlib import Path

import pytest

from discuss.config import ConfigError, validate_config
from discuss.playback import Target
from discuss.speech import SpeechChunk, SpeechPipeline, SpeechWord
from discuss.storage import Store
from test_config_policy import config_data
from test_runtime import moment

NOW = moment() + timedelta(seconds=30)


def chunk(key: str, member: str = "100", offset: int = 0) -> SpeechChunk:
    return SpeechChunk("1", "10", member, key, moment() + timedelta(seconds=offset), bytes(38400))


class GatedTranscriber:
    def __init__(self, *keys: str) -> None:
        self.started = {key: threading.Event() for key in keys}
        self.release = {key: threading.Event() for key in keys}
        self.finished = {key: threading.Event() for key in keys}

    def transcribe(self, item: SpeechChunk) -> list[SpeechWord]:
        key = item.chunk_id
        self.started[key].set()
        assert self.release[key].wait(10)
        self.finished[key].set()
        if key == "fault":
            raise RuntimeError("synthetic failure")
        return [SpeechWord("violet", 0.1)]

    def unblock(self) -> None:
        for gate in self.release.values():
            gate.set()


async def until(condition) -> None:
    async with asyncio.timeout(5):
        while not condition():
            await asyncio.sleep(0.001)


@asynccontextmanager
async def running(root: Path, backend: GatedTranscriber, **settings):
    data = config_data()
    data["transcription"] = settings
    server = data["servers"][0]
    server["privacy"]["context_reporting_acknowledged"] = True
    server["detection_reporting"] = {"enabled": True, "interval_seconds": 60}
    server["playback"] = {"enabled": True, "mode": "first_curse"}
    server["profanity"] = {"use_builtin_list": False, "custom_words": ["violet"]}
    cfg = validate_config(json.dumps(data))
    with closing(Store(root / "state.sqlite3")) as store:
        pipeline = SpeechPipeline(cfg, store, backend)
        pipeline.playback.clock = lambda: NOW
        pipeline.playback.draw = lambda: 0
        targets = [Target("primary", "10", m) for m in ("100", "200")]
        pipeline.playback.tick(cfg.servers[0], moment(), targets)
        pipeline.start()
        try:
            yield pipeline
        finally:
            backend.unblock()
            await pipeline.close()


def test_worker_configuration() -> None:
    data = config_data()
    assert validate_config(json.dumps(data)).transcription.workers == 2
    for count in (1, 8):
        data["transcription"] = {"workers": count}
        assert validate_config(json.dumps(data)).transcription.workers == count
    for invalid in (0, 9, 1.5, True, "2"):
        data["transcription"] = {"workers": invalid}
        with pytest.raises(ConfigError):
            validate_config(json.dumps(data))


def test_late_submission_overlaps_and_faster_result_waits_for_first(tmp_path: Path) -> None:
    async def run():
        backend = GatedTranscriber("first", "fast", "queued")
        async with running(tmp_path, backend, max_queue=1) as pipeline:
            assert pipeline.submit(chunk("first", "100", offset=2))
            await until(backend.started["first"].is_set)
            # A longer utterance started earlier but finished capture second.
            assert pipeline.submit(chunk("fast", "200"))
            await until(backend.started["fast"].is_set)
            assert pipeline.submit(chunk("queued", offset=4))
            assert not pipeline.submit(chunk("excess")) and pipeline.dropped == 1
            backend.release["fast"].set()
            await until(backend.finished["fast"].is_set)
            assert pipeline.in_flight == 2
            assert pipeline.watermark(NOW) == moment()
            assert not backend.started["queued"].is_set() and not pipeline.ready
            assert not pipeline.processed and not pipeline.detection_feed.pending
            backend.unblock()
            await until(lambda: pipeline.watermark(NOW) == NOW)
            assert pipeline.processed == 3 and pipeline.ready
            rows = pipeline.store.db.execute("SELECT chunk FROM events ORDER BY rowid")
            assert [row[0] for row in rows] == ["first", "fast", "queued"]
            assert [item.chunk for item in pipeline.detection_feed.pending] == ["first", "fast", "queued"]
            assert pipeline.playback.cycles["1"].target == Target("primary", "10", "100")

    asyncio.run(run())


@pytest.mark.parametrize("workers", [1, 3])
def test_worker_limit_and_recovery_from_failed_head(tmp_path: Path, workers: int) -> None:
    async def run():
        keys = ["fault", *(str(i) for i in range(workers))]
        backend = GatedTranscriber(*keys)
        async with running(tmp_path, backend, workers=workers) as pipeline:
            for key in keys:
                assert pipeline.submit(chunk(key))
            await until(lambda: all(backend.started[key].is_set() for key in keys[:-1]))
            assert pipeline.in_flight == workers
            assert [item.chunk_id for item in pipeline.queue] == [keys[-1]]
            backend.release["fault"].set()
            await until(backend.started[keys[-1]].is_set)
            assert pipeline.failures == 1 and not pipeline.ready
            backend.unblock()
            await until(lambda: pipeline.watermark(NOW) == NOW)
            assert pipeline.processed == workers and pipeline.ready
            assert [item.chunk for item in pipeline.detection_feed.pending] == keys[1:]

    asyncio.run(run())


def test_opt_in_does_not_revive_any_outstanding_chunks(tmp_path: Path) -> None:
    async def run():
        backend = GatedTranscriber("a", "b", "queued", "other")
        async with running(tmp_path, backend) as pipeline:
            for key in ("a", "b", "queued"):
                assert pipeline.submit(chunk(key))
            assert pipeline.submit(chunk("other", "200"))
            await until(lambda: backend.started["a"].is_set() and backend.started["b"].is_set())
            backend.release["b"].set()
            await until(backend.finished["b"].is_set)
            pipeline.store.set_opt_out("1", "100", True, NOW)
            pipeline.discard("1", "100")
            pipeline.store.set_opt_out("1", "100", False, NOW)
            backend.unblock()
            await until(lambda: pipeline.watermark(NOW) == NOW)
            assert not backend.started["queued"].is_set()
            assert pipeline.store.counts("1", moment(), NOW) == {"200": {"violet": 1}}
            assert [item.chunk for item in pipeline.detection_feed.pending] == ["other"]
            assert pipeline.playback.cycles["1"].target == Target("primary", "10", "200")

    asyncio.run(run())


@pytest.mark.parametrize("cancel", [False, True])
def test_shutdown_joins_every_call_and_cancellation_discards_results(tmp_path: Path, cancel: bool) -> None:
    async def run():
        backend = GatedTranscriber("a", "b", "queued")
        async with running(tmp_path, backend) as pipeline:
            for key in backend.started:
                assert pipeline.submit(chunk(key))
            await until(lambda: backend.started["a"].is_set() and backend.started["b"].is_set())
            if cancel:
                pipeline._task.cancel()
            closing_task = asyncio.create_task(pipeline.close())
            await until(lambda: not pipeline.queue)
            assert not pipeline.submit(chunk("late"))
            backend.release["a"].set()
            await until(backend.finished["a"].is_set)
            assert not closing_task.done()
            backend.release["b"].set()
            await asyncio.wait_for(closing_task, 5)
            assert backend.finished["b"].is_set() and not backend.started["queued"].is_set()
            assert pipeline.in_flight == 0
            assert pipeline.store.counts("1", moment(), NOW) == ({} if cancel else {"100": {"violet": 2}})
            assert not pipeline.detection_feed.pending and not pipeline.playback.cycles

    asyncio.run(run())
