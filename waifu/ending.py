"""When it is over: the shotgun, the diary on the floor, and the next girlfriend."""
import functools
import html
import math
import random

from PySide6.QtCore import QObject, QPoint, QRect, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QCursor, QGuiApplication, QImage, QPainter, QPixmap
from PySide6.QtWidgets import (QComboBox, QDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QTextBrowser,
                               QVBoxLayout)

from . import diary, persona, sprite
from .screen import Picture, area_at, clamp, in_use, on_wayland, pixel_scale
from .sprite import BOOK, BOOK_D, BOOK_L, CREAM_D, GOLD, H, W, WHITE, Layer, to_image

GUN_W, GUN_H, MUZZLE = 50, 18, 6                    # MUZZLE is the row of the barrels
STEEL, STEEL_D, STEEL_L, DARK = "#6f7794", "#474d68", "#aab2ca", "#241c30"
WOOD, WOOD_D, WOOD_L = "#a8653f", "#7c462b", "#d1935f"
SIDE, SKY = 62, 44                                  # room around her for the flying pixels


@functools.lru_cache
def gun(left):
    """A double-barrelled shotgun. Drawn pointing right."""
    out = Layer()

    def put(layer):
        layer.outline(DARK)
        out.update(layer)

    l = Layer()                                     # stock
    l.poly([(14, 5), (14, 10), (10, 11), (3, 16), (1, 15), (1, 9), (8, 6)], WOOD)
    l.stroke([(3, 10), (8, 7.4), (13, 6)], [.7, .8, .6], WOOD_L, clip=True)
    l.stroke([(3, 15), (10, 11)], [.6, .6], WOOD_D, clip=True)
    l.rect(1, 9, 1, 15, DARK)
    put(l)
    l = Layer()                                     # trigger guard
    for x, y in ((16, 11), (16, 12), (17, 13), (18, 13), (19, 13), (20, 12), (20, 11), (18, 11)):
        l.px(x, y, STEEL_D)
    out.update(l)
    l = Layer()                                     # barrels
    l.rect(21, 4, 48, 5, STEEL)
    l.rect(21, 4, 48, 4, STEEL_L)
    l.rect(21, 7, 48, 8, STEEL_D)
    l.rect(21, 6, 48, 6, DARK)
    l.rect(47, 4, 48, 8, STEEL_D)
    l.px(47, 3, GOLD)
    put(l)
    l = Layer()
    l.rect(24, 9, 35, 11, WOOD)
    l.rect(24, 9, 35, 9, WOOD_L)
    for x in (26, 29, 32):
        l.rect(x, 10, x, 11, WOOD_D)
    put(l)
    l = Layer()                                     # receiver
    l.rect(14, 4, 21, 10, STEEL)
    l.rect(14, 4, 21, 4, STEEL_L)
    l.rect(14, 10, 21, 10, STEEL_D)
    l.rect(16, 6, 18, 7, GOLD)
    put(l)
    if left:
        out = Layer({(GUN_W - 1 - x, y): c for (x, y), c in out.items()})
    return to_image(out, GUN_W, GUN_H)


@functools.lru_cache
def star(rx, ry, points, colours, word=""):
    """A comic-book explosion, with a word in it if you like."""
    w, h = rx * 2 + 4, ry * 2 + 4
    out = Layer()
    for shrink, c in zip((1, .74, .45), colours):
        out.poly([(rx + 2 + math.cos(a) * rx * r, ry + 2 + math.sin(a) * ry * r) for a, r in
                  ((math.pi * i / points, shrink * (1 if i % 2 == 0 else .68)) for i in range(points * 2))], c)
    out.outline(DARK)
    if word:
        text = Layer()
        text.write(rx + 2 - (sum(len(sprite.GLYPHS[c][0]) + 2 for c in word) - 1) // 2, ry - 1, word, WHITE, bold=True)
        text.outline(DARK)
        out.update(text)
    return to_image(out, w, h)


@functools.lru_cache
def closed_book():
    out = Layer()
    out.rect(1, 9, 21, 11, WHITE)                   # pages
    out.rect(1, 10, 21, 10, CREAM_D)
    out.poly([(5, 1), (24, 1), (21, 8), (1, 8)], BOOK)
    out.poly([(5, 1), (8, 1), (4, 8), (1, 8)], BOOK_D, clip=True)
    out.rect(9, 1, 23, 1, BOOK_L)
    out.rect(1, 12, 21, 12, BOOK_D)
    out.stamp(13, 3, sprite.SMALL_HEART, GOLD)
    out.outline(DARK)
    return to_image(out, 27, 14)


class Scene(QObject):
    """Plays a script: one yield is one frame."""

    def __init__(self):
        super().__init__()
        self.script = None
        self.timer = QTimer(self, interval=33, timeout=self.frame)

    def play(self, script):
        self.script = script
        self.timer.start()

    def stop(self):
        self.timer.stop()
        self.script = None

    def frame(self):
        script = self.script
        try:
            next(script)
        except StopIteration:
            if self.script is script:               # else it already started the next one
                self.stop()


class Shotgun(Scene):
    """Follows the mouse and points at her, until it is fired or put away."""

    def __init__(self, girl, cfg):
        super().__init__()
        self.girl, self.cfg = girl, cfg
        self.gun, self.left = None, None

    def aim(self):
        if not on_wayland():                        # no window can follow the mouse there, so only the cursor changes
            self.gun = Picture(self.cfg, "pixel-shotgun")
            self.left = None
            self.play(self._follow())

    def put_away(self):
        self.stop()
        if self.gun:
            self.gun.close()
            self.gun = None

    def fire(self, book, done):
        """book falls out of her, done() is called when the smoke has cleared."""
        if self.gun:
            self.play(self._bang(QCursor.pos(), book, done))
        else:
            self.girl.dead = True
            self.girl.step()
            done()

    def _follow(self):
        while True:
            self.gun.raise_()                       # she and the cat keep climbing to the top too
            for _ in range(10):
                self._point(QCursor.pos())
                yield

    def _point(self, at, kick=0):
        s, left = self.cfg["scale"], at.x() > self.girl.geometry().center().x()
        if left != self.left and not kick:
            self.left = left
            self.gun.draw(gun(left))
        gap = (3 + kick) * s
        self.gun.move(at.x() + gap if self.left else at.x() - gap - self.gun.width(), at.y() - (MUZZLE + kick // 3) * s)
        if not self.gun.isVisible():
            self.gun.show()
            self.gun.raise_()

    def _bang(self, at, book, done):
        """A flash, then she bursts into her own pixels. The diary drops out, and a gravestone lands where she stood."""
        girl, s = self.girl, self.cfg["scale"]
        self._point(at)
        home, spot, away = girl.pos(), book.spot(girl), -1 if self.left else 1
        corner = QPoint(home.x() - SIDE * s, home.y() - SKY * s)
        hx, hy = (at.x() - corner.x()) // s, (at.y() - corner.y()) // s
        body, bits = sprite.draw(*girl.key), []
        for y in range(H):
            for x in range(W):
                c = body.pixel(x, y)
                if c >> 24:
                    x1, y1 = x + SIDE, y + SKY
                    bits.append([x1, y1, away * random.uniform(.2, 4.5) + (x1 - hx) * .07,
                                 random.uniform(-4.4, .3) + (y1 - hy) * .05, random.randint(20, 54), c])
        air = Picture(self.cfg, "pixel-bang")
        air.move(corner)
        canvas = QImage(W + 2 * SIDE, H + SKY, QImage.Format_ARGB32)
        flash = star(13, 11, 8, ("#ff8a3c", "#ffd84d", WHITE))
        sign = star(38, 21, 11, ("#e8432e", "#ff9f2e"), "BLAM!")
        white, floor, right = QColor(WHITE).rgba(), H + SKY - 3, W + 2 * SIDE
        toss = book.toss(home + QPoint(girl.width() // 2, girl.height() // 2), spot)
        for f in range(56):
            canvas.fill(0)
            if f < 3:
                for b in bits:
                    canvas.setPixel(b[0], b[1], white)
            else:
                flying = []
                for b in bits:
                    b[0] += b[2]
                    b[1] += b[3]
                    b[3] += .34
                    b[4] -= 1
                    if b[1] > floor:                # bounce a little, then lie there
                        b[1], b[2], b[3] = floor, b[2] * .5, b[3] * -.35
                    if b[4] > 0 and 0 <= b[0] < right:
                        flying.append(b)
                        if b[1] >= 0:
                            canvas.setPixel(int(b[0]), int(b[1]), b[5])
                bits = flying
            p = QPainter(canvas)
            if f < 4:
                p.drawImage(hx - flash.width() // 2 - away * 2, hy - flash.height() // 2, flash)
            if f < 22:
                p.drawImage(SIDE + W // 2 - sign.width() // 2, 0 if f else 3, sign)
            p.end()
            air.draw(canvas)
            if f == 0:
                air.show()
                air.raise_()
                girl.hide()
            if f < 12:
                self._point(at, (4, 9, 8, 7, 6, 5, 4, 3, 2, 2, 1, 1)[f])
                self.gun.raise_()
            elif f == 24:
                self.gun.close()
            if f > 5:
                next(toss, None)
            yield
        air.close()
        self.gun = None
        girl.dead = True
        girl.step()
        drop = min(girl.height(), home.y() - area_at(girl.geometry().center()).top())
        for f in range(8):
            girl.move(home.x(), home.y() - round(drop * (1 - (f / 7) ** 2)))
            girl.show()
            yield
        for up in (2, 3, 2, 0):                     # thud
            girl.move(home.x(), home.y() - up * s)
            yield
        done()


class Book(Picture):
    """A diary on the floor. Click it to pick it up."""
    picked = Signal()

    def __init__(self, cfg):
        super().__init__(cfg, "pixel-diary", solid=True)
        self.setCursor(Qt.PointingHandCursor)
        self.top = QTimer(self, interval=2000, timeout=self.stay_up)
        self.apply()

    def apply(self):
        shown = self.isVisible()
        self.set_flags()
        self.draw(closed_book())
        if shown:
            self.show()

    def stay_up(self):
        if self.isVisible() and self.cfg["always_on_top"] and not in_use() and QGuiApplication.platformName() == "xcb":
            self.raise_()

    def spot(self, girl):
        """On the floor beside her, past where the cat sits, on a side that has room."""
        g, a, gap = girl.geometry(), area_at(girl.geometry().center()), 32 * self.cfg["scale"]
        x = g.right() + gap
        if x + self.width() > a.right():
            x = max(a.left(), g.left() - gap - self.width())
        return QPoint(x, g.bottom() + 1 - self.height())

    def lie(self, girl):
        if not on_wayland():
            self.move(self.spot(girl))
            self.show()
            self.top.start()

    def toss(self, start, spot):
        """Flies out in an arc, bounces twice, and stays."""
        x0, y0 = start.x() - self.width() // 2, start.y()
        for frames, a, b, high in ((17, 0, .72, 26), (8, .72, .92, 7), (5, .92, 1, 2)):
            for f in range(1, frames + 1):
                t = f / frames
                ground = y0 + (spot.y() - y0) * (t * t if a == 0 else 1)
                self.move(round(x0 + (spot.x() - x0) * (a + (b - a) * t)),
                          round(ground - math.sin(t * math.pi) * high * self.cfg["scale"]))
                if not self.isVisible():
                    self.show()
                self.raise_()
                yield
        self.top.start()

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.picked.emit()


def walk_to(girl, book):
    """She goes and gets it, unless it disappears from under her nose. One yield is one frame."""
    pace = girl.cfg["scale"] * .9
    while book.isVisible():
        b = book.geometry()
        goal = clamp(QRect(b.center().x() - girl.width() // 2, b.bottom() + 1 - girl.height(), girl.width(), girl.height()))
        dx, dy = goal.x() - girl.x(), goal.y() - girl.y()
        far = math.hypot(dx, dy)
        if far <= pace:
            break
        girl.acting = "walk-left" if dx < 0 else "walk-right"
        girl.move(round(girl.x() + dx / far * pace), round(girl.y() + dy / far * pace))
        girl.moved.emit()
        yield
    girl.acting = None


class Reader(QDialog):
    """For reading a diary that is not yours."""
    BACK = 2                                        # result code of "Put it back"

    def __init__(self, books, cfg):
        super().__init__()
        self.books = books
        self.setWindowTitle(" & ".join(f"{b['name']}'s diary" for b in books))
        self.setWindowFlag(Qt.WindowStaysOnTopHint, cfg["always_on_top"])
        self.resize(430, 480)
        rows = []
        for b in books:
            rows.append(f'<h3 align="center">{html.escape(b["name"])}\'s diary</h3>')
            for when, text in diary.pages(b["entries"]):
                rows.append(f'<p style="margin:10px 8px;"><span style="color:#a5839a; font-size:11px;">{when}</span><br>{html.escape(text)}</p>')
        page = QTextBrowser()
        page.setHtml("".join(rows))
        back = QPushButton("Put it back", clicked=lambda: self.done(self.BACK), autoDefault=False,
                           toolTip="Leave it on the floor. Your girlfriend will read it if she finds it.")
        close = QPushButton("Keep it", objectName="go", clicked=self.accept, default=True)
        foot = QHBoxLayout()
        foot.addWidget(back)
        foot.addStretch(1)
        foot.addWidget(close)
        col = QVBoxLayout(self)
        col.setContentsMargins(12, 12, 12, 12)
        col.addWidget(page)
        col.addLayout(foot)


class NewGirl(QDialog):
    """Make another girlfriend."""
    SCALE = 3

    def __init__(self, cfg):
        super().__init__()
        self.cfg, self.tick = cfg, 0
        self.setWindowTitle("Make another girlfriend")
        self.setWindowFlag(Qt.WindowStaysOnTopHint, cfg["always_on_top"])
        self.view = QLabel(objectName="face", alignment=Qt.AlignCenter)
        self.view.setFixedSize(W * self.SCALE + 16, H * self.SCALE + 16)
        self.name = QLineEdit(maxLength=24)
        self.hair = QComboBox()
        self.hair.addItems(list(sprite.PALETTES))
        self.kind = QComboBox()
        for key, (label, *_) in persona.PERSONALITIES.items():
            self.kind.addItem(label, key)
        self.me = QLineEdit(cfg["call_me"], maxLength=24)
        form = QFormLayout()
        form.setVerticalSpacing(9)
        for label, w in (("Name", self.name), ("Hair", self.hair), ("Personality", self.kind), ("She calls you", self.me)):
            form.addRow(label, w)
        note = QLabel("She knows nothing about you, or about the last one.", objectName="small", wordWrap=True)
        side = QVBoxLayout()
        side.addLayout(form)
        side.addWidget(note)
        side.addStretch(1)
        foot = QHBoxLayout()
        foot.addWidget(QPushButton("Surprise me", clicked=self.shuffle, autoDefault=False))
        foot.addStretch(1)
        foot.addWidget(QPushButton("Say hi~", objectName="go", clicked=self.accept, default=True))
        side.addLayout(foot)
        row = QHBoxLayout(self)
        row.setContentsMargins(14, 14, 14, 14)
        row.setSpacing(14)
        row.addWidget(self.view)
        row.addLayout(side, 1)
        self.setMinimumWidth(590)
        self.hair.currentIndexChanged.connect(self.step)
        self.shuffle()
        self.timer = QTimer(self, interval=125, timeout=self.step)
        self.timer.start()

    def shuffle(self):
        """Somebody new: never the name or the hair that is on screen now, or that the last one had."""
        def other(options, *used):
            return random.choice([o for o in options if o not in used])
        self.name.setText(other(persona.NAMES, self.name.text(), self.cfg["name"]))
        self.hair.setCurrentText(other(sprite.PALETTES, self.hair.currentText(), self.cfg["palette"]))
        self.kind.setCurrentIndex(self.kind.findData(other(persona.PERSONALITIES, self.kind.currentData())))

    def step(self):
        self.tick += 1
        face = persona.PERSONALITIES[self.kind.currentData()][3]
        img = sprite.draw(self.hair.currentText(), face, 0, self.tick % 30 == 0, self.tick % sprite.LOOP, "idle")
        self.view.setPixmap(QPixmap.fromImage(pixel_scale(img, QSize(W, H) * self.SCALE)))

    def choice(self):
        return {"name": self.name.text().strip() or "Mochi", "call_me": self.me.text().strip() or "senpai",
                "palette": self.hair.currentText(), "personality": self.kind.currentData()}
