"""Relay end to end: a fake upstream stream, a client asking for ICY metadata like a Sonos."""

import asyncio
import socket
from datetime import timedelta
from unittest.mock import AsyncMock

from aiohttp import ClientSession, web
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.indesradios.api import NowPlaying
from custom_components.indesradios.icy import METAINT
from custom_components.indesradios.relay import SENSOR_DELAY_SECONDS, RelayServer, RelayStream

from .test_icy import parse_icy

AUDIO = bytes(range(256)) * 200  # 51200 bytes: 3 metadata blocks


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


async def start_upstream() -> tuple[web.AppRunner, str]:
    async def stream(request: web.Request) -> web.StreamResponse:
        resp = web.StreamResponse(headers={"Content-Type": "audio/mpeg"})
        await resp.prepare(request)
        await resp.write(AUDIO)
        return resp

    app = web.Application()
    app.router.add_get("/live.mp3", stream)
    runner = web.AppRunner(app)
    await runner.setup()
    port = free_port()
    await web.TCPSite(runner, "127.0.0.1", port).start()
    return runner, f"http://127.0.0.1:{port}/live.mp3"


async def fetch(port: int, path: str, icy: bool, agent: str = "VLC/3.0.20 LibVLC/3.0.20") -> tuple[bytes, bytes]:
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    meta = "Icy-MetaData: 1\r\n" if icy else ""
    writer.write(f"GET {path} HTTP/1.1\r\nHost: x\r\nUser-Agent: {agent}\r\n{meta}\r\n".encode())
    await writer.drain()
    data = await asyncio.wait_for(reader.read(), 10)
    writer.close()
    head, _, body = data.partition(b"\r\n\r\n")
    return head, body


async def test_relay_injects_the_title_on_air_and_keeps_the_audio_intact(socket_enabled, hass):
    upstream, url = await start_upstream()
    async with ClientSession() as session:
        relay = RelayServer(hass, session, free_port())
        relay.client.now_playing = AsyncMock(return_value=NowPlaying("GREEN DAY", "Basket Case", None))
        await relay.async_start()
        relay.add(RelayStream("entry/abc", "Oüi FM", "www.ouifm.fr", "123", url))
        try:
            head, body = await fetch(relay.port, "/entry/abc.mp3", icy=True, agent="Linux UPnP/1.0 Sonos/95.0-77060 (ZPS38)")
            assert head.startswith(b"HTTP/1.0 200 OK") and f"icy-metaint: {METAINT}".encode() in head
            audio, metas = parse_icy(body, METAINT)
            assert audio == AUDIO
            assert "StreamTitle='TYPE=SNG|TITLE Basket Case|ARTIST Green Day|ALBUM Oüi FM';" in metas

            _, body = await fetch(relay.port, "/entry/abc.mp3", icy=True)
            audio, metas = parse_icy(body, METAINT)
            assert audio == AUDIO
            assert "StreamTitle='Green Day - Basket Case';" in metas
            assert relay.streams["entry/abc"].last_served > 0

            head, body = await fetch(relay.port, "/entry/abc.mp3", icy=False)
            assert b"icy-metaint" not in head and body == AUDIO

            head, _ = await fetch(relay.port, "/entry/unknown.mp3", icy=True)
            assert head.startswith(b"HTTP/1.0 404")
        finally:
            await relay.async_stop()
            await upstream.cleanup()


async def test_refresh_never_steps_back_to_an_older_diffusion(hass):
    newer = NowPlaying("PUDDLE OF MUDD", "SHE HATES ME", None, "2026-12-13T15:48:10.000Z")
    older = NowPlaying("THE ROLLING STONES", "PAINT IT BLACK", None, "2026-12-13T15:40:54.631Z")
    relay = RelayServer(hass, None, 0)
    relay.client.now_playing = AsyncMock(side_effect=[newer, older, None])
    stream = RelayStream("entry/abc", "Oüi FM", "www.ouifm.fr", "123", "http://up")
    for _ in range(3):
        await relay.async_refresh(stream)
        assert stream.now_playing == newer
    stream.cancel()


async def test_sensors_get_the_new_song_after_the_player_buffer_delay(hass):
    first = NowPlaying("U2", "BEAUTIFUL DAY", None, "2026-12-14T18:47:24Z")
    second = NowPlaying("TEMPER CITY", "SEX & DRUGS", None, "2026-12-14T18:57:56Z")
    relay = RelayServer(hass, None, 0)
    relay.client.now_playing = AsyncMock(side_effect=[first, second])
    stream = RelayStream("entry/abc", "Oüi FM", "www.ouifm.fr", "123", "http://up")
    await relay.async_refresh(stream)
    assert stream.now_playing == first and stream.shown is None
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=SENSOR_DELAY_SECONDS + 1))
    await hass.async_block_till_done()
    assert stream.shown == first and stream.cancel_show is None
    await relay.async_refresh(stream)
    assert stream.now_playing == second and stream.shown == first
    stream.cancel()
    assert stream.cancel_show is None


async def test_serving_audio_restarts_a_stopped_polling_task(hass):
    relay = RelayServer(hass, None, 0)
    relay.client.now_playing = AsyncMock(return_value=NowPlaying("THE CURE", "THE LOVECATS", None, "2026-12-13T16:09:26Z"))
    stream = RelayStream("entry/abc", "Oüi FM", "www.ouifm.fr", "123", "http://up")
    relay._served(stream)
    first = stream.poll_task
    await asyncio.sleep(0)
    assert stream.now_playing.title == "THE LOVECATS"
    first.cancel()
    await asyncio.sleep(0)
    assert stream.poll_task is None or stream.poll_task.done()
    relay._served(stream)
    assert stream.poll_task is not None and stream.poll_task is not first and not stream.poll_task.done()
    stream.cancel()
