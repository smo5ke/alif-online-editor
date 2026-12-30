"""Run against a real Alif container, not the mock transport runner."""
import asyncio
import json
from websockets.asyncio.client import connect


async def main():
    async with connect("ws://127.0.0.1:10000") as ws:
        await ws.send(json.dumps({"type": "run", "code": 'اطبع("ALIF_WS_540")'}))
        output = ""
        while True:
            message = json.loads(await asyncio.wait_for(ws.recv(), 10))
            if message["type"] == "error":
                raise RuntimeError(message["text"])
            if message["type"] == "done":
                break
            output += message.get("text", "")
        assert "ALIF_WS_540" in output, output
        await ws.send(json.dumps({"type": "run", "code": 'اطبع(ادخل("ادخل النص: "))'}))
        output = ""
        sent = False
        while True:
            message = json.loads(await asyncio.wait_for(ws.recv(), 10))
            if message["type"] == "error":
                raise RuntimeError(message["text"])
            if message["type"] == "done":
                break
            output += message.get("text", "")
            if not sent and "ادخل النص:" in output:
                await ws.send(json.dumps({"type": "input", "text": "اختبار_ألف"}))
                sent = True
        assert "اختبار_ألف" in output and sent, output
    print("ALIF_540_REAL_WEBSOCKET_PASS")


asyncio.run(main())
