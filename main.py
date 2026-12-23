#!/usr/bin/env python3
"""Corgi Astronaut Slurping Ramen in Zero Gravity.

Pure standard-library drawing: a tiny scanline rasteriser (spans, ellipses,
polygons, thick paths) plus a hand-rolled PNG encoder (zlib + struct).
No PIL, no assets, fully deterministic.
"""

# Draft notes (design thinking, kept with the entry):
# 1. The brief has five nouns that must read at a glance: corgi, spacesuit,
#    zero gravity, window over Earth, ramen with chopsticks. The layout is
#    built backwards from that checklist, not from decoration.
# 2. A big round porthole fills the right two thirds; Earth curves through
#    its lower half so "window overlooking Earth" needs no caption.
# 3. The corgi floats in front of the window's left edge, slightly high,
#    legs splayed and one paw out for balance: weightlessness by pose.
# 4. The helmet is a ring with the visor flipped up (glass only as a top
#    highlight), otherwise the noodle could never reach the mouth.
# 5. Comedy comes from the food escaping: noodle strands loop upward in
#    ribbons, broth droplets hang as spheres, a halved egg and a narutomaki
#    drift away, and one long strand is mid-slurp into an open mouth.
# 6. One paw steadies the cup from below, the other works the chopsticks;
#    the cup gets a white label with RAMEN lettered in a 5x7 bitmap font.
# 7. Palette: deep cabin blue against warm corgi orange and ramen red, so
#    the dog is the warmest thing in frame and wins the first glance.
# 8. Flat shapes with darker outline passes (drawn fat, then thin on top)
#    keep edges crisp at 1024px without any anti-aliasing library.
# 9. Everything is spans into a bytearray: ellipse rows and polygon
#    scanlines assign whole runs at once, so a megapixel canvas renders
#    in well under a second and the PNG stays far below the 1 MiB gate.
# 10. Stars use a fixed seed; two runs produce byte-identical output.

import math
import os
import random
import struct
import zlib

W = H = 1024

# ---------------------------------------------------------------- palette
INK = (38, 32, 48)          # outlines / eyes
WALL_TOP = (24, 34, 66)     # cabin wall gradient
WALL_BOT = (13, 20, 44)
SPACE = (7, 10, 30)         # inside the window
METAL = (148, 163, 186)     # porthole ring
METAL_D = (92, 106, 132)
METAL_L = (205, 216, 232)
EARTH = (42, 116, 214)
EARTH_D = (28, 84, 176)
LAND = (74, 184, 110)
LAND_D = (52, 150, 88)
CLOUD = (240, 248, 255)
SUIT = (244, 246, 250)
SUIT_SH = (203, 211, 226)
ORANGE = (232, 145, 58)     # corgi coat + suit trim
ORANGE_D = (196, 108, 36)
CREAM = (255, 243, 224)
PINK = (248, 168, 176)
BLUSH = (250, 150, 140)
RED = (214, 48, 49)         # ramen cup
RED_D = (164, 32, 38)
NOODLE = (250, 214, 120)
NOODLE_D = (224, 172, 74)
BROTH = (246, 176, 84)
WOOD = (146, 96, 52)        # chopsticks
TEAL = (38, 178, 178)
YELLOW = (250, 196, 52)
GREEN_L = (96, 214, 120)


class Canvas:
    """RGB bytearray with span-based shape fills."""

    def __init__(self, w, h):
        self.w, self.h = w, h
        self.px = bytearray(w * h * 3)

    def span(self, y, x0, x1, color):
        if y < 0 or y >= self.h:
            return
        x0 = max(0, int(x0))
        x1 = min(self.w, int(x1))
        if x1 <= x0:
            return
        i = (y * self.w + x0) * 3
        self.px[i:i + (x1 - x0) * 3] = bytes(color) * (x1 - x0)

    def blend_span(self, y, x0, x1, color, alpha):
        if y < 0 or y >= self.h:
            return
        x0 = max(0, int(x0))
        x1 = min(self.w, int(x1))
        keep = 1.0 - alpha
        for x in range(x0, x1):
            i = (y * self.w + x) * 3
            self.px[i] = int(self.px[i] * keep + color[0] * alpha)
            self.px[i + 1] = int(self.px[i + 1] * keep + color[1] * alpha)
            self.px[i + 2] = int(self.px[i + 2] * keep + color[2] * alpha)

    def rect(self, x0, y0, x1, y1, color):
        for y in range(int(y0), int(y1)):
            self.span(y, x0, x1, color)

    def ellipse(self, cx, cy, rx, ry, color, clip=None, alpha=None):
        """Filled ellipse; clip=(cx, cy, r) intersects a circular window."""
        for y in range(int(cy - ry), int(cy + ry) + 1):
            t = (y - cy) / ry
            if abs(t) > 1:
                continue
            dx = rx * math.sqrt(1 - t * t)
            x0, x1 = cx - dx, cx + dx
            if clip is not None:
                ccx, ccy, cr = clip
                ct = (y - ccy) / cr
                if abs(ct) > 1:
                    continue
                cdx = cr * math.sqrt(1 - ct * ct)
                x0 = max(x0, ccx - cdx)
                x1 = min(x1, ccx + cdx)
            if alpha is None:
                self.span(y, x0, x1, color)
            else:
                self.blend_span(y, x0, x1, color, alpha)

    def circle(self, cx, cy, r, color, clip=None, alpha=None):
        self.ellipse(cx, cy, r, r, color, clip=clip, alpha=alpha)

    def ring(self, cx, cy, r_out, r_in, color):
        """Annulus: outer span minus inner span, row by row."""
        for y in range(int(cy - r_out), int(cy + r_out) + 1):
            t = (y - cy) / r_out
            if abs(t) > 1:
                continue
            dxo = r_out * math.sqrt(1 - t * t)
            ti = (y - cy) / r_in
            dxi = r_in * math.sqrt(1 - ti * ti) if abs(ti) < 1 else 0
            self.span(y, cx - dxo, cx - dxi, color)
            self.span(y, cx + dxi, cx + dxo, color)

    def poly(self, points, color):
        ys = [p[1] for p in points]
        n = len(points)
        for y in range(int(min(ys)), int(max(ys)) + 1):
            hits = []
            for i in range(n):
                x0, y0 = points[i]
                x1, y1 = points[(i + 1) % n]
                if (y0 <= y < y1) or (y1 <= y < y0):
                    hits.append(x0 + (y - y0) * (x1 - x0) / (y1 - y0))
            hits.sort()
            for i in range(0, len(hits) - 1, 2):
                self.span(y, hits[i], hits[i + 1], color)

    def line(self, x0, y0, x1, y1, width, color):
        dx, dy = x1 - x0, y1 - y0
        length = max(1.0, math.hypot(dx, dy))
        nx, ny = -dy / length * width / 2, dx / length * width / 2
        self.poly([(x0 + nx, y0 + ny), (x1 + nx, y1 + ny),
                   (x1 - nx, y1 - ny), (x0 - nx, y0 - ny)], color)
        self.circle(x0, y0, width / 2, color)
        self.circle(x1, y1, width / 2, color)

    def path(self, points, width, color):
        """Thick polyline through points (noodle strands, hoses, arcs)."""
        for (x0, y0), (x1, y1) in zip(points, points[1:]):
            steps = max(1, int(math.hypot(x1 - x0, y1 - y0) / 3))
            for s in range(steps + 1):
                t = s / steps
                self.circle(x0 + (x1 - x0) * t, y0 + (y1 - y0) * t,
                            width / 2, color)

    def arc(self, cx, cy, r, a0, a1, width, color):
        pts = []
        steps = max(8, int(abs(a1 - a0) * r / 4))
        for i in range(steps + 1):
            a = a0 + (a1 - a0) * i / steps
            pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
        self.path(pts, width, color)

    def rounded_rect(self, x0, y0, x1, y1, r, color):
        self.rect(x0 + r, y0, x1 - r, y1, color)
        self.rect(x0, y0 + r, x1, y1 - r, color)
        for cx, cy in ((x0 + r, y0 + r), (x1 - r, y0 + r),
                       (x0 + r, y1 - r), (x1 - r, y1 - r)):
            self.circle(cx, cy, r, color)


# 5x7 bitmap font, just the letters the cup label needs.
FONT = {
    "R": ("####.", "#...#", "#...#", "####.", "#.#..", "#..#.", "#...#"),
    "A": (".###.", "#...#", "#...#", "#####", "#...#", "#...#", "#...#"),
    "M": ("#...#", "##.##", "#.#.#", "#.#.#", "#...#", "#...#", "#...#"),
    "E": ("#####", "#....", "#....", "####.", "#....", "#....", "#####"),
    "N": ("#...#", "##..#", "#.#.#", "#..##", "#...#", "#...#", "#...#"),
    "!": ("..#..", "..#..", "..#..", "..#..", "..#..", ".....", "..#.."),
}


def draw_text(cv, x, y, text, scale, color):
    for ch in text:
        glyph = FONT[ch]
        for row, line in enumerate(glyph):
            for col, bit in enumerate(line):
                if bit == "#":
                    cv.rect(x + col * scale, y + row * scale,
                            x + (col + 1) * scale, y + (row + 1) * scale,
                            color)
        x += 6 * scale


def wavy(x0, y0, x1, y1, waves, amp, phase=0.0):
    """Points along a sine-wobbled strand from (x0,y0) to (x1,y1)."""
    pts = []
    dx, dy = x1 - x0, y1 - y0
    length = max(1.0, math.hypot(dx, dy))
    nx, ny = -dy / length, dx / length
    for i in range(41):
        t = i / 40
        off = amp * math.sin(phase + t * waves * 2 * math.pi) * math.sin(t * math.pi)
        pts.append((x0 + dx * t + nx * off, y0 + dy * t + ny * off))
    return pts


def droplet(cv, cx, cy, r):
    cv.circle(cx, cy, r, (150, 205, 245), alpha=0.55)
    cv.circle(cx - r * 0.35, cy - r * 0.35, max(2, r * 0.28), CLOUD)


def sparkle(cv, cx, cy, r, color):
    cv.poly([(cx, cy - r), (cx + r * 0.22, cy - r * 0.22), (cx + r, cy),
             (cx + r * 0.22, cy + r * 0.22), (cx, cy + r),
             (cx - r * 0.22, cy + r * 0.22), (cx - r, cy),
             (cx - r * 0.22, cy - r * 0.22)], color)


def draw_scene(cv):
    rng = random.Random(20261223)

    # ---- cabin wall: vertical gradient + panel seams + rivets
    for y in range(H):
        t = y / H
        c = tuple(int(WALL_TOP[i] + (WALL_BOT[i] - WALL_TOP[i]) * t)
                  for i in range(3))
        cv.span(y, 0, W, c)
    for x in (96, 928):
        cv.rect(x, 0, x + 3, H, (18, 26, 54))
    for y in (120, 904):
        cv.rect(0, y, W, y + 3, (18, 26, 54))
    # (cabin wall stays plain: a light halo read as a target, so it went)

    # ---- porthole window with Earth
    wx, wy, wr = 672, 396, 292          # inner glass
    cv.circle(wx, wy, wr + 46, METAL_D)             # outer rim shadow
    cv.circle(wx, wy, wr + 34, METAL)
    cv.circle(wx, wy, wr + 10, METAL_L)
    cv.circle(wx, wy, wr, SPACE)
    clip = (wx, wy, wr)
    for _ in range(150):                              # stars in the glass
        a = rng.uniform(0, 2 * math.pi)
        rr = wr * math.sqrt(rng.uniform(0, 1))
        sx, sy = wx + rr * math.cos(a), wy + rr * math.sin(a)
        s = rng.choice((2, 2, 3, 3, 4))
        cv.rect(sx, sy, sx + s, sy + s, rng.choice((CLOUD, (190, 210, 250),
                                                    (255, 236, 190))))
    sparkle(cv, 872, 196, 20, (255, 240, 200))
    sparkle(cv, 478, 250, 13, CLOUD)
    # Earth: big disc low in the window, clipped by the glass
    cv.circle(788, 668, 316, (120, 190, 255), clip=clip, alpha=0.35)  # glow
    cv.circle(788, 668, 298, EARTH, clip=clip)
    cv.circle(700, 600, 298, EARTH_D, clip=clip, alpha=0.25)
    for cx, cy, rx, ry, c in ((640, 560, 96, 52, LAND), (760, 500, 70, 40, LAND),
                               (880, 590, 110, 60, LAND_D), (700, 660, 130, 54, LAND),
                               (920, 500, 56, 34, LAND), (820, 700, 90, 40, LAND_D)):
        cv.ellipse(cx, cy, rx, ry, c, clip=clip)
    for cx, cy, rx, ry in ((660, 520, 96, 15), (830, 560, 112, 17),
                           (720, 622, 128, 16), (900, 650, 86, 13),
                           (620, 612, 66, 11), (780, 470, 70, 12)):
        cv.ellipse(cx, cy, rx, ry, CLOUD, clip=clip, alpha=0.72)
    # crescent shading on the night side
    cv.circle(520, 660, 290, SPACE, clip=clip, alpha=0.16)
    # glass reflection streaks (thin, blue-white, following the rim curve)
    cv.arc(wx, wy, wr - 42, math.pi * 1.12, math.pi * 1.52, 10,
           (168, 196, 232))
    cv.arc(wx, wy, wr - 70, math.pi * 1.18, math.pi * 1.42, 6,
           (140, 172, 216))
    # rivets around the rim
    for i in range(16):
        a = i * math.pi / 8
        rx_, ry_ = wx + (wr + 22) * math.cos(a), wy + (wr + 22) * math.sin(a)
        cv.circle(rx_, ry_, 9, METAL_D)
        cv.circle(rx_ - 3, ry_ - 3, 3, METAL_L)

    # ---- drifting extras behind the corgi
    droplet(cv, 128, 300, 17)
    droplet(cv, 168, 420, 11)
    droplet(cv, 920, 820, 15)
    droplet(cv, 860, 900, 10)
    sparkle(cv, 120, 620, 15, (255, 226, 160))
    sparkle(cv, 940, 380, 13, (255, 226, 160))

    # ============================ THE CORGI ============================
    # backpack + hose (behind everything of the dog)
    cv.rounded_rect(150, 560, 268, 800, 34, METAL)
    cv.rounded_rect(150, 560, 268, 800, 34, METAL)   # (kept simple, flat)
    cv.rect(150, 640, 268, 656, METAL_D)
    cv.circle(209, 606, 20, TEAL)
    cv.circle(209, 606, 12, (190, 245, 245))
    cv.path(wavy(240, 580, 250, 470, 1.2, 26), 17, METAL_D)
    cv.path(wavy(240, 580, 250, 470, 1.2, 26), 11, SUIT_SH)

    # legs: splayed, kicking in zero gravity (outline pass, then suit)
    for x0, y0, x1, y1 in ((320, 790, 238, 892), (452, 790, 548, 876)):
        cv.line(x0, y0, x1, y1, 76, INK)
        cv.line(x0, y0, x1, y1, 64, SUIT)
        cv.line(x0 + (x1 - x0) * 0.55, y0 + (y1 - y0) * 0.55,
                x0 + (x1 - x0) * 0.72, y0 + (y1 - y0) * 0.72, 66, ORANGE)
    # boots
    cv.ellipse(224, 906, 52, 34, INK)
    cv.ellipse(224, 902, 48, 31, RED)
    cv.ellipse(566, 890, 52, 34, INK)
    cv.ellipse(566, 886, 48, 31, RED)
    cv.rect(180, 922, 268, 934, INK)
    cv.rect(522, 906, 610, 918, INK)

    # tail: little corgi nub poking out left of the suit
    cv.circle(238, 742, 34, INK)
    cv.circle(240, 740, 29, ORANGE)
    cv.circle(228, 730, 15, CREAM)

    # body: round suit belly
    cv.ellipse(388, 706, 162, 148, INK)
    cv.ellipse(388, 702, 155, 141, SUIT)
    cv.ellipse(388, 742, 118, 96, SUIT_SH, alpha=0.55)   # belly shade
    cv.ellipse(330, 640, 66, 44, CLOUD, alpha=0.7)       # top light
    # belt + chest control panel
    cv.path(wavy(268, 788, 508, 788, 0.5, 6), 20, ORANGE_D)
    cv.rounded_rect(330, 648, 446, 742, 16, INK)
    cv.rounded_rect(336, 654, 440, 736, 13, (52, 64, 92))
    cv.rect(350, 666, 426, 692, (24, 40, 56))
    cv.path([(356, 686), (376, 672), (394, 682), (412, 670), (422, 678)],
            4, GREEN_L)
    for bx, bc in ((362, RED), (392, YELLOW), (422, TEAL)):
        cv.circle(bx, 716, 11, bc)
        cv.circle(bx - 3, 712, 3, CLOUD)
    # mission patch
    cv.circle(292, 648, 27, ORANGE)
    cv.circle(292, 648, 21, (30, 52, 110))
    sparkle(cv, 292, 644, 12, YELLOW)
    cv.ellipse(292, 662, 14, 6, EARTH)

    # left arm out for balance, paw up
    cv.line(268, 660, 176, 566, 70, INK)
    cv.line(268, 660, 176, 566, 58, SUIT)
    cv.line(214, 612, 196, 590, 60, ORANGE)
    cv.circle(162, 548, 40, INK)
    cv.circle(162, 548, 35, ORANGE)
    for tx in (140, 162, 184):
        cv.line(tx, 522, tx, 540, 5, ORANGE_D)

    # right arm reaching to the chopsticks (drawn before cup/noodles)
    cv.line(500, 668, 596, 596, 70, INK)
    cv.line(500, 668, 596, 596, 58, SUIT)
    cv.line(560, 622, 578, 608, 60, ORANGE)

    # ---- helmet ring (behind head; visor up) + collar
    hx, hy, hr = 368, 428, 212
    cv.circle(hx, hy, hr + 12, INK)
    cv.circle(hx, hy, hr, METAL)
    cv.circle(hx, hy, hr - 20, (30, 44, 84))
    cv.circle(hx, hy, hr - 20, (120, 170, 235), alpha=0.18)
    for i in range(12):
        a = i * math.pi / 6 + 0.26
        cv.circle(hx + (hr - 10) * math.cos(a), hy + (hr - 10) * math.sin(a),
                  6, METAL_D)
    # ear-lamp bumps on the helmet
    cv.circle(hx - hr + 6, hy - 60, 20, ORANGE)
    cv.circle(hx + hr - 6, hy - 60, 20, ORANGE)
    cv.circle(hx - hr + 2, hy - 66, 7, YELLOW)
    cv.circle(hx + hr - 10, hy - 66, 7, YELLOW)

    # ---- head
    # ears first (tips inside the helmet)
    for sgn in (-1, 1):
        base_in = (hx + sgn * 34, hy - 96)
        base_out = (hx + sgn * 128, hy - 52)
        tip = (hx + sgn * 108, hy - 196)
        cv.poly([base_in, tip, base_out], INK)
        tip2 = (hx + sgn * 104, hy - 186)
        cv.poly([(hx + sgn * 40, hy - 94), tip2, (hx + sgn * 118, hy - 58)],
                ORANGE)
        cv.poly([(hx + sgn * 62, hy - 96), (hx + sgn * 100, hy - 162),
                 (hx + sgn * 108, hy - 74)], PINK)
    cv.ellipse(hx, hy + 18, 148, 134, INK)
    cv.ellipse(hx, hy + 14, 142, 128, ORANGE)
    # white blaze + muzzle + cheeks
    cv.ellipse(hx, hy - 52, 44, 72, CREAM)
    cv.ellipse(hx - 92, hy + 66, 56, 52, CREAM)
    cv.ellipse(hx + 92, hy + 66, 56, 52, CREAM)
    cv.ellipse(hx, hy + 76, 98, 72, CREAM)
    # blush
    cv.ellipse(hx - 104, hy + 44, 26, 15, BLUSH, alpha=0.75)
    cv.ellipse(hx + 104, hy + 44, 26, 15, BLUSH, alpha=0.75)
    # happy raised brows
    cv.arc(hx - 58, hy - 18, 30, math.pi * 1.15, math.pi * 1.85, 8, ORANGE_D)
    cv.arc(hx + 58, hy - 18, 30, math.pi * 1.15, math.pi * 1.85, 8, ORANGE_D)
    # eyes: big, sparkly, looking at the noodles (to the right)
    for ex in (hx - 58, hx + 58):
        cv.ellipse(ex, hy + 16, 19, 25, INK)
        cv.circle(ex + 6, hy + 6, 7, CLOUD)
        cv.circle(ex - 5, hy + 24, 3.5, CLOUD)
    # nose
    cv.ellipse(hx, hy + 58, 27, 19, INK)
    cv.ellipse(hx - 8, hy + 51, 9, 5, (120, 110, 130))
    # open slurping mouth, offset toward the cup
    mx, my = hx + 34, hy + 104
    cv.ellipse(mx, my, 40, 32, INK)
    cv.ellipse(mx, my + 2, 35, 27, (122, 36, 44))
    cv.ellipse(mx - 4, my + 16, 22, 12, (244, 120, 140))   # tongue
    cv.ellipse(mx - 16, my - 16, 12, 7, CLOUD)             # top teeth
    # chin tuft
    cv.poly([(hx - 16, hy + 140), (hx + 16, hy + 140), (hx, hy + 164)], CREAM)

    # glass highlight over the top of the helmet only (visor up)
    cv.arc(hx, hy, hr - 34, math.pi * 1.08, math.pi * 1.62, 17, CLOUD)
    cv.arc(hx, hy, hr - 58, math.pi * 1.14, math.pi * 1.44, 8, CLOUD)

    # collar ring where helmet meets suit
    cv.ellipse(hx + 8, hy + 198, 82, 24, INK)
    cv.ellipse(hx + 8, hy + 195, 78, 21, METAL)
    cv.ellipse(hx + 8, hy + 193, 78, 18, METAL_L)

    # ============================ RAMEN ============================
    # cup, held low-right, tilted by nothing at all (zero gravity!)
    cx0, cy0 = 690, 726
    cv.poly([(cx0 - 104, cy0 - 78), (cx0 + 104, cy0 - 78),
             (cx0 + 76, cy0 + 96), (cx0 - 76, cy0 + 96)], INK)
    cv.poly([(cx0 - 97, cy0 - 72), (cx0 + 97, cy0 - 72),
             (cx0 + 70, cy0 + 90), (cx0 - 70, cy0 + 90)], RED)
    # label band + lettering
    cv.poly([(cx0 - 90, cy0 - 6), (cx0 + 90, cy0 - 6),
             (cx0 + 82, cy0 + 58), (cx0 - 82, cy0 + 58)], CREAM)
    draw_text(cv, cx0 - 72, cy0 + 4, "RAMEN", 5, RED_D)
    draw_text(cv, cx0 + 62, cy0 + 4, "!", 5, RED_D)
    cv.circle(cx0, cy0 - 38, 17, CREAM)
    cv.arc(cx0, cy0 - 38, 10, 0, math.pi * 1.6, 5, RED)    # swirl logo
    # rim + broth + noodle heap
    cv.ellipse(cx0, cy0 - 78, 106, 30, INK)
    cv.ellipse(cx0, cy0 - 80, 100, 27, CREAM)
    cv.ellipse(cx0, cy0 - 80, 90, 22, BROTH)
    for i, (ox, oy, rx) in enumerate(((-46, -88, 40), (6, -96, 46),
                                      (50, -86, 36), (-8, -82, 52))):
        cv.ellipse(cx0 + ox, cy0 + oy, rx, 15, NOODLE)
        cv.path(wavy(cx0 + ox - rx + 8, cy0 + oy, cx0 + ox + rx - 8,
                     cy0 + oy, 3, 5, i * 1.7), 5, NOODLE_D)
    # spring-onion bits on the heap
    for ox, oy in ((-58, -92), (-16, -100), (30, -94), (62, -84), (2, -86)):
        cv.circle(cx0 + ox, cy0 + oy, 6, GREEN_L)
        cv.circle(cx0 + ox, cy0 + oy, 3, (52, 150, 88))

    # paw steadying the cup from below-left
    cv.line(508, 762, 606, 800, 62, INK)
    cv.line(508, 762, 606, 800, 51, SUIT)
    cv.circle(622, 806, 34, INK)
    cv.circle(622, 806, 29, ORANGE)
    for tx in (604, 624, 644):
        cv.line(tx, 782, tx, 798, 5, ORANGE_D)

    # raised paw (chopsticks are drawn later, over the noodle bundle)
    px, py = 612, 584                       # paw centre
    cv.circle(px, py, 40, INK)
    cv.circle(px, py, 35, ORANGE)
    for tx in (px - 20, px, px + 20):
        cv.line(tx, py - 30, tx, py - 12, 5, ORANGE_D)
    cv.ellipse(px + 18, py + 8, 16, 12, CREAM)   # paw pad hint

    # lifted noodle bundle hanging (floating!) from the chopstick tips
    for i, ox in enumerate((-26, -12, 2, 16, 30)):
        top = (cx0 + 12 + ox, cy0 - 116)
        bot = (cx0 + 4 + ox * 1.5, cy0 - 196 - (i % 3) * 22)
        strand = wavy(bot[0], bot[1], top[0], top[1], 2.2, 13, i * 1.3)
        cv.path(strand, 9, NOODLE_D)
        cv.path(strand, 5.5, NOODLE)
    cv.ellipse(cx0 + 14, cy0 - 122, 44, 17, NOODLE)
    cv.path(wavy(cx0 - 24, cy0 - 122, cx0 + 52, cy0 - 122, 3, 5), 5, NOODLE_D)

    # chopsticks over the bundle: long, outlined, tips gripping the noodles,
    # butt ends poking up-left past the paw; paw redrawn over the grip.
    for (x0, y0, x1, y1, c) in ((516, 496, 694, 616, WOOD),
                                (548, 472, 728, 608, (186, 130, 72))):
        cv.line(x0, y0, x1, y1, 16, INK)
        cv.line(x0, y0, x1, y1, 9, c)
    cv.circle(px, py, 40, INK)
    cv.circle(px, py, 35, ORANGE)
    for tx in (px - 20, px, px + 20):
        cv.line(tx, py - 30, tx, py - 12, 5, ORANGE_D)
    cv.ellipse(px + 18, py + 8, 16, 12, CREAM)

    # THE slurp: one long strand from the bundle to the mouth, looping up
    slurp = wavy(mx + 26, my - 6, cx0 - 34, cy0 - 210, 2.6, 34, 0.6)
    cv.path(slurp, 10, NOODLE_D)
    cv.path(slurp, 6, NOODLE)
    slurp2 = wavy(mx + 30, my + 8, cx0 - 60, cy0 - 168, 2.2, 26, 2.4)
    cv.path(slurp2, 8, NOODLE_D)
    cv.path(slurp2, 4.5, NOODLE)
    # stray escaping strand curling toward the window
    stray = wavy(cx0 + 70, cy0 - 96, 880, 430, 3.0, 30, 1.1)
    cv.path(stray, 8, NOODLE_D)
    cv.path(stray, 4.5, NOODLE)
    cv.arc(892, 424, 17, 0, math.pi * 1.7, 6, NOODLE)

    # ---- floating food + broth spheres (the zero-g gag)
    # halved egg drifting top-left
    cv.ellipse(150, 168, 44, 34, INK)
    cv.ellipse(150, 168, 39, 29, CLOUD)
    cv.circle(150, 168, 17, (250, 170, 44))
    cv.circle(144, 162, 5, (255, 214, 130))
    # narutomaki near the window rim
    cv.circle(892, 716, 34, INK)
    cv.circle(892, 716, 29, CLOUD)
    cv.arc(892, 716, 17, 0.4, math.pi * 1.9, 8, PINK)
    cv.arc(892, 716, 7, 2.2, math.pi * 2.4, 6, (238, 110, 140))
    # chashu slice + onion rings
    cv.ellipse(128, 922, 46, 30, INK)
    cv.ellipse(128, 922, 41, 25, (196, 120, 92))
    cv.ellipse(128, 922, 24, 13, (232, 178, 148))
    cv.ring(806, 916, 20, 12, GREEN_L)
    cv.ring(852, 872, 15, 8, GREEN_L)
    # broth droplets around the action
    for dx, dy, r in ((520, 452, 13), (566, 402, 9), (806, 520, 12),
                      (762, 452, 8), (486, 560, 10), (840, 612, 9),
                      (428, 640, 8), (660, 356, 10)):
        droplet(cv, dx, dy, r)
    sparkle(cv, 512, 330, 14, (255, 226, 160))
    sparkle(cv, 176, 760, 12, (255, 226, 160))

    # gentle vignette to seat the scene
    for y in range(H):
        edge = int(26 * (abs(y - H / 2) / (H / 2)) ** 2)
        if edge:
            cv.blend_span(y, 0, 60, (4, 6, 18), edge / 90)
            cv.blend_span(y, W - 60, W, (4, 6, 18), edge / 90)


def write_png(cv, path):
    raw = bytearray()
    stride = cv.w * 3
    for y in range(cv.h):
        raw.append(0)                       # filter: none
        raw += cv.px[y * stride:(y + 1) * stride]

    def chunk(tag, data):
        body = tag + data
        return (struct.pack(">I", len(data)) + body +
                struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF))

    png = (b"\x89PNG\r\n\x1a\n"
           + chunk(b"IHDR", struct.pack(">IIBBBBB", cv.w, cv.h, 8, 2, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(bytes(raw), 9))
           + chunk(b"IEND", b""))
    with open(path, "wb") as fh:
        fh.write(png)
    return len(png)


def main():
    out_dir = os.environ.get("MAKEFUN_OUTPUT_DIR", "/output")
    os.makedirs(out_dir, exist_ok=True)
    cv = Canvas(W, H)
    draw_scene(cv)
    size = write_png(cv, os.path.join(out_dir, "entry.png"))
    print(f"entry.png {W}x{H} {size} bytes -> {out_dir}")


if __name__ == "__main__":
    main()
