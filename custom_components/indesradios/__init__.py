"""Les Indés Radios: relays the stations' public streams with the now-playing title injected, plus now-playing sensors."""

from __future__ import annotations

from homeassistant.components.network import async_get_source_ip
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import CONF_HOST, CONF_PORT, CONF_STREAMS, DEFAULT_PORT, DOMAIN
from .relay import RelayServer, RelayStream

PLATFORMS = [Platform.SENSOR]


def entry_streams(entry: ConfigEntry) -> list[dict]:
    """Configured streams (`id`, `label`, `id_mds`, `image`, `url`), options taking precedence over the initial data."""
    return entry.options.get(CONF_STREAMS, entry.data.get(CONF_STREAMS, []))


def entry_port(entry: ConfigEntry) -> int:
    return entry.options.get(CONF_PORT, entry.data.get(CONF_PORT, DEFAULT_PORT))


def relays(hass: HomeAssistant) -> dict[int, RelayServer]:
    """Running relay servers by port, each shared by the entries using that port."""
    return hass.data.get(DOMAIN, {})


async def stream_url(hass: HomeAssistant, port: int, key: str) -> str:
    """LAN URL of a relayed stream, as players fetch it."""
    return f"http://{await async_get_source_ip(hass)}:{port}/{key}.mp3"


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    port = entry_port(entry)
    servers: dict[int, RelayServer] = hass.data.setdefault(DOMAIN, {})
    relay = servers.get(port)
    if relay is None:
        relay = RelayServer(hass, async_get_clientsession(hass), port)
        try:
            await relay.async_start()
        except OSError as err:
            if not servers:
                hass.data.pop(DOMAIN)
            raise ConfigEntryNotReady(f"Relay port {port} unavailable: {err}") from err
        servers[port] = relay
    keys = []
    for s in entry_streams(entry):
        if s.get("url"):
            key = f"{entry.entry_id}/{s['id']}"
            relay.add(RelayStream(key, s["label"], entry.data[CONF_HOST], s["id_mds"], s["url"], s.get("image")))
            keys.append(key)
    entry.runtime_data = (relay, keys)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_reload))
    return True


async def _async_reload(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    if not await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        return False
    relay, keys = entry.runtime_data
    for key in keys:
        relay.remove(key)
    if not relay.streams:
        await relay.async_stop()
        servers = hass.data[DOMAIN]
        servers.pop(relay.port)
        if not servers:
            hass.data.pop(DOMAIN)
    return True
