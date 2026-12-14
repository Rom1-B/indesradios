"""Pure helpers, no Home Assistant import: ICY metadata injection, latest title pick, stream URL ranking."""

from __future__ import annotations

import unicodedata
from collections.abc import Iterable, Iterator

METAINT = 16000


def icy_block(text: str | None) -> bytes:
    """ICY metadata block: length byte (in 16-byte units) then padded `StreamTitle='...';`, or a single zero byte.
    No StreamUrl cover: a Sonos ignores it (tried 2026-12-13, no artwork in HA)."""
    if text is None:
        return b"\0"
    # A straight quote would end the quoted value early: use the typographic apostrophe instead.
    payload = f"StreamTitle='{text.replace(chr(39), chr(0x2019))}';".encode()[: 255 * 16]
    padded = payload + b"\0" * (-len(payload) % 16)
    return bytes([len(padded) // 16]) + padded


class IcyInjector:
    """Interleaves a metadata block every METAINT audio bytes, repeating the current title in each one:
    a Sonos keeps the first title when later blocks are empty."""

    def __init__(self, metaint: int = METAINT) -> None:
        self.metaint = metaint
        self._count = 0

    def feed(self, chunk: bytes, title: str | None) -> Iterator[bytes]:
        while chunk:
            part, chunk = chunk[: self.metaint - self._count], chunk[self.metaint - self._count :]
            yield part
            self._count += len(part)
            if self._count == self.metaint:
                yield icy_block(title)
                self._count = 0


def format_title(artist: str | None, title: str | None) -> str | None:
    """`Artist - Title`, artist in title case (the API sends it upper-cased); Sonos splits on ` - `."""
    artist = (artist or "").strip()
    title = (title or "").strip()
    if not title:
        return None
    return f"{artist.title()} - {title}" if artist else title


def stream_title(artist: str | None, title: str | None, station: str) -> str:
    """ICY title in the `TYPE=SNG|TITLE ..|ARTIST ..|ALBUM ..` form, which Sonos (soco) parses into title, artist and album,
    the album carrying the station name; the station name alone between songs."""
    title = (title or "").strip()
    if not title:
        return station
    fields = {"TITLE": title, "ARTIST": (artist or "").strip().title(), "ALBUM": station}
    return "TYPE=SNG|" + "|".join(f"{k} {v.replace('|', '/')}" for k, v in fields.items() if v)


def latest_diffusion(items: Iterable[dict]) -> dict | None:
    """Most recent TitleDiffusion by timestamp: the API does not always return the latest one first."""
    items = [i for i in items if i.get("timestamp") and i.get("title")]
    return max(items, key=lambda i: i["timestamp"], default=None)


def ascii_fold(name: str) -> str:
    """Name without accents (`Oüi FM` becomes `Oui FM`), as directories usually spell it."""
    return unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode()


def normalize(name: str) -> str:
    """Lower-case ASCII name without accents or punctuation, for matching labels across directories."""
    return " ".join("".join(c if c.isalnum() else " " for c in ascii_fold(name).lower()).split())


def best_station(label: str, stations: Iterable[dict]) -> dict | None:
    """Radio Browser station whose normalized name equals the label's, else the most voted one containing it."""
    wanted = normalize(label)
    candidates = [s for s in stations if s.get("url_resolved") and s.get("lastcheckok")]
    exact = [s for s in candidates if normalize(s.get("name", "")) == wanted]
    pool = exact or [s for s in candidates if wanted in normalize(s.get("name", ""))]
    return max(pool, key=lambda s: s.get("votes", 0), default=None)
