"""Pure helpers: ICY injection, latest title pick, Radio Browser matching."""

from custom_components.indesradios.icy import (
    IcyInjector,
    best_station,
    format_title,
    icy_block,
    latest_diffusion,
    normalize,
    stream_title,
)


def parse_icy(data: bytes, metaint: int) -> tuple[bytes, list[str | None]]:
    """Split an ICY stream back into audio and the metadata texts (None for empty blocks)."""
    audio, metas, i = b"", [], 0
    while i < len(data):
        audio += data[i : i + metaint]
        i += metaint
        if i >= len(data):
            break
        n = data[i] * 16
        metas.append(data[i + 1 : i + 1 + n].rstrip(b"\0").decode() or None)
        i += 1 + n
    return audio, metas


def test_icy_block_pads_to_16_bytes_and_escapes_quotes():
    block = icy_block("Guns N' Roses - Patience")
    assert (len(block) - 1) % 16 == 0 and block[0] == (len(block) - 1) // 16
    assert block[1:].rstrip(b"\0").decode() == "StreamTitle='Guns N’ Roses - Patience';"
    assert icy_block(None) == b"\0"


def test_injector_keeps_audio_intact_and_repeats_the_current_title_in_every_block():
    audio = bytes(range(256)) * 300  # 76800 bytes, 4 full blocks of 16000
    injector = IcyInjector(16000)
    out = b"".join(
        b for i in range(0, len(audio), 4096) for b in injector.feed(audio[i : i + 4096], "A - 1" if i < 40000 else "B - 2")
    )
    got_audio, metas = parse_icy(out, 16000)
    assert got_audio == audio
    assert metas == ["StreamTitle='A - 1';", "StreamTitle='A - 1';", "StreamTitle='B - 2';", "StreamTitle='B - 2';"]


def test_format_title_title_cases_the_upper_case_artist():
    assert format_title("GREEN DAY", "Wake Me Up When September Ends") == "Green Day - Wake Me Up When September Ends"
    assert format_title(None, "Jingle") == "Jingle"
    assert format_title("X", "  ") is None


def test_stream_title_puts_the_station_in_the_album_and_strips_separators():
    assert stream_title("AC/DC", "Back In Black", "Oüi FM") == "TYPE=SNG|TITLE Back In Black|ARTIST Ac/Dc|ALBUM Oüi FM"
    assert stream_title(None, "Jingle | promo", "Oüi FM") == "TYPE=SNG|TITLE Jingle / promo|ALBUM Oüi FM"
    assert stream_title("X", "", "Oüi FM Rock 80's") == "Oüi FM Rock 80's"


def test_latest_diffusion_picks_the_most_recent_timestamp_whatever_the_order():
    items = [
        {"timestamp": "2026-12-13T14:57:16.156Z", "title": {"title": "HUSH"}},
        {"timestamp": "2026-12-13T15:00:51.744Z", "title": {"title": "Wake Me Up"}},
        {"timestamp": "2026-12-13T14:54:16.933Z", "title": {"title": "96 TEARS"}},
    ]
    assert latest_diffusion(items)["title"]["title"] == "Wake Me Up"
    assert latest_diffusion([]) is None


def test_best_station_prefers_the_exact_accent_free_name_then_votes():
    stations = [
        {"name": "OUI FM ROCK 80's", "url_resolved": "https://a/80s.mp3", "lastcheckok": 1, "votes": 721},
        {"name": "OUI FM ROCK 80's (backup)", "url_resolved": "https://b/80s.mp3", "lastcheckok": 1, "votes": 9999},
        {"name": "Oüi FM Rock 80's", "url_resolved": "https://c/broken.mp3", "lastcheckok": 0, "votes": 5},
    ]
    assert normalize("Oüi FM Rock 80's") == "oui fm rock 80 s"
    assert best_station("Oüi FM Rock 80's", stations)["url_resolved"] == "https://a/80s.mp3"
    assert best_station("Oüi FM Rock 70's", stations) is None
