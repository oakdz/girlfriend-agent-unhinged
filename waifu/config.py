"""Settings, memories and chat history, stored in the user's config folder."""
import json
import os
import sys
from pathlib import Path

if sys.platform == "win32":
    DIR = Path(os.environ.get("APPDATA", Path.home())) / "pixel-waifu"
else:
    DIR = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "pixel-waifu"

# id: (label, base_url, environment variable that can supply the key)
PROVIDERS = {
    "ollama": ("Ollama (local, no key)", "http://localhost:11434", ""),
    "anthropic": ("Claude (Anthropic)", "", "ANTHROPIC_API_KEY"),
    "openai": ("OpenAI", "https://api.openai.com/v1", "OPENAI_API_KEY"),
    "deepseek": ("DeepSeek", "https://api.deepseek.com", "DEEPSEEK_API_KEY"),
    "gemini": ("Google Gemini", "https://generativelanguage.googleapis.com/v1beta/openai/", "GEMINI_API_KEY"),
    "openrouter": ("OpenRouter", "https://openrouter.ai/api/v1", "OPENROUTER_API_KEY"),
    "custom": ("Custom OpenAI-compatible", "http://localhost:1234/v1", ""),
}

DEFAULTS = {
    "provider": "ollama",
    "models": {"anthropic": "claude-opus-5-6", "deepseek": "deepseek-flash"},   # one remembered model per provider
    "keys": {},
    "urls": {},                                   # overrides for ollama/custom only
    "num_ctx": 16384,
    "searxng": "",
    "name": "Mochi",
    "call_me": "senpai",
    "palette": "sakura",
    "scale": 4,
    "auto_approve": False,
    "idle_chatter": True,
    "wander": True,
    "theatrics": True,
    "moody": True,
    "cat": "her",                                 # her | cursor | sit | off
    "cat_name": "Mikan",
    "always_on_top": True,
    "pos": None,
    "setup_done": False,
}


def _read(name, fallback):
    try:
        return json.loads((DIR / name).read_text("utf-8"))
    except (OSError, ValueError):
        return fallback


def _write(name, data):
    """Atomic write, readable only by the owner because it can hold API keys."""
    DIR.mkdir(parents=True, exist_ok=True)
    tmp = DIR / (name + ".tmp")
    tmp.unlink(missing_ok=True)
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2, ensure_ascii=False)
    os.replace(tmp, DIR / name)


class Config(dict):
    def __init__(self):
        super().__init__(json.loads(json.dumps(DEFAULTS)))
        saved = _read("config.json", {})
        if isinstance(saved, dict):
            self.update({k: v for k, v in saved.items() if k in DEFAULTS})

    def save(self):
        _write("config.json", dict(self))

    @property
    def model(self):
        return self["models"].get(self["provider"], "")

    def key(self, provider=None):
        provider = provider or self["provider"]
        env = PROVIDERS[provider][2]
        return self["keys"].get(provider) or (os.environ.get(env, "") if env else "")

    def url(self, provider=None):
        provider = provider or self["provider"]
        return (self["urls"].get(provider) or PROVIDERS[provider][1]).rstrip("/")


def load_memories():
    return _read("memories.json", [])


def add_memory(fact):
    facts = load_memories()
    if fact not in facts:
        facts.append(fact)
        _write("memories.json", facts[-200:])


def load_bond():
    saved = _read("bond.json", {})
    return saved if isinstance(saved, dict) else {}


def save_bond(data):
    _write("bond.json", data)


def load_history():
    return _read("history.json", [])


def save_history(items):
    _write("history.json", items[-200:])
