"""Media source listing the relayed streams, playable on any media player.

Sonos only shows the injected titles when started as a radio (`x-rincon-mp3radio://`), which HA's Sonos integration
does for Radio Browser items only: a Sonos target gets the `x-rincon-mp3radio://` URL, which it passes through as is.
"""

from __future__ import annotations

from homeassistant.components.media_player import BrowseError, MediaClass, MediaType
from homeassistant.components.media_source import BrowseMediaSource, MediaSource, MediaSourceItem, PlayMedia, Unresolvable
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from . import relays, stream_url
from .const import DOMAIN
from .relay import RelayStream


async def async_get_media_source(hass: HomeAssistant) -> MediaSource:
    return IndesMediaSource(hass)


class IndesMediaSource(MediaSource):
    name = "Les Indés Radios"

    def __init__(self, hass: HomeAssistant) -> None:
        super().__init__(DOMAIN)
        self.hass = hass

    def _streams(self) -> dict[str, tuple[int, RelayStream]]:
        """Relayed streams of every relay server, by key, with their server's port."""
        streams = {key: (port, s) for port, relay in relays(self.hass).items() for key, s in relay.streams.items()}
        if not streams:
            raise BrowseError("No radio configured")
        return streams

    async def async_resolve_media(self, item: MediaSourceItem) -> PlayMedia:
        if (found := self._streams().get(item.identifier)) is None:
            raise Unresolvable(f"Unknown stream {item.identifier}")
        url = await stream_url(self.hass, found[0], item.identifier)
        target = item.target_media_player and er.async_get(self.hass).async_get(item.target_media_player)
        if target and target.platform == "sonos":
            url = f"x-rincon-mp3radio://{url}"
        return PlayMedia(url, "audio/mpeg")

    async def async_browse_media(self, item: MediaSourceItem) -> BrowseMediaSource:
        children = [
            BrowseMediaSource(
                domain=DOMAIN,
                identifier=key,
                media_class=MediaClass.CHANNEL,
                media_content_type="audio/mpeg",  # Sonos only lists media source items of an audio/ type
                title=stream.label,
                thumbnail=stream.image,
                can_play=True,
                can_expand=False,
            )
            for key, (_, stream) in sorted(self._streams().items(), key=lambda kv: kv[1][1].label)
        ]
        return BrowseMediaSource(
            domain=DOMAIN,
            identifier=None,
            media_class=MediaClass.DIRECTORY,
            media_content_type=MediaType.MUSIC,
            title=self.name,
            can_play=False,
            can_expand=True,
            children=children,
            children_media_class=MediaClass.CHANNEL,
        )
