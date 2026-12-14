"""Prototype: relay the OUI FM stream and inject the now-playing title as ICY metadata.

usage: python3 relay.py [port]   then play http://<this-host>:<port>/ouifm on a Sonos (x-rincon-mp3radio://...).
Validates that a Sonos displays titles injected by the relay before building the HA integration.
"""
import asyncio
import sys

import aiohttp

STREAM_URL = "https://ouifm.ice.infomaniak.ch/ouifm-high.mp3"
GRAPHQL_URL = "https://www.ouifm.fr/graphql"
MDS_ID = "2174546520932614531"
QUERY = 'query { TitleDiffusions(radioStreamId: "%s", size: 1) { timestamp title { title artist coverUrl } } }' % MDS_ID
METAINT = 16000
POLL_SECONDS = 15

now_playing = {"text": "OUI FM"}


async def poll_titles(session: aiohttp.ClientSession) -> None:
    while True:
        try:
            async with session.post(GRAPHQL_URL, json={"query": QUERY}, timeout=aiohttp.ClientTimeout(total=10)) as resp:
                items = (await resp.json())["data"]["TitleDiffusions"]
            if items:
                t = items[0]["title"]
                text = f"{t['artist'].title()} - {t['title']}"
                if text != now_playing["text"]:
                    now_playing["text"] = text
                    print("now playing:", text, flush=True)
        except Exception as err:  # keep polling on transient API errors
            print("poll error:", err, flush=True)
        await asyncio.sleep(POLL_SECONDS)


def icy_block(text: str) -> bytes:
    payload = f"StreamTitle='{text.replace(chr(39), ' ')}';".encode()
    padded = payload + b"\0" * (-len(payload) % 16)
    return bytes([len(padded) // 16]) + padded


async def handle(session: aiohttp.ClientSession, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    """Raw HTTP/1.0 response (no chunked encoding), as Icecast servers send it."""
    peer = writer.get_extra_info("peername")
    try:
        head = (await reader.readuntil(b"\r\n\r\n")).decode(errors="replace")
        lines = head.split("\r\n")
        method = lines[0].split(" ")[0]
        req_headers = {k.strip().lower(): v.strip() for k, _, v in (l.partition(":") for l in lines[1:] if ":" in l)}
        want_meta = req_headers.get("icy-metadata") == "1"
        print(f"client {peer} {lines[0]} icy={want_meta} ua={req_headers.get('user-agent')}", flush=True)
        out = ["HTTP/1.0 200 OK", "Content-Type: audio/mpeg", "icy-name: OUI FM", "icy-br: 128", "Cache-Control: no-cache"]
        if want_meta:
            out.append(f"icy-metaint: {METAINT}")
        writer.write(("\r\n".join(out) + "\r\n\r\n").encode())
        await writer.drain()
        if method == "HEAD":
            return
        sent_text = None
        count = 0
        async with session.get(STREAM_URL, headers={"User-Agent": "Mozilla/5.0"}) as upstream:
            async for chunk in upstream.content.iter_chunked(4096):
                while chunk:
                    if not want_meta:
                        writer.write(chunk)
                        break
                    room = METAINT - count
                    part, chunk = chunk[:room], chunk[room:]
                    writer.write(part)
                    count += len(part)
                    if count == METAINT:
                        text = now_playing["text"]
                        writer.write(icy_block(text) if text != sent_text else b"\0")
                        sent_text = text
                        count = 0
                await writer.drain()
    except (ConnectionError, asyncio.IncompleteReadError) as err:
        print(f"client {peer} gone: {err!r}", flush=True)
    finally:
        writer.close()


async def main(port: int) -> None:
    session = aiohttp.ClientSession()
    for candidate in range(port, port + 10):
        try:
            await asyncio.start_server(lambda r, w: handle(session, r, w), "0.0.0.0", candidate)
            print(f"relay on port {candidate}", flush=True)
            break
        except OSError:
            continue
    await poll_titles(session)


if __name__ == "__main__":
    asyncio.run(main(int(sys.argv[1]) if len(sys.argv) > 1 else 8099))
