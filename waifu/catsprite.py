"""Her cat, on a 28x24 grid. Drawn facing right, mirrored when he goes left."""
import functools
import math

from PySide6.QtGui import QColor, QImage

from .sprite import Layer

W, H = 28, 24
LOOP = 24
FUR, FUR_D, FUR_L, CREAM, LINE = "#f5a14d", "#d57a2c", "#ffc27d", "#fff1dc", "#5a2a1c"
NOSE, EYE, HEART, ZED = "#e8687a", "#2f6b46", "#ef5a6f", "#5a6aa6"


@functools.lru_cache(maxsize=300)
def draw(pose="sit", tick=0, left=False, love=False):
    """pose: sit | run | groom | sleep | alert."""
    out = Layer()

    def put(layer, ol=LINE):
        if ol:
            layer.outline(ol)
        out.update(layer)

    wag = math.sin(tick * 2 * math.pi / 12)
    if pose == "run":
        _run(put, tick)
    elif pose == "sleep":
        _sleep(put, tick)
    else:
        _sit(put, pose, tick, wag)
    img = QImage(W, H, QImage.Format_ARGB32)
    img.fill(0)
    for (x, y), c in out.items():
        x = W - 1 - x if left else x
        if 0 <= x < W and 0 <= y < H:
            img.setPixel(x, y, QColor(c).rgba())
    # Symbols are drawn last so they are never mirrored.
    marks = {}
    if love:
        for dx, dy in ((0, 0), (1, 0), (3, 0), (4, 0), (0, 1), (1, 1), (2, 1), (3, 1), (4, 1), (1, 2), (2, 2), (3, 2), (2, 3)):
            marks[(22 + dx, 1 + tick // 4 % 3 + dy)] = HEART
    if pose == "sleep":
        for i in range(tick // 8 % 3):
            x, y = 21 + i * 3, 9 - i * 4
            for m in ((0, 0), (1, 0), (2, 0), (1, 1), (0, 2), (1, 2), (2, 2)):
                marks[(x + m[0], y + m[1])] = ZED
    if pose == "alert":
        for dy in (0, 1, 2, 4):
            marks[(24, 1 + dy)] = HEART
    for (x, y), c in marks.items():
        if 0 <= x < W and 0 <= y < H:
            img.setPixel(x, y, QColor(c).rgba())
    return img


def _run(put, tick):
    f = tick // 2 % 4                               # stretch, land, gather, push
    hop = (1, 0, 0, 1)[f]
    y = 14 - hop
    t = Layer()
    t.stroke([(6, y - 1), (3, y - 4 + f % 2), (2, y - 8 + f % 2)], [1.3, 1.2, 1], FUR)
    t.px(2, y - 8 + f % 2, CREAM)
    put(t)
    front, back = ((23, 3), (20, 5), (14, 11), (17, 8))[f]
    for dx, c in ((-2, FUR_D), (0, FUR)):
        l = Layer()
        l.stroke([(17 + dx // 2, y + 1), (front + dx, 21 - hop * 2)], [1.4, 1.1], c)
        l.stroke([(8 + dx // 2, y + 1), (back + dx, 21 - hop * 2)], [1.6, 1.1], c)
        put(l)
    b = Layer()
    b.ellipse(12.5, y, 7.6, 3.8, FUR)
    b.ellipse(13, y + 3, 5, 1.6, CREAM, clip=True)
    for x in (8, 11, 14):
        b.stroke([(x, y - 4), (x, y - 1)], [.6, .6], FUR_D, clip=True)
    put(b)
    h = Layer()
    cy = y - 5
    for ex in (17, 22):
        h.poly([(ex, cy - 2), (ex + 1, cy - 7), (ex + 3, cy - 2)], FUR)
    h.ellipse(20.5, cy, 5, 4.2, FUR)
    h.ellipse(23, cy + 2, 2.6, 1.8, CREAM, clip=True)
    h.rect(20, cy - 4, 20, cy - 3, FUR_D)
    put(h)
    e = Layer()
    e.rect(21, cy - 1, 21, cy + 1, LINE)
    e.rect(24, cy - 1, 24, cy + 1, LINE)
    e.px(25, cy + 1, NOSE)
    put(e, None)


def _sit(put, pose, tick, wag):
    t = Layer()
    t.stroke([(17, 20), (22, 20), (24, 16 + round(wag)), (23 + round(wag), 13)], [1.4, 1.4, 1.2, 1], FUR)
    t.px(23 + round(wag), 12, CREAM)
    put(t)
    b = Layer()
    b.ellipse(13, 17, 5.8, 5.4, FUR)
    b.ellipse(13, 18, 2.8, 4, CREAM, clip=True)
    for y in (15, 18):
        b.rect(8, y, 9, y, FUR_D)
        b.rect(17, y, 18, y, FUR_D)
    put(b)
    p = Layer()
    p.rect(10, 20, 11, 21, CREAM)
    p.rect(15, 20, 16, 21, CREAM)
    put(p)
    dip = 1 if pose == "groom" and tick // 3 % 2 else 0
    cy = 9 + dip
    h = Layer()
    h.poly([(7, cy - 1), (7, cy - 7), (12, cy - 3)], FUR)
    h.poly([(19, cy - 1), (19, cy - 7), (14, cy - 3)], FUR)
    h.ellipse(13, cy, 6.6, 5, FUR)
    h.ellipse(13, cy + 3, 3.2, 2, CREAM, clip=True)
    for x in (11, 13, 15):
        h.rect(x, cy - 4, x, cy - 3, FUR_D)
    h.px(8, cy - 4, NOSE)
    h.px(18, cy - 4, NOSE)
    put(h)
    e = Layer()
    for x in (9, 16):
        if pose == "groom" or pose == "sit" and tick in (10, 11):
            e.rect(x, cy, x + 1, cy, LINE)
        else:
            e.rect(x, cy - 1, x + 1, cy + 1, EYE)
            e.px(x, cy - 1, CREAM)
            e.px(x + 1, cy, LINE)
            e.px(x + 1, cy + 1, LINE)
    e.px(13, cy + 2, NOSE)
    e.px(12, cy + 3, LINE)
    e.px(14, cy + 3, LINE)
    put(e, None)
    if pose == "groom":
        a = Layer()
        a.stroke([(8, 17), (7, 14), (9, cy + 3)], [1.3, 1.3, 1.4], FUR)
        a.px(9, cy + 2, CREAM)
        put(a)


def _sleep(put, tick):
    puff = 1 if tick // 6 % 2 else 0
    b = Layer()
    b.ellipse(12, 18 - puff * .4, 8.8, 4.4 + puff * .5, FUR)
    for x in (7, 10, 13):
        b.stroke([(x, 13), (x, 16)], [.6, .6], FUR_D, clip=True)
    put(b)
    h = Layer()
    h.poly([(14, 16), (14, 11), (18, 14)], FUR)
    h.poly([(23, 16), (23, 11), (19, 14)], FUR)
    h.ellipse(18.5, 18, 5, 3.8, FUR)
    h.ellipse(18.5, 20, 2.6, 1.6, CREAM, clip=True)
    put(h)
    t = Layer()
    t.stroke([(4, 20), (9, 21.5), (13, 21)], [1.2, 1.2, 1], FUR)
    t.px(13, 21, CREAM)
    put(t)
    e = Layer()
    e.rect(15, 18, 16, 18, LINE)
    e.rect(20, 18, 21, 18, LINE)
    e.px(18, 19, NOSE)
    put(e, None)
