"""Her diary. She writes in it, it falls on the floor when she is gone, and whoever gets to it first can read it."""
import random
import threading
import time

from . import config, persona

PAGES, LONGEST = 80, 600                            # entries kept, and characters in each
AGAIN = 3 * 3600                                    # seconds until the same kind of thing is worth another entry
CHAT_AGAIN = 600


def pages(entries):
    """(when, text) for each entry."""
    return [(time.strftime("%d %b %Y, %H:%M", time.localtime(e["at"])), e["text"]) for e in entries]


class Diary:
    """entries is what she wrote. old holds the diaries of those before her, and where each of them is now: "floor", "you"
    (the user has it) or "her" (she found it, and knows everything in it)."""

    def __init__(self, cfg):
        self.cfg, self.lock = cfg, threading.Lock()  # she also writes from the brain's thread
        saved = config.load_diary()
        self.entries, self.old = saved.get("entries", []), saved.get("old", [])

    def save(self):
        try:
            config.save_diary({"entries": self.entries, "old": self.old})
        except OSError:
            pass

    def write(self, text, kind="chat"):
        text = " ".join(text.split())[:LONGEST]
        with self.lock:
            entry = {"at": time.time(), "kind": kind, "text": text[:1].upper() + text[1:]}
            self.entries = (self.entries + [entry])[-PAGES:]
            self.save()

    def lately(self, kind, seconds):
        return any(e["kind"] == kind and time.time() - e["at"] < seconds for e in self.entries)

    def event(self, kind, **more):
        """Something happened to her that she writes down without a model. Not every single time, except for the shotgun."""
        if kind in persona.DIARY and (kind == "gun" or not self.lately(kind, AGAIN)):
            self.write(persona.fill(random.choice(persona.DIARY[kind]), self.cfg, **more), kind)

    def chat(self, text):
        """The model writes about a conversation. False if she only just did."""
        text = persona.split_mood(text)[0]
        if not text or self.lately("chat", CHAT_AGAIN):
            return False
        self.write(text)
        return True

    def digest(self, entries, room):
        """The latest entries that fit into this many characters, for the model."""
        rows = []
        for when, text in reversed(pages(entries)):
            room -= len(when) + len(text) + 4
            if room < 0:
                break
            rows.append(f"- {when}: {text}")
        return "\n".join(reversed(rows))

    def at(self, place):
        return [b for b in self.old if b["where"] == place]

    def move(self, books, place):
        with self.lock:
            for b in books:
                b["where"] = place
            self.save()

    def fall(self):
        """She is gone. Her diary lands on the floor, together with any that she had found."""
        with self.lock:
            if self.entries:
                self.old.append({"name": self.cfg["name"], "where": "floor", "entries": self.entries})
            for b in self.old:
                b["where"] = "floor" if b["where"] == "her" else b["where"]
            self.entries, self.old = [], self.old[-20:]
            self.save()
