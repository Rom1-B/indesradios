"""Config flow: pick a radio, its streams (main program, webradios), then check the public stream URL of each."""

from __future__ import annotations

import asyncio
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from . import entry_port, entry_streams
from .api import IndesApiError, IndesClient, Stream
from .const import CONF_HOST, CONF_PORT, CONF_STREAMS, DEFAULT_PORT, DOMAIN


class StreamsMixin:
    """Shared `streams` and `urls` steps of the config and options flows."""

    host: str
    catalog: list[Stream]
    chosen: list[Stream]
    current: dict[str, str]
    port: int

    def _client(self) -> IndesClient:
        return IndesClient(async_get_clientsession(self.hass))

    def _streams_form(self, errors: dict[str, str] | None = None) -> ConfigFlowResult:
        options = [SelectOptionDict(value=s.id, label=s.label) for s in self.catalog]
        default = [s.id for s in self.catalog if s.id in self.current] or [self.catalog[0].id]
        schema = vol.Schema(
            {
                vol.Required(CONF_STREAMS, default=default): SelectSelector(
                    SelectSelectorConfig(options=options, multiple=True, mode=SelectSelectorMode.LIST)
                ),
                # Shared by the radios using the same port; another port starts another relay server.
                vol.Required(CONF_PORT, default=self.port): vol.All(
                    NumberSelector(NumberSelectorConfig(min=1024, max=65535, mode=NumberSelectorMode.BOX)), vol.Coerce(int)
                ),
            }
        )
        return self.async_show_form(step_id="streams", data_schema=schema, errors=errors or {})

    async def async_step_streams(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is None:
            return self._streams_form()
        self.chosen = [s for s in self.catalog if s.id in user_input[CONF_STREAMS]]
        self.port = user_input[CONF_PORT]
        if not self.chosen:
            return self._streams_form({"base": "no_stream"})
        return await self.async_step_urls()

    async def async_step_urls(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is None:
            client = self._client()
            missing = [s for s in self.chosen if s.id not in self.current]
            found = await asyncio.gather(*(client.suggest_stream_url(s.label) for s in missing))
            defaults = {**self.current, **{s.id: url for s, url in zip(missing, found, strict=True)}}
            schema = vol.Schema(
                {
                    vol.Optional(s.label, description={"suggested_value": defaults.get(s.id, "")}): TextSelector(
                        TextSelectorConfig(type=TextSelectorType.URL)
                    )
                    for s in self.chosen
                }
            )
            return self.async_show_form(step_id="urls", data_schema=schema)
        streams = [
            {"id": s.id, "label": s.label, "id_mds": s.id_mds, "image": s.image, "url": (user_input.get(s.label) or "").strip()}
            for s in self.chosen
        ]
        return self._finish(streams)

    def _finish(self, streams: list[dict]) -> ConfigFlowResult:
        raise NotImplementedError


class IndesRadiosConfigFlow(StreamsMixin, ConfigFlow, domain=DOMAIN):
    """One entry per radio."""

    VERSION = 1

    def __init__(self) -> None:
        self.current = {}
        self.port = DEFAULT_PORT

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            self.host = user_input[CONF_HOST]
            await self.async_set_unique_id(self.host)
            self._abort_if_unique_id_configured()
            try:
                self.catalog = await self._client().streams(self.host)
            except IndesApiError:
                errors["base"] = "cannot_connect"
            else:
                if self.catalog:
                    return await self.async_step_streams()
                errors["base"] = "no_stream"
        try:
            hosts = await self._client().radio_hosts()
        except IndesApiError:
            return self.async_abort(reason="cannot_connect")
        options = [SelectOptionDict(value=h, label=h.removeprefix("www.")) for h in hosts]
        schema = vol.Schema(
            {vol.Required(CONF_HOST): SelectSelector(SelectSelectorConfig(options=options, mode=SelectSelectorMode.DROPDOWN))}
        )
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)

    def _finish(self, streams: list[dict]) -> ConfigFlowResult:
        main = next((s.label for s in self.catalog if s.type == "RADIO"), self.host.removeprefix("www."))
        return self.async_create_entry(title=main, data={CONF_HOST: self.host, CONF_STREAMS: streams, CONF_PORT: self.port})

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return IndesRadiosOptionsFlow()


class IndesRadiosOptionsFlow(StreamsMixin, OptionsFlow):
    """Change the selected streams, their URLs or the relay port."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        self.host = self.config_entry.data[CONF_HOST]
        self.current = {s["id"]: s["url"] for s in entry_streams(self.config_entry)}
        self.port = entry_port(self.config_entry)
        try:
            self.catalog = await self._client().streams(self.host)
        except IndesApiError:
            return self.async_abort(reason="cannot_connect")
        return await self.async_step_streams()

    def _finish(self, streams: list[dict]) -> ConfigFlowResult:
        return self.async_create_entry(data={CONF_STREAMS: streams, CONF_PORT: self.port})
