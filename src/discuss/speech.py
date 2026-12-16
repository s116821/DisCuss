"""Ephemeral per-member segmentation and bounded in-process recognition."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
import uuid
from collections import deque
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from fractions import Fraction
from pathlib import Path
from typing import Protocol

import av
import numpy as np

from .config import Config, Transcription
from .detection_reporting import DetectionFeed
from .lexicon import Lexicon, tokens
from .models import verify_model
from .playback import PlaybackController
from .storage import Store


@dataclass(frozen=True, slots=True)
class SpeechWord:
    text: str = field(repr=False)
    start_seconds: float
    confidence: float | None = None
    end_seconds: float | None = None


@dataclass(frozen=True, slots=True)
class SpeechChunk:
    server_id: str
    channel_id: str
    member_id: str
    chunk_id: str
    started_at: datetime
    pcm: bytes = field(repr=False)
    speaker_name: str = field(default="", repr=False)


class Frame(Protocol):
    @property
    def server_id(self) -> int: ...
    @property
    def channel_id(self) -> int: ...
    @property
    def member_id(self) -> int: ...
    @property
    def received_at(self) -> datetime: ...
    @property
    def timestamp(self) -> int: ...
    @property
    def pcm(self) -> bytes | None: ...
    @property
    def concealed(self) -> bool: ...


class Transcriber(Protocol):
    def transcribe(self, chunk: SpeechChunk) -> list[SpeechWord]: ...


class LocalTranscriber:
    def __init__(self, state_dir: Path, settings: Transcription) -> None:
        from faster_whisper import WhisperModel

        path = verify_model(state_dir, settings)
        logging.getLogger("faster_whisper").setLevel(logging.WARNING)
        self.settings = settings
        self.model = WhisperModel(
            str(path),
            device=settings.device,
            compute_type=settings.compute_type,
            cpu_threads=settings.cpu_threads,
            num_workers=settings.workers,
            local_files_only=True,
        )

    def transcribe(self, chunk: SpeechChunk) -> list[SpeechWord]:
        samples = np.frombuffer(chunk.pcm, dtype="<i2").reshape(1, -1)
        frame = av.AudioFrame.from_ndarray(samples, format="s16", layout="stereo")
        frame.sample_rate = 48000
        frame.time_base = Fraction(1, 48000)
        resampler = av.AudioResampler(format="flt", layout="mono", rate=16000)
        frames = list(resampler.resample(frame)) + list(resampler.resample(None))
        if not frames:
            return []
        audio = np.concatenate([f.to_ndarray().reshape(-1) for f in frames]).astype(np.float32)
        segments, _ = self.model.transcribe(
            audio,
            language=self.settings.language,
            beam_size=5,
            word_timestamps=True,
            vad_filter=False,
            condition_on_previous_text=False,
            initial_prompt="Transcribe spoken words verbatim, including profanity.",
        )
        return [
            SpeechWord(word.word, float(word.start), float(word.probability), float(word.end))
            for segment in segments
            for word in segment.words or []
        ]


@dataclass(slots=True)
class Buffer:
    started_at: datetime
    last_voice_at: datetime
    speaker_name: str = field(default="", repr=False)
    pcm: bytearray = field(default_factory=bytearray, repr=False)
    last_timestamp: int | None = None
    last_samples: int = 0


class Segmenter:
    def __init__(
        self, settings: Transcription, emit: Callable[[SpeechChunk], bool], allowed: Callable[[str, str], bool]
    ) -> None:
        self.settings, self.emit, self.allowed = settings, emit, allowed
        self.buffers: dict[tuple[str, str, str], Buffer] = {}
        self.dropped = 0

    @property
    def watermark(self) -> datetime | None:
        return min((b.started_at for b in self.buffers.values()), default=None)

    def discard(self, server: str, member: str | None = None) -> None:
        for key in list(self.buffers):
            if key[0] == server and (member is None or key[2] == member):
                self.buffers.pop(key)

    def feed(self, frame: Frame, speaker_name: str = "") -> None:
        if not frame.pcm:
            return
        if len(frame.pcm) > self.settings.max_chunk_seconds * 192000 or len(frame.pcm) % 4:
            self.dropped += 1
            return
        key = (str(frame.server_id), str(frame.channel_id), str(frame.member_id))
        if not self.allowed(key[0], key[2]):
            self.buffers.pop(key, None)
            return
        # Handoffs never mix the same member's old and new channel buffers.
        for old in list(self.buffers):
            if old[0] == key[0] and old[2] == key[2] and old[1] != key[1]:
                self._finish(old)
        samples = np.frombuffer(frame.pcm, dtype="<i2").astype(np.float32) / 32768
        voiced = bool(
            not frame.concealed
            and samples.size
            and float(np.sqrt(np.mean(samples * samples))) >= self.settings.vad_threshold
        )
        buffer = self.buffers.get(key)
        if buffer is not None and buffer.last_timestamp is not None:
            delta = (frame.timestamp - buffer.last_timestamp) % 2**32
            if (
                delta >= 2**31
                or len(buffer.pcm) + max(0, delta - buffer.last_samples) * 4 + len(frame.pcm)
                > self.settings.max_chunk_seconds * 192000
            ):
                self._finish(key)
                buffer = None
            else:
                missing = max(0, delta - buffer.last_samples)
                buffer.pcm.extend(bytes(missing * 4))
        if buffer is None:
            if not voiced:
                return
            if len(self.buffers) >= self.settings.max_speakers:
                self.dropped += 1
                return
            buffer = Buffer(
                frame.received_at - timedelta(seconds=len(frame.pcm) / 192000), frame.received_at, speaker_name
            )
            self.buffers[key] = buffer
        if voiced:
            buffer.last_voice_at = frame.received_at
        buffer.pcm.extend(bytes(len(frame.pcm)) if frame.concealed else frame.pcm)
        buffer.last_timestamp, buffer.last_samples = frame.timestamp, len(frame.pcm) // 4
        if sum(len(b.pcm) for b in self.buffers.values()) > self.settings.max_buffer_bytes:
            self.buffers.pop(key, None)
            self.dropped += 1
            return
        elapsed = len(buffer.pcm) / 192000
        silent = (frame.received_at - buffer.last_voice_at).total_seconds()
        if elapsed >= self.settings.max_chunk_seconds or silent >= self.settings.silence_seconds:
            self._finish(key)

    def expire(self, now: datetime) -> None:
        for key, buffer in list(self.buffers.items()):
            if (now - buffer.last_voice_at).total_seconds() >= self.settings.silence_seconds:
                self._finish(key)

    def _finish(self, key: tuple[str, str, str]) -> None:
        buffer = self.buffers.pop(key)
        if len(buffer.pcm) / 192000 < self.settings.minimum_chunk_seconds:
            return
        chunk = SpeechChunk(*key, uuid.uuid4().hex, buffer.started_at, bytes(buffer.pcm), buffer.speaker_name)
        if not self.emit(chunk):
            self.dropped += 1


@dataclass(slots=True)
class _Recognition:
    chunk: SpeechChunk
    future: asyncio.Future[tuple[list[SpeechWord], float]]
    discarded: bool = False


class SpeechPipeline:
    def __init__(self, config: Config, store: Store, transcriber: Transcriber) -> None:
        self.config, self.store, self.transcriber = config, store, transcriber
        self.detection_feed = DetectionFeed(config, store, self.allowed)
        self.playback = PlaybackController(self.allowed)
        self.last_inference_seconds = 0.0
        self.queue: deque[SpeechChunk] = deque()
        self.segmenters: set[Segmenter] = set()
        self._event = asyncio.Event()
        self._task: asyncio.Task[None] | None = None
        self._executor = ThreadPoolExecutor(max_workers=config.transcription.workers, thread_name_prefix="local-speech")
        self._pending: deque[_Recognition] = deque()
        self._closing = False
        self._failed = False
        self.dropped = self.failures = self.processed = 0

    @property
    def ready(self) -> bool:
        return (
            self._task is not None
            and not self._task.done()
            and not self._closing
            and not self._failed
            and len(self.queue) < self.config.transcription.max_queue
        )

    @property
    def in_flight(self) -> int:
        return len(self._pending)

    @property
    def buffered_bytes(self) -> int:
        return sum(len(buffer.pcm) for segmenter in self.segmenters for buffer in segmenter.buffers.values())

    @property
    def oldest_capture_age_seconds(self) -> float:
        return max(0.0, (datetime.now(UTC) - self.watermark(datetime.now(UTC))).total_seconds())

    def allowed(self, server: str, member: str) -> bool:
        policy = next((s for s in self.config.servers if s.server_id == server), None)
        return (
            policy is not None
            and policy.monitoring_enabled
            and not self.store.capture_blocked(server)
            and member not in policy.privacy.excluded_member_ids
            and not self.store.capture_blocked(server, member)
        )

    def submit(self, chunk: SpeechChunk) -> bool:
        if self._closing or not self.allowed(chunk.server_id, chunk.member_id):
            return False
        if len(self.queue) >= self.config.transcription.max_queue:
            self.dropped += 1
            return False
        self.queue.append(chunk)
        self._event.set()
        return True

    def watermark(self, now: datetime) -> datetime:
        points = [c.started_at for c in self.queue]
        points.extend(job.chunk.started_at for job in self._pending)
        points.extend(s.watermark for s in self.segmenters if s.watermark is not None)
        return min([now, *points])

    def new_sink(self) -> PipelineSink:
        segmenter = Segmenter(self.config.transcription, self.submit, self.allowed)
        self.segmenters.add(segmenter)
        return PipelineSink(self, segmenter)

    def discard(self, server: str, member: str | None = None) -> None:
        self.detection_feed.discard(server, member)
        self.playback.discard(server, member)
        for job in self._pending:
            if job.chunk.server_id == server and (member is None or job.chunk.member_id == member):
                job.discarded = True
        self.queue = deque(
            c for c in self.queue if not (c.server_id == server and (member is None or c.member_id == member))
        )
        for segmenter in self.segmenters:
            segmenter.discard(server, member)

    def start(self) -> None:
        self._task = asyncio.create_task(self._run(), name="speech-pipeline")

    def _recognize(self, chunk: SpeechChunk) -> tuple[list[SpeechWord], float]:
        started = time.perf_counter()
        words = self.transcriber.transcribe(chunk)
        return words, time.perf_counter() - started

    def _dispatch(self) -> None:
        loop = asyncio.get_running_loop()
        # Completed results still occupy a slot until publication, even behind a slow first job.
        while self.queue and self.in_flight < self.config.transcription.workers:
            chunk = self.queue.popleft()
            if self.allowed(chunk.server_id, chunk.member_id):
                future = loop.run_in_executor(self._executor, self._recognize, chunk)
                future.add_done_callback(lambda _: self._event.set())
                self._pending.append(_Recognition(chunk, future))

    async def _run(self) -> None:
        while not self._closing or self._pending:
            self._dispatch()
            if not self._pending or not self._pending[0].future.done():
                # New arrivals can fill idle slots while an earlier recognition is running.
                self._event.clear()
                await self._event.wait()
                continue
            try:
                await self._publish(self._pending[0])
                self.processed += 1
                if self._failed:
                    logging.getLogger(__name__).info("speech_processing_recovered")
                self._failed = False
            except Exception:
                if not self._failed:
                    logging.getLogger(__name__).error("speech_processing_failed", exc_info=True)
                self.failures += 1
                self._failed = True
            finally:
                self._pending.popleft()

    async def _publish(self, job: _Recognition) -> None:
        words, self.last_inference_seconds = job.future.result()
        chunk = job.chunk
        if job.discarded or not self.allowed(chunk.server_id, chunk.member_id):
            return
        policy = next(s for s in self.config.servers if s.server_id == chunk.server_id)
        lexicon = Lexicon(policy.profanity.use_builtin_list, policy.profanity.custom_words)
        text = " ".join(w.text for w in words)
        matches = lexicon.matches(text)
        token_times = [
            chunk.started_at + timedelta(seconds=max(0, w.start_seconds)) for w in words for _ in tokens(w.text)
        ]
        match_times = [token_times[m.token_start] for m in matches]
        added = await self.store.run(
            self.store.ingest,
            chunk.server_id,
            chunk.member_id,
            chunk.channel_id,
            chunk.chunk_id,
            chunk.started_at,
            text,
            lexicon,
            detection_times=match_times,
        )
        if not added or job.discarded or not self.allowed(chunk.server_id, chunk.member_id):
            return
        self.playback.offer(policy, chunk, words, matches)
        try:
            self.detection_feed.offer(
                chunk.server_id,
                chunk.channel_id,
                chunk.member_id,
                chunk.chunk_id,
                text,
                matches,
                match_times,
                speaker_name=chunk.speaker_name,
            )
        except Exception:
            self.detection_feed.failures += 1
            logging.getLogger(__name__).warning("detection_queue_failed", exc_info=True)

    async def close(self) -> None:
        self._closing = True
        self.queue.clear()
        self._event.set()
        for server in self.config.servers:
            self.playback.discard(server.server_id, force=True)
        await self.detection_feed.close()
        for segmenter in self.segmenters:
            segmenter.buffers.clear()
        if self._task is not None:
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
        # Cancelling the dispatcher cannot stop work already running in native threads.
        if self._pending:
            await asyncio.gather(*(job.future for job in self._pending), return_exceptions=True)
            self._pending.clear()
        self._executor.shutdown(wait=True, cancel_futures=True)


class PipelineSink:
    def __init__(self, pipeline: SpeechPipeline, segmenter: Segmenter) -> None:
        self.pipeline, self.segmenter = pipeline, segmenter

    async def write(self, frame: Frame, speaker_name: str = "") -> None:
        self.segmenter.feed(frame, speaker_name)
        if self.pipeline.buffered_bytes > self.pipeline.config.transcription.max_buffer_bytes:
            self.segmenter.discard(str(frame.server_id), str(frame.member_id))
            self.pipeline.dropped += 1

    async def close(self, reason: str) -> None:
        for key in list(self.segmenter.buffers):
            self.segmenter._finish(key)
        self.pipeline.segmenters.discard(self.segmenter)
