"""The editor's existing WebSocket protocol, backed by isolated Alif processes."""
import asyncio
import codecs
import errno
import json
import logging
import os
from pathlib import Path
import shutil
import tempfile
from http import HTTPStatus
from websockets.asyncio.server import ServerConnection, serve
from websockets.exceptions import ConnectionClosed

VERSION = "5.4.0"
MAX_CODE = 32 * 1024
MAX_INPUT = 1024
MAX_OUTPUT = 64 * 1024
WALL_SECONDS = 30
MAX_RUNS = 1
JAIL_TEMPLATE = Path("/opt/jail-template")
SANDBOX = "/usr/local/bin/alif-sandbox"


def link_or_copy(src, dest):
    try:
        return os.link(src, dest)
    except OSError:
        return shutil.copy2(src, dest)


def prepare_jail(root, code):
    jail = root / "jail"
    shutil.copytree(JAIL_TEMPLATE, jail, symlinks=True, copy_function=link_or_copy)
    work = jail / "work"
    work.mkdir(mode=0o755)
    source = work / "program.alif"
    source.write_text(code, encoding="utf-8", errors="strict")
    source.chmod(0o444)
    work.chmod(0o555)
    return [SANDBOX, str(jail)]


def open_terminal():
    import termios
    master, slave = os.openpty()
    attrs = termios.tcgetattr(slave)
    attrs[1] &= ~termios.OPOST
    attrs[3] &= ~(termios.ECHO | termios.ECHONL | termios.ISIG | termios.IEXTEN)
    termios.tcsetattr(slave, termios.TCSANOW, attrs)
    os.set_blocking(master, False)
    return master, slave


async def read_terminal(fd):
    loop = asyncio.get_running_loop()
    future = loop.create_future()

    def ready():
        if future.done():
            return
        try:
            future.set_result(os.read(fd, 4096))
        except BlockingIOError:
            return
        except OSError as exc:
            if exc.errno == errno.EIO:
                future.set_result(b"")  # Linux PTY slave closed.
            else:
                future.set_exception(exc)

    loop.add_reader(fd, ready)
    try:
        return await future
    finally:
        loop.remove_reader(fd)


class Run:
    def __init__(self, command_factory, code, emit):
        self.command_factory, self.code, self.emit = command_factory, code, emit
        self.process = None
        self.master = None
        self.bytes = 0
        self.stop_requested = False
        self.control = None

    def stop(self):
        self.stop_requested = True
        if self.control is not None:
            os.close(self.control)
            self.control = None
        elif self.command_factory is not prepare_jail and self.process and self.process.returncode is None:
            try:
                self.process.kill()
            except ProcessLookupError:
                pass

    async def input(self, text):
        if not self.process or not self.process.stdin or self.process.returncode is not None:
            return
        if not isinstance(text, str) or len(text.encode("utf-8", "replace")) > MAX_INPUT or any(c in text for c in "\r\n\x00"):
            await self.emit("error", "مدخل غير صالح أو طويل جدًا.\n")
            return
        try:
            self.process.stdin.write((text + "\n").encode("utf-8", "replace"))
            await asyncio.wait_for(self.process.stdin.drain(), 1)
        except (asyncio.TimeoutError, OSError):
            await self.emit("error", "تعذر إرسال الإدخال.\n")

    async def run(self):
        with tempfile.TemporaryDirectory(prefix="alif-job-") as folder:
            slave = control_read = None
            tasks = []
            try:
                if self.stop_requested:
                    return
                command = self.command_factory(Path(folder), self.code)
                self.master, slave = open_terminal()
                if self.command_factory is prepare_jail:
                    control_read, self.control = os.pipe()
                    command.append(str(control_read))
                self.process = await asyncio.create_subprocess_exec(
                    pass_fds=() if control_read is None else (control_read,),
                    *command, stdin=asyncio.subprocess.PIPE, stdout=slave, stderr=asyncio.subprocess.PIPE,
                    start_new_session=True, env={"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"},
                )
                os.close(slave)
                slave = None
                if self.stop_requested:
                    self.stop()
                    return

                async def stream(reader, kind):
                    decoder = codecs.getincrementaldecoder("utf-8")("replace")
                    while chunk := await reader():
                        self.bytes += len(chunk)
                        if self.bytes > MAX_OUTPUT:
                            self.stop()
                            return
                        decoded = decoder.decode(chunk)
                        if decoded:
                            await self.emit(kind, decoded)
                    tail = decoder.decode(b"", final=True)
                    if tail:
                        await self.emit(kind, tail)

                async def execute():
                    tasks.extend([
                        asyncio.create_task(stream(lambda: read_terminal(self.master), "output")),
                        asyncio.create_task(stream(lambda: self.process.stderr.read(4096), "error")),
                    ])
                    await self.process.wait()
                    await asyncio.gather(*tasks)

                try:
                    await asyncio.wait_for(execute(), WALL_SECONDS)
                except asyncio.TimeoutError:
                    self.stop()
                    await self.emit("error", "\nانتهت المهلة الزمنية للتنفيذ.\n")
                else:
                    if self.bytes > MAX_OUTPUT:
                        await self.emit("error", "\nتم تجاوز الحد الأقصى للمخرجات.\n")
                    elif self.stop_requested:
                        return
                    elif self.process.returncode == 137:
                        await self.emit("error", "انتهى التنفيذ عند بلوغ حد الموارد.\n")
                    elif self.process.returncode:
                        await self.emit("error", f"\nتوقف التنفيذ (رمز {self.process.returncode}).\n")
            finally:
                self.stop()
                if self.process:
                    if self.process.stdin:
                        self.process.stdin.close()
                    await self.process.wait()
                for task in tasks:
                    if not task.done():
                        task.cancel()
                if tasks:
                    await asyncio.gather(*tasks, return_exceptions=True)
                if control_read is not None:
                    os.close(control_read)
                if slave is not None:
                    os.close(slave)
                if self.master is not None:
                    os.close(self.master)
                    self.master = None


class CompilerServer:
    def __init__(self, command_factory=prepare_jail):
        self.command_factory = command_factory
        self.running = 0

    async def handler(self, ws):
        current = None
        active_task = None

        async def emit(kind, text=None):
            data = {"type": kind}
            if text is not None:
                data["text"] = text
            await ws.send(json.dumps(data, ensure_ascii=False))

        async def execute(run):
            try:
                await run.run()
            except asyncio.CancelledError:
                raise
            except ConnectionClosed:
                pass
            except Exception:
                logging.exception("Run failed")
                if ws.state.name == "OPEN":
                    await emit("error", "تعذر تشغيل مفسر ألف.\n")
            finally:
                self.running -= 1
            if ws.state.name == "OPEN":
                await emit("done")

        try:
            async for raw in ws:
                try:
                    message = json.loads(raw)
                    if not isinstance(message, dict):
                        raise ValueError()
                except (ValueError, UnicodeDecodeError):
                    await emit("error", "رسالة غير صالحة.\n")
                    continue
                if message.get("type") == "run":
                    if active_task and not active_task.done():
                        await emit("error", "يوجد برنامج قيد التشغيل.\n")
                        continue
                    code = message.get("code")
                    if not isinstance(code, str) or not code.strip() or len(code.encode("utf-8", "replace")) > MAX_CODE:
                        await emit("error", "الكود فارغ أو يتجاوز الحد الأقصى.\n")
                        await emit("done")
                        continue
                    if self.running >= MAX_RUNS:
                        await emit("error", "المفسر مشغول؛ حاول مجددًا بعد قليل.\n")
                        await emit("done")
                        continue
                    current = Run(self.command_factory, code, emit)
                    self.running += 1
                    active_task = asyncio.create_task(execute(current))
                elif message.get("type") == "stop" and current:
                    current.stop()
                elif message.get("type") == "input" and current:
                    await current.input(message.get("text"))
        except ConnectionClosed:
            pass
        finally:
            if current:
                current.stop()
            if active_task:
                await asyncio.gather(active_task, return_exceptions=True)


class ProbeConnection(ServerConnection):
    """Allow Render HEAD probes through the GET-only websockets HTTP parser."""
    _prefix = b""
    head_only = False

    def data_received(self, data):
        if self._prefix is not None:
            data = self._prefix + data
            if len(data) < 5 and b"HEAD ".startswith(data):
                self._prefix = data
                return
            self._prefix = None
            if data.startswith(b"HEAD "):
                self.head_only = True
                data = b"GET " + data[5:]
        super().data_received(data)


def health(connection, request):
    if connection.head_only:
        # Never upgrade HEAD. Keep GET's Content-Length without sending a body.
        if request.path not in ("/", "/health"):
            return connection.respond(HTTPStatus.NOT_FOUND, "")
        response = connection.respond(HTTPStatus.OK, health_text(request.path))
        response.body = b""
        return response
    if request.path == "/health" or (
        request.path == "/" and request.headers.get("Upgrade", "").lower() != "websocket"
    ):
        return connection.respond(HTTPStatus.OK, health_text(request.path))
    return None


def health_text(path):
    suffix = "ready" if path == "/health" else "WebSocket runtime"
    return f"Alif {VERSION} {suffix}\n"


async def startup_test():
    messages = []
    sent = False
    async def collect(kind, text=None):
        nonlocal sent
        messages.append((kind, text))
        if not sent and "ALIF_540_PROMPT" in "".join(t or "" for k, t in messages if k == "output"):
            sent = True
            await run.input("ALIF_540_SMOKE")
    run = Run(prepare_jail, 'اطبع(ادخل("ALIF_540_PROMPT"))', collect)
    await run.run()
    output = "".join(text for kind, text in messages if text and kind == "output")
    if not run.process or run.process.returncode != 0 or "ALIF_540_SMOKE" not in output:
        raise RuntimeError(f"Sandbox smoke failed: {messages!r}")


async def main():
    # Fail closed: don't accept public execution until real isolated Alif succeeds.
    await startup_test()
    compiler = CompilerServer()
    async with serve(compiler.handler, "0.0.0.0", int(os.environ.get("PORT", "10000")),
                     create_connection=ProbeConnection, process_request=health, max_size=64 * 1024, max_queue=8,
                     compression=None, close_timeout=1, ping_interval=20, ping_timeout=20):
        logging.info("Alif %s listening", VERSION)
        await asyncio.Future()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(main())
