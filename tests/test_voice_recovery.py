"""Exercise the pinned SDK's real reconnect poller and per-server voice client cache offline."""

import asyncio
from contextlib import closing
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import discord
import pytest
from discord.voice_state import ConnectionFlowState, VoiceConnectionState

from discuss.coordinator import Coordinator
from test_gateway_recovery import gateway_error, listener
from test_runtime import moment


def register_server(client):
    client._ready.set()
    state = client._connection
    state.user = SimpleNamespace(id=99)
    channel = dict(id="10", type=2, name="voice", position=0, bitrate=64000, user_limit=0)
    server = discord.Guild(data={"id": "1", "name": "test", "channels": [channel]}, state=state)
    server._members[99] = SimpleNamespace(voice=None)
    state._add_guild(server)
    return server


@pytest.mark.parametrize("external_drop", [True, False])
def test_interrupted_initial_join_releases_sink_and_only_retries_on_failure(tmp_path, monkeypatch, external_drop):
    async def run():
        worker, store = listener(tmp_path / "state.sqlite3")
        started = asyncio.Event()
        joins = []

        async def change_voice_state(server, *, channel, **kwargs):
            if channel:
                joins.append(channel.id)
                started.set()
                if not external_drop:
                    return
            asyncio.create_task(server.voice_client.on_voice_state_update({"channel_id": None}))

        monkeypatch.setattr("discord.voice_state.SocketReader", Mock())
        monkeypatch.setattr(discord.Guild, "change_voice_state", change_voice_state)
        monkeypatch.setattr(worker, "channels", lambda server: [])
        coordinator = Coordinator(worker.config, store, worker.pipeline, {worker.name: worker}, clock=moment)

        async def reconcile(second):
            await coordinator._reconcile(worker, worker.config.servers[0], "10", moment(), second)

        with closing(store):
            async with worker.client:
                register_server(worker.client)
                attempt = asyncio.create_task(reconcile(1))
                await asyncio.wait_for(started.wait(), 2)
                if external_drop:
                    await asyncio.wait_for(attempt, 2)
                    await reconcile(2)
                    assert joins == [10]
                    await reconcile(11)
                    assert joins == [10, 10]
                else:
                    attempt.cancel()
                    with pytest.raises(asyncio.CancelledError):
                        await attempt
                    assert not coordinator.errors
                assert not worker.pipeline.segmenters

    asyncio.run(run())


@pytest.mark.parametrize(
    ("recovery", "expected_requests"),
    [
        ("poller", [10, None, 10, None, 10]),
        ("connector", [10, 10, None, 10]),
        ("server_update", [10, None, 10]),
        ("gateway_reset", [10, 10]),
    ],
    ids=["poller", "connector", "server_update", "gateway_reset"],
)
def test_expired_voice_retry_cannot_disconnect_replacement(tmp_path, monkeypatch, recovery, expected_requests):
    async def run():
        worker, store = listener(tmp_path / "state.sqlite3")
        retrying, resume_old_work = asyncio.Event(), asyncio.Event()
        closures = asyncio.Queue()
        requests = []

        async def change_voice_state(server, *, channel, **kwargs):
            requests.append(channel.id if channel else None)
            voice = server.voice_client
            if channel:
                voice._connection.state = ConnectionFlowState.got_both_voice_updates
            else:
                # The gateway confirms a leave after the SDK sends it.
                asyncio.create_task(voice.on_voice_state_update({"channel_id": None}))

        async def connect_websocket(state, resume):
            if state.ws:
                # Hold only the original client's reconnect until the replacement has joined.
                retrying.set()
                await resume_old_work.wait()
                raise TimeoutError
            ws = AsyncMock()

            async def poll():
                raise gateway_error(1000 if ws.close.called else await closures.get())

            ws.poll_event.side_effect = poll
            return ws

        async def handshake(state):
            state.mode = state.supported_modes[0]
            state.state = ConnectionFlowState.connected

        async def hold_first_close():
            # A gateway update can be between cancelling the poller and starting a connector.
            if not retrying.is_set():
                retrying.set()
                await resume_old_work.wait()

        monkeypatch.setattr("discord.voice_state.SocketReader", Mock())
        monkeypatch.setattr("discord.voice_state.ExponentialBackoff.delay", lambda self: 0)
        monkeypatch.setattr("discord_voice_reception.receiver.Decoder", Mock())
        monkeypatch.setattr(discord.Guild, "change_voice_state", change_voice_state)
        monkeypatch.setattr(VoiceConnectionState, "_connect_websocket", connect_websocket)
        monkeypatch.setattr(VoiceConnectionState, "_handshake_websocket", handshake)

        with closing(store):
            async with worker.client:
                server = register_server(worker.client)
                await worker.assign("1", "10", worker.pipeline.new_sink())
                original = server.voice_client
                connection = original._connection
                if recovery == "gateway_reset":
                    task = connection._runner
                    # A fresh gateway READY clears the voice registry without disconnecting.
                    worker.client._connection.clear(views=False)
                    server = register_server(worker.client)
                    retrying.set()
                elif recovery == "poller":
                    closures.put_nowait(1006)
                    task = connection._runner
                elif recovery == "connector":
                    # A voice server update can also start a connector outside the poll loop.
                    await connection.connect(
                        reconnect=True, timeout=20, self_deaf=False, self_mute=False, resume=False, wait=False
                    )
                    task = connection._connector
                else:
                    connection.state = ConnectionFlowState.websocket_connected
                    connection._create_socket = Mock()
                    connection.ws.close.side_effect = hold_first_close
                    update = {"guild_id": "1", "endpoint": "invalid.example", "token": "offline"}
                    task = asyncio.create_task(original.on_voice_server_update(update))
                await asyncio.wait_for(retrying.wait(), 2)
                assert not worker.connected("1")

                if recovery != "gateway_reset":
                    await worker.release("1")
                    assert task.done()
                await worker.assign("1", "10", worker.pipeline.new_sink())
                replacement = server.voice_client
                assert task.done() and not original.is_listening()
                assert len(worker.pipeline.segmenters) == 1
                assert replacement is not original and worker.capture_ready("1")
                assert requests == expected_requests

                # Trigger a stale handshake timeout or finish the old update without sleeping.
                resume_old_work.set()
                (result,) = await asyncio.wait_for(asyncio.gather(task, return_exceptions=True), 2)
                assert server.voice_client is replacement and worker.capture_ready("1")
                assert result is None or isinstance(result, asyncio.CancelledError)

                # Delayed gateway callbacks and cleanup must also stay local to the retired client.
                await original.on_voice_state_update({"channel_id": None})
                original.cleanup()
                assert requests == expected_requests
                assert server.voice_client is replacement and worker.capture_ready("1")

    asyncio.run(run())
