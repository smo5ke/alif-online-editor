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
    # Exercise real cancellation even on hosts without CAP_KILL.
    async with connect("ws://127.0.0.1:10000") as ws:
        await ws.send(json.dumps({"type": "run", "code": 'اطبع(ادخل("STOP_TEST"))'}))
        prompt = ""
        while "STOP_TEST" not in prompt:
            message = json.loads(await asyncio.wait_for(ws.recv(), 5))
            assert message["type"] == "output", message
            prompt += message["text"]
    await asyncio.sleep(1)
    async with connect("ws://127.0.0.1:10000") as ws:
        await ws.send(json.dumps({"type": "run", "code": 'اطبع(54)'}))
        result = json.loads(await asyncio.wait_for(ws.recv(), 5))
        assert result["type"] == "output" and result["text"].strip() == "54", result
    print("ALIF_540_REAL_WEBSOCKET_PASS")


asyncio.run(main())
