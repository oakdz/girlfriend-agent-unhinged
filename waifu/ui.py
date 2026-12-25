"""Windows: the girl herself, her speech bubble, the chat panel and settings. App ties everything together."""
import html
import random
import re
import sys
import threading
import time
from pathlib import Path

from PySide6.QtCore import QObject, QPoint, QRect, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QBitmap, QColor, QCursor, QDesktopServices, QGuiApplication, QIcon, QImage, QPainter, QPixmap, QRegion
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog, QFormLayout, QFrame, QHBoxLayout, QLabel, QLineEdit,
                               QMenu, QMessageBox, QPlainTextEdit, QPushButton, QSizeGrip, QSpinBox, QSystemTrayIcon, QTabWidget,
                               QTextBrowser, QVBoxLayout, QWidget, QWidgetAction)

from . import brain as brains
from . import bond, catsprite, config, desktop, ending, persona, servers, sprite, stage
from .config import PROVIDERS
from .screen import area_at, clamp, in_use, on_wayland, overlay_flags, pixel_scale
from .tools import ALWAYS

INK, PAPER, PINK, ROSE = "#5a2648", "#fff6fa", "#ffd3e4", "#e8588f"
ART = Path(__file__).resolve().parent.as_posix()
STYLE = f"""
* {{ font-family: "JetBrains Mono", "JetBrainsMono NF", "Cascadia Mono", Consolas, "DejaVu Sans Mono", monospace; font-size: 13px; color: {INK}; }}
#panel, QDialog, QMessageBox {{ background: {PAPER}; border: 3px solid {INK}; }}
#head {{ background: {PINK}; border-bottom: 3px solid {INK}; }}
#face {{ background: #fff0c9; border: 2px solid {INK}; }}
#name {{ font-size: 16px; font-weight: bold; }}
#small {{ font-size: 11px; color: #8a5f78; }}
QTextBrowser {{ background: {PAPER}; border: none; }}
QLineEdit, QComboBox, QSpinBox, QPlainTextEdit {{ background: white; border: 2px solid {INK}; padding: 5px; selection-background-color: {ROSE}; }}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus {{ border-color: {ROSE}; }}
QComboBox::drop-down {{ border: none; width: 22px; }}
QComboBox::down-arrow, QSpinBox::down-arrow {{ image: url("{ART}/down.png"); width: 9px; height: 6px; }}
QSpinBox::up-arrow {{ image: url("{ART}/up.png"); width: 9px; height: 6px; }}
QSpinBox::up-button, QSpinBox::down-button {{ border: none; width: 22px; }}
QComboBox QAbstractItemView {{ background: white; border: 2px solid {INK}; selection-background-color: {PINK}; selection-color: {INK}; }}
QPushButton {{ background: {PINK}; border: 2px solid {INK}; border-bottom-width: 4px; padding: 4px 11px; }}
QPushButton:hover {{ background: #ffe6f0; }}
QPushButton:pressed {{ border-bottom-width: 2px; margin-top: 2px; }}
QPushButton:disabled {{ color: #b79aac; border-color: #b79aac; }}
QPushButton:checked {{ background: #c8323f; color: white; }}
QPushButton#go {{ background: {ROSE}; color: white; }}
QPushButton#go:hover {{ background: #f072a3; }}
QPushButton#tiny {{ padding: 0; border-bottom-width: 3px; }}
#ask {{ background: #fff0c9; border: 2px solid {INK}; }}
QTabWidget::pane {{ border: 2px solid {INK}; background: {PAPER}; top: -2px; }}
QTabBar::tab {{ background: {PINK}; border: 2px solid {INK}; padding: 6px 16px; margin-right: 4px; }}
QTabBar::tab:selected {{ background: {PAPER}; border-bottom-color: {PAPER}; font-weight: bold; }}
QCheckBox {{ spacing: 9px; padding: 3px 0; }}
QCheckBox::indicator, QMenu::indicator {{ width: 11px; height: 11px; border: 2px solid {INK}; background: white; }}
QCheckBox::indicator:checked, QMenu::indicator:checked {{ background: {ROSE}; }}
QMenu {{ background: {PAPER}; border: 3px solid {INK}; padding: 3px; }}
QMenu::item {{ padding: 6px 26px 6px 28px; }}
QMenu::item:selected {{ background: {PINK}; }}
QMenu::item:disabled {{ color: #b79aac; }}
QMenu::indicator {{ left: 8px; }}
QMenu::separator {{ height: 2px; background: {PINK}; margin: 3px 6px; }}
QToolTip {{ background: #fff0c9; border: 2px solid {INK}; padding: 3px; }}
QScrollBar:vertical {{ background: {PAPER}; width: 10px; }}
QScrollBar::handle:vertical {{ background: {PINK}; min-height: 24px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
"""
HEART = (".XX.XX.", "XoXXXXX", "XXXXXXX", ".XXXXX.", "..XXX..", "...X...")


def hearts(love, scale=2):
    """Five pixel hearts, filled left to right by the 0-100 score."""
    step = 9
    img = QImage(step * 5, 8, QImage.Format_ARGB32)
    img.fill(0)
    for n in range(5):
        layer = sprite.Layer()
        filled = (love - n * 20) / 20 * 7
        for y, row in enumerate(HEART):
            for x, c in enumerate(row):
                if c != ".":
                    full = x < filled
                    layer.px(x, y, ("#ffc2cf" if c == "o" else "#ef4f6b") if full else "#f3dbe6")
        layer.outline(INK)
        for (x, y), c in layer.items():
            if 0 <= n * step + x + 1 < img.width() and 0 <= y + 1 < 8:
                img.setPixelColor(n * step + x + 1, y + 1, QColor(c))
    return QPixmap.fromImage(pixel_scale(img, img.size() * scale))


VERBS = {"run_command": "running", "read_file": "reading", "write_file": "writing", "list_dir": "looking in", "web_search": "searching",
         "fetch_url": "visiting", "open_thing": "opening", "system_info": "checking the clock", "set_reminder": "setting a reminder",
         "remember": "remembering", "type_text": "typing", "tell_cat": "telling the cat to", "write_diary": "writing in her diary"}
CAT_MODES = (("cursor", "Follow my cursor"), ("her", "Stay with her"), ("sit", "Sit there"), ("off", "Go away"))


class Girl(QWidget):
    clicked = Signal()
    petted = Signal()
    dropped = Signal(bool)                          # True when thrown or dropped, False when put down gently
    hugged = Signal()
    shaken = Signal()
    shot = Signal()
    moved = Signal()
    menu = Signal(QPoint)

    def __init__(self, cfg):
        super().__init__()
        self.cfg = cfg
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setMouseTracking(True)
        self.mood, self.action, self.tick = "neutral", "idle", 0
        self.talk_until, self.blink_at = 0.0, 20
        self.grab_at = self.start = None
        self.dragging = False
        self.rub_x, self.rub_dir, self.rubs = None, 0, []
        self.frozen = False                         # stands still while her menu is open
        self.acting = None                          # pose set by the stage, wins over everything
        self.armed = self.dead = False              # somebody aims a shotgun at her; only her gravestone is left
        self.fall_speed, self.trail = None, []
        self.shake_x, self.shake_dir, self.shakes = 0, 0, []
        self.gravity = QTimer(self, interval=16, timeout=self.fall)
        self.hold = QTimer(self, singleShot=True, interval=700, timeout=self.held)
        self.goal = None                            # x position she is walking to
        self.legs = QTimer(self, interval=33, timeout=self.glide)
        self.frames, self.shape = {}, None
        self.apply()
        self.timer = QTimer(self, interval=125, timeout=self.step)
        self.timer.start()

    def apply(self):
        shown = self.isVisible()
        self.setWindowFlags(overlay_flags(self.cfg))
        self.setWindowTitle("pixel-waifu")
        self.frames.clear()
        self.shape = None
        s = self.cfg["scale"]
        self.setFixedSize(sprite.W * s, sprite.H * s)
        self.step()
        if shown:
            self.move(clamp(self.geometry()))
            self.show()

    def step(self):
        self.tick += 1
        blink = self.tick >= self.blink_at
        if self.tick > self.blink_at:
            self.blink_at = self.tick + random.randint(18, 45)
        mouth = (1, 2, 1, 0)[self.tick % 4] if time.monotonic() < self.talk_until else 0
        action, mood = ("drag", "surprised") if self.dragging or self.fall_speed is not None else (self.action, self.mood)
        if self.goal is not None and action == "idle":
            action = "walk-left" if self.goal < self.x() else "walk-right"
        action = self.acting or action
        key = self.key = ((self.cfg["palette"], "neutral", 0, False, 0, "grave") if self.dead else
                          (self.cfg["palette"], mood, mouth, blink, self.tick % sprite.LOOP, action))
        if key not in self.frames:
            if len(self.frames) > 150:
                self.frames.pop(next(iter(self.frames)))
            img = pixel_scale(sprite.draw(*key), self.size())
            self.frames[key] = (QPixmap.fromImage(img), QRegion(QBitmap.fromImage(img.createAlphaMask())))
        self.pix, region = self.frames[key]
        if sys.platform != "win32" and region != self.shape:
            # Real window shape: transparent without a compositor, and clicks pass through around her.
            self.shape = region
            self.setMask(region)
        self.update()
        if self.tick % 16 == 0 and self.cfg["always_on_top"] and not in_use() and QGuiApplication.platformName() == "xcb":
            self.raise_()

    def walk(self):
        """Stroll to a random spot on the current screen, keeping her height."""
        if self.acting or on_wayland() or self.start is not None or self.fall_speed is not None:  # Wayland does not let windows move themselves
            return
        if self.armed or self.dead:
            return
        a = area_at(self.geometry().center())
        low, high = a.left(), a.right() + 1 - self.width()
        spots = [x for x in (random.randint(low, max(low, high)) for _ in range(12)) if abs(x - self.x()) > self.width() // 2]
        if spots:
            self.goal = spots[0]
            self.legs.start()

    def stay(self):
        self.goal = None
        self.legs.stop()

    def glide(self):
        if self.goal is None or self.action != "idle":
            self.stay()
            return
        if self.start is not None or self.frozen or self.frameGeometry().adjusted(-20, -20, 20, 20).contains(QCursor.pos()):
            return                                  # wait while the mouse is on her, so she is easy to click
        pace = max(1, round(self.cfg["scale"] * 0.6))
        left = self.goal - self.x()
        self.move(self.x() + max(-pace, min(pace, left)), self.y())
        self.moved.emit()
        if abs(left) <= pace:
            self.stay()
            self.cfg["pos"] = [self.x(), self.y()]

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.SmoothPixmapTransform, False)   # stay nearest-neighbour on scaled displays too
        p.setCompositionMode(QPainter.CompositionMode_Source)
        p.drawPixmap(0, 0, self.pix)

    def talk(self, seconds):
        self.talk_until = time.monotonic() + seconds

    def arm(self, on):
        """While somebody aims at her, a click on her is a shot."""
        self.armed = on
        if on:
            self.setCursor(Qt.CrossCursor)
        else:
            self.unsetCursor()

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton and self.armed:
            self.shot.emit()
        elif e.button() == Qt.LeftButton and not self.acting:
            self.start = e.globalPosition().toPoint()
            self.grab_at = self.start - self.pos()
            self.gravity.stop()                     # caught in mid-air
            self.fall_speed, self.trail, self.shakes, self.shake_x = None, [], [], self.start.x()
            self.hold.start()
        elif e.button() == Qt.RightButton:
            self.menu.emit(e.globalPosition().toPoint())

    def mouseMoveEvent(self, e):
        now = e.globalPosition().toPoint()
        if self.start is not None:
            if not self.dragging and (now - self.start).manhattanLength() > 6:
                self.hold.stop()
                if on_wayland():                    # only the compositor may move windows there
                    self.start = None
                    self.windowHandle().startSystemMove()
                    return
                self.dragging = True
                self.stay()
            if self.dragging:
                self.move(now - self.grab_at)
                self.moved.emit()
                self.track(now)
            return
        if self.armed or self.dead:
            return
        # Rubbing back and forth over her head counts as a headpat.
        if e.position().y() < self.height() * 0.3:
            x = e.position().x()
            if self.rub_x is None:
                self.rub_x = x
            elif abs(x - self.rub_x) > self.width() * 0.07:
                d = 1 if x > self.rub_x else -1
                self.rub_x = x
                if d != self.rub_dir:
                    self.rub_dir = d
                    t = time.monotonic()
                    self.rubs = [r for r in self.rubs if t - r < 1.6] + [t]
                    if len(self.rubs) >= 4:
                        self.rubs = []
                        self.petted.emit()

    def track(self, now):
        t = time.monotonic()
        self.trail = [s for s in self.trail if t - s[0] < 0.12] + [(t, now)]
        dx = now.x() - self.shake_x
        if abs(dx) > 40:
            d = 1 if dx > 0 else -1
            self.shake_x = now.x()
            if d != self.shake_dir:
                self.shake_dir = d
                self.shakes = [s for s in self.shakes if t - s < 1.8] + [t]
                if len(self.shakes) >= 6:
                    self.shakes = []
                    self.shaken.emit()

    def speed(self):
        """Pixels per second just before letting go. Pausing first counts as gentle."""
        t = time.monotonic()
        recent = [s for s in self.trail if t - s[0] < 0.12]
        if len(recent) < 2:
            return 0
        move = recent[-1][1] - recent[0][1]
        return (move.x() ** 2 + move.y() ** 2) ** 0.5 / max(0.016, t - recent[0][0])

    def fall(self):
        floor = area_at(self.geometry().center()).bottom() + 1 - self.height()
        self.fall_speed += 1.6
        y = min(floor, self.y() + round(self.fall_speed))
        self.move(self.x(), y)
        self.moved.emit()
        if y >= floor:
            self.gravity.stop()
            self.fall_speed = None
            self.cfg["pos"] = [self.x(), self.y()]
            self.dropped.emit(True)

    def held(self):
        if self.start is not None and not self.dragging:
            self.start = None                       # so letting go is not also a click
            self.hugged.emit()

    def mouseReleaseEvent(self, e):
        if e.button() != Qt.LeftButton or self.start is None:
            return
        self.start = None
        self.hold.stop()
        if self.dragging:
            self.dragging = False
            self.move(clamp(self.geometry()))
            self.moved.emit()
            if self.speed() > 700:                  # let go while still moving fast
                self.fall_speed = 0.0
                self.gravity.start()
            else:
                self.cfg["pos"] = [self.x(), self.y()]
                self.dropped.emit(False)
        else:
            self.clicked.emit()


class Cat(QWidget):
    """Her cat. Chases the mouse like the old neko toys, or keeps her company."""
    menu = Signal(QPoint)
    petted = Signal()

    def __init__(self, cfg, girl):
        super().__init__()
        self.cfg, self.girl = cfg, girl
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.tick, self.pose, self.left = 0, "sit", False
        self.still, self.love_until, self.excited = 0, 0.0, 0
        self.running = self.frozen = False
        self.grab_at = self.start = None
        self.carried = False
        self.frames, self.shape = {}, None
        self.timer = QTimer(self, interval=50, timeout=self.step)
        self.apply()

    def apply(self):
        self.hide()
        self.setWindowFlags(overlay_flags(self.cfg))
        self.setWindowTitle("pixel-cat")
        self.frames.clear()
        self.shape = None
        s = self.cfg["scale"]
        self.setFixedSize(catsprite.W * s, catsprite.H * s)
        if self.pos().isNull():
            self.move(self.beside_her())
        self.order(self.cfg["cat"])

    def order(self, mode):
        self.cfg["cat"] = mode
        self.still = 0
        if mode == "off" or on_wayland():           # Wayland hides the mouse and window positions from apps
            self.timer.stop()
            self.hide()
            return
        self.draw()
        self.show()
        self.timer.start()

    def beside_her(self):
        g, a = self.girl.geometry(), area_at(self.girl.geometry().center())
        x = g.left() - self.width() + 2 * self.cfg["scale"]
        if x < a.left():
            x = g.right() - 2 * self.cfg["scale"]
        return QPoint(x, g.bottom() + 1 - self.height())

    def target(self):
        """Where his top-left corner wants to be, or None to stay put."""
        if self.cfg["cat"] == "cursor":
            # Sit just next to the pointer, never under it, so he does not eat clicks.
            c = QCursor.pos()
            side = -1 if self.geometry().center().x() < c.x() else 1
            gap = self.width() // 2 + 14
            return QPoint(c.x() + side * gap - self.width() // 2, c.y() - self.height() // 2)
        return self.beside_her() if self.cfg["cat"] == "her" else None

    def step(self):
        self.tick += 1
        goal = None if self.start is not None or self.frozen else self.target()
        s = self.cfg["scale"]
        dx, dy = (goal.x() - self.x(), goal.y() - self.y()) if goal else (0, 0)
        far = (dx * dx + dy * dy) ** 0.5
        pace = 3.2 * s
        if goal is None:
            self.running, self.excited = False, 0
        if self.running and far > pace:
            self.move(self.x() + round(dx / far * pace), self.y() + round(dy / far * pace))
            if abs(dx) > pace:
                self.left = dx < 0
        elif self.running:
            self.move(goal)
            self.running, self.still = False, 0
        elif far > 9 * s:                           # ignore small wiggles, startle, then run
            self.excited += 1
            if self.excited > (5 if self.still > 40 else 1):
                self.running, self.excited = True, 0
        else:
            self.excited = 0
            self.still += 1
        if self.carried or self.running:
            self.pose = "run"
        elif self.excited:
            self.pose = "alert"
        elif self.still > 700:
            self.pose = "sleep"
        else:
            self.pose = "groom" if self.still % 240 > 180 else "sit"
        # Asleep he only needs to look up now and then.
        self.timer.setInterval(150 if self.pose == "sleep" else 50)
        self.draw()
        if self.tick % 40 == 0 and self.cfg["always_on_top"] and not in_use() and QGuiApplication.platformName() == "xcb":
            self.raise_()

    def draw(self):
        beat = self.tick if self.pose in ("run", "sleep") else self.tick // 3
        key = (self.pose, beat % catsprite.LOOP, self.left and self.pose == "run", time.monotonic() < self.love_until)
        if key not in self.frames:
            img = pixel_scale(catsprite.draw(*key), self.size())
            self.frames[key] = (QPixmap.fromImage(img), QRegion(QBitmap.fromImage(img.createAlphaMask())))
        self.pix, region = self.frames[key]
        if sys.platform != "win32" and region != self.shape:
            self.shape = region
            self.setMask(region)
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.SmoothPixmapTransform, False)   # stay nearest-neighbour on scaled displays too
        p.setCompositionMode(QPainter.CompositionMode_Source)
        p.drawPixmap(0, 0, self.pix)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.start = e.globalPosition().toPoint()
            self.grab_at = self.start - self.pos()
        elif e.button() == Qt.RightButton:
            self.menu.emit(e.globalPosition().toPoint())

    def mouseMoveEvent(self, e):
        now = e.globalPosition().toPoint()
        if self.start is not None and (self.carried or (now - self.start).manhattanLength() > 6):
            self.carried = True
            self.move(now - self.grab_at)

    def mouseReleaseEvent(self, e):
        if e.button() != Qt.LeftButton or self.start is None:
            return
        self.start = None
        self.still = 0
        if self.carried:
            self.carried = False
            self.move(clamp(self.geometry()))
        else:
            self.love_until = time.monotonic() + 2.5
            self.petted.emit()


class Bubble(QWidget):
    clicked = Signal()
    TAIL = 12

    def __init__(self, cfg):
        super().__init__()
        self.cfg = cfg
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setWindowFlags(overlay_flags(cfg))
        self.label = QLabel(self, wordWrap=True, textFormat=Qt.PlainText)
        self.label.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.timer = QTimer(self, singleShot=True, timeout=self.hide)

    def say(self, text, girl, seconds, extra=""):
        if len(text) > 260:
            text = text[:250].rstrip() + "… (click me!)"
        text += extra
        self.label.setText(text)
        fm = self.label.fontMetrics()
        w = min(280, max(fm.horizontalAdvance(line) for line in text.split("\n")) + 6)
        h = self.label.heightForWidth(w)
        self.label.setGeometry(15, 12, w, h)
        self.setFixedSize(w + 30, h + 24 + self.TAIL)
        self.place(girl)
        self.show()
        self.raise_()
        self.timer.start(int(seconds * 1000))

    def place(self, girl):
        g = girl.geometry()
        self.move(clamp(QRect(g.center().x() - self.width() // 2, g.top() - self.height() + 4, self.width(), self.height())))
        self.tail_x = max(24, min(g.center().x() - self.x(), self.width() - 24))
        if sys.platform != "win32":
            self.setMask(self.region(0))
        self.update()

    def region(self, inset):
        """Speech bubble with stepped pixel corners."""
        w, h, i = self.width(), self.height() - self.TAIL, inset
        r = QRegion(8 + i * 0, i, w - 16, h - 2 * i) + QRegion(i, 8, w - 2 * i, h - 16) + QRegion(4 + i // 2, 4 + i // 2, w - 8 - i, h - 8 - i)
        for n in range(3):
            half = 9 - n * 3 - (3 if i else 0)
            if half > 0:
                r += QRegion(self.tail_x - half, h - 3 + n * 4 - (1 if i else 0), half * 2, 7 if n < 2 else 7)
        return r

    def paintEvent(self, _):
        p = QPainter(self)
        for region, colour in ((self.region(0), INK), (self.region(3), PAPER)):
            p.setClipRegion(region)
            p.fillRect(self.rect(), QColor(colour))

    def mousePressEvent(self, _):
        self.hide()
        self.clicked.emit()


def to_html(text):
    out = []
    for i, part in enumerate(re.split(r"```", text)):
        if i % 2:
            part = re.sub(r"^\w*\n", "", part)
            out.append(f'<pre style="background:#f4e3ec; white-space:pre-wrap;">{html.escape(part.strip(chr(10)))}</pre>')
        else:
            t = html.escape(part.strip("\n"))
            t = re.sub(r"(https?://[^\s<>()]*[^\s<>().,;:!?'&])", rf'<a style="color:{ROSE}" href="\1">\1</a>', t)
            out.append(t.replace("\n", "<br>"))
    return "".join(out)


class Panel(QWidget):
    send = Signal(str, bool)                        # text, angry
    stop = Signal()
    decide = Signal(int)                            # False, True or ALWAYS
    settings = Signal()
    gun = Signal()

    def __init__(self, cfg):
        super().__init__()
        self.cfg = cfg
        self.setObjectName("panel")
        self.face_key = None
        self.setAttribute(Qt.WA_StyledBackground)
        flags = Qt.Dialog | Qt.FramelessWindowHint
        self.setWindowFlags(flags | Qt.WindowStaysOnTopHint if cfg["always_on_top"] else flags)
        self.resize(410, 520)
        self.setMinimumSize(330, 320)
        self.items, self.live, self.busy, self.grab_at, self.follow = [], "", False, None, True

        self.head = QFrame(objectName="head")
        row = QHBoxLayout(self.head)
        row.setContentsMargins(8, 8, 8, 8)
        row.setSpacing(8)
        self.face = QLabel(objectName="face")
        self.face.setFixedSize(80, 64)
        row.addWidget(self.face)
        info = QVBoxLayout()
        info.setSpacing(2)
        self.title = QLabel(objectName="name", textFormat=Qt.PlainText)
        self.sub = QLabel(objectName="small", textFormat=Qt.PlainText)
        self.bond_row = QWidget()
        bond_line = QHBoxLayout(self.bond_row)
        bond_line.setContentsMargins(0, 0, 0, 0)
        self.bond_hearts = QLabel()
        self.bond_text = QLabel(objectName="small", textFormat=Qt.PlainText)
        self.shotgun = QPushButton("Shotgun", objectName="tiny", visible=False, clicked=lambda: self.gun.emit(),
                                   toolTip="It is over. Click, then click her.")
        self.shotgun.setFocusPolicy(Qt.NoFocus)
        self.shotgun.setFixedSize(74, 22)
        bond_line.addWidget(self.bond_hearts)
        bond_line.addWidget(self.bond_text, 1)
        bond_line.addWidget(self.shotgun)
        info.addWidget(self.title)
        info.addWidget(self.sub)
        info.addWidget(self.bond_row)
        row.addLayout(info, 1)
        for text, tip, slot in (("⚙", "Settings", self.settings.emit), ("✕", "Close (Esc)", self.hide)):
            b = QPushButton(text, toolTip=tip, clicked=lambda _=0, s=slot: s())
            b.setFocusPolicy(Qt.NoFocus)
            b.setObjectName("tiny")
            b.setFixedSize(28, 28)
            row.addWidget(b, 0, Qt.AlignTop)

        self.log = QTextBrowser(openLinks=False)
        self.log.anchorClicked.connect(QDesktopServices.openUrl)

        self.askbox = QFrame(objectName="ask", visible=False)
        col = QVBoxLayout(self.askbox)
        self.ask_title = QLabel(wordWrap=True, textFormat=Qt.PlainText)
        self.ask_title.setStyleSheet("font-weight:bold")
        self.ask_text = QPlainTextEdit(readOnly=True)
        self.ask_text.setFixedHeight(110)
        col.addWidget(self.ask_title)
        col.addWidget(self.ask_text)
        btns = QHBoxLayout()
        self.no = QPushButton("Nope", clicked=lambda: self._decide(False))
        self.always = QPushButton("Always", clicked=lambda: self._decide(ALWAYS), toolTip="Do not ask about this tool again until I quit")
        self.yes = QPushButton("Allow once", objectName="go", clicked=lambda: self._decide(True))
        for b in (self.no, self.always, self.yes):
            b.setFocusPolicy(Qt.NoFocus)            # so typing can never approve something by accident
            btns.addWidget(b)
        col.addLayout(btns)

        self.entry = QLineEdit(returnPressed=self._send)
        self.button = QPushButton("Send", objectName="go", clicked=self._send_or_stop)
        self.button.setFocusPolicy(Qt.NoFocus)
        self.grr = QPushButton("Grr", checkable=True, toolTip="Be angry at her for this message. She works harder on it (slower, and "
                               "costs more with an API key), but it hurts your relationship.")
        self.grr.setFocusPolicy(Qt.NoFocus)
        self.grr.toggled.connect(self.on_grr)
        foot = QHBoxLayout()
        foot.setContentsMargins(8, 4, 8, 0)
        foot.addWidget(self.entry, 1)
        foot.addWidget(self.grr)
        foot.addWidget(self.button)
        body = QVBoxLayout(self)
        body.setContentsMargins(3, 3, 3, 3)
        body.setSpacing(4)
        body.addWidget(self.head)
        body.addWidget(self.log, 1)
        body.addWidget(self.askbox)
        body.addLayout(foot)
        body.addWidget(QSizeGrip(self), 0, Qt.AlignRight)
        self.paint_timer = QTimer(self, singleShot=True, interval=60, timeout=self.render_log)
        self.apply()

    def apply(self):
        self.on_grr(self.grr.isChecked())
        self.status("")
        self.render_log()

    def on_grr(self, on):
        self.entry.setPlaceholderText(f"Yell at {self.cfg['name']}!" if on else f"Talk to {self.cfg['name']}~")

    def show_bond(self, bond):
        self.bond_row.setVisible(self.cfg["moody"])
        self.bond_hearts.setPixmap(hearts(bond.love))
        self.bond_text.setText("0" if bond.over else f"{bond.love}  {bond.status()}")     # the button needs the room
        self.shotgun.setVisible(bond.over)

    def show_face(self, mood, away):
        key = (self.cfg["palette"], mood, away)
        if key != self.face_key:
            self.face_key = key
            img = sprite.draw(self.cfg["palette"], mood, 0, False, 0, "sulk" if away else "idle").copy(13, 9, 38, 30)
            self.face.setPixmap(QPixmap.fromImage(pixel_scale(img, QSize(76, 60))))

    def status(self, text):
        self.title.setText(self.cfg["name"])
        self.sub.setText(text or "online, thinking of you")

    def add(self, who, text):
        self.items.append((who, text))
        self.live = ""
        self.follow = True
        self.paint_timer.start()

    def stream(self, text):
        self.live = text
        if not self.paint_timer.isActive():
            self.paint_timer.start()

    def render_log(self):
        rows = []
        for who, text in self.items[-80:] + ([("her", self.live)] if self.live else []):
            if who == "tool":
                rows.append(f'<p style="color:#a5839a; font-size:11px; margin:2px 6px;">✦ {html.escape(text)}</p>')
                continue
            name, bg, side = (self.cfg["name"], "#ffe6f0", "left") if who == "her" else (self.cfg["call_me"], "#e4ecff", "right")
            if who == "error":
                name, bg, side = "oh no", "#ffe0d6", "left"
            rows.append(f'<table width="88%" align="{side}" cellpadding="6" style="margin:4px;"><tr><td bgcolor="{bg}">'
                        f'<b style="font-size:11px;">{html.escape(name)}</b><br>{to_html(text)}</td></tr></table>')
        if not rows:
            rows.append(f'<p align="center" style="color:#a5839a; margin:28px 18px;">Say hi to {html.escape(self.cfg["name"])}~<br><br>'
                        'Or try:<br>"clean up my downloads folder"<br>"write hi in this terminal"<br>"tell the cat to chase my mouse"</p>')
        bar = self.log.verticalScrollBar()
        at_end = self.follow or bar.value() >= bar.maximum() - 30
        self.follow = False
        old = bar.value()
        self.log.setHtml("".join(rows))
        bar.setValue(bar.maximum() if at_end else old)
        if at_end:                                  # again once the layout has settled
            QTimer.singleShot(0, lambda: bar.setValue(bar.maximum()))

    def set_busy(self, busy):
        self.busy = busy
        self.button.setText("Stop" if busy else "Send")
        self.button.setEnabled(True)
        self.shotgun.setEnabled(not busy)
        if not busy:
            self.askbox.hide()
            self.status("")

    def ask(self, title, detail, lasting):
        self.ask_title.setText(title)
        self.ask_text.setPlainText(detail)
        self.always.setVisible(lasting)
        self.askbox.show()
        self.follow = True
        self.paint_timer.start()

    def _decide(self, yes):
        self.askbox.hide()
        self.decide.emit(yes)

    def _send(self):
        text = self.entry.text().strip()
        if text and not self.busy:
            angry = self.grr.isChecked()
            self.entry.clear()
            self.grr.setChecked(False)
            self.send.emit(text, angry)

    def _send_or_stop(self):
        if self.busy:
            self.button.setEnabled(False)
            self.status("stopping...")
            self.stop.emit()
        else:
            self._send()

    def open_near(self, girl):
        if not self.isVisible():
            g = girl.geometry()
            a = area_at(g.center())
            x = g.left() - self.width() - 6
            if x < a.left():
                x = g.right() + 6
            self.move(clamp(QRect(x, g.bottom() - self.height(), self.width(), self.height())))
        self.show()
        self.raise_()
        self.activateWindow()
        self.entry.setFocus()

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape:
            self.hide()

    def closeEvent(self, e):
        e.ignore()
        self.hide()

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton and self.head.geometry().contains(e.position().toPoint()):
            if on_wayland():
                self.windowHandle().startSystemMove()
            else:
                self.grab_at = e.globalPosition().toPoint() - self.pos()

    def mouseMoveEvent(self, e):
        if self.grab_at is not None:
            self.move(e.globalPosition().toPoint() - self.grab_at)

    def mouseReleaseEvent(self, _):
        self.grab_at = None


class Settings(QDialog):
    listed = Signal(str, list, str)
    pulling = Signal(str, bool)

    def __init__(self, cfg, brain):
        super().__init__()
        self.cfg, self.hub, self.trusted = cfg, brain.hub, brain.box.trusted
        self.setWindowTitle(f"{cfg['name']} settings")
        self.setWindowFlag(Qt.WindowStaysOnTopHint, cfg["always_on_top"])
        self.setMinimumWidth(500)
        # Edits are kept per provider, so switching back and forth loses nothing.
        self.models, self.keys, self.urls = dict(cfg["models"]), dict(cfg["keys"]), dict(cfg["urls"])
        self.current = None
        outer = QVBoxLayout(self)
        outer.setContentsMargins(12, 12, 12, 12)
        tabs = QTabWidget()
        outer.addWidget(tabs)

        def page(title):
            w = QWidget()
            f = QFormLayout(w)
            f.setContentsMargins(14, 14, 14, 14)
            f.setVerticalSpacing(9)
            tabs.addTab(w, title)
            return f
        form = self.form = page("Brain")
        self.provider = QComboBox()
        for pid, (label, _, _) in PROVIDERS.items():
            self.provider.addItem(label, pid)
        form.addRow("Brain", self.provider)
        self.key = QLineEdit(echoMode=QLineEdit.Password)
        form.addRow("API key", self.key)
        self.url = QLineEdit()
        form.addRow("Server URL", self.url)
        self.model = QComboBox(editable=True)
        self.model.setInsertPolicy(QComboBox.NoInsert)
        self.load = QPushButton("Load list", clicked=self.fetch, autoDefault=False)
        form.addRow("Model", self._row(self.model, self.load))
        self.pull_name = QComboBox(editable=True)
        self.pull_name.addItems(["qwen3:4b", "qwen3:8b", "llama3.1:8b", "qwen3:1.7b"])
        self.pull = QPushButton("Download", clicked=self.download, autoDefault=False)
        self.pull_row = self._row(self.pull_name, self.pull)
        form.addRow("Get a model", self.pull_row)
        self.ctx = QSpinBox(minimum=4096, maximum=262144, singleStep=4096, value=cfg["num_ctx"])
        form.addRow("Context size", self.ctx)
        self.note = QLabel(wordWrap=True, textFormat=Qt.PlainText)
        form.addRow(self.note)
        self.searx = QLineEdit(cfg["searxng"], placeholderText="optional, e.g. http://localhost:8080")
        form.addRow("SearXNG URL", self.searx)
        form = page("Her && cat")
        self.name = QLineEdit(cfg["name"])
        form.addRow("Her name", self.name)
        self.me = QLineEdit(cfg["call_me"])
        form.addRow("She calls you", self.me)
        self.palette_box = QComboBox()
        self.palette_box.addItems(list(sprite.PALETTES))
        self.palette_box.setCurrentText(cfg["palette"])
        form.addRow("Hair", self.palette_box)
        self.kind = QComboBox()
        for key, (label, *_) in persona.PERSONALITIES.items():
            self.kind.addItem(label, key)
        self.kind.setCurrentIndex(max(0, self.kind.findData(cfg["personality"])))
        form.addRow("Personality", self.kind)
        self.cat_name = QLineEdit(cfg["cat_name"])
        form.addRow("Cat's name", self.cat_name)
        self.size_box = QSpinBox(minimum=2, maximum=10, value=cfg["scale"])
        form.addRow("Size", self.size_box)
        form = page("Behaviour")
        self.idle = QCheckBox("Say random things now and then", checked=cfg["idle_chatter"])
        self.top = QCheckBox("Always on top", checked=cfg["always_on_top"])
        self.auto = QCheckBox("Do everything WITHOUT asking me (risky!)", checked=cfg["auto_approve"])
        self.auto.clicked.connect(self._warn)
        self.wander = QCheckBox("Walk around by herself", checked=cfg["wander"])
        self.theatrics = QCheckBox("Carry the letters by hand when typing into a window", checked=cfg["theatrics"])
        self.moody = QCheckBox("She can get upset and ignore me", checked=cfg["moody"])
        for w in (self.idle, self.wander, self.theatrics, self.moody, self.top, self.auto):
            form.addRow(w)
        tabs.addTab(self._servers_page(), "MCP")
        cancel = QPushButton("Cancel", clicked=self.reject, autoDefault=False)
        save = QPushButton("Save", objectName="go", clicked=self.accept, default=True)
        foot = QHBoxLayout()
        foot.addStretch(1)
        foot.addWidget(cancel)
        foot.addWidget(save)
        outer.addLayout(foot)
        self.listed.connect(self._listed)
        self.pulling.connect(self._pulling)
        self.provider.currentIndexChanged.connect(self._switch)
        self.provider.setCurrentIndex(max(0, self.provider.findData(cfg["provider"])))
        self._switch()

    def _servers_page(self):
        w = QWidget()
        col = QVBoxLayout(w)
        col.setContentsMargins(14, 14, 14, 14)
        col.setSpacing(9)
        col.addWidget(QLabel("MCP servers give her more tools. Paste their JSON here, the same that Claude Desktop and Cursor use:",
                             wordWrap=True))
        self.mcp = QPlainTextEdit(servers.show(config.load_servers()), placeholderText=servers.EXAMPLE, tabChangesFocus=True)
        self.mcp.setLineWrapMode(QPlainTextEdit.NoWrap)
        self.mcp.setMinimumHeight(190)
        col.addWidget(self.mcp, 1)
        row = QHBoxLayout()
        row.addWidget(QLabel("Local servers run with your full permissions, so only add ones you trust.", objectName="small", wordWrap=True), 1)
        row.addWidget(QPushButton("Save and connect", clicked=self.connect_servers, autoDefault=False))
        col.addLayout(row)
        self.mcp_state = QPlainTextEdit(readOnly=True)
        self.mcp_state.setFixedHeight(92)
        col.addWidget(self.mcp_state)
        self.mcp_error = ""
        self.watch = QTimer(self, interval=400, timeout=self.show_servers)
        self.watch.start()
        self.show_servers()
        return w

    def show_servers(self):
        text = self.mcp_error or self.hub.report()
        if text != self.mcp_state.toPlainText():
            self.mcp_state.setPlainText(text)

    def connect_servers(self):
        """Returns False if what was typed makes no sense."""
        try:
            specs = servers.parse(self.mcp.toPlainText())
            config.save_servers(specs)
        except (ValueError, OSError) as e:
            self.mcp_error = str(e)
        else:
            self.mcp_error = ""
            self.trusted.clear()                    # a name may stand for something else now
            self.hub.start(specs, sign_in=True)
        self.show_servers()
        return not self.mcp_error

    @staticmethod
    def _row(*widgets):
        w = QWidget()
        lay = QHBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        for i, x in enumerate(widgets):
            lay.addWidget(x, 1 if i == 0 else 0)
        return w

    def _warn(self, on):
        if on and QMessageBox.question(self, "Really?", "She will run commands and overwrite files with no confirmation, even if a "
                                       "web page tricks the model into it. Turn it on anyway?") != QMessageBox.Yes:
            self.auto.setChecked(False)

    def _stash(self):
        if self.current:
            for store, value in ((self.models, self.model.currentText()), (self.keys, self.key.text()), (self.urls, self.url.text())):
                if value.strip():
                    store[self.current] = value.strip()
                else:
                    store.pop(self.current, None)

    def _switch(self):
        self._stash()
        p = self.current = self.provider.currentData()
        env = PROVIDERS[p][2]
        local = p in ("ollama", "custom")
        self.key.setText(self.keys.get(p, ""))
        self.key.setPlaceholderText("using " + env + " from your environment" if env and self.cfg.key(p) and not self.keys.get(p)
                                    else "optional" if p == "custom" else "paste your key")
        self.url.setText(self.urls.get(p, ""))
        self.url.setPlaceholderText(PROVIDERS[p][1])
        self.model.clear()
        self.model.setEditText(self.models.get(p, ""))
        self.form.setRowVisible(self.key, p != "ollama")
        self.form.setRowVisible(self.url, local)
        self.form.setRowVisible(self.pull_row, p == "ollama")
        self.form.setRowVisible(self.ctx, p == "ollama")
        self.note.setText("Runs on your own machine. Needs Ollama from ollama.com" if p == "ollama" else
                          "Your chats, and any files she reads, are sent to this service." if not local else "")
        if p == "ollama" or self.cfg.key(p) or self.keys.get(p):
            self.fetch()

    def _draft(self):
        """A copy of the config with the unsaved values in this dialog."""
        self._stash()
        draft = type(self.cfg)()
        draft.update(self.cfg, keys=dict(self.keys), urls=dict(self.urls))
        return draft

    def fetch(self):
        p, draft = self.current, self._draft()
        self.load.setEnabled(False)

        def work():
            try:
                result = (p, brains.list_models(draft, p), "")
            except Exception as e:
                result = (p, [], brains.explain(e))
            self._emit(self.listed, *result)
        threading.Thread(target=work, daemon=True).start()

    @staticmethod
    def _emit(signal, *args):
        try:
            signal.emit(*args)
        except RuntimeError:                        # dialog was closed meanwhile
            pass

    def _listed(self, p, names, error):
        if p != self.current:
            return
        self.load.setEnabled(True)
        if error:
            self.note.setText(error)
            return
        keep = self.model.currentText() or (names[0] if names and p == "ollama" else "")
        self.model.clear()
        self.model.addItems(names)
        self.model.setEditText(keep)
        self.note.setText(f"Found {len(names)} models." if names else "No models yet. Download one above~")

    def download(self):
        name, draft = self.pull_name.currentText().strip(), self._draft()
        self.pull.setEnabled(False)

        def work():
            try:
                brains.pull_model(draft, name, lambda s: self._emit(self.pulling, f"{name}: {s}", False))
                self._emit(self.pulling, name, True)
            except Exception as e:
                self._emit(self.pulling, brains.explain(e), True)
        threading.Thread(target=work, daemon=True).start()

    def _pulling(self, text, finished):
        self.note.setText(text)
        if finished:
            self.pull.setEnabled(True)
            if text == self.pull_name.currentText().strip():
                if self.current == "ollama":
                    self.model.setEditText(text)
                    self.fetch()

    def accept(self):
        try:
            changed = servers.parse(self.mcp.toPlainText()) != config.load_servers()
        except ValueError:
            changed = True
        if changed and not self.connect_servers():
            self.findChild(QTabWidget).setCurrentIndex(3)
            return
        self._stash()
        self.cfg.update(provider=self.current, models=self.models, keys=self.keys, urls=self.urls, num_ctx=self.ctx.value(),
                        name=self.name.text().strip() or "Mochi", call_me=self.me.text().strip() or "senpai",
                        palette=self.palette_box.currentText(), scale=self.size_box.value(), searxng=self.searx.text().strip(),
                        idle_chatter=self.idle.isChecked(), wander=self.wander.isChecked(), cat_name=self.cat_name.text().strip() or "Mikan",
                        moody=self.moody.isChecked(), personality=self.kind.currentData(),
                        theatrics=self.theatrics.isChecked(),
                        always_on_top=self.top.isChecked(), auto_approve=self.auto.isChecked())
        super().accept()


class App(QObject):
    def __init__(self, cfg):
        super().__init__()
        self.cfg = cfg
        self.brain = brains.Brain(cfg)
        self.bond = bond.Bond(cfg)
        self.brain.note = self.bond.note
        self.diary, self.reading = self.brain.diary, ""     # reading: whose diary she is in the middle of
        self.pokes, self.diff, self.popup, self.closed_at = [], "", None, 0.0
        self.girl, self.bubble, self.panel = Girl(cfg), Bubble(cfg), Panel(cfg)
        self.panel.show_face("neutral", False)
        self.last_touch = time.monotonic()
        self.steps_shown = 0
        for item in self.brain.transcript[-30:]:
            if item.get("event"):
                self.panel.add("tool", item["event"])
            else:
                self.panel.add("me" if item["role"] == "user" else "her", item["text"].split("\n(Tools I used:")[0])

        g, b, p = self.girl, self.brain, self.panel
        p.show_bond(self.bond)
        g.clicked.connect(self.on_click)
        g.petted.connect(lambda: self.please("pat"))
        g.hugged.connect(lambda: self.please("hug"))
        g.shaken.connect(lambda: self.annoy("shake"))
        g.dropped.connect(self.on_drop)
        g.moved.connect(lambda: self.bubble.isVisible() and self.bubble.place(g))
        g.menu.connect(self.menu)
        g.shot.connect(self.shoot)
        self.bubble.clicked.connect(self.on_bubble)
        p.gun.connect(self.arm)
        p.send.connect(self.send)
        p.stop.connect(b.stop)
        p.decide.connect(self.on_decide)
        p.settings.connect(self.settings)
        b.text.connect(self.on_text)
        b.mood.connect(self.on_mood)
        b.tool.connect(self.on_tool)
        b.ask.connect(self.on_ask)
        b.remind.connect(self.on_remind)
        b.done.connect(self.on_done)
        b.failed.connect(self.on_failed)

        self.calm = QTimer(self, singleShot=True, timeout=self.rest)
        self.idle = QTimer(self, interval=60_000, timeout=self.on_idle)
        self.idle.start()
        self.next_chat = time.monotonic() + random.randint(600, 1500)

        self.stroll = QTimer(self, singleShot=True, timeout=self.on_stroll)
        self.stroll.start(20_000)

        a = QGuiApplication.primaryScreen().availableGeometry()
        pos = QPoint(*cfg["pos"]) if cfg["pos"] else QPoint(a.right() - g.width() - 30, a.bottom() - g.height())
        g.move(clamp(QRect(pos, g.size())))
        g.dead = self.bond.dead
        g.step()
        g.show()
        self.cat = Cat(cfg, g)
        self.cat.menu.connect(self.cat_menu)
        b.cat.connect(self.order_cat)
        self.stage = stage.Stage(g, lambda: overlay_flags(cfg), self.clear_stage)
        b.act.connect(lambda job: self.stage.play(job, self.cfg["theatrics"]))
        b.box.own_windows, b.box.last_window = lambda: self.own, lambda: self.last_window
        self.own, self.last_window = set(), 0
        try:
            self.desk = desktop.open_desktop()
        except desktop.DesktopError:
            self.desk = None                        # typing into windows is not possible here
        self.watch = QTimer(self, interval=500, timeout=self.note_window)
        self.watch.start()
        self.tray = None
        if QSystemTrayIcon.isSystemTrayAvailable():
            self.tray = QSystemTrayIcon(self.icon(), self)
            self.tray.activated.connect(lambda why: self.menu(QCursor.pos(), False) if why == QSystemTrayIcon.Context else self.toggle())
            self.tray.show()
        self.shotgun, self.scene, self.book = ending.Shotgun(g, cfg), ending.Scene(), ending.Book(cfg)
        self.book.picked.connect(self.pick_up)
        self.creator = self.reader = None
        self.holster = QTimer(self, singleShot=True, interval=30_000, timeout=self.put_away)
        self.notice = QTimer(self, singleShot=True, timeout=self.on_notice)
        if self.diary.at("floor"):
            self.book.lie(g)
            self.notice.start(20_000)
        b.hub.start(config.load_servers())
        if self.bond.dead:
            QTimer.singleShot(600, self.meet)
        elif self.bond.sulking:
            self.rest()
        else:
            self.say(*persona.greeting(cfg), "wave")
        if not cfg["setup_done"]:
            QTimer.singleShot(600, self.settings)

    def icon(self):
        return QIcon(QPixmap.fromImage(pixel_scale(sprite.draw(self.cfg["palette"]).copy(8, 0, 48, 48), QSize(96, 96))))

    # ---- expression
    def pose(self, mood, action="idle"):
        self.girl.mood, self.girl.action = mood, action
        self.panel.show_face(mood, action == "sulk")

    def say(self, mood, text, action="idle"):
        self.bubble_text, diff, self.diff = text, self.diff, ""
        if self.bond.dead:
            return
        self.pose(mood, action)
        seconds = min(25, 3 + len(text) / 14)
        self.girl.talk(min(6, len(text) / 22))
        if not self.panel.isVisible():
            self.bubble.say(text, self.girl, seconds, diff)
        self.calm.start(int(seconds * 1000))

    def rest(self):
        """Her resting pose: normal, or with her back to you."""
        self.panel.show_bond(self.bond)
        if self.brain.busy or self.reading or self.girl.armed:
            return
        if self.bond.sulking:
            self.girl.stay()
            self.pose("neutral", "sulk")
        else:
            self.pose("neutral")
        if self.panel.isVisible():
            self.panel.status("ignoring you" if self.bond.sulking else "")

    def changed(self, before):
        """Show the new score in the panel, and the change in her next bubble."""
        self.panel.show_bond(self.bond)
        diff = self.bond.love - before
        self.diff = f"\n♥ {diff:+d} ({self.bond.love}/100)" if diff else ""
        if self.bond.over and diff:
            self.diary.event("zero")
            self.diff += "\nShotgun unlocked. Right-click her."
        elif self.girl.armed and not self.bond.over:    # you made up with her at gunpoint
            self.disarm()

    def react(self, lines, action="idle"):
        self.last_touch = time.monotonic()
        if not self.brain.busy:
            self.say(*persona.pick(lines, self.cfg), action)

    def annoy(self, how):
        if self.bond.dead:
            return
        was, before = self.bond.sulking, self.bond.love
        fresh = self.bond.annoy(how)
        self.diary.event(how)
        self.changed(before)
        if fresh:
            self.diary.event("sulk")
            self.react(persona.SULK)
        elif was:
            self.react(persona.IGNORE, "sulk")
        else:
            self.react({"drop": persona.DROP, "shake": persona.SHAKE, "poke": persona.POKE}[how])

    def please(self, how):
        if self.bond.dead:
            return
        before = self.bond.love
        result = self.bond.please(how)
        self.diary.event("forgive" if result == "forgiven" else how)
        self.changed(before)
        if result == "sulking":
            self.react(persona.SOFTEN)
        elif result == "forgiven":
            self.react(persona.FORGIVE, "hug")
        else:
            self.react(persona.HUG if how == "hug" else persona.PET, "hug" if how == "hug" else "idle")

    def on_drop(self, hard):
        self.save()
        if self.bond.dead:
            return
        if hard:
            self.annoy("drop")
        elif self.bond.sulking:
            self.react(persona.IGNORE, "sulk")
        elif random.random() < 0.5:
            self.react(persona.PLACE)

    def on_bubble(self):
        if self.girl.armed:                         # you missed
            return
        if not self.bond.dead:
            self.panel.open_near(self.girl)
        elif self.book.isVisible():
            self.pick_up()
        else:
            self.meet()

    def on_click(self):
        if self.bond.dead:
            self.meet()
            return
        now = time.monotonic()
        self.pokes = [t for t in self.pokes if now - t < 2.5] + [now]
        if len(self.pokes) >= 5:
            self.pokes = []
            self.panel.hide()
            self.annoy("poke")
            return
        self.toggle()

    def on_idle(self):
        now = time.monotonic()
        self.panel.show_bond(self.bond)             # keeps the countdown fresh
        if self.brain.busy or self.panel.isVisible():
            self.last_touch = now
        if self.bond.sulking or self.bond.dead or self.reading or self.girl.armed or self.girl.acting:
            return
        if self.girl.action == "sulk":              # she got over it by herself
            self.rest()
        if self.brain.busy or self.panel.isVisible():
            return
        if self.cfg["idle_chatter"] and now > self.next_chat:
            self.next_chat = now + random.randint(900, 2400)
            self.say(*persona.pick(persona.IDLE, self.cfg))
        elif now - self.last_touch > 480 and not self.bubble.isVisible():
            self.girl.stay()
            self.pose("sleepy")

    def on_stroll(self):
        if self.cfg["wander"] and not self.bond.sulking and not self.brain.busy and not self.panel.isVisible() and self.girl.mood != "sleepy":
            self.girl.walk()
        self.stroll.start(random.randint(15_000, 60_000))

    # ---- actions
    def note_window(self):
        """Remember which window the user was in, so "this terminal" means something."""
        if self.desk:
            self.own = {int(w.winId()) for w in QApplication.topLevelWidgets() if w.isWindow() and w.testAttribute(Qt.WA_WState_Created)}
            now = self.desk.active()
            if now and now not in self.own:
                self.last_window = now

    def clear_stage(self):
        self.panel.hide()
        self.bubble.hide()

    def toggle(self):
        if self.bond.dead:
            self.meet()
            return
        self.put_away()
        self.note_window()
        self.last_touch = time.monotonic()
        if self.panel.isVisible():
            self.panel.hide()
        else:
            self.bubble.hide()
            self.girl.stay()
            self.panel.open_near(self.girl)
            self.rest()

    def open_menu(self, owner, fill, pos):
        """One menu at a time, beside its owner rather than on top of them. They hold still until it closes."""
        if time.monotonic() - self.closed_at < 0.25:  # this same click just closed it
            return
        m = self.popup = QMenu()
        fill(m)
        size, g = m.sizeHint(), owner.geometry() if owner else QRect(pos, QSize(0, 0))
        a = area_at(g.center())
        x = g.right() + 4 if g.right() + 4 + size.width() <= a.right() else g.left() - size.width() - 4
        self.girl.frozen = self.cat.frozen = True
        self.bubble.hide()
        m.aboutToHide.connect(self.menu_closed)
        m.popup(clamp(QRect(QPoint(x, pos.y() - size.height() // 2), size)))

    def menu_closed(self):
        self.girl.frozen = self.cat.frozen = False
        self.closed_at = time.monotonic()

    def menu(self, pos, owner=True):
        self.open_menu(self.girl if owner else None, self.fill_menu, pos)

    def later(self, slot):
        """Run after the menu is fully gone, so dialogs do not fight it for the mouse."""
        return lambda: QTimer.singleShot(0, slot)

    def fill_menu(self, m):
        top = QWidget()
        col = QVBoxLayout(top)
        col.setContentsMargins(10, 6, 10, 6)
        col.setSpacing(3)
        col.addWidget(QLabel(("R.I.P. " if self.bond.dead else "") + self.cfg["name"], objectName="name", textFormat=Qt.PlainText))
        if self.cfg["moody"] and not self.bond.dead:
            row = QHBoxLayout()
            strip = QLabel()
            strip.setPixmap(hearts(self.bond.love))
            row.addWidget(strip)
            row.addWidget(QLabel(f"{self.bond.love}  {self.bond.status()}", objectName="small"), 1)
            col.addLayout(row)
        head = QWidgetAction(m)
        head.setDefaultWidget(top)
        m.addAction(head)
        m.addSeparator()
        if self.bond.dead:
            m.addAction("Make another girlfriend", self.later(self.meet))
        else:
            if self.girl.armed:
                m.addAction("Put the shotgun away", self.put_away)
            elif self.bond.over:
                m.addAction("Get the shotgun", self.later(self.arm)).setEnabled(
                    not self.brain.busy and not self.reading and not self.girl.acting)
            self.fill_her_menu(m)
        self.fill_diaries(m)
        m.addSeparator()
        if not on_wayland():
            self.fill_cat_menu(m.addMenu(f"{self.cfg['cat_name']} the cat"))
        m.addAction("Settings", self.later(self.settings)).setEnabled(not self.brain.busy)
        if not self.bond.dead:
            m.addAction("Forget this chat", self.later(self.ask_forget)).setEnabled(not self.brain.busy)
        m.addSeparator()
        m.addAction("Quit", self.later(self.quit))

    def fill_her_menu(self, m):
        m.addAction("Close chat" if self.panel.isVisible() else "Chat", self.later(self.toggle))
        m.addAction("Headpat", lambda: self.please("pat"))
        m.addAction("Hug", lambda: self.please("hug"))
        if not on_wayland():
            m.addAction("Go for a walk", self.walk_now).setEnabled(
                not self.brain.busy and not self.panel.isVisible() and not self.bond.sulking)
            roam = m.addAction("Walk around by herself")
            roam.setCheckable(True)
            roam.setChecked(self.cfg["wander"])
            roam.toggled.connect(self.set_wander)

    def fill_diaries(self, m):
        """Those of her predecessors: on the floor, or already yours."""
        if self.diary.at("floor"):
            m.addAction("Pick up the diary", self.later(self.pick_up))
        yours = self.diary.at("you")
        shelf = m.addMenu("Diaries") if len(yours) > 1 else m
        for book in yours:
            shelf.addAction(f"Read {book['name']}'s diary", self.later(lambda book=book: self.read([book])))

    def ask_forget(self):
        if QMessageBox.question(None, "Forget?", "Delete this whole chat? She keeps the facts she remembers about you.") == QMessageBox.Yes:
            self.forget()

    def fill_cat_menu(self, m):
        for mode, label in CAT_MODES:
            a = m.addAction(label, lambda mode=mode: self.order_cat(mode))
            a.setCheckable(True)
            a.setChecked(self.cfg["cat"] == mode)

    def cat_menu(self, pos):
        self.open_menu(self.cat, self.fill_cat_menu, pos)

    def order_cat(self, mode):
        self.cat.order(mode)
        self.save()

    def walk_now(self):
        self.last_touch = time.monotonic()
        self.pose("happy")
        self.girl.walk()

    def set_wander(self, on):
        self.cfg["wander"] = on
        if not on:
            self.girl.stay()
        self.save()

    def forget(self):
        self.brain.clear()
        self.panel.items.clear()
        self.panel.stream("")
        self.say("neutral", "Fresh start~! What should we talk about?")

    def save(self):
        try:
            self.cfg.save()
        except OSError as e:
            self.panel.add("error", f"I couldn't save my settings: {e}")

    def settings(self):
        if self.brain.busy:
            self.panel.status("finish or stop this first~")
            return
        if self.panel.isVisible():
            self.panel.hide()
        accepted = Settings(self.cfg, self.brain).exec()
        first, self.cfg["setup_done"] = not self.cfg["setup_done"], True
        self.save()
        if accepted:
            self.brain.reset()
            self.girl.apply()
            self.book.apply()
            if self.book.isVisible():
                self.book.lie(self.girl)
            self.panel.show_bond(self.bond)
            self.cat.apply()
            self.panel.apply()
            self.say("happy", "All set! Click me and let's chat~!" if self.cfg.model else "Okay! But I still need a model to think with...")
        elif first and not self.cfg.model:
            self.say("sad", "No brain yet... right-click me and open Settings when you're ready, okay?")

    # ---- the end of her, and the beginning of the next one
    def arm(self):
        """Only when nothing is left between you, and while nothing else is going on."""
        if not self.bond.over or self.brain.busy or self.reading or self.girl.acting or self.girl.armed:
            return
        if self.scene.script:                       # she was about to go for a diary, that has to wait
            self.scene.stop()
            self.notice.start(20_000)
        self.panel.hide()
        self.girl.stay()
        self.girl.arm(True)
        self.shotgun.aim()
        self.holster.start()
        self.diary.event("gun")
        self.react(persona.GUN)

    def disarm(self):
        self.holster.stop()
        self.girl.arm(False)
        self.shotgun.put_away()

    def put_away(self):
        if self.girl.armed:
            self.disarm()
            self.diary.event("spared")
            self.react(persona.SPARED)

    def shoot(self):
        """Everything is settled before the show starts, so quitting in the middle changes nothing."""
        for timer in (self.holster, self.calm, self.notice):
            timer.stop()
        self.girl.arm(False)
        self.bubble.hide()
        self.diary.fall()
        try:
            config.archive(self.cfg)
        except OSError as e:
            self.panel.add("error", f"I couldn't save that: {e}")
        self.brain.clear()
        self.panel.items.clear()
        self.panel.stream("")
        self.bond.die()
        self.shotgun.fire(self.book, self.after)

    def after(self):
        """The smoke has cleared."""
        if self.book.isVisible():
            self.bubble.say(f"{self.cfg['name']}'s diary! Click to pick it up.", self.book, 12)
        QTimer.singleShot(2500, self.meet)

    def meet(self):
        """Not a modal window, so that the diary can still be picked up."""
        if not self.bond.dead:
            return
        if not self.creator:
            self.creator = ending.NewGirl(self.cfg)
            self.creator.finished.connect(self.arrive)
        self.creator.show()
        self.creator.raise_()
        self.creator.activateWindow()

    def arrive(self, result):
        window, self.creator = self.creator, None
        window.deleteLater()
        if result != QDialog.Accepted:
            return                                  # the gravestone opens it again
        self.cfg.update(window.choice())
        self.save()
        self.bond.restart()
        self.diary.event("first")
        self.girl.dead = False
        self.girl.step()
        self.panel.apply()
        self.panel.show_bond(self.bond)
        if self.tray:
            self.tray.setIcon(self.icon())
        self.last_touch = time.monotonic()
        self.next_chat = self.last_touch + random.randint(600, 1500)
        self.say(*persona.pick(persona.HELLO, self.cfg), "wave")
        if self.diary.at("floor"):
            self.notice.start(20_000)

    # ---- whoever gets to the diary first
    def pick_up(self):
        books = self.diary.at("floor")
        self.book.hide()
        self.diary.move(books, "you")
        if self.bond.dead:                          # the bubble was pointing at it
            self.bubble.hide()
        self.read(books)

    def read(self, books):
        if not books:
            return
        if self.reader:
            self.reader.close()
        window = self.reader = ending.Reader(books, self.cfg)
        window.finished.connect(lambda result: self.put_back(books) if result == window.BACK else None)
        window.show()
        window.raise_()
        window.activateWindow()

    def put_back(self, books):
        self.diary.move(books, "floor")
        self.book.lie(self.girl)
        self.notice.start(20_000)

    def on_notice(self):
        """She sees it, unless she is busy with something else right now."""
        g = self.girl
        if self.bond.dead or not self.diary.at("floor"):
            return
        if (self.brain.busy or self.panel.isVisible() or self.bond.sulking or self.popup and self.popup.isVisible()
                or g.armed or g.acting or g.start is not None or g.fall_speed is not None):
            self.notice.start(3000)
            return
        g.stay()
        self.react(persona.NOTICE)
        self.scene.play(self.fetch())

    def fetch(self):
        for _ in range(60):                         # your last chance
            yield
        while self.girl.start is not None or self.girl.fall_speed is not None:      # you are carrying her
            yield
        if not on_wayland():
            self.girl.stay()
            yield from ending.walk_to(self.girl, self.book)
        while self.brain.busy:                      # you started talking to her meanwhile
            yield
        books = self.diary.at("floor")
        if not books:
            self.react(persona.CAUGHT)
            return
        self.reading = " and ".join(b["name"] for b in books)
        self.diary.move(books, "her")               # from now on she knows everything in it
        self.diary.event("found", e=self.reading)
        self.book.hide()
        self.bubble.hide()
        self.calm.stop()
        self.panel.add("tool", f"she found {self.reading}'s diary and is reading it")
        self.panel.set_busy(True)
        self.panel.status("reading...")
        self.pose("surprised", "read")
        QTimer.singleShot(4500, self.think_about_it)

    def think_about_it(self):
        """The model decides what she makes of it. Without one she has a line ready."""
        if self.brain.busy:
            QTimer.singleShot(1000, self.think_about_it)
        elif self.cfg.model:
            self.brain.reset()                      # the diary is part of her instructions now
            self.brain.send(persona.JUST_FOUND.format(ex=self.reading, user=self.cfg["call_me"]),
                            event=f"she found {self.reading}'s diary and read it")
        else:
            self.digest(-7, *persona.pick(persona.READ, self.cfg, e=self.reading))

    def digest(self, points, mood, text):
        self.reading = ""
        self.panel.set_busy(False)
        before = self.bond.love
        self.bond.shock(points)
        self.changed(before)
        self.panel.add("her", text)
        if self.diff:
            self.panel.add("tool", "relationship" + self.diff.replace("\n", " "))
        self.say(mood, text)

    # ---- talking
    def send(self, text, angry=False):
        self.last_touch = time.monotonic()
        if self.brain.busy or self.reading:
            return
        angry = angry or bool(bond.SCOLD.search(text))
        sulk = self.bond.sulking and not angry
        if sulk and not self.cfg.model:             # yelling gets through to her, at a price
            self.panel.add("me", text)
            if bond.SORRY.search(text):
                self.please("sorry")
                if self.bond.sulking:
                    self.panel.add("her", "...hmph. Words are cheap. (a headpat or a hug might help)")
                else:
                    self.panel.add("her", self.bubble_text)
            else:
                self.panel.add("tool", "she ignores you. Try headpats, a hug, or saying sorry")
                self.panel.entry.setText(text)      # keep it, so nothing has to be typed twice
                self.react(persona.IGNORE, "sulk")
            self.panel.status("ignoring you" if self.bond.sulking else "")
            return
        self.calm.stop()
        self.girl.stay()
        self.steps_shown = 0
        self.panel.add("me", text)
        self.panel.set_busy(True)
        self.panel.status("thinking...")
        self.pose("think")
        if angry:
            before = self.bond.love
            self.bond.annoy("scold")                # if this was too much she sulks once the work is done
            self.diary.event("scold")
            self.changed(before)
            mood, line = persona.pick(persona.SCOLDED, self.cfg)
            self.panel.add("her", line)
            self.panel.add("tool", "she is working extra hard" + self.diff.replace("\n", " "))
            self.diff = ""
            self.panel.status("working extra hard...")
            self.pose(mood)
        if sulk:                                    # the model decides whether this makes up for it
            self.asked = text
            self.panel.status("ignoring you")
            self.pose("neutral", "sulk")
        self.brain.send(text, angry, sulk)

    def quit(self):
        self.brain.stop()
        self.stage.finish("She was closed.")
        self.save()
        for w in QApplication.topLevelWidgets():
            w.hide()
        self.brain.hub.close()
        QApplication.quit()

    # ---- from the brain
    def on_text(self, text):
        if self.brain.busy and text:
            self.panel.stream(text)
            if not self.brain.sulk:
                self.girl.action = "idle"
                self.girl.talk(0.5)

    def on_mood(self, mood):
        if not self.brain.sulk:
            self.pose(mood)

    def on_tool(self, name, brief):
        if self.panel.live:
            self.panel.add("her", self.panel.live)
            self.steps_shown += 1
        line = f"{VERBS.get(name) or name.replace('__', ': ', 1)} {brief}".strip()
        self.panel.add("tool", line)
        self.panel.status(line[:34])
        self.pose("neutral", "read" if name == "write_diary" else "work")

    def on_ask(self, title, detail, lasting):
        self.pose("surprised")
        self.panel.ask(title, detail, lasting)
        self.panel.status("needs your OK")
        self.panel.open_near(self.girl)

    def on_decide(self, yes):
        self.pose("happy" if yes else "sad", "work" if yes else "idle")
        self.panel.status("working..." if yes else "thinking...")
        self.brain.decide(yes)

    def on_remind(self, minutes, message):
        QTimer.singleShot(int(minutes * 60_000), lambda: self.reminder(message))

    def reminder(self, message):
        text = f"{self.cfg['call_me']}~! Reminder time! {message}"
        self.panel.add("her", text)
        self.pose("happy", "wave")
        self.bubble.say(text, self.girl, 120)
        self.calm.start(8000)
        QApplication.beep()

    def on_done(self, text):
        # Earlier steps are already in the log, so add only the last one.
        last = self.panel.live or (persona.split_mood(self.brain.said[-1])[0] if self.brain.said else "") or "..."
        if self.reading:
            self.digest(-7 if self.brain.love is None else self.brain.love, self.girl.mood, last)
            return
        self.panel.set_busy(False)
        if self.panel.live or len(self.brain.said) > self.steps_shown or not self.brain.said:
            self.panel.add("her", last)             # else she had nothing to add after her last tool
        result, before = "happy", self.bond.love
        if not self.brain.angry:                    # scolding already had its price
            points = self.brain.love
            if points is None:                      # small models sometimes forget the tag
                points = (3 if bond.SORRY.search(getattr(self, "asked", "")) else 0) if self.brain.sulk else 1
            result = self.bond.judge(points)
            if points <= -4:
                self.diary.event("words")
        self.changed(before)
        if self.diff and result != "happy" or abs(self.bond.love - before) > 1:
            self.panel.add("tool", "relationship" + self.diff.replace("\n", " "))
        if result == "sulk":
            self.diary.event("sulk")
            self.panel.add("her", self.quip(persona.SULK))
        elif result == "forgiven":
            self.panel.add("her", self.quip(persona.FORGIVE, "hug"))
        elif self.bond.sulking:
            if self.brain.sulk:
                self.panel.add("tool", "she is ignoring you. Try headpats, a hug, or a sincere apology")
                if not self.panel.entry.text() and not bond.SORRY.search(self.asked):
                    self.panel.entry.setText(self.asked)    # keep it, so nothing has to be typed twice
            self.say("neutral", last, "sulk")
            self.panel.status("ignoring you")
        else:
            self.say("sad" if result == "hurt" else self.girl.mood, last)

    def quip(self, lines, action="idle"):
        self.react(lines, action)
        return self.bubble_text

    def on_failed(self, text):
        if self.panel.live:
            self.panel.add("her", self.panel.live)
        self.panel.add("error", text)
        self.panel.set_busy(False)
        if self.reading:                            # she can react to the diary without a model too
            self.digest(-7, *persona.pick(persona.READ, self.cfg, e=self.reading))
            return
        self.say("sad", text)
