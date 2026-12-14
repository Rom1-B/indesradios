"""Entry setup, sensors, media source and config flow, with the remote APIs mocked."""

import socket
from unittest.mock import AsyncMock, patch

from homeassistant.components.media_source import async_browse_media, async_resolve_media
from homeassistant.config_entries import SOURCE_USER
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.indesradios.api import Stream
from custom_components.indesradios.const import CONF_HOST, CONF_STREAMS, DOMAIN

STREAMS = [
    {"id": "main", "label": "Oüi FM", "id_mds": "1", "image": None, "url": "https://up/ouifm.mp3"},
    {"id": "w80", "label": "Oüi FM Rock 80's", "id_mds": "2", "image": None, "url": ""},
]


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


async def test_setup_creates_a_sensor_and_a_media_item_per_relayed_stream(socket_enabled, hass):
    port = free_port()
    entry = MockConfigEntry(domain=DOMAIN, title="Oüi FM", data={CONF_HOST: "www.ouifm.fr", CONF_STREAMS: STREAMS})
    entry.add_to_hass(hass)
    with (
        patch("custom_components.indesradios.DEFAULT_PORT", port),
        patch("custom_components.indesradios.async_get_source_ip", AsyncMock(return_value="192.168.1.4")),
    ):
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
        resolved = await async_resolve_media(hass, root.children[0].media_content_id, None)
        assert resolved.url == attrs["stream_url"]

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
