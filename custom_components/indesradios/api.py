"""Read-only client for the Les Indés Radios GraphQL API (catalog, now playing) and Radio Browser (public stream URLs)."""

from __future__ import annotations

import time
from dataclasses import dataclass

import aiohttp

from .const import CATALOG_HOST, RADIO_BROWSER_URL
from .icy import ascii_fold, best_station, format_title, latest_diffusion

TIMEOUT = aiohttp.ClientTimeout(total=15)
HEADERS = {"User-Agent": "HomeAssistant-indesradios/0.1"}


@dataclass(frozen=True)
class Stream:
    """One live stream of a radio: its main program, a regional variant or a webradio."""

    id: str
    label: str
    id_mds: str
    image: str | None
    type: str


@dataclass(frozen=True)
class NowPlaying:
    """Title currently on air."""

    artist: str | None
    title: str | None
    cover: str | None
    timestamp: str = ""  # ISO 8601 UTC start of the diffusion, comparable as text

    @property
    def text(self) -> str | None:
        return format_title(self.artist, self.title)


class IndesApiError(Exception):
    """API unreachable or unexpected answer."""


class IndesClient:
    """Each radio site serves the same GraphQL schema at https://<host>/graphql."""

    def __init__(self, session: aiohttp.ClientSession) -> None:
        self._session = session

    async def _graphql(self, host: str, query: str) -> dict:
        try:
            async with self._session.post(
                f"https://{host}/graphql", json={"query": query}, headers=HEADERS, timeout=TIMEOUT
            ) as resp:
                payload = await resp.json(content_type=None)
        except (aiohttp.ClientError, TimeoutError, ValueError) as err:
            raise IndesApiError(f"{host}: {err}") from err
        if payload.get("errors") or "data" not in payload:
            raise IndesApiError(f"{host}: {payload.get('errors')}")
        return payload["data"]

    async def radio_hosts(self) -> list[str]:
        data = await self._graphql(CATALOG_HOST, "{ RadiosHosts }")
        return sorted(data["RadiosHosts"], key=lambda h: h.removeprefix("www."))

    async def streams(self, host: str) -> list[Stream]:
        fields = "id label idMds imageUrl type displayOnWebsite"
        data = await self._graphql(host, f"{{ Radiostreams {{ {fields} }} Webradios {{ {fields} }} }}")
        return [
            Stream(s["id"], s["label"], s["idMds"], s.get("imageUrl"), s.get("type") or "")
            for s in data["Radiostreams"] + data["Webradios"]
            if s.get("idMds") and s.get("displayOnWebsite", True)
        ]

    async def now_playing(self, host: str, id_mds: str) -> NowPlaying | None:
        # The API's nginx cache keys on the request body and serves entries minutes old: a unique comment bypasses it.
        query = (
            f"# {time.time_ns()}\n"
            f'{{ TitleDiffusions(radioStreamId: "{id_mds}", size: 3) {{ timestamp title {{ title artist coverUrl }} }} }}'
        )
        item = latest_diffusion((await self._graphql(host, query))["TitleDiffusions"])
        if item is None:
            return None
        t = item["title"]
        cover = t.get("coverUrl")
        # The API links 200 px covers; the image service serves any width.
        return NowPlaying(
            t.get("artist"), t.get("title"), cover.replace("width=200", "width=600") if cover else None, item["timestamp"]
        )

    async def suggest_stream_url(self, label: str) -> str:
        """Public stream URL from Radio Browser for this label, or an empty string when none matches."""
        params = {"name": ascii_fold(label), "hidebroken": "true", "order": "votes", "reverse": "true", "limit": "20"}
        try:
            async with self._session.get(RADIO_BROWSER_URL, params=params, headers=HEADERS, timeout=TIMEOUT) as resp:
                stations = await resp.json(content_type=None)
        except (aiohttp.ClientError, TimeoutError, ValueError):
            return ""
        station = best_station(label, stations)
        return station["url_resolved"] if station else ""
