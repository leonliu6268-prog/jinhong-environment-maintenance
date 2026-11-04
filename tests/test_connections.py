import asyncio
import os
import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "services"))
from env_connection_guard import ConnectionPool, ManagedTCPProtocol


class Echo(ManagedTCPProtocol):
    def data_received(self, data):
        if self.touch(data):
            self.transport.write(data)


class ConnectionTests(unittest.IsolatedAsyncioTestCase):
    async def start(self, idle=0.15, total=8, per_peer=8):
        self.pool = ConnectionPool(idle, total, per_peer)
        loop = asyncio.get_running_loop()
        self.server = await loop.create_server(lambda: Echo(self.pool), "127.0.0.1", 0)
        self.port = self.server.sockets[0].getsockname()[1]
        self.writers = []

    async def connect(self):
        reader, writer = await asyncio.open_connection("127.0.0.1", self.port)
        self.writers.append(writer)
        return reader, writer

    async def asyncTearDown(self):
        for writer in getattr(self, "writers", []):
            writer.close()
            try:
                await writer.wait_closed()
            except (ConnectionResetError, BrokenPipeError):
                pass
        for protocol in tuple(getattr(getattr(self, "pool", None), "connections", [])):
            protocol.close("test teardown")
        if hasattr(self, "server"):
            self.server.close()
            await self.server.wait_closed()

    async def test_idle_client_releases_socket(self):
        await self.start()
        reader, _ = await self.connect()
        self.assertEqual(await asyncio.wait_for(reader.read(), 2), b"")
        self.assertEqual(len(self.pool.connections), 0)

    async def test_active_binary_client_survives_and_payload_is_unchanged(self):
        await self.start(idle=0.2)
        reader, writer = await self.connect()
        frame = b"\xc9\x03\x18" + bytes(24) + b"\x00\x20"
        for _ in range(8):
            writer.write(frame)
            await writer.drain()
            self.assertEqual(await asyncio.wait_for(reader.readexactly(len(frame)), 1), frame)
            await asyncio.sleep(0.04)
        self.assertEqual(len(self.pool.connections), 1)

    async def test_peer_half_close_releases_slot(self):
        await self.start()
        reader, writer = await self.connect()
        writer.write_eof()
        self.assertEqual(await asyncio.wait_for(reader.read(), 1), b"")
        self.assertEqual(len(self.pool.connections), 0)

    async def test_global_limit_rejects_new_client_without_dropping_active_one(self):
        await self.start(idle=1, total=1, per_peer=1)
        first, first_writer = await self.connect()
        second, _ = await self.connect()
        self.assertEqual(await asyncio.wait_for(second.read(), 1), b"")
        first_writer.write(b"active")
        self.assertEqual(await asyncio.wait_for(first.readexactly(6), 1), b"active")
        self.assertEqual(len(self.pool.connections), 1)

    async def test_per_peer_limit_and_reconnect_after_close(self):
        await self.start(idle=1, total=3, per_peer=1)
        first, writer = await self.connect()
        second, _ = await self.connect()
        self.assertEqual(await asyncio.wait_for(second.read(), 1), b"")
        writer.write_eof()
        await asyncio.wait_for(first.read(), 1)
        third, third_writer = await self.connect()
        third_writer.write(b"ok")
        self.assertEqual(await asyncio.wait_for(third.readexactly(2), 1), b"ok")

    async def test_repeated_connections_do_not_accumulate(self):
        await self.start(idle=1)
        fd_count_before = len(os.listdir("/proc/self/fd")) if os.path.isdir("/proc/self/fd") else None
        for _ in range(150):
            reader, writer = await self.connect()
            writer.write_eof()
            await asyncio.wait_for(reader.read(), 1)
            writer.close()
            await writer.wait_closed()
        self.assertEqual(len(self.pool.connections), 0)
        await asyncio.sleep(0)
        if fd_count_before is not None:
            self.assertLessEqual(len(os.listdir("/proc/self/fd")), fd_count_before)


class ConfigurationTests(unittest.TestCase):
    def test_unsafe_or_nonfinite_limits_are_rejected(self):
        for arguments in ((0, 8, 8), (float("nan"), 8, 8), (300, 300, 32), (300, 8, 9)):
            with self.subTest(arguments=arguments), self.assertRaises(ValueError):
                ConnectionPool(*arguments)


if __name__ == "__main__":
    unittest.main()
