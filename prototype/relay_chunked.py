"""Prototype variant: same ICY relay served by aiohttp.web (chunked HTTP/1.1 response, as an HA view would send it)."""
import asyncio
import sys

import aiohttp
from aiohttp import web

STREAM_URL = "https://ouifm.ice.infomaniak.ch/ouifm-high.mp3"
METAINT = 16000


async def handle(request: web.Request) -> web.StreamResponse:
    want_meta = request.headers.get("Icy-MetaData") == "1"
    print(f"client {request.remote} {request.method} v{request.version} icy={want_meta}", flush=True)
    headers = {"Content-Type": "audio/mpeg", "icy-name": "OUI FM chunked"}
    if want_meta:
        headers["icy-metaint"] = str(METAINT)
    resp = web.StreamResponse(headers=headers)
    await resp.prepare(request)
    if request.method == "HEAD":
        return resp
    count = 0
    sent = False
    async with request.app["session"].get(STREAM_URL) as upstream:
        async for chunk in upstream.content.iter_chunked(4096):
            while chunk:
                if not want_meta:
                    await resp.write(chunk)
                    break
                part, chunk = chunk[: METAINT - count], chunk[METAINT - count :]
                await resp.write(part)
                count += len(part)
                if count == METAINT:
                    payload = b"StreamTitle='Test - Relais chunked';"
                    payload += b"\0" * (-len(payload) % 16)
                    await resp.write(b"\0" if sent else bytes([len(payload) // 16]) + payload)
                    sent, count = True, 0
    return resp


async def main(port: int) -> None:
    app = web.Application()
    app["session"] = aiohttp.ClientSession()
    app.router.add_route("*", "/ouifm", handle)
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", port).start()
    print(f"chunked relay on port {port}", flush=True)
    await asyncio.Event().wait()


if __name__ == "__main__":
    import logging

    logging.basicConfig(level=logging.DEBUG)
    asyncio.run(main(int(sys.argv[1]) if len(sys.argv) > 1 else 8099))
