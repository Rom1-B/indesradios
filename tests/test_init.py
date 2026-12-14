"""Entry setup, sensors, media source and config flow, with the remote APIs mocked."""

import socket
from unittest.mock import AsyncMock, patch

from homeassistant.components.media_source import async_browse_media, async_resolve_media
from homeassistant.config_entries import SOURCE_USER, ConfigEntryState
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.indesradios.api import Stream
from custom_components.indesradios.const import CONF_HOST, CONF_PORT, CONF_STREAMS, DEFAULT_PORT, DOMAIN

STREAMS = [
    {"id": "main", "label": "Oüi FM", "id_mds": "1", "image": "https://img/ouifm.jpeg", "url": "https://up/ouifm.mp3"},
    {"id": "w80", "label": "Oüi FM Rock 80's", "id_mds": "2", "image": None, "url": ""},
]


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


async def test_setup_creates_a_sensor_and_a_media_item_per_relayed_stream(socket_enabled, hass):
    port = free_port()
    entry = MockConfigEntry(
        domain=DOMAIN, title="Oüi FM", data={CONF_HOST: "www.ouifm.fr", CONF_STREAMS: STREAMS, CONF_PORT: port}
    )
    entry.add_to_hass(hass)
    with patch("custom_components.indesradios.async_get_source_ip", AsyncMock(return_value="192.168.1.4")):
        assert await async_setup_component(hass, "media_source", {})
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

        states = [s for s in hass.states.async_all("sensor") if s.attributes.get("source_url")]
        assert len(states) == 1  # the stream without URL is not relayed
        attrs = states[0].attributes
        assert attrs["stream_url"] == f"http://192.168.1.4:{port}/{entry.entry_id}/main.mp3"
        assert attrs["sonos_url"] == f"x-rincon-mp3radio://{attrs['stream_url']}"

        root = await async_browse_media(hass, f"media-source://{DOMAIN}")
        assert [c.title for c in root.children] == ["Oüi FM"]
        assert root.children[0].media_content_type.startswith("audio/")  # Sonos hides media source items otherwise
        assert root.children[0].thumbnail == "https://img/ouifm.jpeg"
        item_id = root.children[0].media_content_id
        assert (await async_resolve_media(hass, item_id, None)).url == attrs["stream_url"]
        registry = er.async_get(hass)
        sonos = registry.async_get_or_create("media_player", "sonos", "RINCON_1").entity_id
        vlc = registry.async_get_or_create("media_player", "vlc_telnet", "vlc_1").entity_id
        assert (await async_resolve_media(hass, item_id, sonos)).url == attrs["sonos_url"]
        assert (await async_resolve_media(hass, item_id, vlc)).url == attrs["stream_url"]

        assert await hass.config_entries.async_unload(entry.entry_id)
        assert DOMAIN not in hass.data


async def test_config_flow_creates_an_entry_with_the_suggested_urls(hass):
    catalog = [Stream("main", "Oüi FM", "1", None, "RADIO"), Stream("w80", "Oüi FM Rock 80's", "2", None, "WEBRADIO")]
    with (
        patch("custom_components.indesradios.config_flow.IndesClient.radio_hosts", AsyncMock(return_value=["www.ouifm.fr"])),
        patch("custom_components.indesradios.config_flow.IndesClient.streams", AsyncMock(return_value=catalog)),
        patch(
            "custom_components.indesradios.config_flow.IndesClient.suggest_stream_url",
            AsyncMock(side_effect=lambda label: "https://up/80s.mp3" if "80" in label else ""),
        ),
        patch("custom_components.indesradios.async_setup_entry", AsyncMock(return_value=True)),
    ):
        result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
        assert result["step_id"] == "user"
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_HOST: "www.ouifm.fr"})
        assert result["step_id"] == "streams"
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_STREAMS: ["main", "w80"]})
        assert result["step_id"] == "urls"
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {"Oüi FM": "https://up/ouifm.mp3", "Oüi FM Rock 80's": "https://up/80s.mp3"}
        )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Oüi FM"
    assert [s["url"] for s in result["data"][CONF_STREAMS]] == ["https://up/ouifm.mp3", "https://up/80s.mp3"]
    assert result["data"][CONF_PORT] == DEFAULT_PORT


def radio_entry(host: str, port: int, streams: list[dict] = STREAMS) -> MockConfigEntry:
    data = {CONF_HOST: host, CONF_STREAMS: streams, CONF_PORT: port}
    return MockConfigEntry(domain=DOMAIN, title=host, unique_id=host, data=data)


async def test_radios_share_the_relay_of_their_port_and_another_port_starts_another(socket_enabled, hass):
    shared, other = free_port(), free_port()
    hosts = [("www.ouifm.fr", shared), ("www.radioscoop.com", shared), ("www.vibration.fr", other)]
    entries = [radio_entry(host, port) for host, port in hosts]
    with patch("custom_components.indesradios.async_get_source_ip", AsyncMock(return_value="192.168.1.4")):
        for entry in entries:
            entry.add_to_hass(hass)
            assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        servers = hass.data[DOMAIN]
        assert sorted(servers) == sorted([shared, other]) and len(servers[shared].streams) == 2
        urls = sorted(s.attributes["stream_url"] for s in hass.states.async_all("sensor") if s.attributes.get("source_url"))
        assert [u.split("/")[2] for u in urls].count(f"192.168.1.4:{shared}") == 2

        assert await hass.config_entries.async_unload(entries[0].entry_id)
        assert shared in hass.data[DOMAIN]  # still used by the second radio
        for entry in entries[1:]:
            assert await hass.config_entries.async_unload(entry.entry_id)
        assert DOMAIN not in hass.data


async def test_a_busy_port_retries_the_setup(socket_enabled, hass):
    port = free_port()
    entry = radio_entry("www.ouifm.fr", port)
    entry.add_to_hass(hass)
    with patch("custom_components.indesradios.RelayServer.async_start", AsyncMock(side_effect=OSError(98, "Address in use"))):
        await hass.config_entries.async_setup(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_RETRY
    assert DOMAIN not in hass.data


async def test_options_flow_changes_the_relay_port(hass):
    entry = radio_entry("www.ouifm.fr", DEFAULT_PORT)
    entry.add_to_hass(hass)
    catalog = [Stream("main", "Oüi FM", "1", None, "RADIO")]
    with (
        patch("custom_components.indesradios.config_flow.IndesClient.streams", AsyncMock(return_value=catalog)),
        patch("custom_components.indesradios.async_setup_entry", AsyncMock(return_value=True)),
    ):
        result = await hass.config_entries.options.async_init(entry.entry_id)
        assert result["step_id"] == "streams"
        result = await hass.config_entries.options.async_configure(result["flow_id"], {CONF_STREAMS: ["main"], CONF_PORT: 8099})
        result = await hass.config_entries.options.async_configure(result["flow_id"], {"Oüi FM": "https://up/ouifm.mp3"})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options[CONF_PORT] == 8099
