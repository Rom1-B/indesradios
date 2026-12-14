# 📻 Les Indés Radios for Home Assistant

[![HACS Custom](https://img.shields.io/badge/HACS-Custom-41BDF5.svg)](https://hacs.xyz/docs/faq/custom_repositories/)
[![Release](https://img.shields.io/github/v/release/Rom1-B/indesradios)](https://github.com/Rom1-B/indesradios/releases)
[![CI](https://github.com/Rom1-B/indesradios/actions/workflows/ci.yml/badge.svg)](https://github.com/Rom1-B/indesradios/actions/workflows/ci.yml)
[![Coverage](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/Rom1-B/indesradios/badges/coverage-python.json)](https://github.com/Rom1-B/indesradios/actions/workflows/ci.yml)
[![License](https://img.shields.io/github/license/Rom1-B/indesradios)](LICENSE)

Custom integration that relays the public streams of the Les Indés Radios stations (OUI FM and 70+ independent French radios, main programs and webradios) with the now-playing title injected as ICY metadata, which the station's own stream does not carry.
Sonos players get it in the `TYPE=SNG|TITLE ..|ARTIST ..|ALBUM <station>` form, so they show the title, the artist and the station as album; any other player reading ICY metadata (VLC, Music Assistant, ...) gets `Artist - Title`.

Not affiliated with Les Indés Radios or its stations.

## ✨ What it provides

- A relay on a port of the HA host (8098 by default, set per radio in its options), reachable from private network addresses only, one URL per stream: `http://<ha-ip>:<port>/<entry_id>/<stream_id>.mp3`.
  Players must reach that port: on a Docker install without host networking, publish it.
- A now-playing sensor per stream (`Artist - Title`, cover as entity picture), refreshed every 15 s only while someone listens through the relay; attributes `stream_url`, `sonos_url` (with the `x-rincon-mp3radio://` prefix Sonos needs to read titles) and `source_url`.
- The sensor changes 10 s after the title is injected into the stream, since a Sonos shows the title only when it plays that part of its buffer (11 s measured on a One SL): a card showing the sensor's cover next to the player's title changes both together.
- A media source listing the relayed streams.

## 📦 Installation

[![Open in HACS](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=Rom1-B&repository=indesradios&category=integration)

1. In HACS, add `https://github.com/Rom1-B/indesradios` as a custom repository (category Integration), then install "Les Indés Radios".
2. Restart Home Assistant.
3. Add the integration, pick a radio, its streams, and check the public stream URL suggested for each:

[![Add integration](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=indesradios)

Manual install: copy `custom_components/indesradios/` to `/homeassistant/custom_components/` and restart Home Assistant.

## ⚙️ How it works

- Catalog and titles come from the GraphQL API every radio site serves at `https://<radio-host>/graphql` (`RadiosHosts`, `Radiostreams`, `Webradios`, `TitleDiffusions`); it is undocumented and may change.
- The stations' own stream URLs (`streams.lesindesradios.fr`) refuse calls outside their websites, so the relay uses the public stream URLs listed by Radio Browser, matched by name and editable in the config flow.
- The relay is its own asyncio server answering raw HTTP/1.0 like an Icecast server, not an HA view, so it never goes through remote access.
- HA's Sonos integration only starts Radio Browser media sources as radios, so the media source hands a Sonos target the `x-rincon-mp3radio://` URL (the sensor's `sonos_url`, also usable as a `custom:sonos-card` custom favorite) and any other player the plain `stream_url`.
- Sonos players are recognized by their `User-Agent` header.

## 🛠️ Development

```bash
pip install -r requirements-dev.txt
pytest
ruff check . && ruff format .
```

`prototype/` holds the standalone relay scripts used to validate the approach on a Sonos.
