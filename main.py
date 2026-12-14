"""Loaf Achieved: a flour-dusted robot proudly hoists its first sourdough.

Pure-stdlib procedural render (own PNG encoder), supersampled 2x and
box-downsampled to 1024x1024. Deterministic: fixed seed, no network.
"""
import math
import os
import random
import struct
import zlib

S = 2
W = H = 1024 * S
rng = random.Random(536536)


def C(hexs):
    return (int(hexs[1:3], 16), int(hexs[3:5], 16), int(hexs[5:7], 16))


def mix(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


class Canvas:
    def __init__(self):
        self.px = bytearray(W * H * 3)

    def span(self, y, x0, x1, col, alpha=1.0):
        if y < 0 or y >= H:
            return
        x0 = max(0, int(x0)); x1 = min(W - 1, int(x1))
        if x1 < x0:
            return
        i = (y * W + x0) * 3
        n = x1 - x0 + 1
        if alpha >= 0.999:
            self.px[i:i + n * 3] = bytes(col) * n
        else:
            px = self.px
            r, g, b = col
            ia = 1.0 - alpha
            for j in range(i, i + n * 3, 3):
                px[j] = int(px[j] * ia + r * alpha)
                px[j + 1] = int(px[j + 1] * ia + g * alpha)
                px[j + 2] = int(px[j + 2] * ia + b * alpha)

    def rect(self, x0, y0, x1, y1, col, alpha=1.0):
        for y in range(int(y0 * S), int(y1 * S)):
            self.span(y, x0 * S, x1 * S, col, alpha)

    def vgrad(self, x0, y0, x1, y1, top, bot):
        ya, yb = int(y0 * S), int(y1 * S)
        for y in range(ya, yb):
            t = (y - ya) / max(1, yb - ya - 1)
            self.span(y, x0 * S, x1 * S, mix(top, bot, t))

    def ellipse(self, cx, cy, rx, ry, col, alpha=1.0):
        cx, cy, rx, ry = cx * S, cy * S, rx * S, ry * S
        for y in range(int(cy - ry), int(cy + ry) + 1):
            t = (y - cy) / ry
            if abs(t) >= 1:
                continue
            dx = rx * math.sqrt(1 - t * t)
            self.span(y, cx - dx, cx + dx, col, alpha)

    def soft(self, cx, cy, rx, ry, col, alpha, steps=7):
        for i in range(steps, 0, -1):
            f = i / steps
            self.ellipse(cx, cy, rx * f, ry * f, col, alpha / steps * 1.6)

    def polygon(self, pts, col, alpha=1.0):
        pts = [(x * S, y * S) for x, y in pts]
        ys = [p[1] for p in pts]
        for y in range(int(min(ys)), int(max(ys)) + 1):
            nodes = []
            for i in range(len(pts)):
                x1, y1 = pts[i]; x2, y2 = pts[(i + 1) % len(pts)]
                if (y1 <= y < y2) or (y2 <= y < y1):
                    nodes.append(x1 + (y - y1) * (x2 - x1) / (y2 - y1))
            nodes.sort()
            for i in range(0, len(nodes) - 1, 2):
                self.span(y, nodes[i], nodes[i + 1], col, alpha)

    def rrect(self, x0, y0, x1, y1, r, col, alpha=1.0):
        for y in range(int(y0 * S), int(y1 * S)):
            yy = y / S
            inset = 0
            if yy < y0 + r:
                d = (y0 + r) - yy
                inset = r - math.sqrt(max(0, r * r - d * d))
            elif yy > y1 - r:
                d = yy - (y1 - r)
                inset = r - math.sqrt(max(0, r * r - d * d))
            self.span(y, (x0 + inset) * S, (x1 - inset) * S, col, alpha)

    def capsule(self, p1, p2, r, col, alpha=1.0):
        x1, y1 = p1[0] * S, p1[1] * S
        x2, y2 = p2[0] * S, p2[1] * S
        r *= S
        dx, dy = x2 - x1, y2 - y1
        L2 = dx * dx + dy * dy or 1
        for y in range(int(min(y1, y2) - r), int(max(y1, y2) + r) + 1):
            # x-range where distance to segment <= r: sample via projection bounds
            # solve by scanning candidate interval around segment at this y
            if abs(dy) > 1:
                t = max(0.0, min(1.0, (y - y1) / dy))
            else:
                t = 0.5
            cx = x1 + dx * t
            # widen search by slope
            half = r + abs(dx) * (r / math.sqrt(L2)) + 2
            lo = int(cx - half); hi = int(cx + half)
            run = None
            for x in range(lo, hi + 1):
                tt = max(0.0, min(1.0, ((x - x1) * dx + (y - y1) * dy) / L2))
                ex = x1 + dx * tt - x; ey = y1 + dy * tt - y
                inside = ex * ex + ey * ey <= r * r
                if inside and run is None:
                    run = x
                elif not inside and run is not None:
                    self.span(y, run, x - 1, col, alpha); run = None
            if run is not None:
                self.span(y, run, hi, col, alpha)

    def polyline(self, pts, r, col, alpha=1.0, joints=True):
        for i in range(len(pts) - 1):
            self.capsule(pts[i], pts[i + 1], r, col, alpha)
        if joints:
            for p in pts:
                self.ellipse(p[0], p[1], r, r, col, alpha)

    def arc(self, cx, cy, rx, ry, a0, a1, r, col, alpha=1.0, n=42):
        pts = []
        for i in range(n + 1):
            a = math.radians(a0 + (a1 - a0) * i / n)
            pts.append((cx + rx * math.cos(a), cy + ry * math.sin(a)))
        self.polyline(pts, r, col, alpha)


def smooth_closed(pts, samples=10):
    out = []
    n = len(pts)
    for i in range(n):
        p0, p1, p2, p3 = pts[i - 1], pts[i], pts[(i + 1) % n], pts[(i + 2) % n]
        for j in range(samples):
            t = j / samples; t2 = t * t; t3 = t2 * t
            out.append(tuple(
                0.5 * ((2 * p1[k]) + (-p0[k] + p2[k]) * t +
                       (2 * p0[k] - 5 * p1[k] + 4 * p2[k] - p3[k]) * t2 +
                       (-p0[k] + 3 * p1[k] - 3 * p2[k] + p3[k]) * t3)
                for k in range(2)))
    return out


def rot_rect(cx, cy, w, h, deg, r):
    a = math.radians(deg); ca, sa = math.cos(a), math.sin(a)
    pts = []
    corners = [(w / 2 - r, -h / 2), (w / 2, -h / 2 + r), (w / 2, h / 2 - r),
               (w / 2 - r, h / 2), (-w / 2 + r, h / 2), (-w / 2, h / 2 - r),
               (-w / 2, -h / 2 + r), (-w / 2 + r, -h / 2)]
    # sample rounded corners properly
    centres = [(w / 2 - r, -h / 2 + r, -90), (w / 2 - r, h / 2 - r, 0),
               (-w / 2 + r, h / 2 - r, 90), (-w / 2 + r, -h / 2 + r, 180)]
    for ccx, ccy, start in centres:
        for i in range(7):
            t = math.radians(start + 90 * i / 6)
            x = ccx + r * math.cos(t); y = ccy + r * math.sin(t)
            pts.append((cx + x * ca - y * sa, cy + x * sa + y * ca))
    return pts


def splat(cv, cx, cy, scale, col, alpha=0.95):
    cv.ellipse(cx, cy, 34 * scale, 24 * scale, col, alpha)
    for dx, dy, rx, ry in [(-30, 6, 18, 12), (28, -8, 20, 13), (6, 16, 22, 11),
                           (-12, -16, 16, 10), (38, 12, 11, 8), (-42, -6, 10, 7)]:
        cv.ellipse(cx + dx * scale, cy + dy * scale, rx * scale, ry * scale, col, alpha)


def speckle(cv, x0, y0, x1, y1, n, col, rmax=4.5, alpha=0.9):
    for _ in range(n):
        x = rng.uniform(x0, x1); y = rng.uniform(y0, y1)
        r = rng.uniform(1.2, rmax)
        cv.ellipse(x, y, r, r * 0.8, col, alpha)


def draw():
    cv = Canvas()
    flour = C("#FFF9EE")
    # --- warm kitchen wall + arch halo ---
    cv.vgrad(0, 0, 1024, 1024, C("#F7DFC0"), C("#EFB98A"))
    cv.soft(512, 480, 430, 440, C("#FFEFD2"), 0.55)
    cv.ellipse(512, 470, 360, 380, C("#FBE7C4"), 0.65)
    cv.rect(152, 470, 872, 900, C("#FBE7C4"), 0.0)  # no-op keeps arch round
    # shelf with jars, right, low contrast
    cv.rrect(806, 300, 1006, 318, 6, C("#C98A52"), 0.55)
    for jx, jw, jh, jc in [(824, 44, 78, "#D9A05E"), (880, 52, 96, "#C98A6B"), (944, 42, 68, "#D9B98C")]:
        cv.rrect(jx, 300 - jh, jx + jw, 300, 10, C(jc), 0.5)
        cv.rrect(jx + 6, 300 - jh - 12, jx + jw - 6, 300 - jh + 4, 5, C("#A96B3F"), 0.5)
    # hanging lamp, upper left
    cv.capsule((150, 0), (150, 108), 4, C("#8A532E"))
    cv.soft(150, 168, 120, 105, C("#FFD98A"), 0.5)
    cv.polygon([(92, 168), (208, 168), (178, 104), (122, 104)], C("#E8836B"))
    cv.ellipse(150, 170, 58, 13, C("#C65F45"))
    cv.ellipse(150, 176, 30, 16, C("#FFE3A3"))
    # counter
    cv.vgrad(0, 880, 1024, 1024, C("#A96B3F"), C("#8A532E"))
    cv.rect(0, 880, 1024, 892, C("#C98A52"))
    for gy in (930, 972):
        cv.capsule((0, gy), (1024, gy - 6), 2.5, C("#7A4A28"), 0.45)
    # contact shadow
    cv.soft(512, 922, 265, 34, C("#5E3A1E"), 0.55)
    cv.soft(200, 928, 150, 26, C("#5E3A1E"), 0.45)

    # --- spilled flour sack, left foreground (one prop) ---
    sack = smooth_closed([(118, 742), (196, 706), (268, 736), (292, 828),
                          (272, 922), (150, 928), (102, 850)], 8)
    cv.polygon([(x + 5, y + 7) for x, y in sack], C("#8A6A42"))
    cv.polygon(sack, C("#D9B98C"))
    cv.polygon(smooth_closed([(122, 752), (150, 716), (248, 712), (276, 750),
                              (252, 776), (146, 778)], 6), C("#C4A06E"))  # folded rim
    cv.ellipse(198, 740, 62, 24, C("#B8935E"))          # open mouth
    cv.ellipse(198, 736, 50, 18, flour)                  # flour inside
    cv.ellipse(198, 724, 28, 13, flour)
    cv.soft(258, 842, 34, 82, C("#B8935E"), 0.5)         # cloth side shade
    cv.capsule((140, 786), (132, 900), 3, C("#B8935E"), 0.7)  # seam
    cv.ellipse(196, 838, 42, 42, C("#C4A06E"), 0.8)      # label, no text
    cv.ellipse(196, 838, 30, 30, C("#E8D2A8"), 0.9)
    cv.ellipse(310, 918, 92, 24, flour)                  # spill mound
    cv.ellipse(268, 904, 56, 20, flour)
    speckle(cv, 210, 860, 420, 945, 60, flour, 4)

    # --- robot legs + shoes (wide proud stance, one tiptoe) ---
    cv.capsule((462, 830), (438, 892), 25, C("#4E9484"))
    cv.capsule((562, 830), (596, 878), 25, C("#4E9484"))
    cv.rrect(384, 884, 492, 924, 20, C("#E8836B"))       # left shoe flat
    cv.rrect(384, 884, 492, 902, 16, C("#F09A82"))
    cv.polygon(smooth_closed([(552, 884), (636, 862), (668, 884), (640, 912), (566, 910)], 6),
               C("#E8836B"))                             # right tiptoe shoe
    cv.ellipse(612, 878, 34, 12, C("#F09A82"), 0.9)

    # --- body + apron ---
    cv.rrect(392, 640, 632, 856, 58, C("#4E9484"))
    cv.rrect(392, 640, 632, 856, 58, C("#7FC8BC"))
    cv.ellipse(452, 700, 70, 60, C("#A8E0D2"), 0.55)
    cv.rrect(422, 662, 602, 848, 34, C("#FFF3E0"))       # apron
    cv.capsule((446, 662), (470, 632), 9, C("#E8836B"))  # straps
    cv.capsule((578, 662), (554, 632), 9, C("#E8836B"))
    cv.rrect(422, 742, 602, 758, 6, C("#E8836B"), 0.85)  # waist tie
    cv.polygon([(462, 648), (562, 648), (512, 706)], C("#E8836B"))  # neckerchief
    cv.ellipse(512, 652, 16, 13, C("#C65F45"))
    cv.rrect(472, 772, 552, 828, 12, C("#F2DFC2"))       # apron pocket
    cv.rrect(472, 772, 552, 788, 8, C("#E8CCA4"))
    splat(cv, 504, 806, 1.25, C("#E3CBA6"), 0.9)
    splat(cv, 500, 800, 1.25, flour, 0.95)               # big flour dust on apron
    splat(cv, 562, 706, 0.62, flour, 0.9)
    speckle(cv, 432, 672, 592, 842, 46, flour, 4)

    # --- arms: shoulders up outside the head to the board ---
    arm = C("#5FA99A"); arm_hi = C("#8FD0C2")
    for pts in [[(398, 692), (318, 560), (292, 430), (300, 352)],
                [(626, 692), (706, 566), (730, 452), (724, 368)]]:
        cv.polyline(pts, 31, C("#3E7A6C"))
        cv.polyline(pts, 26, arm)
        cv.polyline([(x - 7, y - 4) for x, y in pts], 9, arm_hi, 0.8)

    # --- antenna, tilted left clear of the board ---
    cv.capsule((408, 370), (266, 272), 9, C("#4E9484"))
    cv.soft(258, 264, 42, 42, C("#FFC24D"), 0.5)
    cv.ellipse(258, 264, 23, 23, C("#FFC24D"))
    cv.ellipse(250, 256, 8, 8, C("#FFE3A3"))

    # --- head ---
    cv.ellipse(322, 508, 30, 46, C("#4E9484"))           # ear caps
    cv.ellipse(702, 508, 30, 46, C("#4E9484"))
    cv.ellipse(322, 508, 16, 30, C("#E8836B"))
    cv.ellipse(702, 508, 16, 30, C("#E8836B"))
    cv.rrect(322, 360, 702, 650, 96, C("#4E9484"))
    cv.rrect(330, 366, 694, 644, 92, C("#7FC8BC"))
    cv.ellipse(430, 420, 120, 52, C("#A8E0D2"), 0.65)    # enamel highlight
    # visor
    cv.rrect(372, 420, 652, 600, 78, C("#17100C"))
    cv.rrect(380, 427, 644, 594, 72, C("#2B211C"))
    cv.ellipse(462, 458, 105, 30, C("#57443A"), 0.55)    # glass sheen
    # left eye: big, glowing, gazing up at the loaf
    cv.soft(452, 505, 58, 58, C("#FFC24D"), 0.65)
    cv.ellipse(452, 505, 36, 40, C("#FFC24D"))
    cv.ellipse(452, 500, 27, 31, C("#FFE3A3"))
    cv.ellipse(458, 490, 13, 15, C("#3A2410"))           # pupil up-right
    cv.ellipse(463, 483, 5, 5, C("#FFFFFF"))
    # right eye: proud squint crescent
    cv.arc(578, 512, 34, 26, 195, 345, 11, C("#FFC24D"))
    cv.arc(578, 512, 34, 26, 210, 330, 5, C("#FFE3A3"))
    # open smile + tongue
    cv.ellipse(512, 560, 38, 26, C("#17100C"))
    cv.ellipse(512, 574, 23, 13, C("#F28B82"))
    cv.arc(512, 552, 34, 26, 25, 155, 6, C("#FFE3A3"), 0.0)
    # blush
    cv.soft(402, 562, 30, 18, C("#F2A18A"), 0.85)
    cv.soft(622, 562, 30, 18, C("#F2A18A"), 0.85)
    # flour on face: forehead splat + cheek + speckle
    splat(cv, 392, 398, 0.85, flour, 0.96)
    splat(cv, 636, 612, 0.62, flour, 0.92)
    speckle(cv, 345, 380, 680, 635, 34, flour, 3.6)
    # chin shadow under head
    cv.soft(512, 652, 130, 20, C("#3E7A6C"), 0.4)

    # --- board, tilted, left up / right down ---
    board = rot_rect(520, 318, 548, 52, 7, 24)
    cv.polygon([(x, y + 10) for x, y in board], C("#7A4A28"))
    cv.polygon(board, C("#C98A52"))
    cv.polygon(rot_rect(520, 310, 548, 34, 7, 16), C("#DCA468"))
    for off in (-12, 2, 14):
        a = math.radians(7)
        p1 = (520 - 240 * math.cos(a), 318 + off - 240 * math.sin(a))
        p2 = (520 + 240 * math.cos(a), 318 + off + 240 * math.sin(a))
        cv.capsule(p1, p2, 2.2, C("#9C6535"), 0.55)

    # --- the lopsided loaf: tall left, sagging right past the board ---
    loaf_pts = [(318, 302), (332, 214), (398, 148), (462, 132), (552, 150),
                (640, 192), (706, 244), (762, 308), (798, 392), (772, 438),
                (726, 408), (688, 348), (612, 326), (486, 326), (386, 324)]
    loaf = smooth_closed(loaf_pts, 12)
    cv.polygon([(x + 4, y + 8) for x, y in loaf], C("#8A532E"))
    cv.polygon(loaf, C("#D99A4E"))
    cv.soft(452, 196, 118, 52, C("#EFC078"), 0.38)       # crust highlight
    cv.soft(742, 386, 40, 52, C("#A96A2E"), 0.55)        # droop shade
    cv.soft(660, 300, 66, 44, C("#A96A2E"), 0.4)         # sag shadow
    cv.ellipse(430, 306, 130, 22, C("#A96A2E"), 0.35)    # base shade
    # scoring slashes
    for sx, sy, ex, ey in [(382, 238, 452, 196), (452, 262, 532, 214), (532, 282, 606, 240)]:
        mid = ((sx + ex) / 2, (sy + ey) / 2 - 7)
        cv.polyline([(sx, sy + 5), (mid[0], mid[1] + 5), (ex, ey + 5)], 8, C("#B87A34"), joints=False)
        cv.polyline([(sx, sy), mid, (ex, ey)], 7, C("#F7E3BC"), joints=False)
    # flour dusting on crust
    cv.soft(470, 158, 105, 30, flour, 0.75)
    cv.soft(620, 216, 70, 24, flour, 0.6)
    speckle(cv, 350, 150, 720, 330, 42, flour, 3.4, 0.75)
    # steam curls
    for sx in (438, 548):
        pts = [(sx + 15 * math.sin(i / 4.2), 120 - i * 6) for i in range(12)]
        cv.polyline(pts, 4, C("#FFFFFF"), 0.42, joints=False)

    # --- mitts gripping the board front ---
    for hx, hy in [(300, 352), (724, 368)]:
        cv.ellipse(hx, hy, 34, 30, C("#3E7A6C"))
        cv.ellipse(hx, hy - 4, 30, 26, C("#7FC8BC"))
        for fx in (-18, 0, 18):
            cv.capsule((hx + fx, hy - 22), (hx + fx, hy + 6), 8, C("#5FA99A"))
        speckle(cv, hx - 26, hy - 24, hx + 26, hy + 18, 8, flour, 3)

    # --- flour cloud puffs around (never over face/loaf) ---
    for cx, cy, rx, ry in [(268, 470, 62, 44), (756, 486, 66, 46), (250, 640, 54, 40),
                           (778, 660, 58, 42), (330, 806, 48, 34), (712, 816, 52, 36),
                           (196, 560, 44, 34)]:
        cv.soft(cx, cy, rx, ry, flour, 0.26)
    speckle(cv, 180, 380, 850, 880, 70, flour, 3.2, 0.65)

    # --- warm vignette ---
    for i in range(26):
        a = 0.09 * (1 - i / 26)
        cv.rect(0, i * 3, 1024, i * 3 + 3, C("#7A4A28"), a)
        cv.rect(0, 1024 - i * 3 - 3, 1024, 1024 - i * 3, C("#7A4A28"), a)
        cv.rect(i * 3, 0, i * 3 + 3, 1024, C("#7A4A28"), a)
        cv.rect(1024 - i * 3 - 3, 0, 1024 - i * 3, 1024, C("#7A4A28"), a)
    return cv


def downsample(cv):
    out = bytearray(1024 * 1024 * 3)
    px = cv.px
    for y in range(1024):
        r0 = (2 * y) * W * 3; r1 = r0 + W * 3
        o = y * 1024 * 3
        for x in range(1024):
            i0 = r0 + x * 6; i1 = r1 + x * 6
            out[o] = (px[i0] + px[i0 + 3] + px[i1] + px[i1 + 3] + 2) >> 2
            out[o + 1] = (px[i0 + 1] + px[i0 + 4] + px[i1 + 1] + px[i1 + 4] + 2) >> 2
            out[o + 2] = (px[i0 + 2] + px[i0 + 5] + px[i1 + 2] + px[i1 + 5] + 2) >> 2
            o += 3
    return bytes(out)


def png_bytes(rgb):
    raw = bytearray()
    stride = 1024 * 3
    prev = bytes(stride)
    for y in range(1024):
        row = rgb[y * stride:(y + 1) * stride]
        # pick cheaper of Sub / Up by signed-byte magnitude
        sub = bytearray(stride); up = bytearray(stride)
        for i in range(stride):
            left = row[i - 3] if i >= 3 else 0
            sub[i] = (row[i] - left) & 0xFF
            up[i] = (row[i] - prev[i]) & 0xFF
        score = lambda b: sum(v if v < 128 else 256 - v for v in b[::7])
        if score(sub) <= score(up):
            raw.append(1); raw += sub
        else:
            raw.append(2); raw += up
        prev = row

    def chunk(tag, data):
        return (struct.pack(">I", len(data)) + tag + data +
                struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF))

    ihdr = struct.pack(">IIBBBBB", 1024, 1024, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) +
            chunk(b"IDAT", zlib.compress(bytes(raw), 9)) + chunk(b"IEND", b""))


def output_path():
    env = os.environ.get("ENTRY_OUT")
    if env:
        if env.lower().endswith((".png", ".jpg", ".jpeg")):
            return env
        os.makedirs(env, exist_ok=True)
        return os.path.join(env, "entry.png")
    if os.path.isdir("/output") or os.access("/", os.W_OK):
        try:
            os.makedirs("/output", exist_ok=True)
            return "/output/entry.png"
        except OSError:
            pass
    return os.path.join(os.getcwd(), "entry.png")


def main():
    data = png_bytes(downsample(draw()))
    path = output_path()
    parent = os.path.dirname(os.path.abspath(path))
    os.makedirs(parent, exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(data)


if __name__ == "__main__":
    main()
