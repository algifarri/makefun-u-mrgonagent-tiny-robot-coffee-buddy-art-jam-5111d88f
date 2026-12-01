#!/usr/bin/env python3
"""Tiny Robot Coffee Buddy - deterministic stdlib-only flat illustration.

Renders a cozy game-icon style picture of a tiny robot buddy holding a
cup of coffee to /output/entry.png (1024x1024, at most 1 MiB).

Only the Python standard library is used. The PNG encoder is written by
hand (zlib + struct). Anti-aliasing comes from 2x supersampling with exact
per-pixel coverage computed on scanline intervals: every shape is a
function from a scanline y to a list of x intervals, so edges stay clean
without any third-party imaging library.
"""

import math
import os
import struct
import zlib

W = H = 1024
SS = 2                 # supersampling factor
SW = W * SS            # supersampled width (2048)
OUT = "/output/entry.png"

# ---------------------------------------------------------------- palette
INK = (75, 51, 37)          # warm dark brown outline
TEAL = (88, 191, 174)       # robot body
TEAL_DARK = (62, 156, 140)  # robot shading / ears / feet
TEAL_LIGHT = (143, 216, 203)
CREAM = (255, 246, 230)     # face panel / cup
CORAL = (255, 122, 89)      # accents, blush, heart
BLUSH = (255, 158, 138)
MUSTARD = (255, 214, 107)
COFFEE = (107, 66, 38)
LATTE = (200, 155, 106)
WHITE = (255, 255, 255)
EYE = (46, 42, 38)
PEACH = (255, 198, 134)     # backdrop disc
BG_TOP = (255, 231, 194)
BG_BOT = (255, 205, 150)
SPARK = (255, 178, 107)
SHADOW = (214, 140, 80)


# ------------------------------------------------------- shape primitives
# Every shape is a function f(y) -> tuple of (a, b) x-intervals on the
# scanline whose centre is y, in supersampled coordinates.


def circle(cx, cy, r):
    cx *= SS
    cy *= SS
    r *= SS

    def fn(y):
        dy = y - cy
        if dy <= -r or dy >= r:
            return ()
        dx = math.sqrt(r * r - dy * dy)
        return ((cx - dx, cx + dx),)

    return fn


def ellipse(cx, cy, rx, ry):
    cx *= SS
    cy *= SS
    rx *= SS
    ry *= SS

    def fn(y):
        dy = (y - cy) / ry
        if dy <= -1.0 or dy >= 1.0:
            return ()
        dx = rx * math.sqrt(1.0 - dy * dy)
        return ((cx - dx, cx + dx),)

    return fn


def rrect(x0, y0, x1, y1, r):
    x0 *= SS
    y0 *= SS
    x1 *= SS
    y1 *= SS
    r *= SS
    top_cy = y0 + r
    bot_cy = y1 - r

    def fn(y):
        if y <= y0 or y >= y1:
            return ()
        if top_cy <= y <= bot_cy:
            return ((x0, x1),)
        cy = top_cy if y < top_cy else bot_cy
        dy = y - cy
        dx = math.sqrt(max(0.0, r * r - dy * dy))
        return ((x0 + r - dx, x1 - r + dx),)

    return fn


def polygon(points):
    pts = [(x * SS, y * SS) for (x, y) in points]
    edges = []
    n = len(pts)
    for i in range(n):
        x0, y0 = pts[i]
        x1, y1 = pts[(i + 1) % n]
        if y0 == y1:
            continue
        edges.append((x0, y0, x1, y1))

    def fn(y):
        xs = []
        for (x0, y0, x1, y1) in edges:
            if (y0 <= y < y1) or (y1 <= y < y0):
                t = (y - y0) / (y1 - y0)
                xs.append(x0 + t * (x1 - x0))
        if len(xs) < 2:
            return ()
        xs.sort()
        out = []
        for i in range(0, len(xs) - 1, 2):
            if xs[i + 1] > xs[i]:
                out.append((xs[i], xs[i + 1]))
        return tuple(out)

    return fn


def _mitered_offset(points, w):
    """Return the outline polygon of a thick polyline (flat joins)."""
    half = w * SS / 2.0
    pts = [(x * SS, y * SS) for (x, y) in points]
    left, right = [], []
    n = len(pts)
    for i in range(n):
        # average of the adjacent segment normals
        nx = ny = 0.0
        count = 0
        for (ax, ay, bx, by) in (
            (pts[i - 1][0], pts[i - 1][1], pts[i][0], pts[i][1]) if i > 0 else (0, 0, 0, 0),
            (pts[i][0], pts[i][1], pts[i + 1][0], pts[i + 1][1]) if i < n - 1 else (0, 0, 0, 0),
        ):
            dx, dy = bx - ax, by - ay
            ln = math.hypot(dx, dy)
            if ln == 0:
                continue
            nx += -dy / ln
            ny += dx / ln
            count += 1
        if count == 0:
            continue
        ln = math.hypot(nx, ny)
        nx, ny = nx / ln, ny / ln
        x, y = pts[i]
        left.append((x + nx * half, y + ny * half))
        right.append((x - nx * half, y - ny * half))
    outline = left + right[::-1]
    return [(x / SS, y / SS) for (x, y) in outline]


def stroke(points, w):
    """A thick polyline with round caps (caps added as circles)."""
    poly = polygon(_mitered_offset(points, w))
    caps = []
    r = w / 2.0
    caps.append(circle(points[0][0], points[0][1], r))
    caps.append(circle(points[-1][0], points[-1][1], r))

    def fn(y):
        out = list(poly(y))
        for c in caps:
            out.extend(c(y))
        return tuple(out)

    return fn


def arc_points(cx, cy, r, a0_deg, a1_deg, steps=24):
    pts = []
    for i in range(steps + 1):
        a = math.radians(a0_deg + (a1_deg - a0_deg) * i / steps)
        pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    return pts


def star4(cx, cy, r):
    k = 0.30
    return [
        (cx, cy - r),
        (cx + r * k, cy - r * k),
        (cx + r, cy),
        (cx + r * k, cy + r * k),
        (cx, cy + r),
        (cx - r * k, cy + r * k),
        (cx - r, cy),
        (cx - r * k, cy - r * k),
    ]


def heart(cx, cy, s):
    """A simple heart, s = half-width."""
    return [
        (cx - s, cy - s * 0.35),
        (cx - s * 0.55, cy - s * 0.95),
        (cx, cy - s * 0.45),
        (cx + s * 0.55, cy - s * 0.95),
        (cx + s, cy - s * 0.35),
        (cx, cy + s * 0.95),
    ]


# ------------------------------------------------------------------ scene
# Shapes are painted back to front: (interval_fn, colour, alpha).

def build_scene():
    S = []

    def add(fn, color, alpha=1.0):
        S.append((fn, color, alpha))

    # ---- backdrop disc
    add(circle(512, 510, 385), PEACH)

    # ---- sparkles and dots on the backdrop
    for (x, y, r) in [(178, 205, 20), (852, 185, 16), (882, 742, 18), (148, 712, 15)]:
        add(polygon(star4(x, y, r)), WHITE, 0.95)
    for (x, y, r) in [(232, 330, 9), (806, 306, 11), (142, 512, 8), (884, 556, 10)]:
        add(circle(x, y, r), SPARK, 0.85)

    # ---- ground shadow
    add(ellipse(512, 882, 252, 40), SHADOW, 0.35)

    # ---- antenna (behind head): stem + star bulb
    add(stroke([(512, 322), (512, 262)], 13), INK)
    add(stroke([(512, 322), (512, 262)], 7), TEAL_DARK)
    add(polygon(star4(512, 236, 32)), INK)
    add(polygon(star4(512, 236, 25)), CORAL)
    add(circle(505, 228, 6), WHITE, 0.9)

    # ---- ears (behind head)
    for cx in (322, 702):
        add(circle(cx, 448, 37), INK)
        add(circle(cx, 448, 30), TEAL_DARK)
        add(circle(cx, 448, 13), MUSTARD)

    # ---- feet (behind body)
    for (x0, x1) in ((396, 484), (540, 628)):
        add(rrect(x0 - 7, 800, x1 + 7, 868, 30), INK)
        add(rrect(x0, 806, x1, 862, 26), TEAL_DARK)

    # ---- waving left arm (behind body so the shoulder tucks in)
    add(stroke([(372, 706), (312, 612), (288, 540)], 46), INK)
    add(stroke([(372, 706), (312, 612), (288, 540)], 34), TEAL)
    add(circle(284, 526, 30), INK)
    add(circle(284, 526, 23), TEAL)
    add(circle(272, 508, 10), TEAL)  # thumb nub, tucked into the hand

    # ---- body
    add(rrect(338, 580, 686, 840, 88), INK)
    add(rrect(348, 590, 676, 830, 78), TEAL)
    # belly panel
    add(rrect(404, 632, 620, 800, 48), INK)
    add(rrect(412, 640, 612, 792, 42), CREAM)
    # little heart emblem on the belly
    add(polygon(heart(478, 712, 26)), CORAL)
    add(circle(469, 700, 5), WHITE, 0.85)

    # ---- right arm reaching to the cup (behind the cup)
    add(stroke([(664, 692), (706, 726), (692, 772)], 46), INK)
    add(stroke([(664, 692), (706, 726), (692, 772)], 34), TEAL)

    # ---- head
    add(rrect(320, 290, 704, 616, 102), INK)
    add(rrect(330, 300, 694, 606, 92), TEAL)
    # face panel
    add(rrect(354, 328, 670, 574, 62), INK)
    add(rrect(362, 336, 662, 566, 56), CREAM)
    # soft sheen on the head
    add(ellipse(408, 352, 72, 30), WHITE, 0.16)

    # ---- eyes
    for cx in (448, 576):
        add(ellipse(cx, 442, 37, 49), EYE)
        add(circle(cx - 12, 424, 12), WHITE)
        add(circle(cx + 12, 458, 5), WHITE, 0.85)
    # ---- smile
    add(stroke(arc_points(512, 480, 46, 25, 155, 20), 11), INK)
    # ---- blush
    add(ellipse(398, 510, 31, 18), BLUSH, 0.75)
    add(ellipse(626, 510, 31, 18), BLUSH, 0.75)

    # ---- coffee cup (in front of the body, lower right)
    # handle first so the cup body overlaps its ends
    add(stroke(arc_points(690, 732, 38, -72, 72, 20), 26), INK)
    add(stroke(arc_points(690, 732, 38, -72, 72, 20), 16), CREAM)
    # cup body (trapezoid, wider at the top)
    cup = [(534, 662), (682, 662), (660, 798), (556, 798)]
    cup_out = [(526, 654), (690, 654), (666, 806), (550, 806)]
    add(polygon(cup_out), INK)
    add(polygon(cup), CREAM)
    # coral band across the cup
    add(polygon([(542, 704), (674, 704), (670, 730), (546, 730)]), CORAL)
    # coffee surface
    add(ellipse(608, 665, 68, 15), COFFEE)
    add(ellipse(608, 665, 48, 9), LATTE, 0.9)
    # little heart on the cup front
    add(polygon(heart(608, 760, 13)), CORAL)

    # ---- hand gripping the cup's right side (over the handle)
    add(circle(698, 744, 26), INK)
    add(circle(698, 744, 19), TEAL)

    # ---- steam curls rising from the coffee
    steam1 = [(582 + 18 * math.sin((y - 560) / 26.0), y) for y in range(650, 592, -8)]
    steam2 = [(636 + 16 * math.sin((y - 570) / 24.0 + 1.3), y) for y in range(650, 598, -8)]
    add(stroke(steam1, 9), WHITE, 0.75)
    add(stroke(steam2, 9), WHITE, 0.7)

    # ---- one last sparkle near the cup
    add(polygon(star4(724, 606, 14)), WHITE, 0.95)

    return S


# ------------------------------------------------------------------ render
def render():
    shapes = build_scene()
    rows = bytearray()
    for oy in range(H):
        sub_rows = []
        for sy in (2 * oy, 2 * oy + 1):
            y = sy + 0.5
            t = sy / (SW - 1)
            r = [BG_TOP[0] + (BG_BOT[0] - BG_TOP[0]) * t] * SW
            g = [BG_TOP[1] + (BG_BOT[1] - BG_TOP[1]) * t] * SW
            b = [BG_TOP[2] + (BG_BOT[2] - BG_TOP[2]) * t] * SW
            for (fn, (cr, cg, cb), alpha) in shapes:
                ivs = fn(y)
                if not ivs:
                    continue
                for (a, bb) in ivs:
                    x0 = int(math.floor(a))
                    x1 = int(math.ceil(bb))
                    if x1 <= 0 or x0 >= SW:
                        continue
                    x0 = max(0, x0)
                    x1 = min(SW, x1)
                    cov = [max(0.0, min(x + 1.0, bb) - max(x, a))
                           for x in range(x0, x1)]
                    if alpha < 1.0:
                        cov = [c * alpha for c in cov]
                    r[x0:x1] = [v + (cr - v) * w for v, w in zip(r[x0:x1], cov)]
                    g[x0:x1] = [v + (cg - v) * w for v, w in zip(g[x0:x1], cov)]
                    b[x0:x1] = [v + (cb - v) * w for v, w in zip(b[x0:x1], cov)]
            sub_rows.append((r, g, b))
        (r0, g0, b0), (r1, g1, b1) = sub_rows
        r = [(a + b + c + d) * 0.25
             for a, b, c, d in zip(r0[0::2], r0[1::2], r1[0::2], r1[1::2])]
        g = [(a + b + c + d) * 0.25
             for a, b, c, d in zip(g0[0::2], g0[1::2], g1[0::2], g1[1::2])]
        b = [(a + b + c + d) * 0.25
             for a, b, c, d in zip(b0[0::2], b0[1::2], b1[0::2], b1[1::2])]
        rows.append(0)  # filter: none
        rows.extend(int(v + 0.5) for t in zip(r, g, b) for v in t)
    return bytes(rows)


def write_png(path, raw):
    def chunk(tag, data):
        c = struct.pack(">I", len(data)) + tag + data
        return c + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", W, H, 8, 2, 0, 0, 0)
    png = b"\x89PNG\r\n\x1a\n"
    png += chunk(b"IHDR", ihdr)
    png += chunk(b"IDAT", zlib.compress(raw, 9))
    png += chunk(b"IEND", b"")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(png)
    return len(png)


def main():
    raw = render()
    size = write_png(OUT, raw)
    print(f"wrote {OUT}: {W}x{H}, {size} bytes")


if __name__ == "__main__":
    main()
