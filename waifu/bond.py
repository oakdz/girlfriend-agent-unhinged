"""How she feels about you: a 0-100 affection score, plus sulking when you push it."""
import re
import time

from . import config

START = 60
COST = {"drop": 12, "shake": 9, "poke": 6, "scold": 8}
GAIN = {"pat": 3, "hug": 5, "sorry": 3, "chat": 1}
HEAL = {"pat": 1, "hug": 2, "sorry": 1}             # progress towards being forgiven
FORGIVE = 4
SCOLD = re.compile(r"\b(you('?re| are) (so )?(useless|stupid|dumb|lazy|terrible)|you idiot|bad girl|try harder|"
                   r"do (it|this) (properly|right)|i'?m (so |really )?(angry|mad|pissed|furious) (at|with) you)\b", re.I)
SULKING = ("\n\n(Private note from the program, do not mention it: you are upset with them and giving them the silent treatment. "
           "Do not do tasks or use tools now, just refuse with a few cold words such as \"...hmph.\" If this message is a sincere "
           "apology or truly sweet, soften a little and score it 3 or more. An insincere or demanding one gets 0 or less.)")
SCOLDED = ("\n\n(Private note from the program, do not mention it: they are angry with you, and it stings. Work differently this time. "
           "Drop the cute noises, keep the talk short and a little cold or hurt. Think the problem through first, consider a "
           "second approach, do the whole job, and check the result with your tools before you say it is done. "
           "Being scolded does not make risky shortcuts okay.)")
SULK_SECONDS = 600                                  # she always gets over it by herself
SORRY = re.compile(r"\b(sorry|gomen\w*|sumimasen|apologi[sz]e|my bad|forgive me)\b|ごめん", re.I)


class Bond:
    def __init__(self, cfg):
        self.cfg = cfg
        saved = config.load_bond()
        self.love = max(0, min(100, int(saved.get("love", START))))
        self.dead = bool(saved.get("dead"))         # shot, and there is no new girlfriend yet
        self.sulk_until = float(saved.get("sulk_until", 0))
        self.healed, self.recent = 0, []

    def save(self):
        try:
            config.save_bond({"love": self.love, "sulk_until": self.sulk_until, "dead": self.dead})
        except OSError:
            pass

    @property
    def sulking(self):
        left = self.sulk_until - time.time()
        return self.cfg["moody"] and 0 < left <= SULK_SECONDS

    @property
    def over(self):
        """Nothing left between you. This is what unlocks the shotgun."""
        return self.cfg["moody"] and self.love == 0 and not self.dead

    def die(self):
        self.dead, self.sulk_until = True, 0
        self.save()

    def restart(self):
        """Somebody new."""
        self.love, self.dead, self.sulk_until, self.healed, self.recent = START, False, 0, 0, []
        self.save()

    def shock(self, points):
        """She read the diary of the one before her. Counts three times as much as talk, but it never ends things by itself."""
        if self.cfg["moody"]:
            self.love = max(5, min(100, self.love + 3 * max(-10, min(5, points))))
            self.save()

    def annoy(self, how, cost=None):
        """Returns True if this was the last straw and she starts sulking."""
        if not self.cfg["moody"]:
            return False
        already, now = self.sulking, time.time()
        self.love = max(0, self.love - (COST[how] if cost is None else cost))
        self.recent = [t for t in self.recent if now - t < 90] + [now]
        self.healed = 0
        if already or len(self.recent) >= 3 or self.love < 20:
            self.sulk_until, self.recent = now + SULK_SECONDS, []
        self.save()
        return self.sulking and not already

    def judge(self, points):
        """The model's verdict on how the user just spoke. Returns hurt, sulk, or what please() returns."""
        points = max(-10, min(5, points))
        if not self.cfg["moody"] or points == 0:
            return "sulking" if self.sulking else "happy"
        if points > 0:
            return self.please("chat", points, 2 if points >= 3 else 1)
        if points <= -4:                            # properly mean, counts like being dropped
            return "sulk" if self.annoy("words", -points) else "hurt"
        self.love, self.healed = max(0, self.love + points), 0
        self.save()
        return "hurt"

    def please(self, how, gain=None, heal=None):
        """Returns "sulking", "forgiven" or "happy"."""
        was = self.sulking
        self.love = min(100, self.love + (GAIN[how] if gain is None else gain))
        result = "happy"
        if was:
            self.healed += HEAL.get(how, 0) if heal is None else heal
            result = "sulking"
            if self.healed >= FORGIVE:
                self.sulk_until, self.healed, result = 0, 0, "forgiven"
                self.love = max(self.love, 35)
        self.save()
        return result

    def status(self):
        if self.sulking:
            return f"Ignoring you ({max(1, round((self.sulk_until - time.time()) / 60))} min left)"
        return ("Hurt" if self.love < 25 else "Distant" if self.love < 50 else "In love" if self.love < 80
                else "Head over heels")

    def note(self, angry=False):
        """Told to the model with each message, so her tone matches."""
        if angry:
            return SCOLDED
        if self.sulking:
            return SULKING
        if not self.cfg["moody"]:
            return ""
        feel = ("hurt and wary, short answers, slowly warming up" if self.love < 25 else
                "a bit distant and tsundere" if self.love < 50 else
                "close and affectionate" if self.love < 80 else "head over heels, extra sweet")
        return f"\n\n(Private note from the program, do not mention it: your affection is {self.love}/100, you feel {feel}.)"
