"""Les Indés Radios: relays the stations' public streams with the now-playing title injected, plus now-playing sensors."""

from __future__ import annotations

from homeassistant.components.network import async_get_source_ip
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import CONF_HOST, CONF_STREAMS, DEFAULT_PORT, DOMAIN
from .relay import RelayServer, RelayStream

PLATFORMS = [Platform.SENSOR]


def entry_streams(entry: ConfigEntry) -> list[dict]:
    """Configured streams (`id`, `label`, `id_mds`, `image`, `url`), options taking precedence over the initial data."""
    return entry.options.get(CONF_STREAMS, entry.data.get(CONF_STREAMS, []))


async def stream_url(hass: HomeAssistant, key: str) -> str:
    """LAN URL of a relayed stream, as players fetch it."""
    return f"http://{await async_get_source_ip(hass)}:{DEFAULT_PORT}/{key}.mp3"


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    relay: RelayServer | None = hass.data.get(DOMAIN)
    if relay is None:
        relay = RelayServer(hass, async_get_clientsession(hass), DEFAULT_PORT)
        await relay.async_start()
        hass.data[DOMAIN] = relay
    keys = []
    for s in entry_streams(entry):
        if s.get("url"):
            key = f"{entry.entry_id}/{s['id']}"
            relay.add(RelayStream(key, s["label"], entry.data[CONF_HOST], s["id_mds"], s["url"]))
            keys.append(key)
    entry.runtime_data = keys
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_reload))
    return True


async def _async_reload(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    if not await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        return False
    relay: RelayServer = hass.data[DOMAIN]
    for key in entry.runtime_data:
        relay.remove(key)
    if not relay.streams:
        await relay.async_stop()
        hass.data.pop(DOMAIN)
    return True
