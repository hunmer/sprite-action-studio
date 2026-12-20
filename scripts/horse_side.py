"""Side raster and shared equine gait solver for build_horse.py."""

from math import sin, cos, pi, hypot
from PIL import Image, ImageDraw, ImageChops
import build_quad_semantic as quad

N = 12
INK = "#201522"
deep = "#482334"
lo = "#713137"
mid = "#a04830"
bay = "#c66538"
hi = "#e9914b"
sun = "#ffc275"
hair = "#322032"
glint = "#563047"
silk = "#82505a"
white = "#fff1cf"
cream = "#e4bc94"
slate = "#786276"


def pt(p):
    return tuple(round(j) for j in p)


def add(p, x, y):
    return p[0] + x, p[1] + y


def mix(a, b, f):
    return tuple(x + (y - x) * f for x, y in zip(a, b))


def ik(a, b, l1, l2, bend):
    j, _ = quad.solve_2bone_ik_yz((0, -a[1], a[0]), (0, -b[1], b[0]), l1, l2, bend)
    return j[2], -j[1]


def stamp(img, colour=INK):
    mask = img.getchannel("A")
    ed = Image.new("L", img.size)
    for dx, dy in [(1, 0), (-1, 0), (0, 1), (0, -1)]:
        ed = ImageChops.lighter(ed, ImageChops.offset(mask, dx, dy))
    res = Image.new("RGBA", img.size, colour)
    res.putalpha(ed)
    res.alpha_composite(img)
    return res


def leg_color(front, near, sem):
    if sem:
        return (
            ("#bc4480" if near else "#792f5b")
            if front
            else ("#344fa4" if near else "#273664")
        )
    return "#502737" if near else "#332035"


def frame(kind, i, mode="coat"):
    fast = kind == "run"
    a = 2 * pi * i / N
    sem = mode == "guide"
    out = Image.new("RGBA", (64, 64))
    joints = {}
    support = []

    def layer():
        nonlocal im, pen
        im = Image.new("RGBA", (64, 64))
        pen = ImageDraw.Draw(im)

    def finish(edge=INK):
        out.alpha_composite(stamp(im, edge))

    im = pen = None

    def poly(c, *coords):
        pen.polygon([pt(p) for p in coords], c)

    def line(c, *coords, w=1):
        pen.line([pt(p) for p in coords], c, width=w, joint="curve")

    def dot(c, p):
        pen.point(pt(p), c)

    def oval(c, p, w, h):
        pen.ellipse([pt(add(p, -w, -h)), pt(add(p, w, h))], c)

    def bone(c, p, q, r, s):
        dx = q[0] - p[0]
        dy = q[1] - p[1]
        ln = max(0.001, hypot(dx, dy))
        nx, ny = dy / ln, -dx / ln
        poly(
            c,
            add(p, r * nx, r * ny),
            add(q, s * nx, s * ny),
            add(q, -s * nx, -s * ny),
            add(p, -r * nx, -r * ny),
        )

    if kind == "idle":
        dy = 0
        pitch = 0
        lift = round(-1.1 * cos(a))
    elif fast:
        dy = [-2, -1, 0, 0, 0, 1, 2, 2, 1, 0, -1, -2][i]
        pitch = [-1, -2, -2, -1, 0, 1, 1, 2, 2, 1, 0, -1][i]
        lift = [1, 1, 0, 0, 0, 0, 1, 1, 0, -1, -2, -1][i]
    else:
        dy = round(0.63 * sin(2 * a))
        pitch = 0
        lift = round(0.53 * sin(2 * a - 1.95))
    rump = (21, 28 + dy - round(pitch * 0.55))
    chest = (39, 28 + dy + round(pitch * 0.55))
    poll = (49 + (2 if fast else 0), 15 + dy + pitch + lift + (2 if fast else 0))

    def leg(front, near):
        key = ("front" if front else "hind") + ("_near" if near else "_far")
        root = chest if front else rump
        if kind == "idle":
            dx = (2 if front else -2) * (1 if near else -1)
            h = fold = 0
        elif not fast:
            # Same RR -> RF -> LR -> LF contact order as 64px_quad_shiba.
            p = (i - (3 if front else 0) - (0 if near else 6)) % N
            dx = [7, 5, 3, 1, -1, -3, -5, -7, -7, -4, 1, 6][p]
            h = [0, 0, 0, 0, 0, 0, 0, 0, 2, 5, 5, 2][p]
            fold = [0, 0, 0, 0, 0, 0, 0, 0, 0.45, 0.97, 0.8, 0.22][p]
        else:
            p = (i - ((6 if near else 4) if front else (1 if near else 0))) % N
            if front:
                dx = [12, 6, 0, -6, -10, -11, -8, -4, 1, 7, 12, 15][p]
                h = [0, 0, 0, 0, 3, 7, 11, 13, 13, 10, 7, 4][p]
                fold = [0, 0, 0, 0, 0.18, 0.48, 0.9, 1, 0.96, 0.72, 0.33, 0.08][p]
            else:
                dx = [10, 4, -2, -8, -13, -15, -13, -9, -4, 2, 8, 12][p]
                h = [0, 0, 0, 0, 4, 8, 10, 10, 9, 8, 6, 3][p]
                fold = [0, 0, 0, 0, 0.16, 0.4, 0.7, 0.95, 1, 0.8, 0.45, 0.15][p]
        if h == 0:
            support.append(key)
        toe = (root[0] + dx, 50 - h)
        ankle = add(toe, -1 + fold * 2, -2)
        if front:
            elbow = add(root, -1.7 + dx * 0.26, 5.8 - fold * 2.6)
            straight = mix(elbow, ankle, 0.48)
            bent = ik(elbow, ankle, 7.6, 7.7, 1)
            knee = mix(straight, bent, fold)
            if fold > 0.6 and knee[1] < elbow[1] + 1:
                knee = add(knee, 0, 1)
        else:
            elbow = add(root, 2.5 + dx * 0.38, 5.9 - fold * 2.4)
            knee = ik(elbow, ankle, 8.1, 7.5, -1)
            knee = mix(mix(elbow, ankle, 0.47), knee, 0.80)
        joints[key] = [pt(x) for x in (root, elbow, knee, ankle, toe)]
        layer()
        c = (bay if near else lo) if not sem else leg_color(front, near, True)
        shade = mid if near else deep
        bone(c, root, elbow, 3.1 if front else 4.1, 1.8)
        oval(c, elbow, 1.8, 1.7)
        bone(c, elbow, knee, 1.55, 1)
        oval(c, knee, 1.1, 1.2)
        bone(c, knee, ankle, 0.82, 0.78)
        line(c, ankle, toe, w=2)
        distal = leg_color(front, near, sem)
        bone(distal, knee, ankle, 0.82, 0.78)
        line(distal, ankle, toe, w=2)
        if not sem:
            line(shade, add(elbow, -1, -1), add(knee, -1, 0))
            line(deep if near else hair, knee, ankle, w=2)
            if near:
                line(hi, add(elbow, 1, -1), mix(elbow, knee, 0.6))
                line(deep, mix(knee, ankle, 0.63 if front else 0.4), ankle, toe, w=2)
                dot(glint, add(ankle, 1, 0))
            else:
                line(hair, ankle, toe)
        line(c if sem else hair, add(toe, -1, 0), add(toe, 1, 0))
        if not sem:
            dot(glint if near else hair, add(toe, 1, 0))
        finish("#000000" if sem else INK)

    def tail():
        layer()
        p = add(rump, -5, -3)
        if fast:
            coords = [(0, 0), (-4, 0), (-7, 2), (-10, 2), (-13, 3), (-14, 2)]
        else:
            coords = [(0, 0), (-4, 2), (-6, 7), (-7, 12), (-8, 16), (-11, 18)]
        path = [
            add(
                p,
                x + (0 if fast else sin(a - j * 0.63) * j * 0.30),
                y + sin(a - j * 0.78) * j * (0.50 if fast else 0.21),
            )
            for j, (x, y) in enumerate(coords)
        ]
        if kind == "idle":
            path = [
                add(
                    p,
                    dx + sin(a - j * 0.32) * j * 0.62,
                    dy + sin(a - j * 0.62) * j * 0.18,
                )
                for j, (dx, dy) in enumerate(coords)
            ]
        c = quad.SEM_PELVIS if sem else hair
        for j in range(5):
            bone(
                c,
                path[j],
                path[j + 1],
                [1.6, 2, 2.2, 2.5, 1.5][j],
                [2, 2.2, 2.5, 1.5, 0][j],
            )
        line(c, path[2], add(path[3], 0, 3), add(path[4], 0, 3), w=2)
        if not sem:
            line(
                glint,
                path[0],
                add(path[1], 0, -1),
                add(path[2], 0, -1),
                path[3],
                path[4],
            )
            line(INK, add(path[1], 1, 1), add(path[2], 1, 1), add(path[3], 1, 1))
        finish("#000000" if sem else INK)

    def barrel():
        layer()
        r = rump
        c = chest
        P = lambda x, y: add(r, x, y)
        Q = lambda x, y: add(c, x, y)
        base = quad.SEM_TORSO if sem else mid
        poly(
            base,
            P(-3, -5),
            P(0, -6),
            P(6, -5),
            Q(-6, -5),
            Q(-2, -7),
            Q(4, -5),
            Q(6, -1),
            Q(4, 4),
            Q(0, 6),
            Q(-7, 7),
            P(7, 6),
            P(0, 4),
            P(-4, 4),
        )
        oval(quad.SEM_PELVIS if sem else bay, r, 6.6, 6.5)
        oval(base, c, 6, 6)
        if not sem:
            poly(
                lo,
                P(0, 1),
                P(7, 3),
                Q(-4, 3),
                Q(3, 0),
                Q(3, 4),
                Q(-1, 6),
                Q(-7, 7),
                P(7, 6),
                P(0, 4),
            )
            poly(
                bay,
                P(1, -5),
                P(7, -4),
                Q(-4, -5),
                Q(-1, -6),
                Q(2, -3),
                Q(-4, 1),
                P(8, 3),
                P(1, 0),
            )
            poly(
                hi,
                P(-5, -3),
                P(-3, -5),
                P(1, -6),
                P(4, -4),
                P(1, -4),
                P(-2, -2),
                P(-4, -1),
            )
            line(sun, P(-3, -5), P(0, -6))
            line(hi, P(5, -4), Q(-5, -4))
            poly(
                mid,
                P(-6, 1),
                P(-4, 2),
                P(-1, 1),
                P(1, -1),
                P(5, -1),
                P(3, 3),
                P(0, 5),
                P(-4, 4),
            )
            line(lo, P(4, 0), P(2, 3), P(1, 5))
            poly(bay, Q(-4, -3), Q(1, -5), Q(5, -2), Q(4, 2), Q(1, 5), Q(-2, 3))
            poly(hi, Q(0, -4), Q(4, -3), Q(4, 0), Q(1, 2), Q(2, -1))
        finish("#000000" if sem else INK)

    tail()
    leg(False, False)
    leg(True, False)
    barrel()
    leg(False, True)
    leg(True, True)
    # Blend the shoulders into the barrel without obscuring the elbows.
    if not sem:
        pen = ImageDraw.Draw(out)
        for root, rad in [(rump, 4), (chest, 3)]:
            oval(bay, root, rad + 1, rad + 1)
            oval(mid, add(root, -1, 2), rad, rad - 1)
            line(hi, add(root, -rad, -1), add(root, -2, -3), add(root, 1, -3))
            dot(sun, add(root, -2, -3))
    layer()
    C = lambda x, y: add(chest, x, y)
    H = lambda x, y: add(poll, x, y)
    neck = quad.SEM_TORSO if sem else bay
    poly(
        neck,
        C(-4, -5),
        C(0, -9),
        H(-4, -1),
        H(-1, -3),
        H(2, 1),
        H(0, 6),
        C(6, 0),
        C(2, 0),
    )
    if not sem:
        poly(mid, C(-2, -5), H(-2, 0), H(0, 4), C(4, -1), C(3, 1))
        poly(hi, C(1, -6), H(-3, 0), H(-1, -1), C(2, -4))
        line(lo, H(0, 4), C(5, -2))
    # mane
    dark = quad.SEM_TORSO if sem else hair
    shift = round(sin(a) * 1.1)
    poly(
        dark,
        H(1, -2),
        H(-4, -3),
        H(-8, -1),
        C(-7, -7 + shift),
        C(-10, -6 + shift),
        C(-4, -6),
        C(-7, -4),
        C(0, -6),
        H(-4, 3),
    )
    if not sem:
        line(glint, H(-2, -2), H(-6, -1), C(-5, -7 + shift))
        line(INK, H(-3, 0), C(-3, -6))
        dot(silk, H(-4, -2))
    finish("#000000" if sem else INK)
    # remove seam at base of neck
    pen = ImageDraw.Draw(out)
    poly(neck, C(-1, -5), C(2, -6), C(5, -3), C(4, 0), C(1, 2), C(-3, -2))
    if not sem:
        line(hi, C(2, -5), C(4, -3), C(3, -1))
        line(mid, C(0, -3), C(1, 0), C(0, 2))
    layer()
    base = quad.SEM_HEAD if sem else bay
    poly(
        base,
        H(-3, -1),
        H(-4 - (kind == "idle" and i in [7, 8]), -6),
        H(-1, -4),
        H(0, -2),
    )
    poly(base, H(0, -1), H(2, -6), H(3, -4), H(2, -1))
    poly(
        base,
        H(-3, -1),
        H(2, -2),
        H(5, 0),
        H(6, 2),
        H(10, 6),
        H(9, 9),
        H(7, 9),
        H(3, 6),
        H(0, 6),
        H(-3, 4),
    )
    poly(
        quad.SEM_FACE if sem else deep,
        H(6, 5),
        H(9, 5),
        H(10, 6),
        H(9, 9),
        H(7, 9),
        H(5, 7),
    )
    if not sem:
        poly(mid, H(-3, 1), H(0, 4), H(3, 4), H(5, 5), H(4, 6), H(0, 6), H(-3, 4))
        line(lo, H(-3, -4), H(-2, -2))
        line(hi, H(-2, 0), H(1, -1), H(4, 0))
        poly(white, H(4, 0), H(5, 0), H(6, 2), H(9, 5), H(7, 5), H(5, 3))
        line(cream, H(7, 5), H(9, 6))
        line(INK, H(9, 8), H(7, 8))
        dot(INK, H(9, 6))
        dot(hi, H(0, 3))
        poly(hair, H(-1, -2), H(3, -2), H(5, -1), H(2, 0), H(0, -1))
    if kind == "idle" and i == 8:
        line(lo if not sem else INK, H(2, 3), H(4, 3))
    else:
        dot(INK, H(3, 2))
        dot(INK, H(2, 2))
    if not sem:
        dot(sun, H(2, 1))
    finish("#000000" if sem else INK)
    return out, dict(contacts=support, legs=joints, poll=pt(poll))
