"""Now-playing sensor per relayed stream, updated while someone listens through the relay."""

from __future__ import annotations

from homeassistant.components.sensor import SensorEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from . import stream_url
from .const import CONF_HOST, DOMAIN, SIGNAL_NOW_PLAYING
from .relay import RelayServer, RelayStream


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback) -> None:
    relay: RelayServer = hass.data[DOMAIN]
    device = DeviceInfo(
        identifiers={(DOMAIN, entry.data[CONF_HOST])},
        name=entry.title,
        manufacturer="Les Indés Radios",
        entry_type=DeviceEntryType.SERVICE,
        configuration_url=f"https://{entry.data[CONF_HOST]}",
    )
    async_add_entities([NowPlayingSensor(relay.streams[key], device, await stream_url(hass, key)) for key in entry.runtime_data])


class NowPlayingSensor(SensorEntity):
    """State `Artist - Title`; attributes carry the relay URL to play (`x-rincon-mp3radio://` prefix for Sonos)."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    _attr_icon = "mdi:radio"

    def __init__(self, stream: RelayStream, device: DeviceInfo, url: str) -> None:
        self._stream = stream
        self._url = url
        self._attr_unique_id = stream.key.replace("/", "_")
        self._attr_name = stream.label
        self._attr_device_info = device

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(async_dispatcher_connect(self.hass, SIGNAL_NOW_PLAYING, self._on_update))

    @callback
    def _on_update(self, key: str) -> None:
        if key == self._stream.key:
            self.async_write_ha_state()

    @property
    def native_value(self) -> str | None:
        return self._stream.shown.text if self._stream.shown else None

    @property
    def entity_picture(self) -> str | None:
        return self._stream.shown.cover if self._stream.shown else None

    @property
    def extra_state_attributes(self) -> dict:
        now = self._stream.shown
        return {
            "artist": now.artist.title() if now and now.artist else None,
            "title": now.title if now else None,
            "stream_url": self._url,
            "sonos_url": f"x-rincon-mp3radio://{self._url}",
            "source_url": self._stream.url,
        }
