"""Procedural pixel art. Everything is drawn on a 64x78 grid and scaled up."""
import functools
import math

from PySide6.QtGui import QColor, QImage

W, H = 64, 78

PALETTES = {
    "sakura": {"hair": "#f59ac0", "hair_d": "#cf6a9e", "hair_l": "#ffc9de", "line": "#5a2648", "eye": "#3fa7d6", "eye_d": "#1d4e89"},
    "lavender": {"hair": "#b79cf0", "hair_d": "#8768c9", "hair_l": "#dccdff", "line": "#38265e", "eye": "#e0609a", "eye_d": "#8c2a63"},
    "mint": {"hair": "#7fdcc8", "hair_d": "#45a99a", "hair_l": "#c2f7ea", "line": "#1d4a50", "eye": "#f0a03c", "eye_d": "#9c5418"},
    "midnight": {"hair": "#4d5580", "hair_d": "#333859", "hair_l": "#7f8bc0", "line": "#171a30", "eye": "#e2506a", "eye_d": "#7d1c3a"},
    "honey": {"hair": "#f7d070", "hair_d": "#d19a3c", "hair_l": "#fff0b8", "line": "#5c3a1c", "eye": "#4fae72", "eye_d": "#1f5f3f"},
    "cherry": {"hair": "#dd5468", "hair_d": "#a3304c", "hair_l": "#ff98a0", "line": "#471425", "eye": "#f0b545", "eye_d": "#9c5f16"},
    "snow": {"hair": "#e4e8f6", "hair_d": "#a9b1d1", "hair_l": "#ffffff", "line": "#3a3e5e", "eye": "#8a7bf0", "eye_d": "#43389c"},
}
SKIN, SKIN_D, BLUSH = "#ffe3d3", "#f3b9a6", "#ff9d9d"
WHITE, CREAM, CREAM_D = "#ffffff", "#fff6ee", "#dccfdd"
NAVY, NAVY_D, NAVY_L = "#3d4a7c", "#2b3459", "#5a6aa6"
RED, RED_D = "#ef5a6f", "#b8354f"
TIGHTS, TIGHTS_D, BOOT, BOOT_L = "#54486b", "#40365a", "#8a5240", "#b8765c"
STONE, STONE_D, STONE_L, GRASS, GRASS_D = "#a4abc0", "#7b829b", "#cdd2e0", "#7cc46a", "#4f9650"
BOOK, BOOK_D, BOOK_L, GOLD = "#7058c4", "#4d3a94", "#9a86e6", "#ffd166"
GLYPHS = {"R": ("XXX.", "X..X", "X..X", "XXX.", "X.X.", "X..X", "X..X"), "I": ("X",) * 7,
          "P": ("XXX.", "X..X", "X..X", "XXX.", "X...", "X...", "X..."), "B": ("XXX.", "X..X", "X..X", "XXX.", "X..X", "X..X", "XXX."),
          "L": ("X...",) * 6 + ("XXXX",), "A": (".XX.", "X..X", "X..X", "XXXX", "X..X", "X..X", "X..X"),
          "M": ("X...X", "XX.XX", "X.X.X", "X.X.X", "X...X", "X...X", "X...X"), "!": ("X", "X", "X", "X", "X", ".", "X")}
SMALL_HEART = ("X.X", "XXX", ".X.")

MOODS = ("neutral", "happy", "sad", "angry", "shy", "surprised", "think", "sleepy", "smug")


class Layer(dict):
    """Sparse pixel layer: {(x, y): colour}."""

    def px(self, x, y, c):
        self[(x, y)] = c

    def rect(self, x0, y0, x1, y1, c):
        for y in range(y0, y1 + 1):
            for x in range(x0, x1 + 1):
                self[(x, y)] = c

    def ellipse(self, cx, cy, rx, ry, c, clip=False):
        for y in range(int(cy - ry) - 1, int(cy + ry) + 2):
            for x in range(int(cx - rx) - 1, int(cx + rx) + 2):
                if ((x - cx) / rx) ** 2 + ((y - cy) / ry) ** 2 < 1 and (not clip or (x, y) in self):
                    self[(x, y)] = c

    def poly(self, pts, c, clip=False):
        ys = [p[1] for p in pts]
        for y in range(math.floor(min(ys)), math.ceil(max(ys)) + 1):
            xs = []
            for (x0, y0), (x1, y1) in zip(pts, pts[1:] + pts[:1]):
                if (y0 <= y < y1) or (y1 <= y < y0):
                    xs.append(x0 + (y - y0) * (x1 - x0) / (y1 - y0))
            xs.sort()
            for a, b in zip(xs[::2], xs[1::2]):
                for x in range(round(a), round(b) + 1):
                    if not clip or (x, y) in self:
                        self[(x, y)] = c

    def stroke(self, pts, widths, c, clip=False):
        """Thick tapered curve through points."""
        n = len(pts) - 1
        for i in range(n):
            (x0, y0), (x1, y1) = pts[i], pts[i + 1]
            steps = int(max(abs(x1 - x0), abs(y1 - y0)) * 2) + 1
            for s in range(steps + 1):
                t = s / steps
                r = max(0.6, widths[i] + (widths[i + 1] - widths[i]) * t)
                self.ellipse(x0 + (x1 - x0) * t, y0 + (y1 - y0) * t, r, r, c, clip)

    def stamp(self, x, y, rows, c):
        for dy, row in enumerate(rows):
            for dx, cell in enumerate(row):
                if cell == "X":
                    self[(x + dx, y + dy)] = c

    def write(self, x, y, word, c, bold=False):
        for ch in word:
            for b in range(1 + bold):
                self.stamp(x + b, y, GLYPHS[ch], c)
            x += len(GLYPHS[ch][0]) + 1 + bold

    def mirror(self):
        for (x, y), c in list(self.items()):
            self[(W - 1 - x, y)] = c

    def outline(self, c):
        for x, y in list(self):
            for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                self.setdefault((x + dx, y + dy), c)


def to_image(layer, w=W, h=H):
    img = QImage(w, h, QImage.Format_ARGB32)
    img.fill(0)
    cache = {}
    for (x, y), c in layer.items():
        if 0 <= x < w and 0 <= y < h:
            img.setPixel(x, y, cache.setdefault(c, QColor(c).rgba()))
    return img


LOOP = 36                                      # every animation repeats after this many ticks
SPIN = 2 * math.pi / LOOP


@functools.lru_cache(maxsize=400)
def draw(palette="sakura", mood="neutral", mouth=0, blink=False, tick=0, action="idle"):
    """Return a W x H QImage. action: idle | work | read | drag | wave | walk-left | walk-right | carry-left | carry-right | lift | hug
    | sulk (back turned) | grave (what is left of her)."""
    p = PALETTES.get(palette, PALETTES["sakura"])
    if action == "grave":
        return to_image(_grave(p))
    line = p["line"]
    out = Layer()
    drag = action == "drag"
    carry = action.startswith("carry") or action == "lift"
    look = {"walk-left": -1, "walk-right": 1, "carry-left": -1, "carry-right": 1}.get(action, 0)
    stride = math.sin(tick * 6 * SPIN)
    bob = 0 if drag else (1 if abs(stride) < .5 else 0) if look else (1 if math.sin(tick * 3 * SPIN) > 0.2 else 0)
    sway = math.sin(tick * 2 * SPIN) * (2.6 if drag else 1.3)
    drift = -2 * look                          # hair trails behind her when she walks

    def put(layer, dy=0, ol=line):
        if ol:
            layer.outline(ol)
        for (x, y), c in layer.items():
            out[(x, y + dy)] = c

    # ---- twin tails
    for side in (-1, 1):
        def fx(x):
            return x if side < 0 else W - 1 - x
        s = sway + drift
        l = Layer()
        pts = [(fx(14), 17), (fx(9) + s * .3, 24), (fx(7.5) + s * .6, 36), (fx(9) + s, 48), (fx(6) + s * 1.3, 57)]
        l.stroke(pts, [3, 4.6, 5, 3.6, .8], p["hair"])
        dark = [(x + 2.6 * -side * 1.0, y) for x, y in pts]
        l.stroke(dark, [1, 1.7, 1.9, 1.3, .6], p["hair_d"], clip=True)
        light = [(x + side * 2.2, y) for x, y in pts[1:4]]
        l.stroke(light, [.6, .8, .6], p["hair_l"], clip=True)
        put(l, bob)

    # ---- back hair
    l = Layer()
    l.ellipse(31.5, 24, 17, 17, p["hair_d"])
    l.poly([(16, 26), (47, 26), (45, 43), (40, 40), (23, 40), (18, 43)], p["hair_d"])
    put(l, bob)

    # ---- legs
    for side in (0, 1):
        k = round(math.sin(tick * 5 * SPIN + side * 3) * 1.5) if drag else 0
        if look:
            k = -round(max(0, stride if side else -stride) * 3)
        x = 24 if side == 0 else 34
        l = Layer()
        l.rect(x, 57, x + 5, 70, TIGHTS)
        l.rect(x + (0 if side else 4), 57, x + (1 if side else 5), 70, TIGHTS_D)
        a, b = (x - 1, x + 5) if side == 0 else (x, x + 6)
        l.rect(x, 67, x + 5, 70, BOOT)
        l.rect(x, 67, x + 5, 67, BOOT_L)
        l.rect(a, 71, b, 74, BOOT)
        l.rect(a, 74, b, 74, line)
        l.rect(a + 1, 71, a + 2, 71, BOOT_L)
        put(l, k)

    # ---- skirt
    l = Layer()
    l.poly([(23, 51), (40, 51), (45, 61), (18, 61)], NAVY)
    for x0, x1 in ((27, 24), (31, 31), (36, 39)):
        l.stroke([(x0, 53), (x1, 60)], [.6, .6], NAVY_D, clip=True)
    for x, y in list(l):
        if y == 59:
            l[(x, y)] = NAVY_L
    put(l)

    # ---- torso: cosy turtleneck with a heart
    l = Layer()
    l.poly([(25, 39), (38, 39), (41, 45), (41, 54), (22, 54), (22, 45)], CREAM)
    l.poly([(38, 40), (41, 45), (41, 54), (37, 54)], CREAM_D, clip=True)
    for x in range(22, 42, 2):                 # ribbed hem
        l.rect(x, 53, x, 54, CREAM_D)
    l.rect(27, 38, 36, 41, CREAM)
    l.rect(27, 41, 36, 41, CREAM_D)
    for dy, spans in enumerate((((28, 30), (33, 35)), ((27, 36),), ((28, 35),), ((29, 34),), ((30, 33),), ((31, 32),))):
        for x0, x1 in spans:
            l.rect(x0, 44 + dy, x1, 44 + dy, RED)
    l.px(28, 45, "#ffb3bd")
    if action == "sulk":
        for xy, c in list(l.items()):
            if c in (RED, "#ffb3bd"):
                l[xy] = CREAM
    put(l, bob)

    # ---- arms
    def arm(pts):
        """One pose for both arms, or a [left, right] pair."""
        for m, pose in enumerate(pts if isinstance(pts[0], list) else [pts, pts]):
            q = [((W - 1 - x) if m else x, y) for x, y in pose]
            a = Layer()
            a.stroke(q[-2:], [1.9, 1.9], SKIN)
            a.stroke(q[:-1], [2.4, 3.0], CREAM)
            ex, ey = q[-2]
            a.ellipse(ex, ey, 2.9, 1.5, CREAM_D, clip=True)
            put(a, bob)

    down = [(24, 41), (20, 49), (20, 53)]
    flap = round(math.sin(tick * 6 * SPIN) * 1.5)
    up = [(24, 42), (16, 38), (12, 33 + flap)]
    chin = [(24, 42), (21, 47), (26, 43)]
    typing = tick % 2
    late_arms = None
    if look:
        swing = round(stride * 2)
        down = [[(24, 41), (20, 48), (20 + swing, 52)], [(24, 41), (20, 48), (20 - swing, 52)]]
    if action == "work":
        late_arms = [[(24, 42), (20, 48), (25, 51 + typing)], [(24, 42), (20, 48), (25, 52 - typing)]]
    elif action == "read":
        late_arms = [[(24, 42), (18, 49), (19, 56)], [(24, 42), (18, 49), (19, 56 - 2 * (tick % 12 in (0, 1)))]]
    elif drag:
        late_arms = up
    elif carry:                                # both hands over her head
        late_arms = [(24, 42), (15, 34), (15, 27)]
    elif action == "hug":
        late_arms = [(24, 42), (17, 44 + flap // 2), (10, 41 + flap // 2)]
    elif action == "wave":
        late_arms = [down, up]
    elif mood == "happy" and not look:
        late_arms = [(24, 42), (19, 46), (25, 47)]
    elif mood == "shy" and not look:
        late_arms = [(24, 42), (21, 48), (29, 49)]
    elif mood == "think" and not look:
        late_arms = [down, chin]
    else:
        arm(down)

    # ---- cat ears (behind the hair)
    l = Layer()
    tw = 1 if tick % 23 in (0, 1) else 0
    l.poly([(15, 17), (15 - tw, 2 + tw), (28, 9)], p["hair"])
    l.poly([(17, 13), (17 - tw, 6 + tw), (24, 10)], p["hair_d"] if action == "sulk" else BLUSH, clip=True)
    l.mirror()
    put(l, bob)

    if action == "sulk":
        _back_of_head(put, p, bob)
    else:
        _front_of_head(put, p, mood, mouth, blink, tick, look, bob)

    # ---- ribbons
    for m in (0, 1):
        l = Layer()
        q = (lambda x: W - 1 - x) if m else (lambda x: x)
        l.poly([(q(14), 16), (q(8), 11), (q(8), 19)], RED)
        l.poly([(q(14), 16), (q(17), 10), (q(20), 17)], RED)
        l.rect(min(q(13), q(15)), 14, max(q(13), q(15)), 17, RED_D)
        put(l, bob, RED_D)

    if action == "work":
        l = Layer()
        l.poly([(20, 50), (43, 50), (45, 62), (18, 62)], "#c9cfdf")
        l.rect(20, 51, 43, 52, "#e6eaf5")
        l.ellipse(31.5, 57, 2, 2, RED)
        put(l)
    if action == "read":                       # an open diary, seen from behind
        l = Layer()
        l.poly([(19, 48), (31, 50), (31, 61), (19, 59)], BOOK)
        l.poly([(44, 48), (32, 50), (32, 61), (44, 59)], BOOK)
        l.rect(31, 50, 32, 61, BOOK_D)
        l.stamp(37, 53, SMALL_HEART, GOLD)
        put(l)
        l = Layer()
        for i in range(12):                    # the pages stick out on top
            l.px(20 + i, 47 + i // 6, WHITE)
            l.px(43 - i, 47 + i // 6, WHITE)
        put(l, 0, None)
    if late_arms:
        arm(late_arms)

    # ---- floating symbols
    if mood == "think":
        for i in range(tick // 3 % 4):
            out[(49 + i * 4, 6)] = out[(50 + i * 4, 6)] = out[(49 + i * 4, 7)] = out[(50 + i * 4, 7)] = p["hair_d"]
    if mood == "sleepy":
        for i in range(tick // 4 % 3 + 1):
            x, y, n = 48 + i * 5, 12 - i * 4, 2 + i // 2
            for d in range(n + 1):
                out[(x + d, y - n)] = out[(x + d, y)] = out[(x + n - d, y - n + d)] = NAVY_L
    if action == "hug" or mood in ("happy", "shy") and tick % 18 < 11:
        rise = tick % 18 // 4
        for ox, oy in ((56, 4 - rise), (3, 1 + rise), (1, 66 - rise), (57, 62 + rise)) if action == "hug" else ((56, 4 - rise),):
            for dx, dy in ((0, 0), (1, 0), (3, 0), (4, 0), (0, 1), (1, 1), (2, 1), (3, 1), (4, 1), (1, 2), (2, 2), (3, 2), (2, 3)):
                out[(ox + dx, oy + dy)] = RED
    if mood == "angry" and action != "hug":
        for dx, dy in ((0, 1), (1, 1), (1, 0), (3, 0), (3, 1), (4, 1), (0, 3), (1, 3), (1, 4), (3, 3), (4, 3), (3, 4)):
            out[(54 + dx, 3 + dy)] = RED

    return to_image(out)


def _grave(p):
    """A headstone with her ears and one of her ribbons."""
    out = Layer()

    def put(layer, ol):
        layer.outline(ol)
        out.update(layer)

    l = Layer()
    l.poly([(18, 40), (17, 24), (30, 33)], p["hair"])
    l.poly([(20, 37), (19, 28), (27, 34)], BLUSH, clip=True)
    l.mirror()
    put(l, p["line"])
    l = Layer()
    l.ellipse(31.5, 46, 17, 15, STONE)
    l.rect(15, 46, 48, 72, STONE)
    l.rect(45, 44, 48, 72, STONE_D)
    l.stroke([(18, 46), (21, 38), (28, 34)], [.7, .8, .6], STONE_L, clip=True)
    l.rect(16, 47, 16, 70, STONE_L)
    l.write(25, 43, "RIP", "#4a4f68", bold=True)
    l.stamp(30, 54, SMALL_HEART, RED)
    for x, y in ((37, 62), (38, 63), (38, 64), (39, 65), (38, 66), (39, 67), (40, 68)):    # a crack
        l.px(x, y, STONE_D)
    put(l, "#3b3f57")
    l = Layer()                                # the ribbon, left on one ear
    l.poly([(47, 33), (54, 28), (54, 37)], RED)
    l.poly([(47, 33), (41, 28), (40, 36)], RED)
    l.rect(46, 31, 48, 35, RED_D)
    put(l, RED_D)
    l = Layer()
    l.rect(9, 73, 54, 75, GRASS)
    for x, h in ((9, 3), (12, 5), (15, 2), (47, 3), (50, 6), (53, 4), (22, 2), (38, 2)):
        l.rect(x, 73 - h, x, 73, GRASS if x % 2 else GRASS_D)
    put(l, "#2f5a3a")
    l = Layer()                                # a flower
    l.rect(12, 62, 12, 70, GRASS_D)
    for dx, dy in ((0, -2), (0, 2), (-2, 0), (2, 0), (1, 1), (-1, -1), (1, -1), (-1, 1)):
        l.px(12 + dx, 60 + dy, WHITE)
    l.rect(11, 60, 13, 60, GOLD)
    l.rect(12, 59, 12, 61, GOLD)
    put(l, "#5a6a80")
    return out


def _back_of_head(put, p, bob):
    l = Layer()
    l.ellipse(31.5, 23, 17.2, 17, p["hair"])
    l.poly([(15, 24), (48, 24), (46, 42), (42, 45), (38, 42), (34, 46), (29, 46), (25, 42), (21, 45), (17, 42)], p["hair"])
    for pts in ([(31, 8), (32, 22), (31, 42)], [(23, 14), (20, 28), (22, 41)], [(40, 14), (43, 28), (41, 41)]):
        l.stroke(pts, [.6, .8, .6], p["hair_d"], clip=True)
    for y, spans in ((12, ((21, 28), (35, 41))), (13, ((19, 24), (38, 44)))):
        for x0, x1 in spans:
            l.rect(x0, y, x1, y, p["hair_l"])
    put(l, bob)


def _front_of_head(put, p, mood, mouth, blink, tick, look, bob):
    # ---- face
    l = Layer()
    l.ellipse(31.5, 25, 14, 13, SKIN)
    l.poly([(19, 29), (44, 29), (37, 38), (33, 40), (30, 40), (26, 38)], SKIN)
    for x, y in list(l):                       # shadow cast by the fringe
        if y <= 21:
            l[(x, y)] = SKIN_D
    put(l, bob)

    f = Layer()
    _face(f, p, mood, mouth, blink, tick, look)
    put(f, bob, None)

    # ---- fringe and side locks
    l = Layer()
    l.ellipse(31.5, 22, 17.2, 16, p["hair"])
    for x, y in list(l):
        if y > 17:
            del l[(x, y)]
    for tri in ([(14, 17), (22, 17), (17, 28)], [(19, 17), (28, 17), (23, 25)], [(25, 17), (34, 17), (30, 26)],
                [(32, 17), (41, 17), (37, 24)], [(38, 17), (45, 17), (43, 25)], [(43, 17), (49, 17), (46, 28)]):
        l.poly(tri, p["hair"])
    l.poly([(14, 17), (17, 17), (18, 30), (16, 38), (14, 29)], p["hair"])
    l.poly([(46, 17), (49, 17), (49, 29), (47, 38), (45, 30)], p["hair"])
    for a, b in (((22, 17), (22, 22)), ((29, 14), (30, 23)), ((38, 15), (37, 21)), ((44, 17), (44, 22))):
        l.stroke([a, b], [.6, .6], p["hair_d"], clip=True)
    for y, spans in ((11, ((21, 27), (35, 39))), (12, ((19, 24), (30, 33), (38, 42))), (13, ((18, 20),))):
        for x0, x1 in spans:                   # shine band
            for x in range(x0, x1 + 1):
                if (x, y) in l:
                    l[(x, y)] = p["hair_l"]
    put(l, bob)


def _face(f, p, mood, mouth, blink, tick, look=0):
    line = p["line"]
    closed = blink or mood == "sleepy"
    for m in (0, 1):
        def q(x):
            return W - 1 - x if m else x
        gaze = -look if m else look              # pupils slide the way she is walking
        if mood == "happy" and mouth == 0 or mood == "happy" and blink:      # ^ ^
            for x, y in ((19, 30), (20, 29), (21, 28), (22, 27), (23, 27), (24, 28), (25, 29), (26, 30)):
                f.px(q(x), y, line)
                f.px(q(x), y + 1, line)
        elif closed:                                                         # soft lashes
            for x, y in ((19, 29), (20, 30), (21, 31), (22, 31), (23, 31), (24, 31), (25, 30), (26, 29)):
                f.px(q(x), y, line)
        else:
            top = 27 if mood in ("smug", "angry") else 25
            for y in range(top, 34):
                for x in range(20, 27):
                    if y in (33,) and x in (20, 26):
                        continue
                    f.px(q(x), y, WHITE)
            iris0 = 26 if mood == "surprised" else top
            for y in range(iris0, 34):
                for x in range(21, 26):
                    if y == 33 and x in (21, 25):
                        continue
                    if mood == "surprised" and (x in (21, 25) or y in (26, 33)):
                        continue
                    f.px(q(x + gaze), y, p["eye_d"] if y < 30 else p["eye"])
            for y in (28, 29, 30):
                f.px(q(23 + gaze), y, line)
            # Highlights sit on the same side in both eyes, like a real light source.
            hx = (21 if not m else W - 1 - 25) + look
            up = 0 if mood != "think" else -1
            for dx, dy in ((0, 0), (1, 0), (0, 1), (1, 1)):
                f.px(hx + dx, max(top, 26) + dy + up, WHITE)
            f.px(hx + 3, 31, p["hair_l"])
            for x in range(19, 27):
                f.px(q(x), top - 1, line)
            f.px(q(19), top, line)
            f.px(q(18), top, line)
            for x in range(21, 26):
                f.px(q(x), 34, SKIN_D)
        if mood == "angry":
            for i in range(5):
                f.px(q(21 + i), 22 + i // 2, line)
        if mood == "sad":
            for i in range(5):
                f.px(q(21 + i), 23 - i // 2, line)
            if tick % 12 < 8:
                for d in (0, 1):
                    f.px(q(20), 34 + d + tick % 12 // 3, "#8fd3ff")
        # blush
        strong = mood in ("shy", "happy")
        for x in range(18, 22 if not strong else 23):
            f.px(q(x), 35, BLUSH)
            if strong:
                f.px(q(x), 34, BLUSH)
    # mouth
    d = "#a03a52"
    if mouth == 1:
        f.rect(30, 36, 33, 37, d)
    elif mouth == 2:
        f.rect(29, 36, 34, 36, d)
        f.rect(30, 37, 33, 38, d)
        f.rect(31, 38, 32, 38, BLUSH)
    elif mood == "happy":
        f.rect(28, 35, 35, 35, d)
        f.rect(29, 36, 34, 37, d)
        f.rect(30, 38, 33, 38, BLUSH)
    elif mood == "surprised":
        f.rect(31, 36, 32, 38, d)
    elif mood in ("sad", "angry"):
        for x, y in ((29, 38), (30, 37), (31, 36), (32, 36), (33, 37), (34, 38)):
            f.px(x, y, d)
    elif mood == "think":
        f.rect(30, 37, 32, 37, d)
    else:                                                                    # :3
        for x, y in ((28, 35), (29, 36), (30, 36), (31, 35), (32, 35), (33, 36), (34, 36), (35, 35)):
            f.px(x, y, d)
        if mood == "smug":
            f.px(35, 36, WHITE)
