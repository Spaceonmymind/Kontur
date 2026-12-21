"""Demo-only HTTPS CONNECT relay. Upstream TLS is verified by the worker."""

import asyncio
import socket
import json
import time

ALLOWED = {b"polza.ai:443", b"api.polza.ai:443"}


# Both directions can be idle until a non-streaming analysis completes.
IDLE_SECONDS = 390


async def copy(source, destination, activity=None):
    # A request can be silent in one direction while the other carries SSE.
    if activity is None:
        activity = {"last": time.monotonic()}
    while True:
        remaining = IDLE_SECONDS - (time.monotonic() - activity["last"])
        if remaining <= 0:
            return "idle"
        try:
            data = await asyncio.wait_for(source.read(65536), timeout=remaining)
        except TimeoutError:
            continue
        except OSError as exc:
            return "read_" + type(exc).__name__
        if not data:
            return "eof"
        activity["last"] = time.monotonic()
        try:
            destination.write(data)
            await asyncio.wait_for(destination.drain(), timeout=10)
        except OSError as exc:
            return "write_" + type(exc).__name__


async def handle(reader, writer):
    remote = None
    tasks = set()
    try:
        headers = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), timeout=5)
        parts = headers.split(b"\r\n", 1)[0].split(b" ")
        if (len(parts) != 3 or parts[0] != b"CONNECT" or parts[1] not in ALLOWED
                or parts[2] not in {b"HTTP/1.0", b"HTTP/1.1"}):
            writer.write(b"HTTP/1.1 403 Forbidden\r\nConnection: close\r\n\r\n")
            await writer.drain()
            return
        host = parts[1].decode("ascii").split(":")[0]
        try:
            incoming, remote = await asyncio.wait_for(asyncio.open_connection(host, 443), timeout=8)
        except (OSError, TimeoutError):
            writer.write(b"HTTP/1.1 502 Bad Gateway\r\nConnection: close\r\n\r\n")
            await writer.drain()
            return
        writer.write(b"HTTP/1.1 200 Connection Established\r\n\r\n")
        await writer.drain()
        started = time.monotonic()
        activity = {"last": started}
        tasks = {
            asyncio.create_task(copy(reader, remote, activity), name="worker_to_upstream"),
            asyncio.create_task(copy(incoming, writer, activity), name="upstream_to_worker"),
        }
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        now = time.monotonic()
        print(json.dumps(dict(event="tunnel_closed", duration_ms=round((now-started)*1000),
                              idle_ms=round((now-activity["last"])*1000),
                              ended={task.get_name(): task.result() for task in done})), flush=True)
    except (OSError, TimeoutError, asyncio.IncompleteReadError, asyncio.LimitOverrunError):
        pass
    finally:
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
        if remote:
            remote.close()
        writer.close()


async def main():
    address = socket.gethostbyname("polza-egress-internal")
    server = await asyncio.start_server(handle, address, 8080, limit=8192, backlog=16)
    async with server:
        await server.serve_forever()


if __name__ == "__main__":
    asyncio.run(main())
