"""Stream relay: serves each configured stream on a LAN-only port with the now-playing title injected as ICY metadata.

Own asyncio server with raw HTTP/1.0 responses, like an Icecast server: a Sonos accepted this from the prototype,
and it keeps the relay off the HA web server (never reachable through remote access).
"""

from __future__ import annotations

import asyncio
import ipaddress
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime

import aiohttp
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import async_call_later

from .api import IndesApiError, IndesClient, NowPlaying
from .const import POLL_SECONDS, SIGNAL_NOW_PLAYING
from .icy import METAINT, IcyInjector, format_title, stream_title

_LOGGER = logging.getLogger(__name__)
UPSTREAM_TIMEOUT = aiohttp.ClientTimeout(total=None, sock_connect=10, sock_read=30)
IDLE_SECONDS = 30
# Sonos shows the ICY title only when it plays that part of its buffer (11 s measured on a One SL): sensors (and the
# card's cover) wait as long, so they change with the title and the audio.
SENSOR_DELAY_SECONDS = 10


@dataclass
class RelayStream:
    """A relayed stream and its live state."""

    key: str
    label: str
    host: str
    id_mds: str
    url: str
    image: str | None = None  # stream logo from the catalog
    now_playing: NowPlaying | None = None  # injected into the stream as soon as the API reports it
    shown: NowPlaying | None = None  # exposed by the sensor, SENSOR_DELAY_SECONDS later
    last_served: float = 0.0  # loop time of the last audio chunk sent to a player
    poll_task: asyncio.Task | None = field(default=None, repr=False)
    cancel_show: Callable[[], None] | None = field(default=None, repr=False)

    def cancel(self) -> None:
        if self.poll_task:
            self.poll_task.cancel()
        if self.cancel_show:
            self.cancel_show()
            self.cancel_show = None


class RelayServer:
    """One server per HA instance, shared by every config entry (streams keyed by `<entry_id>/<stream_id>`)."""

    def __init__(self, hass: HomeAssistant, session: aiohttp.ClientSession, port: int) -> None:
        self.hass = hass
        self.session = session
        self.client = IndesClient(session)
        self.port = port
        self.streams: dict[str, RelayStream] = {}
        self._server: asyncio.Server | None = None

    async def async_start(self) -> None:
        self._server = await asyncio.start_server(self._handle, "0.0.0.0", self.port)
        _LOGGER.info("Relay listening on port %s", self.port)

    async def async_stop(self) -> None:
        for stream in self.streams.values():
            stream.cancel()
        if self._server:
            self._server.close()
            await self._server.wait_closed()

    @callback
    def add(self, stream: RelayStream) -> None:
        self.streams[stream.key] = stream

    @callback
    def remove(self, key: str) -> None:
        if stream := self.streams.pop(key, None):
            stream.cancel()

    async def async_refresh(self, stream: RelayStream) -> None:
        """Fetch the title on air: injected at once, notified to the sensors SENSOR_DELAY_SECONDS later."""
        try:
            now = await self.client.now_playing(stream.host, stream.id_mds)
        except IndesApiError as err:
            _LOGGER.debug("Now playing unavailable for %s: %s", stream.label, err)
            return
        current = stream.now_playing
        _LOGGER.debug("Now playing for %s: %s", stream.label, now and f"{now.timestamp} {now.title}")
        # Right after a song change some API answers still lack it: never step back to an older diffusion.
        if now is None or (current is not None and now.timestamp < current.timestamp):
            return
        if now == current:
            return
        stream.now_playing = now

        @callback
        def show(_: datetime) -> None:
            stream.cancel_show = None
            stream.shown = now
            async_dispatcher_send(self.hass, SIGNAL_NOW_PLAYING, stream.key)

        # A newer song within the delay replaces the pending one, which the player will never show anyway.
        if stream.cancel_show:
            stream.cancel_show()
        stream.cancel_show = async_call_later(self.hass, SENSOR_DELAY_SECONDS, show)

    async def _poll(self, stream: RelayStream) -> None:
        """Refresh while audio was served recently: no listener bookkeeping that a lost connection could leave wrong."""
        loop = asyncio.get_running_loop()
        _LOGGER.debug("Polling started for %s", stream.label)
        try:
            while loop.time() - stream.last_served < IDLE_SECONDS:
                try:
                    await self.async_refresh(stream)
                except Exception:  # one bad answer must not stop the titles
                    _LOGGER.exception("Now playing refresh failed for %s", stream.label)
                await asyncio.sleep(POLL_SECONDS)
        finally:
            _LOGGER.debug("Polling stopped for %s, %.0f s since audio was served", stream.label, loop.time() - stream.last_served)
            stream.poll_task = None

    def _served(self, stream: RelayStream) -> None:
        """Mark audio as served and (re)start the polling task if it is not running."""
        stream.last_served = asyncio.get_running_loop().time()
        if stream.poll_task is None or stream.poll_task.done():
            stream.poll_task = self.hass.async_create_background_task(self._poll(stream), f"indesradios poll {stream.key}")

    async def _handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        peer = writer.get_extra_info("peername")
        stream: RelayStream | None = None
        try:
            if not ipaddress.ip_address(peer[0]).is_private:
                return
            head = (await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 10)).decode(errors="replace")
            lines = head.split("\r\n")
            method, path, *_ = (lines[0].split(" ") + ["", ""])[:3]
            headers = {k.strip().lower(): v.strip() for k, _, v in (line.partition(":") for line in lines[1:] if ":" in line)}
            stream = self.streams.get(path.strip("/").removesuffix(".mp3"))
            if stream is None:
                writer.write(b"HTTP/1.0 404 Not Found\r\n\r\n")
                return
            _LOGGER.debug("%s %s from %s (%s)", method, stream.label, peer, headers.get("user-agent"))
            sonos = "sonos" in headers.get("user-agent", "").lower()
            await self._serve(stream, method, headers.get("icy-metadata") == "1", sonos, writer)
        except aiohttp.ClientError as err:
            _LOGGER.warning("Upstream of %s failed: %s", stream.label if stream else peer, err)
        except (ConnectionError, asyncio.IncompleteReadError, asyncio.LimitOverrunError, TimeoutError) as err:
            _LOGGER.debug("Client %s gone: %r", peer, err)
        except RuntimeError as err:  # aiohttp's "Connection closed." when HA closes its session on shutdown
            if not self.hass.is_stopping:
                raise
            _LOGGER.debug("Upstream of %s closed by shutdown: %s", stream.label if stream else peer, err)
        finally:
            _LOGGER.debug("Connection from %s closed", peer)
            writer.close()

    async def _serve(self, stream: RelayStream, method: str, want_meta: bool, sonos: bool, writer: asyncio.StreamWriter) -> None:
        """Sonos parses the `TYPE=SNG|..` title into title, artist and album; other players get `Artist - Title`."""
        async with self.session.get(
            stream.url, headers={"User-Agent": "HomeAssistant-indesradios/0.1"}, timeout=UPSTREAM_TIMEOUT
        ) as upstream:
            upstream.raise_for_status()
            head = [
                "HTTP/1.0 200 OK",
                f"Content-Type: {upstream.headers.get('Content-Type', 'audio/mpeg')}",
                f"icy-name: {stream.label}",
                "Cache-Control: no-cache",
            ]
            if want_meta:
                head.append(f"icy-metaint: {METAINT}")
            writer.write(("\r\n".join(head) + "\r\n\r\n").encode())
            await writer.drain()
            if method == "HEAD":
                return
            self._served(stream)
            injector = IcyInjector()
            async for chunk in upstream.content.iter_chunked(4096):
                if want_meta:
                    now = stream.now_playing
                    if now is None:
                        text = stream.label
                    elif sonos:
                        text = stream_title(now.artist, now.title, stream.label)
                    else:
                        text = format_title(now.artist, now.title) or stream.label
                    writer.writelines(injector.feed(chunk, text))
                else:
                    writer.write(chunk)
                await writer.drain()
                self._served(stream)
