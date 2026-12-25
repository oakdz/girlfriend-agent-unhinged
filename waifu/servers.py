"""MCP servers: other programs and websites that lend her more tools. Built on the official MCP SDK."""
import asyncio
import concurrent.futures
import json
import os
import re
import threading
import time
from contextlib import asynccontextmanager

from . import config

RETRY = (5, 20, 60, 300, 900)                       # seconds until the next try, after a server failed
START_SECONDS, CALL_SECONDS = 180, 600              # the first start may have to download the server
MOST_TOOLS = 100                                    # OpenAI refuses more than 128 in all
# Local servers get the basics (PATH, HOME...) from the SDK, and these. Everything else, such as API keys, is kept from them.
PASS_ON = re.compile(r"(XDG|LC|NVM)_\w+|LANG|DISPLAY|WAYLAND_DISPLAY|XAUTHORITY|DBUS_SESSION_BUS_ADDRESS"
                     r"|(HTTPS?|ALL|NO)_PROXY|SSL_CERT_(FILE|DIR)|NODE_EXTRA_CA_CERTS", re.I)
GEMINI = {"type", "description", "enum", "items", "properties", "required", "anyOf", "minimum", "maximum", "minItems", "maxItems"}
EXAMPLE = """{
  "mcpServers": {
    "files": {
      "command": "npx",
      "args": ["-y", "@modelcontextprotocol/server-filesystem", "~/Documents"]
    },
    "some-website": {
      "url": "https://example.com/mcp"
    }
  }
}"""


def parse(text):
    """{name: settings} from pasted JSON in any of the usual shapes. Raises ValueError with a readable message."""
    text = text.strip().strip(",").strip()
    if not text:
        return {}
    try:
        data = json.loads(text if text.startswith("{") else "{" + text + "}")
    except ValueError as e:
        raise ValueError(f"That is not valid JSON: {e}") from None
    data = next((data[k] for k in ("mcpServers", "servers") if isinstance(data.get(k), dict)), data)
    if isinstance(data.get("command") or data.get("url"), str):
        raise ValueError('That server needs a name, like this: {"my-server": {"command": ...}}')
    for name, spec in data.items():
        if not isinstance(spec, dict) or not isinstance(spec.get("command") or address(spec), str):
            raise ValueError(f'"{name}" needs a "command" or a "url".')
        if not isinstance(spec.get("args") or [], list) or not all(isinstance(spec.get(k) or {}, dict) for k in ("env", "headers")):
            raise ValueError(f'In "{name}", "args" must be a list, and "env" and "headers" must be objects.')
    return data


def show(specs):
    return json.dumps({"mcpServers": specs}, indent=2, ensure_ascii=False) if specs else ""


def address(spec):
    return spec.get("url") or spec.get("serverUrl") or spec.get("httpUrl")


def tidy(schema):
    """AI services want a plain object at the top, and choke on some keywords there. The server still checks everything."""
    out = {k: v for k, v in schema.items() if k not in ("$schema", "anyOf", "oneOf", "allOf", "not", "enum")}
    return {**out, "type": "object", "properties": out.get("properties") or {}}


def for_gemini(node, defs=None, depth=0):
    """Gemini knows only a part of JSON Schema, and rejects the whole request over anything else."""
    if not isinstance(node, dict) or depth > 8:
        return {"type": "string"}
    defs = defs if defs is not None else node.get("$defs") or node.get("definitions") or {}
    if "$ref" in node:
        node = {**(defs.get(node["$ref"].rsplit("/", 1)[-1]) or {}), **node}
    out = {k: v for k, v in node.items() if k in GEMINI}
    if isinstance(out.get("type"), list):
        out["type"] = next((t for t in out["type"] if t != "null"), "string")
    if isinstance(out.get("properties"), dict):
        out["properties"] = {k: for_gemini(v, defs, depth + 1) for k, v in out["properties"].items()}
        out["required"] = [k for k in out.get("required") or [] if k in out["properties"]]
    if "items" in out:
        out["items"] = for_gemini(out["items"], defs, depth + 1)
    if "anyOf" in out:
        out["anyOf"] = [for_gemini(v, defs, depth + 1) for v in out["anyOf"] if v != {"type": "null"}]
    return out


def to_text(result):
    """What a tool answered, as text. Models here cannot see pictures or hear sounds."""
    rows = []
    for part in result.content:
        if part.type == "text":
            rows.append(part.text)
        elif part.type in ("image", "audio"):
            rows.append(f"[{part.type}, {part.mime_type}, {len(part.data) * 3 // 4096} KB. It cannot be shown to you.]")
        elif part.type == "resource_link":
            rows.append(f"[{part.name}: {part.uri}]")
        elif part.type == "resource":
            rows.append(getattr(part.resource, "text", None) or f"[file: {part.resource.uri}]")
    if not rows and result.structured_content is not None:
        rows.append(json.dumps(result.structured_content, ensure_ascii=False))
    return "\n".join(rows)


def explain(e, spec, said=""):
    """The real reason, dug out of the nested errors that the SDK raises."""
    while getattr(e, "exceptions", None):
        e = e.exceptions[0]
    if type(e).__name__ == "ConnectionClosedError" and e.__cause__:
        e = e.__cause__                             # the network's own error says more
    kind = type(e).__name__
    if isinstance(e, ModuleNotFoundError):
        return "MCP support is not installed. Restart me to install it (it needs Python 3.11 or newer)."
    if isinstance(e, FileNotFoundError):
        return f"{e.filename or spec.get('command')} was not found on this computer. Is it installed?"
    why = {"AuthorizationRequiredError": 'You have to sign in. Press "Save and connect" and look at your browser.',
           "PreRegistrationRequiredError": 'It does not let new apps sign in. Get a token on its website and add it under "headers".',
           "TimeoutError": "It did not answer in time.", "ConnectError": "There is no answer at that address.",
           "ConnectTimeout": "There is no answer at that address.", "ConnectionClosedError": "It stopped right away."}.get(kind, str(e) or kind)
    if "error response" in why and spec.get("headers"):
        why += '. Is what you put under "headers" right?'
    return why + (f" It said:\n{said}" if said else "")


def gone(e):
    """The server itself has gone away. A cause would mean that only the network failed."""
    return type(e).__name__ in ("ConnectionClosedError", "SessionNotFoundError") and e.__cause__ is None


class Tail:
    """Remembers the last things a server printed, to explain why it failed."""

    def __init__(self):
        read, write = os.pipe()
        self.file, self.text = os.fdopen(write, "w"), ""
        self.reader = threading.Thread(target=self._read, args=(read,), daemon=True)
        self.reader.start()

    def _read(self, fd):
        with os.fdopen(fd, encoding="utf-8", errors="replace") as f:
            for line in f:
                self.text = (self.text + line)[-900:]

    def close(self):
        if not self.file.closed:
            self.file.close()
            self.reader.join(0.5)
        return self.text.strip()


class Server:
    def __init__(self, name, spec):
        self.name, self.spec = name, spec
        self.state, self.problem = "starting", ""   # or "ready", or "failed"
        self.tools, self.client, self.task = [], None, None
        self.lost, self.ended = asyncio.Event(), threading.Event()


class Hub:
    """Keeps the servers connected, on a thread of its own. Everything else is called from other threads."""

    def __init__(self):
        self.servers, self.names, self.loop = {}, {}, None

    def start(self, specs, sign_in=False):
        """Run exactly these. Servers that already work and did not change are left alone."""
        old, new = self.servers, {}
        for name, spec in specs.items():
            if not spec.get("disabled"):
                s = old.get(name)
                new[name] = s if s and s.spec == spec and s.state == "ready" else Server(name, spec)
        self.servers = new
        if new and not self.loop:
            self.loop = asyncio.new_event_loop()
            threading.Thread(target=self.loop.run_forever, daemon=True).start()
        for name, s in old.items():
            if new.get(name) is not s:
                self.loop.call_soon_threadsafe(s.task.cancel)
        for name, s in new.items():
            if s is not old.get(name):
                self.loop.call_soon_threadsafe(self._launch, s, sign_in, old.get(name))

    def close(self, seconds=6):
        """Lets local servers shut down properly."""
        servers, self.servers, end = self.servers.values(), {}, time.monotonic() + seconds
        for s in servers:
            self.loop.call_soon_threadsafe(s.task.cancel)
        for s in servers:
            s.ended.wait(max(0, end - time.monotonic()))

    def refresh(self):
        """Some servers change their tools as they go. Asked in the background, so that nobody waits for it."""
        for s in self.servers.values():
            if s.client:
                asyncio.run_coroutine_threadsafe(self._again(s, s.client), self.loop)

    def tools(self, provider=""):
        """What they offer, in the same shape as her own tools. Also settles which name means what."""
        out, names = [], {}
        for s in list(self.servers.values()):
            for t in s.tools[:MOST_TOOLS - len(out)]:
                name = base = re.sub(r"[^a-zA-Z0-9_-]+", "_", re.sub(r"^(?=[^a-zA-Z])", "mcp_", f"{s.name}__{t.name}"))[:64]
                n = 2
                while name in names:                # cut to the same start, or two spellings of one name
                    name, n = f"{base[:61]}_{n}", n + 1
                names[name] = s, t.name
                about = t.description or t.title or t.name
                out.append({"name": name, "description": about[:1024] if provider == "openai" else about,
                            "schema": tidy(for_gemini(t.input_schema) if provider == "gemini" else t.input_schema)})
        self.names = names
        return out

    def call(self, name, args, stopped):
        """Returns (text, is_error)."""
        s, tool = self.names[name]
        if not s.client:
            return f"The {s.name} server is not connected right now. {s.problem}", True
        job = asyncio.run_coroutine_threadsafe(s.client.call_tool(tool, args, read_timeout_seconds=CALL_SECONDS), self.loop)
        while not concurrent.futures.wait([job], 0.1).done:
            if stopped():
                job.cancel()
                return "Stopped by the user.", True
        try:
            result = job.result()
        except Exception as e:                      # reported to the model so it can adapt
            if gone(e):
                self.loop.call_soon_threadsafe(s.lost.set)
                return f"The {s.name} server went away and is being started again. Try once more in a few seconds.", True
            return explain(e, s.spec), True
        return to_text(result), result.is_error

    def report(self):
        """How it is going, for the settings window."""
        if not self.servers:
            return "No servers yet."
        rows = []
        for s in self.servers.values():
            rows.append({"ready": f"● {s.name}: {len(s.tools)} tool{'s' * (len(s.tools) != 1)}", "starting": f"○ {s.name}: connecting..."}.get(
                s.state, f"✕ {s.name}: {s.problem}"))
        tools = self.tools()
        if tools:
            left = sum(len(s.tools) for s in self.servers.values()) - len(tools)
            rows.append(f"They add about {len(json.dumps(tools)) // 4000 + 1}k tokens to every message."
                        + (f" She can only use {MOST_TOOLS} tools at once, so {left} are left out." if left else ""))
        return "\n".join(rows)

    # ---- on the loop's thread
    def _launch(self, s, sign_in, before):
        s.task = self.loop.create_task(self._run(s, sign_in, before))
        s.task.add_done_callback(lambda _: s.ended.set())

    async def _run(self, s, sign_in, before):
        if before:                                  # it may still hold on to a port or a file
            await self.loop.run_in_executor(None, before.ended.wait, 8)
        tries = 0
        while True:
            s.state, s.lost = "starting", asyncio.Event()
            tail = Tail()
            try:
                async with asyncio.timeout(START_SECONDS * (2 if sign_in else 1)) as limit:
                    async with self._connect(s.spec, sign_in, tail.file) as client:
                        await self._list(s, client)
                        limit.reschedule(None)      # connected, so from here on it may take as long as it likes
                        s.client, s.state, s.problem, tries = client, "ready", "", 0
                        await s.lost.wait()
            except Exception as e:
                s.problem, s.state = explain(e, s.spec, tail.close()), "failed"
            finally:
                s.client, s.tools = None, []
                tail.close()
            sign_in = False
            if s.state == "failed":
                if tries == len(RETRY):
                    return
                await asyncio.sleep(RETRY[tries])
                tries += 1

    async def _list(self, s, client):
        tools, cursor = [], None
        while True:
            page = await client.list_tools(cursor=cursor)
            tools += page.tools
            cursor = page.next_cursor
            if not cursor or len(tools) > 500:
                break
        s.tools = tools

    async def _again(self, s, client):
        try:
            await self._list(s, client)
        except Exception as e:
            if gone(e):
                s.lost.set()

    @asynccontextmanager
    async def _connect(self, spec, sign_in, log):
        # Imported here because they load slowly, and nobody needs them without a server.
        import httpx2
        from mcp import Client, StdioServerParameters
        from mcp.client.sse import sse_client
        from mcp.client.stdio import stdio_client
        from mcp.client.streamable_http import streamable_http_client
        home = os.path.expanduser
        if spec.get("command"):
            env = {k: v for k, v in os.environ.items() if PASS_ON.fullmatch(k)}
            env.update({k: str(v) for k, v in (spec.get("env") or {}).items()})
            program = StdioServerParameters(command=home(spec["command"]), args=[home(str(a)) for a in spec.get("args") or []],
                                            env=env, cwd=home(spec.get("cwd") or "~"))
            async with Client(stdio_client(program, errlog=log)) as client:
                yield client
            return
        url, headers = address(spec), {k: str(v) for k, v in (spec.get("headers") or {}).items()}
        auth = None if any(k.lower() == "authorization" for k in headers) else self._auth(url, sign_in)
        if spec.get("type") == "sse" or url.rstrip("/").endswith("/sse"):
            async with Client(sse_client(url, headers=headers, auth=auth)) as client:
                yield client
            return
        async with httpx2.AsyncClient(headers=headers, auth=auth, timeout=httpx2.Timeout(30, read=300)) as http:
            async with Client(streamable_http_client(url, http_client=http, keep_open_on_network_error=True)) as client:
                yield client

    @staticmethod
    def _auth(url, sign_in):
        """Signs in through the browser if a website asks for it, but only when the user is there and expects that."""
        from mcp.client.oauth import BrowserAuth, FileOAuthStore, OAuthApp
        store = FileOAuthStore(config.DIR, encryption_key=None)     # readable only by the user, like the API keys
        if sign_in:
            return BrowserAuth("pixel-waifu", store=store)
        return OAuthApp("pixel-waifu", store=store).auth(url, user_id="local")
