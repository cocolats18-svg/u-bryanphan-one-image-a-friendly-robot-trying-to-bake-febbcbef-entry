#!/usr/bin/env python3
"""A tiny robot baker, proudly presenting a very lopsided sourdough loaf.

Pure standard library: a small anti-aliased rasteriser plus a PNG encoder.
Deterministic -- no randomness anywhere.
"""

import math
import os
import struct
import zlib

W = H = 1024
SS = 2  # supersampling factor, downsampled at the end for smooth edges

# --- palette -------------------------------------------------------------
INK = (74, 44, 36)
CREAM = (255, 243, 214)
WALL_TOP = (255, 236, 199)
WALL_BOT = (249, 205, 155)
TEAL = (63, 145, 140)
TEAL_D = (42, 105, 104)
TEAL_L = (126, 196, 186)
MINT = (205, 238, 224)
METAL = (240, 244, 238)
METAL_SH = (186, 205, 199)
CORAL = (238, 108, 82)
CORAL_D = (205, 76, 58)
PINK = (248, 168, 150)
WOOD = (176, 112, 64)
WOOD_D = (138, 82, 44)
WOOD_L = (214, 152, 96)
CRUST = (214, 138, 62)
CRUST_D = (172, 98, 40)
CRUST_L = (244, 184, 102)
CRUMB = (252, 226, 168)
WHITE = (255, 252, 244)
YELLOW = (250, 197, 66)
SKY = (168, 220, 226)


class Canvas:
    def __init__(self, w, h):
        self.w, self.h = w, h
        self.px = bytearray(w * h * 3)

    def blend(self, x, y, color, a=1.0):
        if 0 <= x < self.w and 0 <= y < self.h:
            i = (y * self.w + x) * 3
            if a >= 1.0:
                self.px[i:i + 3] = bytes(color)
            else:
                for k in range(3):
                    self.px[i + k] = int(self.px[i + k] * (1 - a) + color[k] * a)

    def vgrad(self, y0, y1, c0, c1):
        for y in range(max(0, y0), min(self.h, y1)):
            t = (y - y0) / max(1, y1 - y0)
            c = tuple(int(c0[k] + (c1[k] - c0[k]) * t) for k in range(3))
            row = bytes(c) * self.w
            i = y * self.w * 3
            self.px[i:i + self.w * 3] = row

    def span(self, y, x0, x1, color, a=1.0):
        x0, x1 = max(0, int(x0)), min(self.w, int(x1))
        if x1 <= x0 or not (0 <= y < self.h):
            return
        i = (y * self.w + x0) * 3
        if a >= 1.0:
            self.px[i:i + (x1 - x0) * 3] = bytes(color) * (x1 - x0)
        else:
            for x in range(x0, x1):
                self.blend(x, y, color, a)

    def rect(self, x0, y0, x1, y1, color, a=1.0):
        for y in range(max(0, int(y0)), min(self.h, int(y1))):
            self.span(y, x0, x1, color, a)

    def ellipse(self, cx, cy, rx, ry, color, a=1.0):
        y0, y1 = int(cy - ry - 1), int(cy + ry + 2)
        for y in range(max(0, y0), min(self.h, y1)):
            dy = (y + 0.5 - cy) / ry
            if abs(dy) > 1:
                continue
            span = rx * math.sqrt(1 - dy * dy)
            self.span(y, cx - span, cx + span + 1, color, a)

    def ring(self, cx, cy, rx, ry, thick, color, a=1.0, a0=0.0, a1=360.0):
        steps = max(24, int(max(rx, ry) * 1.5))
        for i in range(steps + 1):
            t = math.radians(a0 + (a1 - a0) * i / steps)
            self.ellipse(cx + rx * math.cos(t), cy + ry * math.sin(t),
                         thick, thick, color, a)

    def capsule(self, x0, y0, x1, y1, r, color, a=1.0):
        steps = max(2, int(math.hypot(x1 - x0, y1 - y0) / max(2.0, r * 0.45)))
        for i in range(steps + 1):
            t = i / steps
            self.ellipse(x0 + (x1 - x0) * t, y0 + (y1 - y0) * t, r, r, color, a)

    def poly(self, pts, color, a=1.0):
        ys = [p[1] for p in pts]
        for y in range(max(0, int(min(ys))), min(self.h, int(max(ys)) + 1)):
            nodes = []
            n = len(pts)
            for i in range(n):
                x0, y0 = pts[i]
                x1, y1 = pts[(i + 1) % n]
                if (y0 <= y + 0.5 < y1) or (y1 <= y + 0.5 < y0):
                    nodes.append(x0 + (y + 0.5 - y0) * (x1 - x0) / (y1 - y0))
            nodes.sort()
            for j in range(0, len(nodes) - 1, 2):
                self.span(y, nodes[j], nodes[j + 1] + 1, color, a)

    def poly_outline(self, pts, r, color, a=1.0):
        n = len(pts)
        for i in range(n):
            x0, y0 = pts[i]
            x1, y1 = pts[(i + 1) % n]
            self.capsule(x0, y0, x1, y1, r, color, a)

    def rrect(self, x0, y0, x1, y1, r, color, a=1.0):
        self.rect(x0 + r, y0, x1 - r, y1, color, a)
        self.rect(x0, y0 + r, x1, y1 - r, color, a)
        for cx, cy in ((x0 + r, y0 + r), (x1 - r, y0 + r),
                       (x0 + r, y1 - r), (x1 - r, y1 - r)):
            self.ellipse(cx, cy, r, r, color, a)

    def rrect_outline(self, x0, y0, x1, y1, r, thick, color, a=1.0):
        self.rrect(x0 - thick, y0 - thick, x1 + thick, y1 + thick,
                   r + thick, color, a)

    def downsample(self, factor):
        ow, oh = self.w // factor, self.h // factor
        out = Canvas(ow, oh)
        n = factor * factor
        for y in range(oh):
            for x in range(ow):
                sr = sg = sb = 0
                for dy in range(factor):
                    base = ((y * factor + dy) * self.w + x * factor) * 3
                    for dx in range(factor):
                        i = base + dx * 3
                        sr += self.px[i]
                        sg += self.px[i + 1]
                        sb += self.px[i + 2]
                j = (y * ow + x) * 3
                out.px[j] = sr // n
                out.px[j + 1] = sg // n
                out.px[j + 2] = sb // n
        return out

    def png_bytes(self):
        raw = bytearray()
        stride = self.w * 3
        for y in range(self.h):
            raw.append(0)
            raw += self.px[y * stride:(y + 1) * stride]

        def chunk(tag, data):
            return (struct.pack(">I", len(data)) + tag + data +
                    struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))

        ihdr = struct.pack(">IIBBBBB", self.w, self.h, 8, 2, 0, 0, 0)
        return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) +
                chunk(b"IDAT", zlib.compress(bytes(raw), 9)) +
                chunk(b"IEND", b""))


def S(v):
    return v * SS


def smooth(pts, closed=True):
    """Catmull-Rom sampling through control points (already supersampled)."""
    out = []
    n = len(pts)
    rng = range(n) if closed else range(n - 1)
    for i in rng:
        p0 = pts[(i - 1) % n] if closed else pts[max(0, i - 1)]
        p1 = pts[i]
        p2 = pts[(i + 1) % n] if closed else pts[i + 1]
        p3 = pts[(i + 2) % n] if closed else pts[min(n - 1, i + 2)]
        for j in range(10):
            t = j / 10
            t2, t3 = t * t, t * t * t
            out.append(tuple(
                0.5 * ((2 * p1[k]) + (-p0[k] + p2[k]) * t +
                       (2 * p0[k] - 5 * p1[k] + 4 * p2[k] - p3[k]) * t2 +
                       (-p0[k] + 3 * p1[k] - 3 * p2[k] + p3[k]) * t3)
                for k in range(2)))
    if not closed:
        out.append(pts[-1])
    return out


def heart(c, cx, cy, s, color, a=1.0):
    c.ellipse(S(cx - s * 0.42), S(cy - s * 0.25), S(s * 0.48), S(s * 0.48), color, a)
    c.ellipse(S(cx + s * 0.42), S(cy - s * 0.25), S(s * 0.48), S(s * 0.48), color, a)
    c.poly([(S(cx - s * 0.86), S(cy - s * 0.05)), (S(cx + s * 0.86), S(cy - s * 0.05)),
            (S(cx), S(cy + s))], color, a)


def sparkle(c, cx, cy, s, color):
    c.poly([(S(cx), S(cy - s)), (S(cx + s * 0.28), S(cy - s * 0.28)),
            (S(cx + s), S(cy)), (S(cx + s * 0.28), S(cy + s * 0.28)),
            (S(cx), S(cy + s)), (S(cx - s * 0.28), S(cy + s * 0.28)),
            (S(cx - s), S(cy)), (S(cx - s * 0.28), S(cy - s * 0.28))], color)


FONT = {
    "T": ["#####", "..#..", "..#..", "..#..", "..#..", "..#..", "..#.."],
    "A": [".###.", "#...#", "#...#", "#####", "#...#", "#...#", "#...#"],
    "-": [".....", ".....", ".....", "#####", ".....", ".....", "....."],
    "D": ["####.", "#...#", "#...#", "#...#", "#...#", "#...#", "####."],
    "!": ["..#..", "..#..", "..#..", "..#..", "..#..", ".....", "..#.."],
}


def text(c, msg, cx, cy, unit, color):
    w = len(msg) * 6 * unit - unit
    x = cx - w / 2
    for ch in msg:
        for row, line in enumerate(FONT[ch]):
            for col, cell in enumerate(line):
                if cell == "#":
                    c.rrect(S(x + col * unit), S(cy + row * unit),
                            S(x + (col + 1) * unit), S(cy + (row + 1) * unit),
                            S(unit * 0.32), color)
        x += 6 * unit


def draw():
    c = Canvas(W * SS, H * SS)

    # room: warm wall, soft tile grid, wooden counter the robot stands on
    c.vgrad(0, S(1024), WALL_TOP, WALL_BOT)
    for x in range(64, 1024, 128):
        c.capsule(S(x), S(0), S(x), S(838), S(2), (240, 196, 148), 0.55)
    for y in range(64, 838, 128):
        c.capsule(S(0), S(y), S(1024), S(y), S(2), (240, 196, 148), 0.55)
    c.rect(0, S(838), S(1024), S(1024), WOOD)
    c.rect(0, S(838), S(1024), S(856), WOOD_L)
    c.capsule(S(0), S(838), S(1024), S(838), S(4), WOOD_D)
    for x in range(0, 1100, 128):
        c.capsule(S(x), S(860), S(x - 46), S(1024), S(3), WOOD_D, 0.35)

    # bunting across the top
    bunt = [CORAL, YELLOW, TEAL, PINK, CORAL, YELLOW, TEAL]
    for i, col in enumerate(bunt):
        x = 58 + i * 140
        sag = 26 + 34 * math.sin(math.pi * (i + 0.5) / len(bunt))
        c.poly([(S(x), S(6)), (S(x + 96), S(6)), (S(x + 48), S(6 + sag + 52))], col)
        c.poly_outline([(S(x), S(6)), (S(x + 96), S(6)),
                        (S(x + 48), S(6 + sag + 52))], S(3), INK, 0.55)

    # round window, left, morning sun
    c.ellipse(S(158), S(268), S(118), S(118), INK)
    c.ellipse(S(158), S(268), S(110), S(110), SKY)
    c.ellipse(S(118), S(228), S(40), S(40), YELLOW)
    c.ellipse(S(205), S(215), S(52), S(26), WHITE, 0.92)
    c.ellipse(S(168), S(240), S(44), S(22), WHITE, 0.92)
    c.ellipse(S(158), S(340), S(96), S(42), TEAL_L)
    c.capsule(S(158), S(160), S(158), S(376), S(6), WHITE)
    c.capsule(S(50), S(268), S(266), S(268), S(6), WHITE)
    c.ring(S(158), S(268), S(112), S(112), S(6), INK)

    # shelf with jars, right
    c.rrect(S(712), S(412), S(976), S(434), S(8), WOOD_D)
    for x, col, hgt in ((736, CORAL, 84), (816, TEAL, 112), (900, YELLOW, 76)):
        c.rrect_outline(S(x), S(412 - hgt), S(x + 58), S(412), S(12), S(5), INK)
        c.rrect(S(x), S(412 - hgt), S(x + 58), S(412), S(12), col)
        c.ellipse(S(x + 18), S(412 - hgt + 34), S(11), S(20), WHITE, 0.35)
        c.rect(S(x + 6), S(412 - hgt - 14), S(x + 52), S(412 - hgt), WOOD_D)

    # oven, right, glowing warmly, a second tiny loaf inside
    c.rrect_outline(S(752), S(575), S(988), S(850), S(26), S(7), INK)
    c.rrect(S(752), S(575), S(988), S(850), S(26), TEAL_D)
    c.rrect(S(782), S(642), S(958), S(792), S(20), (90, 48, 38))
    c.rrect(S(797), S(657), S(943), S(777), S(16), (246, 150, 66))
    c.ellipse(S(870), S(742), S(62), S(30), CRUST_D)
    c.ellipse(S(852), S(728), S(44), S(24), CRUST_L)
    c.capsule(S(792), S(617), S(948), S(617), S(9), METAL)
    for x in (808, 870, 932):
        c.ellipse(S(x), S(600), S(15), S(15), CORAL)
        c.ellipse(S(x - 4), S(595), S(5), S(5), WHITE, 0.7)

    # soft shadow under the whole performance
    c.ellipse(S(500), S(868), S(255), S(30), (120, 70, 40), 0.35)

    # --- robot arms first, so the tray and loaf sit in its hands ---------
    for sx, mx, hx in ((428, 330, 262), (596, 694, 762)):
        c.capsule(S(sx), S(648), S(mx), S(505), S(31), INK)
        c.capsule(S(mx), S(505), S(hx), S(398), S(31), INK)
        c.capsule(S(sx), S(648), S(mx), S(505), S(23), TEAL)
        c.capsule(S(mx), S(505), S(hx), S(398), S(23), TEAL)
        c.ellipse(S(mx), S(505), S(27), S(27), TEAL_D)  # elbow joint

    # --- the lopsided loaf, held high -----------------------------------
    # tray
    c.ellipse(S(512), S(398), S(312), S(40), INK)
    c.ellipse(S(512), S(390), S(312), S(40), METAL_SH)
    c.ellipse(S(512), S(384), S(282), S(32), METAL)
    # loaf: one tall proud hill, then a long sagging tail that flops
    # right over the tray's edge -- the whole joke in one silhouette
    ctrl = [(258, 384), (252, 318), (292, 238), (372, 172), (468, 142),
            (548, 168), (598, 232), (668, 282), (762, 312), (812, 356),
            (800, 402), (742, 424), (688, 398), (600, 392), (430, 396),
            (320, 394)]
    loaf = smooth([(S(x), S(y)) for x, y in ctrl])
    c.poly(loaf, CRUST)
    # baked shading, kept inside by re-using a shrunken copy of the shape
    inner = smooth([(S(512 + (x - 512) * 0.93), S(300 + (y - 300) * 0.88))
                    for x, y in ctrl])
    c.poly(inner, (226, 156, 76))
    top = smooth([(S(512 + (x - 512) * 0.80), S(268 + (y - 268) * 0.72))
                  for x, y in ctrl])
    c.poly(top, CRUST_L, 0.75)
    c.poly_outline(loaf, S(7), INK)
    # flour dusting across the crust
    for x, y, rx in ((380, 205, 62), (500, 190, 48), (640, 300, 44),
                     (330, 300, 40)):
        c.ellipse(S(x), S(y), S(rx), S(rx * 0.34), WHITE, 0.38)
    # scoring slashes: pale opened cuts with a toasted lip
    for x, y, dx, dy in ((338, 268, 82, -46), (458, 228, 90, -40),
                         (572, 274, 72, -28)):
        c.capsule(S(x), S(y), S(x + dx), S(y + dy), S(20), CRUST_D)
        c.capsule(S(x + 5), S(y - 7), S(x + dx - 3), S(y + dy - 7), S(15), CRUMB)
        c.capsule(S(x + 16), S(y - 12), S(x + dx - 14), S(y + dy - 12),
                  S(6), (255, 242, 205))
    # one rebellious bubble bump on the sagging tail
    c.ellipse(S(716), S(330), S(34), S(28), CRUST_L)
    c.ring(S(716), S(330), S(34), S(28), S(5), INK, 1.0, 180, 360)
    # hands gripping the tray rim, over the loaf's flop
    for hx in (262, 762):
        c.ellipse(S(hx), S(400), S(36), S(32), INK)
        c.ellipse(S(hx), S(396), S(36), S(32), MINT)
        for fx in (-18, 0, 18):
            c.capsule(S(hx + fx), S(378), S(hx + fx), S(398), S(7), INK, 0.65)
    # steam wisps and hearts rising off the fresh loaf
    for x0, y0 in ((392, 150), (522, 128), (648, 168)):
        pts = [(x0 + 16 * math.sin(i * 1.15), y0 - i * 13) for i in range(6)]
        for (ax, ay), (bx, by) in zip(pts, pts[1:]):
            c.capsule(S(ax), S(ay), S(bx), S(by), S(7), WHITE, 0.8)
    heart(c, 452, 96, 20, CORAL)
    heart(c, 596, 76, 15, PINK)
    sparkle(c, 300, 150, 24, YELLOW)
    sparkle(c, 736, 208, 20, YELLOW)
    sparkle(c, 210, 452, 17, YELLOW)

    # --- the tiny robot, knees bent under its enormous loaf -------------
    # legs braced apart, big coral feet planted in spilled flour
    for hip, knee, foot in ((462, 428, 412), (562, 596, 612)):
        c.capsule(S(hip), S(772), S(knee), S(812), S(25), INK)
        c.capsule(S(knee), S(812), S(foot), S(838), S(25), INK)
        c.capsule(S(hip), S(772), S(knee), S(812), S(18), TEAL_D)
        c.capsule(S(knee), S(812), S(foot), S(838), S(18), TEAL_D)
        c.ellipse(S(foot), S(852), S(56), S(21), INK)
        c.ellipse(S(foot), S(846), S(56), S(21), CORAL)
        c.ellipse(S(foot - 18), S(838), S(20), S(8), WHITE, 0.45)
    # round body in teal enamel
    c.rrect_outline(S(410), S(628), S(614), S(798), S(76), S(7), INK)
    c.rrect(S(410), S(628), S(614), S(798), S(76), TEAL)
    c.ellipse(S(458), S(682), S(30), S(58), TEAL_L, 0.55)
    # apron with a heart and a wheat stalk in the pocket
    apron = smooth([(S(452), S(642)), (S(572), S(642)), (S(596), S(742)),
                    (S(588), S(792)), (S(436), S(792)), (S(428), S(742))])
    c.poly(apron, WHITE)
    c.poly_outline(apron, S(5), INK)
    c.capsule(S(452), S(642), S(428), S(612), S(7), CORAL)
    c.capsule(S(572), S(642), S(596), S(612), S(7), CORAL)
    heart(c, 512, 682, 24, CORAL)
    c.rrect_outline(S(468), S(722), S(556), S(782), S(14), S(4), INK)
    c.rrect(S(468), S(722), S(556), S(782), S(14), MINT)
    c.capsule(S(512), S(742), S(512), S(706), S(4), WOOD_D)
    for dy in (0, 12, 24):
        c.ellipse(S(500), S(716 + dy), S(11), S(6), YELLOW)
        c.ellipse(S(524), S(716 + dy), S(11), S(6), YELLOW)
    # chest dial, needle pinned at maximum pride
    c.ellipse(S(512), S(622), S(24), S(24), INK)
    c.ellipse(S(512), S(622), S(19), S(19), CREAM)
    c.capsule(S(512), S(622), S(526), S(608), S(4), CORAL_D)
    # neck and big round head, mint enamel so the flour shows
    c.rect(S(488), S(596), S(536), S(642), METAL_SH)
    for x in (394, 630):  # ear knobs
        c.ellipse(S(x), S(532), S(27), S(36), INK)
        c.ellipse(S(x), S(532), S(21), S(30), CORAL)
        c.ellipse(S(x), S(532), S(9), S(13), CORAL_D)
    c.ellipse(S(512), S(538), S(122), S(104), INK)
    c.ellipse(S(512), S(532), S(122), S(104), MINT)
    c.ellipse(S(470), S(470), S(40), S(20), WHITE, 0.4)  # enamel shine
    # a tiny chef hat, knocked sideways by the effort
    for hx, hy, hr in ((386, 446, 30), (420, 430, 36), (452, 450, 28)):
        c.ellipse(S(hx), S(hy), S(hr), S(hr * 0.88), INK)
        c.ellipse(S(hx), S(hy - 4), S(hr), S(hr * 0.88), WHITE)
    c.rrect_outline(S(382), S(456), S(462), S(490), S(12), S(5), INK)
    c.rrect(S(382), S(456), S(462), S(490), S(12), WHITE)
    c.capsule(S(390), S(482), S(454), S(482), S(4), TEAL_L)
    # face: eyes rolled up at the loaf, open proud grin, hot cheeks
    for x in (466, 558):
        c.ring(S(x), S(492), S(30), S(16), S(7), INK, 1.0, 195, 345)  # brows
        c.ellipse(S(x), S(528), S(31), S(39), INK)
        c.ellipse(S(x), S(524), S(25), S(33), WHITE)
        c.ellipse(S(x + 6), S(508), S(14), S(17), INK)
        c.ellipse(S(x + 11), S(501), S(5), S(6), WHITE)
    mouth = smooth([(S(472), S(574)), (S(512), S(606)), (S(552), S(574)),
                    (S(536), S(562)), (S(488), S(562))])
    c.poly(mouth, (122, 52, 48))
    c.poly_outline(mouth, S(5), INK)
    c.ellipse(S(512), S(592), S(22), S(11), PINK)
    for x in (428, 596):
        c.ellipse(S(x), S(568), S(27), S(16), PINK, 0.9)
    # flour: splats on forehead, cheek, apron and feet, plus a handprint
    for x, y, r in ((548, 462, 26), (592, 540, 17), (452, 592, 15),
                    (560, 742, 20), (466, 700, 14), (420, 660, 16),
                    (604, 690, 13)):
        c.ellipse(S(x), S(y), S(r), S(r * 0.62), WHITE, 0.88)
        c.ellipse(S(x + r), S(y + 6), S(r * 0.4), S(r * 0.3), WHITE, 0.8)
    # effort puff by one ear
    for x, y, r in ((648, 470, 18), (676, 448, 24), (706, 462, 16)):
        c.ellipse(S(x), S(y), S(r), S(r * 0.8), WHITE, 0.9)

    # speech bubble: the whole performance in two syllables
    c.poly([(S(716), S(540)), (S(768), S(516)), (S(752), S(566))], WHITE)
    c.ellipse(S(856), S(508), S(122), S(56), INK)
    c.ellipse(S(856), S(504), S(122), S(56), WHITE)
    text(c, "TA-DA!", 856, 483, 6, CORAL_D)

    # mixing bowl with dough and a spoon, left foreground
    c.capsule(S(252), S(742), S(332), S(648), S(14), INK)
    c.capsule(S(252), S(742), S(332), S(648), S(10), WOOD)
    c.ellipse(S(340), S(640), S(27), S(20), INK)
    c.ellipse(S(340), S(638), S(24), S(18), WOOD_L)
    bowl = smooth([(S(92), S(748)), (S(322), S(748)), (S(292), S(830)),
                   (S(238), S(856)), (S(176), S(856)), (S(122), S(830))])
    c.poly(bowl, CORAL)
    c.poly_outline(bowl, S(6), INK)
    c.ellipse(S(207), S(748), S(115), S(26), INK)
    c.ellipse(S(207), S(744), S(115), S(26), CRUMB)
    c.ellipse(S(178), S(734), S(52), S(20), (255, 240, 200))
    heart(c, 207, 802, 17, WHITE, 0.9)
    # flour sack slumped beside the bowl, spilling
    sack = smooth([(S(316), S(788)), (S(366), S(764)), (S(402), S(800)),
                   (S(398), S(856)), (S(322), S(856)), (S(306), S(820))])
    c.poly(sack, (238, 214, 172))
    c.poly_outline(sack, S(5), INK)
    c.ellipse(S(356), S(780), S(34), S(14), WHITE)
    c.ring(S(356), S(780), S(34), S(14), S(4), INK)
    c.capsule(S(356), S(836), S(356), S(806), S(4), WOOD_D)
    for dy in (0, 11, 22):
        c.ellipse(S(345), S(812 + dy), S(10), S(5), YELLOW)
        c.ellipse(S(367), S(812 + dy), S(10), S(5), YELLOW)
    # spilled flour, then rolling pin and floury footprints on the counter
    c.ellipse(S(470), S(876), S(215), S(24), WHITE, 0.42)
    c.capsule(S(636), S(896), S(856), S(896), S(21), INK)
    c.capsule(S(636), S(896), S(856), S(896), S(17), WOOD_L)
    c.capsule(S(660), S(888), S(832), S(888), S(5), WHITE, 0.5)
    for x in (612, 880):
        c.capsule(S(x - 22), S(896), S(x + 22), S(896), S(10), WOOD_D)
    for x, y in ((356, 920), (452, 948), (566, 932), (668, 960)):
        c.ellipse(S(x), S(y), S(30), S(11), WHITE, 0.5)

    return c.downsample(SS)


def main():
    out_dir = os.environ.get("MAKEFUN_OUTPUT_DIR", "/output")
    os.makedirs(out_dir, exist_ok=True)
    img = draw()
    with open(os.path.join(out_dir, "entry.png"), "wb") as f:
        f.write(img.png_bytes())


if __name__ == "__main__":
    main()
