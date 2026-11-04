"""Build a reviewable patched copy; never writes to the production path."""
import argparse
import ast
import hashlib
import pathlib


BASE_SHA256 = "d224d2fd0bb0c11c162273b551fb294a8560a33ef2c80a96aa7cf9d7e1296c38"


def replace_once(source, old, new):
    if source.count(old) != 1:
        raise ValueError("Expected exactly one integration anchor: " + old[:80])
    return source.replace(old, new, 1)


def patch_source(source):
    source = replace_once(source, "from queue import Queue", "from queue import Queue, Empty")
    source = replace_once(
        source, "from typing import Optional",
        "from typing import Optional\nfrom env_connection_guard import (\n"
        "    ConnectionPool, ManagedTCPProtocol, enable_keepalive,\n)"
    )
    source = replace_once(source, "class MyTCPHandler(asyncio.Protocol):",
                          "class MyTCPHandler(ManagedTCPProtocol):")
    source = replace_once(
        source, "    def connection_made(self, transport) -> None:\n",
        "    def connection_made(self, transport) -> None:\n"
        "        super().connection_made(transport)\n"
        "        if not self.accepted:\n            return\n"
    )
    source = replace_once(
        source, "    def connection_lost(self, exc: Optional[Exception]) -> None:\n",
        "    def connection_lost(self, exc: Optional[Exception]) -> None:\n"
        "        super().connection_lost(exc)\n"
    )
    source = replace_once(
        source, "    def data_received(self, data: bytes) -> None:\n",
        "    def data_received(self, data: bytes) -> None:\n"
        "        if not self.touch(data):\n            return\n"
    )
    source = replace_once(
        source, "    server = await loop.create_server(lambda: MyTCPHandler(), HOST, PORT)",
        "    pool = ConnectionPool.from_environment()\n"
        "    logger.info(\"Environment TCP limits: idle={}s total={} per_peer={}\",\n"
        "                pool.idle_seconds, pool.max_connections, pool.max_per_peer)\n"
        "    server = await loop.create_server(lambda: MyTCPHandler(pool), HOST, PORT)"
    )
    start = source.index("async def led_client():")
    end = source.index("\n\nif __name__ == '__main__':", start)
    source = source[:start] + '''async def led_client():
    while True:
        led_writer = None
        try:
            led_reader, led_writer = await asyncio.wait_for(
                asyncio.open_connection(LED_SERVER_IP, LED_SERVER_PORT), timeout=10
            )
            enable_keepalive(led_writer.transport)
            while not led_writer.is_closing() and not led_reader.at_eof():
                try:
                    led_message = LED_MSG_QUEUE.get_nowait()
                except Empty:
                    await asyncio.sleep(0.2)
                    continue
                if led_message:
                    led_writer.write(led_message)
                    await asyncio.wait_for(led_writer.drain(), timeout=5)
        except Exception as error:
            logger.error("Led connection error: {}", error)
        finally:
            if led_writer is not None:
                led_writer.close()
                try:
                    await asyncio.wait_for(led_writer.wait_closed(), timeout=2)
                except Exception:
                    led_writer.transport.abort()
        await asyncio.sleep(3)
''' + source[end:]
    ast.parse(source)
    return source


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=pathlib.Path)
    parser.add_argument("destination", type=pathlib.Path)
    args = parser.parse_args()
    raw = args.source.read_bytes()
    if hashlib.sha256(raw).hexdigest() != BASE_SHA256:
        raise SystemExit("Production baseline changed: re-review before patching")
    if args.source.resolve() == args.destination.resolve() or args.destination.exists():
        raise SystemExit("Destination must be a new staging file")
    patched = patch_source(raw.decode("utf-8").replace("\r\n", "\n"))
    args.destination.write_text(patched, encoding="utf-8", newline="\n")
    print("STAGED=" + str(args.destination))


if __name__ == "__main__":
    main()
