import ast
import asyncio
import pathlib
from queue import Queue, Empty
import sys
import types
import unittest
from unittest.mock import Mock

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "tools"))
from prepare_patch import patch_source


# An anonymized integration fixture, containing no site addresses or data.
LEGACY = '''import asyncio
from queue import Queue
from typing import Optional
class MyTCPHandler(asyncio.Protocol):
    def connection_made(self, transport) -> None:
        self.transport = transport
    def connection_lost(self, exc: Optional[Exception]) -> None:
        pass
    def data_received(self, data: bytes) -> None:
        recv_data = data
async def tcp_server():
    loop = asyncio.get_event_loop()
    server = await loop.create_server(lambda: MyTCPHandler(), HOST, PORT)
async def led_client():
    pass

if __name__ == '__main__':
    pass
'''


class Writer:
    def __init__(self):
        self.closed = asyncio.Event()
        self.transport = self
        self.writes = []

    def is_closing(self):
        return self.closed.is_set()

    def write(self, data):
        self.writes.append(data)

    async def drain(self):
        raise ConnectionResetError("simulated LED disconnect")

    def close(self):
        self.closed.set()

    async def wait_closed(self):
        pass

    def abort(self):
        self.closed.set()


class LedCleanupTests(unittest.IsolatedAsyncioTestCase):
    async def create_led_task(self, messages):
        writer = Writer()
        async def open_connection(*args):
            return types.SimpleNamespace(at_eof=lambda: False), writer
        queue = Queue()
        for message in messages:
            queue.put(message)
        namespace = {
            "asyncio": types.SimpleNamespace(open_connection=open_connection,
                wait_for=asyncio.wait_for, sleep=asyncio.sleep),
            "logger": Mock(), "LED_MSG_QUEUE": queue,
            "LED_SERVER_IP": "localhost", "LED_SERVER_PORT": 0,
            "enable_keepalive": lambda transport: None, "Empty": Empty,
        }
        tree = ast.parse(patch_source(LEGACY))
        led = next(node for node in tree.body if isinstance(node, ast.AsyncFunctionDef)
                   and node.name == "led_client")
        exec(compile(ast.Module(body=[led], type_ignores=[]), "staged_led", "exec"), namespace)
        return asyncio.create_task(namespace["led_client"]()), writer

    async def test_disconnect_closes_writer(self):
        task, writer = await self.create_led_task([b"binary payload"])
        try:
            await asyncio.wait_for(writer.closed.wait(), 1)
            self.assertEqual(writer.writes, [b"binary payload"])
        finally:
            # Python 3.10 wait_for has a cancellation/completion race. Let
            # the already-tested cleanup complete before cancelling the loop.
            await asyncio.sleep(0.05)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await asyncio.wait_for(task, 2)

    async def test_empty_queue_does_not_block_and_cancellation_closes_writer(self):
        task, writer = await self.create_led_task([])
        await asyncio.sleep(0.05)
        self.assertFalse(writer.closed.is_set())
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await asyncio.wait_for(task, 1)
        self.assertTrue(writer.closed.is_set())


if __name__ == "__main__":
    unittest.main()
