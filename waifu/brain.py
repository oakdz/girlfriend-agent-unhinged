"""The agent loop, for Claude, any OpenAI-compatible API, and local Ollama."""
import http.client
import json
import socket
import threading
import urllib.error
import urllib.parse
import urllib.request

from PySide6.QtCore import QObject, Signal

from . import config
from .diary import Diary
from .persona import love_score, split_mood, system_prompt
from .servers import Hub
from .stage import Job
from .tools import Toolbox

MAX_STEPS = 30
CLOUD_CHARS = 400_000


class Stopped(Exception):
    pass


class BrainError(Exception):
    """Message is shown to the user as is."""


def _http(url, body=None, timeout=300):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
    return urllib.request.urlopen(req, timeout=timeout)


def _openai(cfg, provider):
    import openai
    key = cfg.key(provider)
    if not key and provider != "custom":
        raise BrainError("I need an API key for that one! Right-click me and open Settings~")
    return openai.OpenAI(api_key=key or "none", base_url=cfg.url(provider))


def _anthropic(cfg):
    import anthropic
    key = cfg.key("anthropic")
    # With no key the SDK looks for its own credentials, such as an `ant auth login` profile.
    return anthropic.Anthropic(api_key=key) if key else anthropic.Anthropic()


def list_models(cfg, provider):
    if provider == "ollama":
        with _http(cfg.url("ollama") + "/api/tags", timeout=5) as r:
            return sorted(m["name"] for m in json.load(r)["models"])
    if provider == "anthropic":
        return [m.id for m in _anthropic(cfg).with_options(timeout=20).models.list()]
    ids = [m.id for m in _openai(cfg, provider).with_options(timeout=20).models.list()]
    return sorted(i.removeprefix("models/") for i in ids)


def pull_model(cfg, name, progress):
    with _http(cfg.url("ollama") + "/api/pull", {"model": name}) as r:
        for line in r:
            d = json.loads(line)
            if d.get("error"):
                raise BrainError(d["error"])
            pct = f" {100 * d.get('completed', 0) // d['total']}%" if d.get("total") else ""
            progress(d.get("status", "") + pct)


def explain(e):
    """Turn an exception into something readable."""
    if isinstance(e, BrainError):
        return str(e)
    status = getattr(e, "status_code", None) or getattr(e, "code", None)
    if isinstance(e, urllib.error.HTTPError):
        try:
            detail = json.load(e).get("error", str(e))
        except ValueError:
            detail = str(e)
        return f"The model server said: {detail}"
    if isinstance(e, urllib.error.URLError):
        return "I can't reach Ollama! Is it installed and running? (ollama serve)"
    name = type(e).__name__
    if status == 401 or "Could not resolve authentication" in str(e):
        return "That API key isn't working... check it in Settings?"
    if status == 404:
        return f"I can't find that model. Pick another in Settings? ({e})"
    if status == 429:
        return f"Rate limited or out of credits! ({e})"
    if name == "APIConnectionError":
        return "I can't reach the AI server. Is the internet (or your local server) up?"
    return f"{name}: {e}"


class Brain(QObject):
    text = Signal(str)              # visible text of the current reply so far
    mood = Signal(str)
    tool = Signal(str, str)         # name, short description
    ask = Signal(str, str, bool)    # approval request; answer with decide(). True: ALWAYS is an answer too
    remind = Signal(float, str)
    act = Signal(object)            # a stage.Job to perform
    cat = Signal(str)               # new order for her cat
    done = Signal(str)              # final text
    failed = Signal(str)

    def __init__(self, cfg):
        super().__init__()
        self.cfg = cfg
        self.transcript = config.load_history()     # [{"role", "text"}], provider neutral
        self.native = None                          # provider format, rebuilt when None
        self.busy = False
        self.love = None                            # how the model judged the last message
        self.sulk = False                           # she answers, but does no work
        self.angry = False                          # the user scolded her: think harder on this one
        self.note = lambda angry: ""                      # how she feels right now, set by the UI
        self._stop = threading.Event()
        self._answer = threading.Event()
        self._yes = False
        self.box = Toolbox(self._approve, self.remind.emit, self._stop.is_set, lambda: self.cfg["auto_approve"],
                           lambda: self.cfg["searxng"])
        self.box.cat = self.cat.emit
        self.box.perform = self._perform
        self.box.own_windows = set                  # both replaced by the UI
        self.box.last_window = lambda: 0
        self.hub = self.box.hub = Hub()             # MCP servers
        self.diary = self.box.diary = Diary(cfg)
        self.sock = None

    # ---- called from the UI thread
    def send(self, text, angry=False, sulk=False, event=""):
        """event: something happened to her, and text tells her about it. The user did not write it, and sees event instead."""
        if self.busy:
            return False
        self.busy, self.angry, self.sulk, self.love = True, angry, sulk, None
        self._stop.clear()
        self.hub.refresh()
        threading.Thread(target=self._run, args=(text, event), daemon=True).start()
        return True

    def stop(self):
        self._stop.set()
        self.decide(False)
        sock = self.sock
        if sock:                                    # wakes a worker waiting on a slow local model
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def decide(self, yes):
        self._yes = False if self._stop.is_set() else yes
        self._answer.set()

    def reset(self):
        """Settings changed: rebuild the request from the plain transcript."""
        self.native = None

    def clear(self):
        self.transcript, self.native = [], None
        config.save_history([])

    # ---- worker thread
    def _approve(self, title, detail, lasting=False):
        self._answer.clear()
        if self._stop.is_set():
            return False
        self.ask.emit(title, detail, lasting)
        self._answer.wait()
        return self._yes

    def _perform(self, window, text):
        job = Job(window, text)
        self.act.emit(job)
        return job

    def _check(self):
        if self._stop.is_set():
            raise Stopped

    def _show(self, text):
        clean, mood = split_mood(text)
        if mood:
            self.mood.emit(mood)
        self.text.emit(clean)

    def _run(self, text, event):
        self.said = []                              # finished text of each step
        self.live = ""                              # text of the step being streamed
        self.acts = []
        ok, final = True, ""
        try:
            provider, model = self.cfg["provider"], self.cfg.model
            if not model:
                raise BrainError("I don't have a brain yet! Right-click me, open Settings and pick a model~")
            limit = self.cfg["num_ctx"] * 2 if provider == "ollama" else CLOUD_CHARS
            if self.native is None or self.size > limit:
                self._rebuild(limit // 2)
            self._push({"role": "user", "content": text + self.note(self.angry)})
            step = {"anthropic": self._step_anthropic, "ollama": self._step_ollama}.get(provider, self._step_openai)
            for _ in range(MAX_STEPS):
                self._check()
                self.live = ""
                more = step(model)
                if self.live.strip():
                    self.said.append(self.live)
                self.live = ""
                if not more:
                    break
            else:
                self.said.append("[think] That took a lot of steps, so I paused. Want me to keep going?")
                self.native = None
        except Stopped:
            self.native = None
            self.said += [self.live] if self.live.strip() else []
            self.said.append("[sad] (stopped)")
        except Exception as e:
            self.native = None                      # a half-finished tool call must not be replayed
            self.said += [self.live] if self.live.strip() else []
            if self._stop.is_set():
                self.said.append("[sad] (stopped)")
            else:
                ok, final = False, explain(e)
        self.love = love_score("\n".join(self.said))
        reply = "\n\n".join(s for s in (split_mood(t)[0] for t in self.said) if s)
        note = f"\n(Tools I used: {'; '.join(self.acts)})" if self.acts else ""
        if ok or reply or note:
            self.transcript += [{"role": "user", "text": text, **({"event": event} if event else {})},
                                {"role": "assistant", "text": (reply or "(no reply)") + note}]
        try:
            config.save_history(self.transcript)
        except OSError:
            pass
        self.busy = False
        if ok:
            self._show("\n\n".join(self.said))
            self.done.emit(reply or "...")
        else:
            self.failed.emit(final)

    def _push(self, msg, size=None):
        self.native.append(msg)
        self.size += len(str(msg)) if size is None else size

    def _rebuild(self, budget):
        self.system, self.native, self.size = system_prompt(self.cfg, self.diary), [], 0
        keep = []
        for item in reversed(self.transcript[-60:]):
            budget -= len(item["text"])
            if budget < 0:
                break
            keep.append({"role": item["role"], "content": item["text"]})
        keep.reverse()
        while keep and keep[0]["role"] != "user":
            keep.pop(0)
        if keep and self.cfg["provider"] == "deepseek":
            # DeepSeek rejects assistant turns that lack their original reasoning, which is not saved. Quote them instead.
            who = {"user": self.cfg["call_me"], "assistant": self.cfg["name"]}
            self.system += "\n\n# Your conversation so far\n" + "\n\n".join(f"{who[m['role']]}: {m['content']}" for m in keep)
            self.size, keep = len(self.system), []
        for m in keep:
            self._push(m)

    def _call(self, name, args):
        self._check()
        if self.sulk and name != "write_diary":
            return "You are giving them the silent treatment, so nothing was run. Just answer.", True
        brief = ""
        if isinstance(args, dict):
            brief = str(next((args[k] for k in ("command", "path", "text", "query", "url", "target", "message", "fact") if k in args), ""))
        brief = " ".join(brief.split())[:120]
        self.acts.append(f"{name} {brief}".strip())
        self.tool.emit(name, brief)
        result = self.box.run(name, args)
        self._check()
        return result

    # ---- Claude
    def _step_anthropic(self, model):
        self.client = getattr(self, "client", None)
        key = self.cfg.key("anthropic")
        if self.client is None or self.client_key != key:
            self.client, self.client_key = _anthropic(self.cfg), key
        extra = {}
        if model.startswith(("claude-opus-5", "claude-sonnet-5-5", "claude-sonnet-5-6", "claude-fable-5")):
            # If a safety classifier declines, let the API retry on its recommended fallback model.
            extra = {"betas": ["server-side-fallback-2026-07-01"], "fallbacks": "default"}
        if self.angry and model.startswith(("claude-opus-5", "claude-sonnet-5", "claude-fable-5", "claude-haiku-5",
                                            "claude-opus-4-6", "claude-opus-4-7", "claude-opus-4-8", "claude-sonnet-4-6")):
            extra["output_config"] = {"effort": "high"}
        tools = [{"name": t["name"], "description": t["description"], "input_schema": t["schema"]}
                 for t in self.box.offer() if t["name"] != "web_search"]
        tools.append({"type": "web_search_20250305", "name": "web_search", "max_uses": 5})   # runs on Anthropic's side
        with self.client.beta.messages.stream(model=model, max_tokens=32000, system=self.system, tools=tools,
                                              messages=self.native, cache_control={"type": "ephemeral"}, **extra) as s:
            for event in s:
                self._check()
                if event.type == "text":
                    self.live += event.text
                    self._show(self.live)
            msg = s.get_final_message()
        if msg.stop_reason == "refusal":
            raise BrainError("Gomen... the model declined to answer that one.")
        if msg.stop_reason == "max_tokens":
            raise BrainError("My answer got too long and was cut off! Ask me for a smaller piece?")
        self._push({"role": "assistant", "content": msg.content})
        if msg.stop_reason == "pause_turn":
            return True
        if msg.stop_reason != "tool_use":
            return False
        results = []
        for b in msg.content:
            if b.type == "tool_use":
                out, bad = self._call(b.name, b.input)
                results.append({"type": "tool_result", "tool_use_id": b.id, "content": out, "is_error": bad})
        self._push({"role": "user", "content": results})
        return True

    # ---- OpenAI, Gemini, OpenRouter, LM Studio, llama.cpp, vLLM...
    def _step_openai(self, model):
        client = _openai(self.cfg, self.cfg["provider"])
        tools = [{"type": "function", "function": {"name": t["name"], "description": t["description"],
                                                   "parameters": t["schema"]}} for t in self.box.offer(self.cfg["provider"])]
        calls, finish, reasoning = [], None, ""
        # Only DeepSeek: other servers can reject this setting on models that do not reason.
        extra = {"reasoning_effort": "max"} if self.angry and self.cfg["provider"] == "deepseek" else {}
        with client.chat.completions.create(model=model, stream=True, tools=tools, **extra,
                                            messages=[{"role": "system", "content": self.system}] + self.native) as s:
            for chunk in s:
                self._check()
                if not chunk.choices:
                    continue
                ch = chunk.choices[0]
                finish = ch.finish_reason or finish
                reasoning += getattr(ch.delta, "reasoning_content", None) or ""
                if ch.delta.content:
                    self.live += ch.delta.content
                    self._show(self.live)
                for d in ch.delta.tool_calls or []:
                    # Some servers omit the index and send each call whole.
                    i = d.index if d.index is not None else len(calls)
                    while len(calls) <= i:
                        calls.append({"id": "", "type": "function", "function": {"name": "", "arguments": ""}})
                    c = calls[i]
                    c["id"] = d.id or c["id"]
                    if (d.model_extra or {}).get("extra_content"):   # Gemini needs its signature back
                        c["extra_content"] = d.model_extra["extra_content"]
                    if d.function:
                        c["function"]["name"] += d.function.name or ""
                        c["function"]["arguments"] += d.function.arguments or ""
        if finish == "length":
            raise BrainError("My answer got too long and was cut off! Ask me for a smaller piece?")
        if finish == "content_filter":
            raise BrainError("Gomen... the model declined to answer that one.")
        for n, c in enumerate(calls):
            c["id"] = c["id"] or f"call_{len(self.native)}_{n}"
            c["function"]["arguments"] = c["function"]["arguments"] or "{}"
        msg = {"role": "assistant", "content": self.live}
        if self.cfg["provider"] == "deepseek":
            msg["reasoning_content"] = reasoning    # must be sent back on every later request
        if calls:
            msg["tool_calls"] = calls
        self._push(msg)
        for c in calls:
            try:
                args = json.loads(c["function"]["arguments"])
            except ValueError:
                out, bad = "Those arguments were not valid JSON, nothing was run.", True
                c["function"]["arguments"] = "{}"
            else:
                out, bad = self._call(c["function"]["name"], args)
            self._push({"role": "tool", "tool_call_id": c["id"], "content": ("ERROR: " if bad else "") + out})
        return bool(calls)

    # ---- Ollama's own API, because its OpenAI one cannot set the context size
    def _step_ollama(self, model):
        body = {"model": model, "stream": True, "options": {"num_ctx": self.cfg["num_ctx"]},
                "messages": [{"role": "system", "content": self.system}] + self.native}
        if getattr(self, "no_tools", None) != model:
            body["tools"] = [{"type": "function", "function": {"name": t["name"], "description": t["description"],
                                                               "parameters": t["schema"]}} for t in self.box.offer()]
        u = urllib.parse.urlsplit(self.cfg.url("ollama"))
        kind = http.client.HTTPSConnection if u.scheme == "https" else http.client.HTTPConnection
        conn = kind(u.hostname, u.port, timeout=900)
        try:
            conn.connect()
        except OSError:
            raise BrainError("I can't reach Ollama! Is it installed and running? (ollama serve)") from None
        self.sock = conn.sock
        try:
            self._check()
            conn.request("POST", u.path + "/api/chat", json.dumps(body), {"Content-Type": "application/json"})
            r = conn.getresponse()
            if r.status == 200:
                calls = self._read_ollama(r)
            else:
                raw = r.read().decode("utf-8", "replace")
        finally:
            self.sock = None
            conn.close()
        if r.status != 200:
            if "tools" in body and "does not support tools" in raw:
                self.no_tools = model               # chat only for this model
                return self._step_ollama(model)
            try:
                raw = json.loads(raw).get("error", raw)
            except ValueError:
                pass
            raise BrainError(f"Ollama said: {raw}")
        msg = {"role": "assistant", "content": self.live}
        if calls:
            msg["tool_calls"] = calls
        self._push(msg)
        for c in calls:
            f = c["function"]
            out, bad = self._call(f["name"], f.get("arguments") or {})
            self._push({"role": "tool", "tool_name": f["name"], "content": ("ERROR: " if bad else "") + out})
        return bool(calls)

    def _read_ollama(self, r):
        calls, finished = [], False
        for line in r:
            self._check()
            d = json.loads(line)
            if d.get("error"):
                raise BrainError(f"Ollama said: {d['error']}")
            m = d.get("message") or {}
            if m.get("content"):
                self.live += m["content"]
                self._show(self.live)
            calls += m.get("tool_calls") or []
            finished = finished or d.get("done")
            if d.get("done_reason") == "length":
                raise BrainError("I ran out of context space! Try a bigger context size in Settings.")
        self._check()
        if not finished:
            raise BrainError("Ollama hung up in the middle of my sentence!")
        return calls
