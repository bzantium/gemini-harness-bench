"""TCP relay so task containers reach the local proxy: listens on the docker0 bridge address only
(not on any outside interface) and forwards to 127.0.0.1:<upstream> (default 4000).

    .cache/proxy-venv/bin/python bench/proxy/relay.py 172.17.0.1 4000

With TAP_DIR set it also writes every byte a client sends to TAP_DIR/<time>-<n>.bin: the raw HTTP
requests that analysis/capture_extract.py reads for agy, whose /gemini passthrough skips the proxy's
body logger. Used for the request capture only (see docs/method.md), never with a real key:
agy sends only the local proxy key.

    TAP_DIR=.cache/proxy/bodies/agy-tap .cache/proxy-venv/bin/python bench/proxy/relay.py 127.0.0.1 4002 4001
"""
import asyncio, itertools, os, sys, time

UPSTREAM = 4000
TAP_DIR = os.environ.get("TAP_DIR")
_n = itertools.count()


async def pipe(r, w, tap=None):
    try:
        while data := await r.read(65536):
            if tap:
                tap.write(data)
            w.write(data)
            await w.drain()
    except (ConnectionResetError, BrokenPipeError):
        pass
    finally:
        w.close()
        if tap:
            tap.close()


async def handle(cr, cw):
    try:
        ur, uw = await asyncio.open_connection("127.0.0.1", UPSTREAM)
    except OSError:
        cw.close()
        return
    tap = open(os.path.join(TAP_DIR, f"{time.time():.3f}-{next(_n):05d}.bin"), "wb") if TAP_DIR else None
    await asyncio.gather(pipe(cr, uw, tap), pipe(ur, cw))


async def main(host, port):
    server = await asyncio.start_server(handle, host, port)
    async with server:
        await server.serve_forever()


if __name__ == "__main__":
    if len(sys.argv) > 3:
        UPSTREAM = int(sys.argv[3])
    if TAP_DIR:
        os.makedirs(TAP_DIR, exist_ok=True)
    asyncio.run(main(sys.argv[1], int(sys.argv[2])))
