"""The show: she walks to a window, picks up letters and throws them in. Each one is typed for real as it lands."""
import math
import random
import threading

from PySide6.QtCore import QObject, QPoint, QRect, Qt, QTimer
from PySide6.QtGui import QBitmap, QColor, QFont, QGuiApplication, QImage, QPainter, QPixmap, QRegion
from PySide6.QtWidgets import QWidget

from . import desktop
from .sprite import Layer

FACES = {"\n": "↵", " ": "␣"}
COLOURS = ("#ffd166", "#ff8fab", "#8fd3ff", "#b8f2a0", "#d3b8ff")


class Job:
    """One request to type something. The brain's thread waits on done."""

    def __init__(self, window, text):
        self.window, self.text = window, text
        self.typed, self.error = 0, ""
        self.cancel, self.done = False, threading.Event()


class Abort(Exception):
    pass


class Block(QWidget):
    """A single letter as a chunky pixel sticker."""

    def __init__(self, ch, scale, flags):
        super().__init__()
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setWindowFlags(flags | Qt.WindowTransparentForInput)
        self.setWindowTitle("pixel-letter")
        n = 17
        img = QImage(n, n, QImage.Format_ARGB32)
        img.fill(0)
        p = QPainter(img)
        p.setRenderHint(QPainter.TextAntialiasing, False)
        font = QFont("DejaVu Sans Mono")
        font.setPixelSize(14)
        font.setBold(True)
        font.setStyleStrategy(QFont.NoAntialias)
        p.setFont(font)
        p.setPen(QColor("#ffffff"))
        p.drawText(img.rect(), Qt.AlignCenter, FACES.get(ch, ch))
        p.end()
        layer, colour = Layer(), random.choice(COLOURS)
        for y in range(1, n - 1):
            for x in range(1, n - 1):
                if img.pixelColor(x, y).alpha() > 127:
                    layer.px(x, y, colour)
        layer.outline("#3a2140")
        img.fill(0)
        for (x, y), c in layer.items():
            if 0 <= x < n and 0 <= y < n:
                img.setPixelColor(x, y, QColor(c))
        size = max(2, scale - 1) * n
        img = img.scaled(size, size, Qt.IgnoreAspectRatio, Qt.FastTransformation)
        self.pix = QPixmap.fromImage(img)
        self.setFixedSize(size, size)
        self.setMask(QRegion(QBitmap.fromImage(img.createAlphaMask())))

    def paintEvent(self, _):
        p = QPainter(self)
        p.setCompositionMode(QPainter.CompositionMode_Source)
        p.drawPixmap(0, 0, self.pix)

    def put(self, x, y):
        self.move(round(x - self.width() / 2), round(y - self.height() / 2))
        if not self.isVisible():
            self.show()


class Stage(QObject):
    CARRY_MAX = 10                                  # longer texts are thrown from one spot

    def __init__(self, girl, flags, before):
        super().__init__()
        self.girl, self.flags, self.before = girl, flags, before
        self.job = self.script = self.desk = None
        self.blocks = []
        self.timer = QTimer(self, interval=33, timeout=self.frame)

    def play(self, job, acting):
        self.finish()
        self.job = job
        self.girl.stay()
        self.script = self._show(job, acting)
        self.timer.start()

    def frame(self):
        try:
            next(self.script)
        except StopIteration:
            self.finish()
        except (Abort, desktop.DesktopError) as e:
            self.finish(str(e))
        except Exception as e:                      # never leave the brain waiting
            self.finish(f"{type(e).__name__}: {e}")

    def finish(self, error=""):
        self.timer.stop()
        self.script = None
        for b in self.blocks:
            b.close()
        self.blocks = []
        self.girl.acting = None
        if self.desk:
            desk, self.desk = self.desk, None
            QTimer.singleShot(400, lambda: desk.close())   # programs may still be reading borrowed keys
        if self.job and not self.job.done.is_set():
            self.job.error = error or ("" if self.job.typed >= len(self.job.text) else "Interrupted.")
            self.job.done.set()
        self.job = None

    # ---- the script. Each yield is one frame.
    def _show(self, job, acting):
        self.before()                               # hides the chat window
        self.desk = desk = desktop.open_desktop()
        yield from self._wait(5)
        yield from self._focus(job)
        if desk.prepare(job.text):
            yield from self._wait(8)
        if not acting:
            for i, ch in enumerate(job.text):
                yield from self._type(job, ch)
                if i % 4 == 3:
                    yield
        else:
            yield from self._act(job)
        job.done.set()
        if acting:
            self.girl.acting = "hug"
            yield from self._wait(20)
            yield from self._walk(self.home.x(), self.home.y(), "walk")

    def _act(self, job):
        g = self.girl
        self.home = g.pos()
        ratio = g.devicePixelRatioF()
        x, y, w, h = (round(v / ratio) for v in self.desk.rect(job.window))
        area = (QGuiApplication.screenAt(QPoint(x + w // 2, y + h // 2)) or g.screen()).availableGeometry()
        win = QRect(x, y, w, h).intersected(area)
        if win.isEmpty():
            raise Abort("That window is not on the screen right now.")
        s, floor = g.cfg["scale"], win.bottom() - 2 * g.cfg["scale"]
        goal = (win.center().x(), win.top() + win.height() * 0.35)
        gy = max(area.top(), floor - g.height())
        middle = max(area.left(), min(win.center().x() - g.width() // 2, area.right() - g.width()))
        yield from self._walk(middle, gy, "walk")

        text = job.text
        if len(text) <= self.CARRY_MAX:
            # Letters drop out of the air and bounce, then she fetches them one by one.
            blocks = [self._block(c) for c in text]
            gap = blocks[0].width() + s
            room = max(1, min(len(blocks), (area.width() - gap) // gap))
            left = max(area.left() + gap, min(win.center().x() - gap * (room - 1) / 2, area.right() - gap * room))
            ground = min(area.bottom(), floor) - blocks[0].height() / 2
            order = random.sample(range(len(blocks)), len(blocks))
            spots = [(left + (order[i] % room) * gap, ground) for i in range(len(blocks))]
            for f in range(26):
                t = f / 25
                hop = abs(math.cos(t * math.pi * 2.5)) * (1 - t) ** 1.5
                for b, (bx, by) in zip(blocks, spots):
                    b.put(bx, by - hop * min(320, by - area.top()))
                yield
            for ch, b, (bx, by) in zip(text, blocks, spots):
                tx = max(area.left(), min(round(bx - g.width() / 2), area.right() - g.width()))
                yield from self._walk(tx, gy, "walk")
                g.acting = "lift"
                hx, hy = g.x() + g.width() / 2, g.y() - b.height() * 0.15
                for f in range(1, 6):               # hoist it over her head
                    b.put(bx + (hx - bx) * f / 5, by + (hy - by) * f / 5)
                    yield
                yield from self._walk(middle, gy, "carry", b)
                yield from self._throw([b], goal)
                yield from self._type(job, ch)
            return
        # Long text: she stands there tossing letters, a few in the air at once, in about ten seconds.
        frames = 300 / len(text)
        flying, due, i = [], 0.0, 0
        while i < len(text) or flying:
            due += 1
            while i < len(text) and due >= frames:
                due -= frames
                chunk = text[i]
                i += 1
                b = self._block(chunk) if len(flying) < 14 else None
                flying.append([b, chunk, 0])
            g.acting = "lift" if g.tick % 4 < 2 else "wave"
            for item in flying:
                item[2] += 1
                if item[0]:
                    self._arc(item[0], item[2] / 11, goal)
            while flying and flying[0][2] >= 11:    # strictly in order
                b, chunk, _ = flying.pop(0)
                if b:
                    self._drop(b)
                yield from self._type(job, chunk)
            yield

    def _block(self, ch):
        b = Block(ch, self.girl.cfg["scale"], self.flags())
        self.blocks.append(b)
        return b

    def _drop(self, b):
        self.blocks.remove(b)
        b.close()

    def _arc(self, b, t, goal):
        g = self.girl
        x0, y0 = g.x() + g.width() / 2, g.y() - b.height() * 0.15
        lift = max(60, (y0 - goal[1]) * 0.25)
        b.put(x0 + (goal[0] - x0) * t, y0 + (goal[1] - y0) * t - math.sin(t * math.pi) * lift)

    def _throw(self, blocks, goal):
        self.girl.acting = "wave"
        for f in range(1, 9):
            for b in blocks:
                self._arc(b, f / 8, goal)
            yield
        for b in blocks:
            self._drop(b)

    def _walk(self, x, y, how, cargo=None):
        g = self.girl
        pace = g.cfg["scale"] * (3.4 if how == "walk" else 2.6)
        while True:
            dx, dy = x - g.x(), y - g.y()
            far = math.hypot(dx, dy)
            if far <= pace:
                g.move(round(x), round(y))
            else:
                g.move(round(g.x() + dx / far * pace), round(g.y() + dy / far * pace))
                g.acting = f"{how}-{'left' if dx < 0 else 'right'}"
            g.moved.emit()
            if cargo:
                cargo.put(g.x() + g.width() / 2, g.y() - cargo.height() * 0.15)
            if far <= pace:
                return
            self._check_stop()
            yield

    def _wait(self, frames):
        for _ in range(frames):
            self._check_stop()
            yield

    def _check_stop(self):
        if self.job.cancel:
            raise Abort("Stopped by the user.")

    def _focus(self, job):
        for attempt in (None, self.desk.focus, self.desk.point_at):
            if attempt:
                attempt(job.window)
            for _ in range(10):
                if self.desk.active() == job.window:
                    return
                yield
        raise Abort("I could not switch to that window. Ask the user to click it first.")

    def _type(self, job, ch):
        """Type one character, but only if the right window still has the keyboard."""
        for _ in range(150):
            self._check_stop()
            if not self.desk.keys_held():           # a held Ctrl would turn letters into shortcuts
                break
            yield
        else:
            raise Abort("A modifier key was held down the whole time.")
        if self.desk.active() != job.window:
            raise Abort("The user switched to another window, so typing stopped.")
        self.desk.type(ch)
        job.typed += 1
