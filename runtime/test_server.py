import asyncio
import json
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

from websockets.asyncio.server import serve
from websockets.asyncio.client import connect
from server import CompilerServer, health


def fake_runtime(root: Path, code: str):
    # Test protocol, PTY and resource handling without pretending Python is Alif.
    return [sys.executable, "-u", "-c", code]


class ProtocolTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.compiler = CompilerServer(fake_runtime)
        self.server = await serve(self.compiler.handler, "127.0.0.1", 0, process_request=health)
        self.url = f"ws://127.0.0.1:{self.server.sockets[0].getsockname()[1]}"

    async def asyncTearDown(self):
        self.server.close()
        await self.server.wait_closed()

    @staticmethod
    async def receive_until(ws, predicate):
        messages = []
        while True:
            message = json.loads(await asyncio.wait_for(ws.recv(), 5))
            messages.append(message)
            if predicate(message):
                return messages

    async def test_interactive_utf8(self):
        async with connect(self.url) as ws:
            await ws.send(json.dumps({"type": "run", "code": 'print("أهلاً", flush=True); print(input("ادخل: "), flush=True)'}))
            first = await self.receive_until(ws, lambda m: "ادخل:" in m.get("text", ""))
            await ws.send(json.dumps({"type": "input", "text": "اختبار"}))
            rest = await self.receive_until(ws, lambda m: m["type"] == "done")
            output = "".join(m.get("text", "") for m in first + rest if m["type"] == "output")
            self.assertIn("أهلاً", output)
            self.assertIn("اختبار", output)
            self.assertEqual(output.count("اختبار"), 1)  # No terminal echo.

    async def test_errors(self):
        async with connect(self.url) as ws:
            await ws.send(json.dumps({"type": "run", "code": "raise ValueError('test')"}))
            messages = await self.receive_until(ws, lambda m: m["type"] == "done")
            self.assertTrue(any(m["type"] == "error" and "ValueError" in m["text"] for m in messages))

    async def test_bounds(self):
        async with connect(self.url) as ws:
            await ws.send(json.dumps({"type": "run", "code": " " * 100}))
            messages = await self.receive_until(ws, lambda m: m["type"] == "done")
            self.assertTrue(any(m["type"] == "error" for m in messages))
            with patch("server.MAX_OUTPUT", 1000):
                await ws.send(json.dumps({"type": "run", "code": "print('x' * 10000)"}))
                messages = await self.receive_until(ws, lambda m: m["type"] == "done")
                self.assertTrue(any("الحد الأقصى للمخرجات" in m.get("text", "") for m in messages))

    async def test_disconnect_kills(self):
        async with connect(self.url) as ws:
            await ws.send(json.dumps({"type": "run", "code": "import time; print('ready'); time.sleep(60)"}))
            await self.receive_until(ws, lambda m: "ready" in m.get("text", ""))
        for _ in range(100):
            if self.compiler.running == 0:
                break
            await asyncio.sleep(.02)
        self.assertEqual(self.compiler.running, 0)

    async def test_timeout(self):
        async with connect(self.url) as ws:
            with patch("server.WALL_SECONDS", .15):
                await ws.send(json.dumps({"type": "run", "code": "import time; time.sleep(60)"}))
                messages = await self.receive_until(ws, lambda m: m["type"] == "done")
                self.assertTrue(any("المهلة" in m.get("text", "") for m in messages))


if __name__ == "__main__":
    unittest.main()
