#!/usr/bin/env python3
"""A friendly robot trying to bake bread.

Stdlib-only procedural illustration: a tiny signed-distance rasterizer
(anti-aliased ellipses, capsules, rounded rects and polygons, gradients,
soft shadows) plus a hand-rolled zlib PNG encoder.

The scene: a tiny earnest kitchen robot, dusted in flour, wearing a
too-big chef hat that is slipping over one eye and an oversized apron,
proudly hoisting a comically lopsided sourdough loaf — much bigger than
itself — overhead like a trophy. The loaf's weight tilts the little
robot and lifts one foot off the counter.
"""

import math
import os
import struct
import zlib

W = H = 1024


def clamp(v, lo=0.0, hi=1.0):
    return lo if v < lo else hi if v > hi else v


def lerp(a, b, t):
    return a + (b - a) * t


def mix(c1, c2, t):
    return (lerp(c1[0], c2[0], t), lerp(c1[1], c2[1], t), lerp(c1[2], c2[2], t))


def grad_y(y0, y1, c_top, c_bottom):
    """Colour callable: vertical gradient between y0 and y1."""
    def f(x, y):
        return mix(c_top, c_bottom, clamp((y - y0) / max(1.0, y1 - y0)))
    return f


def grad_x(x0, x1, c_left, c_right):
    def f(x, y):
        return mix(c_left, c_right, clamp((x - x0) / max(1.0, x1 - x0)))
    return f


def radial(cx, cy, r, c_inner, c_outer):
    def f(x, y):
        d = math.hypot(x - cx, y - cy) / max(1.0, r)
        return mix(c_inner, c_outer, clamp(d))
    return f


class Canvas:
    def __init__(self, w=W, h=H):
        self.w, self.h = w, h
        self.px = bytearray(w * h * 3)

    def blend(self, x, y, color, alpha):
        if alpha <= 0.0 or x < 0 or y < 0 or x >= self.w or y >= self.h:
            return
        i = (y * self.w + x) * 3
        if alpha >= 1.0:
            self.px[i] = int(clamp(color[0], 0, 255))
            self.px[i + 1] = int(clamp(color[1], 0, 255))
            self.px[i + 2] = int(clamp(color[2], 0, 255))
        else:
            inv = 1.0 - alpha
            self.px[i] = int(self.px[i] * inv + color[0] * alpha)
            self.px[i + 1] = int(self.px[i + 1] * inv + color[1] * alpha)
            self.px[i + 2] = int(self.px[i + 2] * inv + color[2] * alpha)

    def fill_gradient(self, c_top, c_bottom):
        for y in range(self.h):
            c = mix(c_top, c_bottom, y / (self.h - 1))
            row = bytes((int(c[0]), int(c[1]), int(c[2]))) * self.w
            self.px[y * self.w * 3:(y + 1) * self.w * 3] = row

    def shape(self, bbox, sdf, color, opacity=1.0, feather=1.0):
        """Fill where sdf(x, y) <= 0, with anti-aliased / feathered edge."""
        x0 = max(0, int(math.floor(bbox[0])))
        y0 = max(0, int(math.floor(bbox[1])))
        x1 = min(self.w - 1, int(math.ceil(bbox[2])))
        y1 = min(self.h - 1, int(math.ceil(bbox[3])))
        is_callable = callable(color)
        for y in range(y0, y1 + 1):
            for x in range(x0, x1 + 1):
                d = sdf(x + 0.5, y + 0.5)
                a = clamp(0.5 - d / feather) * opacity
                if a > 0.003:
                    self.blend(x, y, color(x, y) if is_callable else color, a)

    def ellipse(self, cx, cy, rx, ry, color, opacity=1.0, angle=0.0, feather=1.0):
        ca, sa = math.cos(angle), math.sin(angle)
        m = min(rx, ry)
        pad = feather + 2

        def sdf(x, y):
            dx, dy = x - cx, y - cy
            lx = ca * dx + sa * dy
            ly = -sa * dx + ca * dy
            return (math.hypot(lx / rx, ly / ry) - 1.0) * m

        ex = math.hypot(rx * ca, ry * sa) + pad
        ey = math.hypot(rx * sa, ry * ca) + pad
        self.shape((cx - ex, cy - ey, cx + ex, cy + ey), sdf, color, opacity, feather)

    def circle(self, cx, cy, r, color, opacity=1.0, feather=1.0):
        self.ellipse(cx, cy, r, r, color, opacity, 0.0, feather)

    def capsule(self, x1, y1, x2, y2, r, color, opacity=1.0, feather=1.0):
        vx, vy = x2 - x1, y2 - y1
        length2 = vx * vx + vy * vy or 1.0

        def sdf(x, y):
            t = clamp(((x - x1) * vx + (y - y1) * vy) / length2)
            return math.hypot(x - (x1 + vx * t), y - (y1 + vy * t)) - r

        pad = r + feather + 2
        self.shape((min(x1, x2) - pad, min(y1, y2) - pad,
                    max(x1, x2) + pad, max(y1, y2) + pad),
                   sdf, color, opacity, feather)

    def polyline(self, points, r, color, opacity=1.0, feather=1.0):
        for (x1, y1), (x2, y2) in zip(points, points[1:]):
            self.capsule(x1, y1, x2, y2, r, color, opacity, feather)

    def rrect(self, cx, cy, w, h, r, color, opacity=1.0, angle=0.0, feather=1.0):
        ca, sa = math.cos(angle), math.sin(angle)
        hw, hh = w / 2.0, h / 2.0

        def sdf(x, y):
            dx, dy = x - cx, y - cy
            lx = ca * dx + sa * dy
            ly = -sa * dx + ca * dy
            qx = abs(lx) - (hw - r)
            qy = abs(ly) - (hh - r)
            return math.hypot(max(qx, 0.0), max(qy, 0.0)) + min(max(qx, qy), 0.0) - r

        ex = hw * abs(ca) + hh * abs(sa) + feather + 2
        ey = hw * abs(sa) + hh * abs(ca) + feather + 2
        self.shape((cx - ex, cy - ey, cx + ex, cy + ey), sdf, color, opacity, feather)

    def polygon(self, points, color, opacity=1.0):
        xs = [p[0] for p in points]
        ys = [p[1] for p in points]
        n = len(points)

        def sdf(x, y):
            # signed distance: min distance to edges, sign from ray casting
            inside = False
            dmin = 1e18
            for i in range(n):
                x1, y1 = points[i]
                x2, y2 = points[(i + 1) % n]
                vx, vy = x2 - x1, y2 - y1
                t = clamp(((x - x1) * vx + (y - y1) * vy) / (vx * vx + vy * vy or 1.0))
                d = math.hypot(x - (x1 + vx * t), y - (y1 + vy * t))
                if d < dmin:
                    dmin = d
                if (y1 > y) != (y2 > y):
                    if x < x1 + (y - y1) * vx / vy:
                        inside = not inside
            return -dmin if inside else dmin

        self.shape((min(xs) - 2, min(ys) - 2, max(xs) + 2, max(ys) + 2),
                   sdf, color, opacity)

    def sparkle(self, cx, cy, r, color, opacity=0.9):
        pts = [(cx, cy - r), (cx + r * 0.22, cy - r * 0.22), (cx + r, cy),
               (cx + r * 0.22, cy + r * 0.22), (cx, cy + r),
               (cx - r * 0.22, cy + r * 0.22), (cx - r, cy),
               (cx - r * 0.22, cy - r * 0.22)]
        self.polygon(pts, color, opacity)

    def handprint(self, cx, cy, scale, color, opacity, angle=0.0):
        """A floury handprint: palm plus four fingers and a thumb."""
        ca, sa = math.cos(angle), math.sin(angle)

        def place(dx, dy):
            return (cx + (ca * dx - sa * dy) * scale,
                    cy + (sa * dx + ca * dy) * scale)

        px, py = place(0, 6)
        self.ellipse(px, py, 15 * scale, 17 * scale, color, opacity, angle, feather=3)
        for dx, dy, ln in ((-15, -14, 20), (-5, -19, 26), (5, -19, 24), (15, -13, 18)):
            x1, y1 = place(dx, dy + 8)
            x2, y2 = place(dx * 1.25, dy - ln + 8)
            self.capsule(x1, y1, x2, y2, 5.2 * scale, color, opacity, feather=3)
        x1, y1 = place(-14, 8)
        x2, y2 = place(-27, -2)
        self.capsule(x1, y1, x2, y2, 5.2 * scale, color, opacity, feather=3)


# Palette
CREAM = (255, 243, 222)
FLOUR = (255, 252, 246)
TEAL = (63, 148, 141)
TEAL_DARK = (35, 96, 94)
TEAL_DEEP = (24, 66, 68)
ORANGE = (244, 141, 74)
PINK = (255, 150, 138)
BROWN = (122, 74, 40)


def draw_kitchen(c):
    c.fill_gradient((252, 219, 168), (240, 170, 112))
    # soft arched glow behind the hero
    c.ellipse(512, 470, 400, 430, (255, 240, 205), 0.38, feather=130)
    c.ellipse(512, 470, 330, 365, (255, 246, 220), 0.32, feather=90)
    # faint wall tiles
    for y in range(96, 850, 86):
        c.capsule(0, y, 1024, y, 2, (190, 120, 70), 0.10)
    for row, y in enumerate(range(96, 850, 86)):
        offset = 90 if row % 2 else 0
        for x in range(offset, 1024, 180):
            c.capsule(x, y, x, y + 86, 2, (190, 120, 70), 0.07)
    # side shelves with jars
    for sx in (118, 906):
        c.rrect(sx, 372, 170, 16, 7, (150, 92, 52), 0.9)
        c.rrect(sx - 42, 322, 52, 84, 12, grad_y(280, 364, (255, 226, 180), (232, 180, 120)))
        c.rrect(sx - 42, 282, 56, 16, 7, TEAL_DARK)
        c.rrect(sx + 38, 334, 44, 60, 10, grad_y(304, 364, (214, 240, 232), (150, 200, 190)))
        c.rrect(sx + 38, 306, 48, 14, 6, ORANGE)
        c.circle(sx - 42, 330, 15, (255, 250, 238), 0.55, feather=8)
    # counter
    c.rrect(512, 945, 1100, 210, 10, grad_y(842, 1024, (176, 108, 62), (116, 66, 36)))
    c.capsule(0, 846, 1024, 846, 5, (226, 158, 96), 0.9)
    c.capsule(0, 858, 1024, 858, 3, (90, 50, 26), 0.35)
    for x in (150, 380, 650, 880):
        c.capsule(x, 880, x, 1010, 3, (90, 50, 26), 0.22)
    # mixing bowl, left
    c.ellipse(168, 858, 104, 30, (0, 0, 0), 0.16, feather=16)
    c.ellipse(168, 832, 98, 52, grad_y(790, 885, (84, 168, 158), (38, 105, 100)))
    c.ellipse(168, 800, 98, 30, (255, 238, 210))
    c.ellipse(168, 798, 82, 23, (250, 222, 178))
    c.circle(140, 790, 26, (252, 230, 192))
    c.circle(196, 792, 22, (248, 224, 182))
    c.capsule(196, 792, 262, 736, 9, (170, 110, 62))
    # eggs by the bowl
    c.ellipse(308, 866, 52, 12, (0, 0, 0), 0.16, feather=10)
    for ex, ey in ((288, 842), (326, 850)):
        c.ellipse(ex, ey, 20, 25, grad_y(ey - 25, ey + 25, (255, 248, 232), (232, 208, 172)))
    # rolling pin, right
    c.ellipse(880, 902, 118, 18, (0, 0, 0), 0.14, feather=14)
    c.capsule(792, 884, 962, 858, 24, grad_y(838, 906, (222, 170, 112), (178, 120, 70)))
    c.capsule(762, 890, 796, 884, 11, BROWN)
    c.capsule(958, 859, 992, 852, 11, BROWN)
    # scattered flour on the counter
    for fx, fy, fr in ((330, 905, 46), (700, 918, 54), (520, 940, 70), (120, 930, 40)):
        c.ellipse(fx, fy, fr, fr * 0.32, FLOUR, 0.35, feather=18)


def draw_arms_behind(c):
    # raised arms straining up to the loaf (uneven: the loaf is winning)
    for (sx, sy), (ex, ey), (wx, wy) in (
            ((398, 692), (238, 566), (338, 352)),
            ((642, 676), (794, 548), (700, 330))):
        c.capsule(sx, sy, ex, ey, 24, grad_y(ey, sy, (86, 172, 162), TEAL_DARK))
        c.capsule(ex, ey, wx, wy, 21, grad_y(wy, ey, (96, 182, 170), (52, 128, 122)))
        c.circle(ex, ey, 24, ORANGE)
        c.circle(ex, ey, 13, (255, 178, 110))
        c.circle(sx, sy, 34, TEAL_DARK)
        c.circle(sx, sy, 21, TEAL)


def draw_loaf(c):
    # steam wisps curling off the crust
    for sx, phase in ((330, 0.0), (700, 2.2)):
        pts = [(sx + 14 * math.sin(phase + t * 2.6), 78 - t * 38)
               for t in (i / 14 for i in range(15))]
        c.polyline(pts, 8, (255, 252, 246), 0.20, feather=10)
    # soft shadow the loaf casts on the hat / head below
    c.ellipse(520, 392, 300, 52, (120, 60, 20), 0.20, feather=34)
    crust = radial(480, 150, 430, (247, 186, 96), (176, 102, 42))
    # lopsided mass: big main body, proud bulge right, shy shoulder left
    c.ellipse(305, 248, 128, 102, crust, angle=-0.18)
    c.ellipse(520, 218, 318, 148, crust, angle=-0.13)
    c.ellipse(748, 188, 152, 122, crust, angle=-0.2)
    # toasted underside shading, kept inside the silhouette
    c.ellipse(535, 300, 268, 78, (146, 78, 30), 0.38, angle=-0.13, feather=26)
    c.ellipse(748, 252, 112, 62, (146, 78, 30), 0.30, angle=-0.2, feather=22)
    # glossy top light
    c.ellipse(468, 140, 215, 54, (255, 226, 160), 0.5, angle=-0.13, feather=30)
    c.ellipse(720, 122, 96, 38, (255, 232, 175), 0.45, angle=-0.2, feather=24)
    # crust speckle: little toasted blisters
    for i in range(46):
        a = i * 2.39996  # golden-angle scatter, deterministic
        rr = 0.25 + 0.68 * ((i * 37 % 17) / 17.0)
        sx = 520 + 300 * rr * math.cos(a)
        sy = 212 + 132 * rr * math.sin(a) - 14
        c.ellipse(sx, sy, 7 + (i % 4) * 3, 4 + (i % 3) * 2,
                  (168, 94, 38), 0.20, angle=a, feather=6)
    # baker's scoring slashes: tapered leaves opening pale
    for (x1, y1), (x2, y2) in (((356, 192), (448, 152)),
                               ((496, 172), (596, 132)),
                               ((640, 154), (732, 120))):
        mx, my = (x1 + x2) / 2, (y1 + y2) / 2
        ang = math.atan2(y2 - y1, x2 - x1)
        c.ellipse(mx, my + 7, 58, 12, (150, 82, 32), 0.6, angle=ang)
        c.ellipse(mx, my, 58, 11, (248, 218, 168), 0.95, angle=ang)
        c.capsule(x1 + 18, y1 + 2, x2 - 18, y2 + 2, 3, (196, 128, 66), 0.65)
    # flour dusting settled on top
    for fx, fy, fr in ((420, 128, 60), (610, 108, 48), (300, 190, 40), (800, 150, 44)):
        c.ellipse(fx, fy, fr, fr * 0.4, FLOUR, 0.30, angle=-0.15, feather=20)
    # sparkles: the trophy moment
    c.sparkle(168, 168, 34, (255, 214, 110), 0.95)
    c.sparkle(884, 128, 28, (255, 214, 110), 0.9)
    c.sparkle(838, 300, 20, (255, 226, 150), 0.85)
    c.sparkle(196, 330, 18, (255, 226, 150), 0.8)


def draw_hands(c):
    # little hands gripping the underside of the giant loaf
    for hx, hy, flip in ((338, 348, 1), (700, 326, -1)):
        c.circle(hx, hy, 42, grad_y(hy - 42, hy + 42, (255, 240, 216), (222, 196, 158)))
        for i, dx in enumerate((-26, -9, 9, 26)):
            c.capsule(hx + dx, hy - 8, hx + dx * 1.15, hy - 44 + abs(dx) * 0.35,
                      11, (255, 238, 210))
        c.capsule(hx + 36 * flip, hy + 12, hx + 52 * flip, hy - 16, 11, (250, 232, 200))
        c.ellipse(hx - 12, hy + 18, 20, 12, (200, 168, 128), 0.35, feather=10)
        # flour on the fingers
        c.ellipse(hx, hy - 30, 30, 14, FLOUR, 0.5, feather=12)


def draw_body(c):
    # ground shadow + flour puffs at the feet
    c.ellipse(520, 936, 235, 34, (60, 30, 12), 0.30, feather=26)
    # legs: one planted, one kicked up by the loaf's tilt
    c.capsule(468, 838, 442, 902, 27, TEAL_DARK)
    c.capsule(588, 838, 638, 878, 27, TEAL_DARK)
    c.rrect(436, 920, 138, 50, 24, grad_y(895, 945, (52, 110, 108), TEAL_DEEP))
    c.rrect(660, 888, 132, 48, 23, grad_y(864, 912, (52, 110, 108), TEAL_DEEP), angle=-0.38)
    c.capsule(382, 906, 492, 906, 6, ORANGE, 0.9)
    c.capsule(606, 902, 714, 862, 7, ORANGE, 0.95)
    # torso
    c.rrect(520, 758, 306, 278, 96, grad_y(620, 900, (104, 190, 178), (42, 118, 112)), angle=0.035)
    c.ellipse(430, 700, 52, 110, (190, 240, 228), 0.35, angle=0.2, feather=26)
    # chest light above the apron bib
    c.circle(524, 648, 21, (255, 176, 92))
    c.circle(524, 648, 12, (255, 224, 150))
    c.circle(518, 642, 5, (255, 252, 240))
    # oversized apron: bib, straps, flared skirt, pocket
    c.capsule(452, 640, 492, 700, 13, (255, 250, 238))
    c.capsule(600, 634, 562, 700, 13, (255, 250, 238))
    apron = grad_y(668, 898, (255, 251, 240), (238, 224, 198))
    c.polygon([(448, 676), (606, 668), (664, 892), (398, 898)], apron)
    c.rrect(531, 888, 272, 30, 14, (246, 234, 210))
    c.capsule(446, 690, 610, 682, 4, (214, 190, 156), 0.8)
    # waist tie knotted at the side, tails tucked behind the skirt
    c.ellipse(400, 748, 26, 14, (244, 232, 208), angle=0.7)
    c.ellipse(404, 776, 22, 12, (238, 224, 196), angle=-0.6)
    c.circle(412, 760, 11, (232, 214, 184))
    # pocket with a wooden spoon poking out
    c.capsule(566, 806, 596, 748, 9, (176, 116, 64))
    c.ellipse(600, 738, 17, 23, (196, 138, 80), angle=0.45)
    c.rrect(530, 826, 138, 88, 16, grad_y(784, 870, (250, 242, 224), (234, 218, 188)))
    for i in range(6):
        x = 472 + i * 23
        c.capsule(x, 792, x + 11, 792, 3, (196, 160, 118), 0.9)
    # flour: handprint + smears all over the apron
    c.handprint(478, 748, 1.15, (233, 213, 182), 0.9, angle=0.35)
    c.ellipse(600, 856, 42, 18, FLOUR, 0.45, angle=-0.2, feather=16)
    c.ellipse(452, 848, 34, 15, FLOUR, 0.4, angle=0.25, feather=14)
    # flour puffs kicked up around the feet
    for fx, fy, fr in ((352, 922, 34), (612, 930, 40), (716, 908, 28)):
        c.circle(fx, fy, fr, FLOUR, 0.4, feather=22)
        c.circle(fx + fr * 0.7, fy - fr * 0.4, fr * 0.6, FLOUR, 0.35, feather=18)


def draw_head(c):
    # neck + ear knobs
    c.rrect(518, 648, 74, 44, 14, TEAL_DARK)
    for ex, ey in ((342, 548), (688, 532)):
        c.circle(ex, ey, 40, grad_y(ey - 40, ey + 40, (255, 172, 102), (226, 116, 58)))
        c.circle(ex, ey, 22, (255, 196, 132))
        c.circle(ex, ey, 10, TEAL_DEEP)
    # head shell, leaning with the effort
    c.rrect(515, 542, 336, 264, 98, grad_y(412, 674, (255, 242, 220), (222, 196, 160)), angle=-0.045)
    c.ellipse(408, 486, 40, 86, (255, 252, 242), 0.5, angle=0.25, feather=24)
    # face screen
    c.rrect(515, 552, 274, 198, 72, grad_y(454, 650, (48, 78, 88), (26, 44, 54)), angle=-0.045)
    c.ellipse(440, 492, 74, 26, (190, 230, 235), 0.20, angle=-0.35, feather=20)
    # eyes gazing up at the loaf, pupils high, one half-hidden by the hat
    for ex, ey in ((458, 540), (578, 530)):
        c.ellipse(ex, ey, 36, 48, (255, 253, 248))
        c.circle(ex + 2, ey - 20, 22, (30, 34, 44))
        c.circle(ex + 10, ey - 29, 8, (255, 255, 255))
        c.circle(ex - 7, ey - 10, 4, (255, 255, 255), 0.85)
        # happy upper lid line
        lid = [(ex + 34 * math.cos(a), ey - 6 + 44 * math.sin(a))
               for a in [math.radians(d) for d in range(205, 338, 9)]]
        c.polyline(lid, 6, (30, 44, 54), 0.9)
    # raised brows: pure pride
    c.polyline([(424, 478), (456, 464), (490, 476)], 8, (255, 240, 214), 0.95)
    c.polyline([(546, 466), (578, 454), (610, 464)], 8, (255, 240, 214), 0.95)
    # rosy cheeks
    c.ellipse(408, 602, 30, 18, PINK, 0.75, feather=12)
    c.ellipse(626, 592, 30, 18, PINK, 0.75, feather=12)
    # wide proud grin of triumph
    grin = [(518 + 37 * math.cos(a), 598 + 29 * math.sin(a))
            for a in [math.radians(d) for d in range(18, 164, 8)]]
    c.polyline(grin, 15, (255, 244, 226))
    c.ellipse(518, 614, 28, 17, (146, 52, 52))
    c.ellipse(518, 623, 18, 8, (255, 138, 122))
    c.ellipse(518, 603, 29, 9, (255, 253, 248))
    # flour handprint slapped on the cheek + dust on the shell
    c.handprint(632, 556, 0.95, FLOUR, 0.9, angle=0.5)
    c.ellipse(386, 632, 36, 16, FLOUR, 0.5, angle=0.3, feather=14)
    c.ellipse(640, 452, 30, 14, FLOUR, 0.45, angle=-0.3, feather=12)


def draw_hat(c):
    # too-big chef hat, slipping down over the left eye
    shadow = (214, 196, 172)
    puffs = ((338, 468, 84), (388, 398, 94), (492, 360, 114),
             (596, 384, 98), (668, 432, 74))
    for px, py, pr in puffs:
        c.circle(px + 8, py + 14, pr, shadow, 0.55, feather=10)
    for px, py, pr in puffs:
        c.circle(px, py, pr, radial(px - pr * 0.35, py - pr * 0.4, pr * 1.7,
                                    (255, 253, 247), (238, 226, 205)))
    # soft fold shading between puffs
    for fx, fy in ((438, 408), (548, 398), (636, 442), (366, 478)):
        c.ellipse(fx, fy, 24, 44, (206, 186, 158), 0.5, angle=0.3, feather=16)
    # shadow where the puffs meet the band, so the two read as separate
    c.ellipse(502, 446, 178, 30, (206, 186, 158), 0.45, angle=-0.2, feather=18)
    # the band, tilted hard: left side droops down over the eye
    c.rrect(502, 472, 368, 74, 32, grad_y(428, 516, (255, 252, 244), (230, 212, 186)), angle=-0.225)
    c.rrect(502, 500, 368, 24, 11, (212, 192, 162), 0.55, angle=-0.225)
    for i in range(5):
        x = 372 + i * 66
        y = 472 - (x - 502) * 0.229
        c.capsule(x, y - 24, x + 6, y + 24, 4, (212, 192, 162), 0.65)
    # flour dusted across the hat
    c.ellipse(470, 340, 70, 26, FLOUR, 0.5, angle=-0.1, feather=20)
    c.ellipse(612, 392, 44, 18, FLOUR, 0.45, angle=0.2, feather=16)
    c.handprint(592, 446, 0.75, (236, 220, 194), 0.55, angle=-0.4)


def render():
    c = Canvas()
    draw_kitchen(c)
    draw_arms_behind(c)
    draw_body(c)
    draw_head(c)
    draw_hat(c)
    draw_loaf(c)
    draw_hands(c)
    # warm vignette to settle the corners
    for cx, cy in ((0, 0), (1024, 0), (0, 1024), (1024, 1024)):
        c.ellipse(cx, cy, 430, 430, (120, 58, 24), 0.16, feather=320)
    return c


def write_png(canvas, path):
    raw = bytearray()
    stride = canvas.w * 3
    for y in range(canvas.h):
        raw.append(0)  # filter: none
        raw.extend(canvas.px[y * stride:(y + 1) * stride])

    def chunk(tag, data):
        return (struct.pack(">I", len(data)) + tag + data
                + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))

    png = (b"\x89PNG\r\n\x1a\n"
           + chunk(b"IHDR", struct.pack(">IIBBBBB", canvas.w, canvas.h, 8, 2, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(bytes(raw), 9))
           + chunk(b"IEND", b""))
    with open(path, "wb") as f:
        f.write(png)
    return len(png)


def main():
    os.makedirs("/output", exist_ok=True)
    write_png(render(), "/output/entry.png")


if __name__ == "__main__":
    main()
