"""Helpers for windows that sit loose on the desktop."""
import sys

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QBitmap, QGuiApplication, QPainter, QPixmap, QRegion
from PySide6.QtWidgets import QApplication, QWidget


def pixel_scale(img, size):
    """Nearest-neighbour, so pixels stay crisp squares."""
    return img.scaled(size, Qt.IgnoreAspectRatio, Qt.FastTransformation)


def on_wayland():
    return QGuiApplication.platformName().startswith("wayland")


def overlay_flags(cfg):
    flags = Qt.Tool | Qt.FramelessWindowHint | Qt.NoDropShadowWindowHint | Qt.WindowDoesNotAcceptFocus
    if cfg["always_on_top"]:
        flags |= Qt.WindowStaysOnTopHint
    if QGuiApplication.platformName() == "xcb":
        flags |= Qt.X11BypassWindowManagerHint      # tiling WMs must not tile or frame her
    return flags


def in_use():
    """One of our own menus or windows has the user's attention, so nothing may climb over it."""
    return QApplication.activePopupWidget() or QApplication.activeWindow()


def area_at(point):
    return (QGuiApplication.screenAt(point) or QGuiApplication.primaryScreen()).availableGeometry()


def clamp(rect):
    a = area_at(rect.center())
    x = max(a.left(), min(rect.x(), a.right() + 1 - rect.width()))
    y = max(a.top(), min(rect.y(), a.bottom() + 1 - rect.height()))
    return QPoint(x, y)


class Picture(QWidget):
    """A piece of pixel art on the desktop. The mouse goes through it, unless it is solid."""

    def __init__(self, cfg, title, solid=False):
        super().__init__()
        self.cfg, self.solid, self.pix = cfg, solid, QPixmap()
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setWindowTitle(title)
        self.set_flags()

    def set_flags(self):
        flags = overlay_flags(self.cfg)
        self.setWindowFlags(flags if self.solid else flags | Qt.WindowTransparentForInput)

    def draw(self, img):
        big = pixel_scale(img, img.size() * self.cfg["scale"])
        self.pix = QPixmap.fromImage(big)
        self.setFixedSize(big.size())
        if sys.platform != "win32":                 # a real shape, so it works without a compositor
            self.setMask(QRegion(QBitmap.fromImage(big.createAlphaMask())))
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.SmoothPixmapTransform, False)
        p.setCompositionMode(QPainter.CompositionMode_Source)
        p.drawPixmap(0, 0, self.pix)
