"""Horse walk, gallop and idle: project the side rig into the studio's eight views."""

from pathlib import Path
import json, math
from PIL import Image, ImageDraw, ImageOps
import horse_side as horse
from horse_side import (
    INK,
    deep,
    lo,
    mid,
    bay,
    hi,
    sun,
    hair,
    glint,
    silk,
    white,
    cream,
    pt,
    add,
    mix,
    stamp,
    leg_color,
)
import build_quad_semantic as q

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "outputs/workshop/horse_8dir"
DIRS = ["s", "se", "e", "ne", "n", "nw", "w", "sw"]
LABELS = ["正面", "右前", "右侧", "右后", "背面", "左后", "左侧", "左前"]
KINDS = {"idle": ("待机", 6), "walk": ("步行", 12), "run": ("奔跑", 20)}
N = 12


def draw(kind, i, d, sem=False):
    if d > 4:
        return ImageOps.mirror(draw(kind, i, 8 - d, sem))
    side, m = horse.frame(kind, i, "guide" if sem else "coat")
    if d == 2:
        return side
    back = d >= 3
    diag = d in (1, 3)
    ang = math.pi * d / 4
    sn, cs = math.sin(ang), math.cos(ang)
    phase = 2 * math.pi * i / N
    fast = kind == "run"
    still = kind == "idle"

    def proj(p, lat=0):
        x, y = p
        z = x - 30
        return (
            31.5 + sn * z - cs * lat,
            51 - (51 - y) * 0.96 + 0.32 * (cs * z + sn * lat),
        )

    out = Image.new("RGBA", (64, 64))
    im = pen = None

    def start():
        nonlocal im, pen
        im = Image.new("RGBA", (64, 64))
        pen = ImageDraw.Draw(im)

    edge = ("#e60000" if back else "#000000") if sem else INK

    def end():
        out.alpha_composite(stamp(im, edge))

    def poly(c, *points):
        pen.polygon([pt(p) for p in points], c)

    def line(c, *points, w=1):
        pen.line([pt(p) for p in points], c, width=w, joint="curve")

    def dot(c, p):
        pen.point(pt(p), c)

    def oval(c, p, rx, ry):
        x, y = pt(p)
        pen.ellipse((x - rx, y - ry, x + rx, y + ry), c)

    def taper(c, p, t, r1, r2):
        dx = t[0] - p[0]
        dy = t[1] - p[1]
        l = max(0.01, math.hypot(dx, dy))
        x, y = dy / l, -dx / l
        poly(
            c,
            add(p, r1 * x, r1 * y),
            add(t, r2 * x, r2 * y),
            add(t, -r2 * x, -r2 * y),
            add(p, -r1 * x, -r1 * y),
        )
        line(c, p, t)

    def at(p):
        return lambda x, y: add(p, x, y)

    legs = m["legs"]
    r = legs["hind_near"][0]
    c = legs["front_near"][0]
    R, C = at(pt(proj(r))), at(pt(proj(c)))
    h = pt(proj(m["poll"]))
    if not diag:
        if still:
            h = add(h, round(0.8 * math.sin(phase)), 0)
        if back:
            h = add(h, 0, 2)
    H = at(h)
    torso = q.SEM_TORSO if sem else bay
    rump = q.SEM_PELVIS if sem else bay
    dark = q.SEM_PELVIS if sem else hair

    def limb(key):
        front = key.startswith("front")
        near = key.endswith("near")
        lat = (3.8 if front else 4.3) * (1 if near else -1)
        if not diag:
            near_silhouette = front != back
            lat = (1 if near else -1) * (5.0 if near_silhouette else 2.25)
        raw = legs[key]
        points = [proj(p, lat) for p in raw]
        if not diag:
            sign = 1 if (near == back) else -1
            fold = min(1, (50 - raw[-1][1]) / 6)
            points[2] = add(points[2], sign * fold, 0)
            if not near_silhouette:
                points = [add(p, 0, 2) for p in points]
        root, elbow, knee, ankle, toe = points
        visible = near if diag else front != back
        col = leg_color(front, visible, sem)
        top = col if sem else (mid if visible else lo)
        start()
        taper(top, root, elbow, 2.8 if front else 3.3, 1.65)
        oval(top, elbow, 2, 2)
        taper(top, elbow, knee, 1.5, 0.94)
        taper(col, knee, ankle, 1, 0.78)
        oval(col, knee, 1, 1)
        line(col, ankle, toe, w=2)
        line(col if sem else hair, add(toe, -1, 0), add(toe, 1, 0))
        if not sem:
            line(lo if visible else deep, add(elbow, -1, 0), add(knee, -1, 0))
            if visible:
                line(bay, add(elbow, 1, -1), mix(elbow, knee, 0.54))
                dot(glint, add(toe, 1, 0))
            else:
                line(INK, ankle, toe)
        end()

    def barrel():
        start()
        taper(torso, R(0, 0), C(0, 0), 6.4, 6.4)
        oval(torso, mix(R(0, 0), C(0, 0), 0.5), 8, 7)
        if not sem and diag:
            taper(mid, R(0, 3), C(0, 3), 3, 3)
            line(hi, R(0, -5), C(0, -6))

        def haunch():
            oval(rump, R(0, 0), 7, 7)
            if not sem:
                poly(
                    mid,
                    R(-7, -1),
                    R(-4, 1),
                    R(0, 2),
                    R(5, -1),
                    R(6, 3),
                    R(4, 5),
                    R(1, 6),
                    R(-4, 5),
                    R(-6, 3),
                )
                line(hi, R(-5, -3), R(-3, -5), R(0, -6), R(3, -5), w=2)
                line(sun, R(-3, -5), R(-1, -6))
                line(lo, R(-4, 4), R(-1, 6), R(3, 5))
                if back:
                    line(hi, R(3, -4), R(5, -2), R(5, 0))

        def shoulder():
            oval(torso, C(0, 0), 7, 7)
            if not sem:
                poly(
                    mid,
                    C(-6, -2),
                    C(-4, 1),
                    C(1, 3),
                    C(5, 0),
                    C(6, 3),
                    C(3, 5),
                    C(0, 6),
                    C(-4, 4),
                    C(-6, 2),
                )
                line(hi, C(1, -5), C(4, -4), C(5, -1), w=2)
                line(lo, C(-4, 3), C(-1, 5), C(2, 5))

        if back:
            shoulder()
            haunch()
        else:
            haunch()
            shoulder()
        end()

    def tail():
        start()
        pts = []
        for j in range(7):
            x = 15 - j * (2.45 if fast else 1.42)
            y = (
                r[1]
                - 3
                + (j * 0.68 if fast else j * 2.94)
                + math.sin(phase - 0.64 * j) * j * 0.29
            )
            lat = math.sin(phase - j * 0.48) * j * (0.48 if fast else 0.68)
            if not diag and fast:
                y += j * 1.25
            if not diag and not back:
                lat = math.sin(phase - 0.28 * j) * j * 1.66
                y += j * 0.52
            if not diag and back:
                lat *= 1.45
            pts.append(proj((x, y), lat))
        col = dark
        for j in range(6):
            taper(
                col,
                pts[j],
                pts[j + 1],
                [1, 2, 2, 2.3, 2, 1.3][j],
                [2, 2, 2.3, 2, 1.3, 0][j],
            )
        line(col, pts[3], add(pts[4], 2, 2), add(pts[5], 1, 3), w=2)
        if not sem:
            line(glint, *[add(p, 1, -1) for p in pts[:5]])
            line(INK, *pts[1:5])
            dot(silk, pts[1])
        end()

    def neck():
        start()
        taper(torso, C(0, 0), H(0, 1), 5.6, 3.8)
        oval(torso, H(-1, 2), 4, 4)
        if not sem:
            taper(mid, C(0, 1), H(0, 3), 2.4, 2)
            line(hi, C(4, -2), H(3, 2), w=2)
            line(lo, C(-2, -1), H(-2, 3))
        if diag or back:
            x = -3 if diag else 0
            mane = q.SEM_TORSO if sem else hair
            A = H(x, -2)
            B = C(x - 1 if diag else x, -3)
            offset = round(math.sin(phase))
            poly(
                mane,
                A,
                add(A, -3, 1),
                add(B, -4, offset),
                add(B, -1, 0),
                add(B, -3, 2),
                add(B, 1, 1),
                add(A, 2, 1),
            )
            if not sem:
                line(glint, add(A, -1, 0), add(B, -3, offset))
                line(INK, A, add(B, 0, 1))
        end()

    def head():
        start()
        horsehead = q.SEM_HEAD if sem else bay
        snout = q.SEM_FACE if sem else deep
        base = H(0, 0)
        # The visible eye and blaze are on the front half of the head.
        for sign in [-1, 1]:
            x = sign * 3 if not diag else (-3 if sign < 0 else 1)
            tip = H(x + sign * (2 if still and i in (7, 8) else 1), -5)
            if still and sign == 1 and i in [2, 3]:
                tip = add(tip, 1, 1)
            poly(horsehead, H(x - 1, 0), tip, H(x + 1, -3), H(x + 1, 1))
            if not sem:
                line(lo, H(x, -1), H(x, -3))
        if diag:
            poly(
                horsehead,
                H(-3, -1),
                H(2, -2),
                H(4, 0),
                H(5, 3),
                H(8, 7 if not back else 3),
                H(7, 10 if not back else 6),
                H(3, 8 if not back else 5),
                H(-2, 5),
                H(-4, 2),
            )
            if not back:
                poly(snout, H(4, 6), H(7, 6), H(8, 7), H(7, 10), H(4, 10), H(3, 8))
                if not sem:
                    poly(mid, H(-3, 1), H(2, 4), H(3, 6), H(-1, 5))
                    line(hi, H(-2, 0), H(1, -1), H(3, 0))
                    line(white, H(3, 0), H(6, 5), H(6, 6), w=2)
                    line(INK, H(5, 9), H(7, 9))
                    dot(INK, H(7, 7))
                    dot(cream, H(5, 7))
                line(INK, H(1, 2), H(2, 2))
                if not sem:
                    dot(sun, H(1, 1))
            elif not sem:
                line(mid, H(3, 1), H(6, 4), w=2)
                line(deep, H(6, 5), H(7, 5))
                line(hi, H(1, -1), H(3, 0))
                poly(hair, H(-3, -2), H(0, -1), H(0, 3), H(-4, 5), H(-4, 1))
                line(glint, H(-2, -1), H(-3, 3))
        else:
            oval(horsehead, H(0, 2), 5, 5)
            if back:
                if not sem:
                    line(hi, H(-4, 2), H(-2, -1), H(1, -2))
                    poly(
                        hair, H(-2, -2), H(2, -1), H(2, 3), H(4, 7), H(-2, 6), H(-3, 3)
                    )
                    line(glint, H(0, -2), H(-1, 2), H(1, 6))
            else:
                poly(horsehead, H(-4, 4), H(4, 4), H(3, 9), H(-3, 9))
                oval(snout, H(0, 10), 3, 2)
                if not sem:
                    line(white, H(0, 0), H(0, 8), w=2)
                    line(hi, H(-3, 0), H(-2, 1))
                    line(hi, H(2, 1), H(3, 0))
                    line(cream, H(-1, 8), H(1, 8))
                    line(INK, H(-1, 11), H(1, 11))
                    poly(hair, H(-3, -2), H(2, -2), H(0, 1), H(0, 0), H(-2, 1))
                for sign in [-1, 1]:
                    if not (still and i == 10):
                        dot(INK, H(sign * 3, 3))
                    dot(INK, H(sign * 4, 3))
                    dot(INK, H(sign * 2, 9))
                    if not sem:
                        dot(sun, H(sign * 3, 2))
        end()

    if not back:
        tail()
    if back:
        head()
        neck()
    order = ["front", "hind"] if back else ["hind", "front"]
    if diag:
        for name in order:
            limb(name + "_far")
        barrel()
        for name in order:
            limb(name + "_near")
            pen = ImageDraw.Draw(out)
            p = proj(c if name == "front" else r, 4)
            col = torso if name == "front" else rump
            oval(col, p, 4, 4)
            if not sem:
                line(hi, add(p, -3, -1), add(p, -1, -3), add(p, 2, -3))
                line(mid, add(p, -3, 1), add(p, -1, 3), add(p, 2, 3), w=2)
    else:
        for name in order:
            for lr in ["far", "near"]:
                limb(name + "_" + lr)
        barrel()
    if back:
        tail()
    else:
        neck()
        head()
    return out


def check():
    OUT.mkdir(exist_ok=True, parents=True)
    canvas = Image.new("RGB", (64 * 8, 64 * 6), "#99b7ad")
    for j, (kind, i) in enumerate(
        [("idle", 0), ("walk", 1), ("run", 0), ("run", 4), ("run", 7), ("run", 10)]
    ):
        for d in range(8):
            f = draw(kind, i, d, True)
            canvas.paste(f, (d * 64, j * 64), f)
    canvas.resize((1024, 768), 0).save(OUT / "check.png")


def register():
    pid = "64px_quad_horse_guide"
    folder = ROOT / "resources" / pid
    folder.mkdir(exist_ok=True, parents=True)
    actions = {}
    groups = {x: [] for x in ("base", "idle", "walk", "run", "movement", "diagonal")}
    for kind, (label, fps) in KINDS.items():
        (folder / "strips" / kind).mkdir(parents=True, exist_ok=True)
        first = []
        strips = []
        for d, dr in enumerate(DIRS):
            key = kind + "_" + ["down", "se", "side", "ne", "up", "nw", "w", "sw"][d]
            if kind == "idle":
                key = {0: "stand_front", 4: "stand_back"}.get(d, key)
            rel = f"{kind}/{kind}-{45 * d}.png"
            frames = [draw(kind, i, d, True) for i in range(N)]
            first.append(frames[0])
            strip = Image.new("RGBA", (64 * N, 64))
            for i, f in enumerate(frames):
                l, t, r, b = f.getbbox()
                assert l > 0 and t > 0 and r < 64 and b < 64, (kind, d, i, f.getbbox())
                assert f.tobytes() != frames[i - 1].tobytes(), (
                    pid,
                    kind,
                    dr,
                    i,
                    "duplicate",
                )
                strip.paste(f, (i * 64, 0))
            strip.save(folder / "strips" / rel)
            strips.append(strip)
            actions[key] = dict(
                label=label + "·" + LABELS[d],
                frame_count=N,
                fps=fps,
                strip=rel,
                loop=True,
                back=d in [3, 4, 5],
            )
            for g in (
                ["base", kind]
                + (["movement"] if kind != "idle" else [])
                + (["diagonal"] if d % 2 else [])
            ):
                groups[g].append(key)
        suffix = "_guide"
        atlas = Image.new("RGBA", (64 * N, 64 * 8))
        for d, strip in enumerate(strips):
            atlas.paste(strip, (0, 64 * d))
        atlas.save(OUT / (kind + suffix + ".png"))
        if kind == "idle":
            (folder / "3view").mkdir(exist_ok=True)
            three = Image.new("RGBA", (192, 64))
            eight = Image.new("RGB", (192, 192), "white")
            for j, d in enumerate([0, 2, 4]):
                three.paste(first[d], (j * 64, 0))
            for j, d in enumerate([5, 4, 3, 6, None, 2, 7, 0, 1]):
                if d is not None:
                    eight.paste(first[d], (j % 3 * 64, j // 3 * 64), first[d])
            three.save(folder / "3view" / (pid + "_3view_1x.png"))
            eight.resize((2048, 2048), 0).save(folder / "8view.webp", lossless=True)
    groups["core"] = ["stand_front", "idle_side", "stand_back", "walk_side", "run_side"]
    aliases = {kind: kind + "_side" for kind in KINDS}
    aliases.update(idle_down="stand_front", idle_up="stand_back")
    label = "马匹素体"
    data = dict(
        preset_id=pid,
        name=pid,
        label="64px 四足 · " + label,
        bundled_cache="resources/" + pid,
        three_view=f"resources/{pid}/3view/{pid}_3view_1x.png",
        default_ref_action="idle_side",
        foot_y=51,
        species_preset="horse",
        style_desc="64px 四足马匹，长腿、窄吻、长鬃尾，前后脚深色。"
        + (
            "头天蓝、吻亮黄、躯干绿、臀尾紫、前腿深粉、后腿深蓝，背向红描边。"
        ),
        grid=dict(cell_width=64, cell_height=64, cols=N, rows=24),
        groups=groups,
        actions=actions,
        aliases=aliases,
    )
    (ROOT / "presets" / (pid + ".json")).write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    )
    print(pid, len(actions), "strips")


if __name__ == "__main__":
    check()
    register()
