"""What she can do on your computer. Anything with side effects asks first."""
import html
import json
import os
import platform
import re
import signal
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from . import config, desktop

MAX_OUT = 16000
UA = {"User-Agent": "Mozilla/5.0 (compatible; desktop-assistant)"}


def _t(name, desc, required=(), **props):
    return {"name": name, "description": desc, "schema": {
        "type": "object", "required": list(required),
        "properties": {k: {"type": v[0], "description": v[1]} for k, v in props.items()}}}


SHELL = "cmd.exe" if sys.platform == "win32" else "/bin/sh"
TOOLS = [
    _t("run_command", f"Run a shell command ({SHELL}) on the user's computer and get its output. Starts in the home "
       "directory each time. No interactive input. The user is asked to approve it.", ["command"],
       command=("string", "The command line"), timeout=("integer", "Seconds before it is killed, default 60, max 600")),
    _t("read_file", "Read a text file.", ["path"], path=("string", "File path, ~ allowed"),
       offset=("integer", "Character offset to start at, for long files")),
    _t("write_file", "Create or fully overwrite a text file. The user is asked to approve it.", ["path", "content"],
       path=("string", "File path, ~ allowed"), content=("string", "Complete new file contents")),
    _t("type_text", "Type text into another window, as if on the keyboard, such as when the user says to write something in "
       "\"this terminal\" or in an open app. You act it out by carrying the letters there. The user is asked to approve it. You "
       "cannot see the result; to run a command and read its output use run_command. Never type passwords.", ["text"],
       text=("string", "What to type, up to 2000 characters"),
       window=("string", "Part of the window's title or app name. Leave out for the window the user was just using"),
       press_enter=("boolean", "Press Enter at the end. In a terminal that runs the text, so only when asked")),
    _t("list_dir", "List a folder.", ["path"], path=("string", "Folder path, ~ allowed")),
    _t("web_search", "Search the web. Returns titles, links and snippets.", ["query"], query=("string", "Search query")),
    _t("fetch_url", "Download a web page as readable text. The user approves each new site.", ["url"],
       url=("string", "http(s) URL")),
    _t("open_thing", "Open a URL, file or folder in the user's default app. The user is asked to approve it.", ["target"],
       target=("string", "URL or path")),
    _t("system_info", "Current date and time, operating system, and user's home directory."),
    _t("set_reminder", "Pop up a reminder later. It is lost if this program is closed before then.",
       ["minutes", "message"], minutes=("number", "Minutes from now"), message=("string", "What to say then")),
    _t("tell_cat", "Give your pet cat, who also lives on the desktop, an order.", ["order"],
       order=("string", "follow_cursor (chase the user's mouse), follow_me (stay near you), sit (stay where he is), "
              "hide (leave the screen)")),
    _t("remember", "Save a lasting fact about the user for future conversations. Never save passwords or keys.", ["fact"],
       fact=("string", "One short fact")),
    _t("write_diary", "Write an entry in your own diary: what happened, how it felt, what you learned about the user. At most "
       "once per conversation, and without announcing it. Never write passwords or keys.", ["entry"],
       entry=("string", "One to four sentences, in your own voice")),
]
BY_NAME = {t["name"]: t for t in TOOLS}
PRIVATE = re.compile(r"(^|/)(\.ssh|\.gnupg|\.aws|\.kube|\.docker|\.password-store|\.mozilla|\.thunderbird|\.netrc|\.env[^/]*"
                     r"|\.git-credentials|\.pgpass|keyrings|shadow|environ|id_(rsa|ed25519|ecdsa)[^/]*|[^/]*\.(pem|key|kdbx)"
                     r"|[^/]*(credential|secret|token|cookie|password|history)[^/]*"
                     r"|google-chrome|chromium|bravesoftware|firefox|gcloud|gh|anthropic|pixel-waifu(-unhinged)?)(/|$)", re.I)


ALWAYS = 2                                          # approve() can answer False, True, or this: do not ask again this session


class ToolError(Exception):
    pass


def validate(name, args):
    if name not in BY_NAME:
        raise ToolError(f"No tool called {name}.")
    if not isinstance(args, dict):
        raise ToolError("Arguments must be a JSON object.")
    schema = BY_NAME[name]["schema"]
    kinds = {"boolean": bool, "string": str, "integer": int, "number": (int, float)}
    for k in schema["required"]:
        if k not in args:
            raise ToolError(f"Missing argument: {k}")
    for k, v in args.items():
        want = schema["properties"].get(k)
        if want and (isinstance(v, bool) != (want["type"] == "boolean") or not isinstance(v, kinds[want["type"]])):
            raise ToolError(f"Argument {k} must be a {want['type']}.")


def resolve(path):
    p = Path(path).expanduser()
    return (p if p.is_absolute() else Path.home() / p).resolve()


def clip(text, limit=MAX_OUT):
    if len(text) <= limit:
        return text
    half = limit // 2
    return f"{text[:half]}\n\n[... {len(text) - limit} characters cut from the middle ...]\n\n{text[-half:]}"


class _SameHost(urllib.request.HTTPRedirectHandler):
    """Approval is per site, so a redirect to another site has to be asked for again."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if _site(newurl) != _site(req.full_url):
            raise ToolError(f"Redirects to a different site: {newurl} (call fetch_url with that URL to follow it)")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _site(url):
    u = urllib.parse.urlsplit(url)
    host = (u.hostname or "").lower()
    default = {"http": 80, "https": 443}.get(u.scheme)
    return host + ("" if u.port in (None, default) else f":{u.port}")


def _get(url, data=None):
    req = urllib.request.Request(url, data=data, headers=UA)
    with urllib.request.build_opener(_SameHost).open(req, timeout=25) as r:
        raw = r.read(3_000_000)
        return raw.decode(r.headers.get_content_charset() or "utf-8", "replace"), r.headers.get_content_type()


def _text(page):
    page = re.sub(r"(?is)<(script|style|noscript|svg|head)\b.*?</\1>", " ", page)
    page = re.sub(r"(?i)<(br|/p|/div|/li|/h\d|/tr)[^>]*>", "\n", page)
    page = html.unescape(re.sub(r"(?s)<[^>]+>", " ", page))
    return re.sub(r"\s*\n\s*", "\n", re.sub(r"[ \t\r\f\v\xa0]+", " ", page)).strip()


class Toolbox:
    """approve(title, detail, lasting) blocks until the user decides. lasting offers them ALWAYS as an answer."""

    def __init__(self, approve, remind, stopped, auto_approve, searxng):
        self.approve, self.remind, self.stopped = approve, remind, stopped
        self.auto, self.searxng = auto_approve, searxng
        self.sites, self.trusted = set(), set()

    def _ask(self, title, detail, trust=None):
        """trust is a name that the user may choose to allow until she is closed."""
        if self.auto() or trust in self.trusted:
            return
        answer = self.approve(title, detail, trust is not None)
        if not answer:
            raise ToolError("The user said no to this. Do not retry it another way; ask what they want instead.")
        if answer == ALWAYS:
            self.trusted.add(trust)

    def offer(self, provider=""):
        """Everything she can use right now: her own tools, then those of MCP servers."""
        return TOOLS + self.hub.tools(provider)

    def run(self, name, args):
        """Returns (text, is_error)."""
        try:
            if name in self.hub.names:
                return self._borrowed(name, args)
            validate(name, args)
            return clip(getattr(self, "t_" + name)(**{k: v for k, v in args.items()
                                                      if k in BY_NAME[name]["schema"]["properties"]})) or "(empty)", False
        except ToolError as e:
            return str(e), True
        except Exception as e:                      # reported to the model so it can adapt
            return f"{type(e).__name__}: {e}", True

    def _borrowed(self, name, args):
        """A tool of an MCP server."""
        if not isinstance(args, dict):
            raise ToolError("Arguments must be a JSON object.")
        server, tool = self.hub.names[name]
        self._ask(f"Use {tool} from {server.name}?", json.dumps(args, indent=2, ensure_ascii=False) if args else "(no details)", name)
        text, bad = self.hub.call(name, args, self.stopped)
        return clip(text) or "(empty)", bad

    def t_run_command(self, command, timeout=60):
        self._ask("Run this command?", command)
        kw = {"creationflags": subprocess.CREATE_NO_WINDOW} if sys.platform == "win32" else {"start_new_session": True}
        proc = subprocess.Popen(command, shell=True, cwd=Path.home(), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, **kw)
        chunks, size = [], [0]

        def pump():
            for block in iter(lambda: proc.stdout.read1(65536), b""):
                if size[0] < 5_000_000:             # keep draining, stop storing
                    chunks.append(block)
                    size[0] += len(block)

        reader = threading.Thread(target=pump, daemon=True)
        reader.start()
        end, note = time.monotonic() + min(max(timeout, 1), 600), ""
        while proc.poll() is None:
            if self.stopped() or time.monotonic() > end:
                note = "\n[stopped by user]" if self.stopped() else "\n[killed: timed out]"
                self._kill(proc)
                break
            time.sleep(0.05)
        reader.join(1)                              # a background child may hold the pipe open
        text = b"".join(list(chunks)).decode("utf-8", "replace")
        return f"{clip(text)}{note}\n[exit code {proc.poll()}]"

    @staticmethod
    def _kill(proc):
        if sys.platform == "win32":
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True,
                           creationflags=subprocess.CREATE_NO_WINDOW)
        else:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        proc.wait(5)

    def _guard(self, p, verb):
        if PRIVATE.search(p.as_posix()):
            self._ask(f"{verb} something that looks private?", str(p))

    def t_read_file(self, path, offset=0):
        p = resolve(path)
        self._guard(p, "Read")
        if not p.is_file():
            raise ToolError(f"Not a regular file: {p}")
        if p.stat().st_size > 20_000_000:
            raise ToolError("File is over 20 MB, use a command to look at part of it.")
        raw = p.read_bytes()
        if b"\0" in raw[:4096]:
            raise ToolError("That is a binary file.")
        text, offset = raw.decode("utf-8", "replace"), max(0, offset)
        part = text[offset:offset + MAX_OUT - 200]
        left = len(text) - offset - len(part)
        return part + (f"\n[{left} more characters, continue with offset={offset + len(part)}]" if left > 0 else "")

    def t_write_file(self, path, content):
        p = resolve(path)
        verb = "OVERWRITE" if p.exists() else "Create"
        self._ask(f"{verb} {p}?", content)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, "utf-8")
        return f"Wrote {len(content)} characters to {p}"

    def t_type_text(self, text, window="", press_enter=False):
        text = text.replace("\r\n", "\n").replace("\r", "\n").replace("\t", "    ")
        if press_enter:
            text = text.rstrip("\n") + "\n"
        if not text or len(text) > 2000:
            raise ToolError("Text must be 1 to 2000 characters. For more, use write_file.")
        if any(ord(c) < 32 and c != "\n" or 127 <= ord(c) < 160 for c in text):
            raise ToolError("Text must not contain control characters.")
        try:
            desk = desktop.open_desktop()
            try:
                mine = self.own_windows()
                if window:
                    want = window.lower()
                    hits = [w for w in desk.windows() if w not in mine and want in " ".join(desk.describe(w)).lower()]
                    target = hits[0] if hits else 0
                else:
                    now = desk.active()
                    target = now if now and now not in mine else self.last_window()
                if not target or not desktop.usable(target, desk):
                    raise ToolError(f"No window matches {window!r}." if window else
                                    "I don't know which window. Ask the user to click it once, then ask again.")
                app, title = desk.describe(target)
            finally:
                desk.close()
        except desktop.DesktopError as e:
            raise ToolError(str(e)) from None
        enter = " and press Enter" if "\n" in text else ""
        self._ask(f"Type this{enter} into {app}: {title[:80]}?", text.replace("\n", " ⏎\n"))
        job = self.perform(target, text)
        while not job.done.wait(0.1):
            job.cancel = job.cancel or self.stopped()
        if job.error:
            raise ToolError(f"Typed {job.typed} of {len(text)} characters into {app}, then stopped: {job.error}")
        return f"Typed all {len(text)} characters into {app}."

    def t_list_dir(self, path):
        p = resolve(path)
        self._guard(p, "List")
        rows = sorted(p.iterdir(), key=lambda e: (not e.is_dir(), e.name.lower()))
        return "\n".join([str(p)] + [e.name + ("/" if e.is_dir() else "") for e in rows[:400]]
                         + ([f"[{len(rows) - 400} more]"] if len(rows) > 400 else []))

    def t_web_search(self, query):
        base = self.searxng().rstrip("/")
        q = urllib.parse.urlencode({"q": query, "format": "json"})
        if base:
            rows = [f"{r.get('title')}\n{r.get('url')}\n{r.get('content') or ''}"
                    for r in json.loads(_get(f"{base}/search?{q}")[0]).get("results", [])[:8]]
            return "\n\n".join(rows) or "No results."
        q = urllib.parse.urlencode({"action": "query", "list": "search", "srsearch": query, "srlimit": 6, "format": "json"})
        hits = json.loads(_get(f"https://en.wikipedia.org/w/api.php?{q}")[0])["query"]["search"]
        rows = [f"{h['title']}\nhttps://en.wikipedia.org/wiki/{urllib.parse.quote(h['title'].replace(' ', '_'))}\n"
                f"{_text(h['snippet'])}" for h in hits]
        return "[Only Wikipedia was searched. For the whole web the user can set a SearXNG URL in Settings.]\n\n" + (
            "\n\n".join(rows) or "No results.")

    def t_fetch_url(self, url):
        if urllib.parse.urlsplit(url).scheme not in ("http", "https"):
            raise ToolError("Only http and https URLs.")
        site = _site(url)
        if site not in self.sites:
            self._ask(f"Visit {site}?", url)
            self.sites.add(site)
        body, kind = _get(url)
        return _text(body) if kind == "text/html" else body

    def t_open_thing(self, target):
        is_url = re.match(r"https?://", target)
        if not is_url:
            target = str(resolve(target))
            if not os.path.exists(target):
                raise ToolError(f"Does not exist: {target}")
        self._ask("Open this?", target)
        if sys.platform == "win32":
            os.startfile(target)
        else:
            subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", target], start_new_session=True,
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return "Opened."

    def t_system_info(self):
        return (f"Now: {time.strftime('%A %Y-%m-%d %H:%M %Z')}\nOS: {platform.platform()}\nHome: {Path.home()}\n"
                f"Desktop: {os.environ.get('XDG_CURRENT_DESKTOP') or os.environ.get('XDG_SESSION_TYPE') or 'unknown'}")

    def t_set_reminder(self, minutes, message):
        if not 0 < minutes <= 60 * 24 * 14:
            raise ToolError("Minutes must be above 0 and at most two weeks.")
        self.remind(float(minutes), message)
        return f"Reminder set for {minutes} minutes from now."

    def t_tell_cat(self, order):
        modes = {"follow_cursor": "cursor", "follow_me": "her", "sit": "sit", "hide": "off"}
        if order not in modes:
            raise ToolError("order must be one of: " + ", ".join(modes))
        self.cat(modes[order])
        return "The cat obeys."

    def t_write_diary(self, entry):
        return "Written." if self.diary.chat(entry) else "You wrote in it a moment ago. That is enough for now."

    def t_remember(self, fact):
        config.add_memory(fact.strip()[:300])
        return "Remembered."
