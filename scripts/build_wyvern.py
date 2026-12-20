"""Pixel wyvern mannequin. Local axes are forward, lateral, vertical."""

from pathlib import Path
from math import sin, cos, pi, sqrt
import json
import numpy as np
from PIL import Image, ImageOps, ImageFilter, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
PID = "64px_wyvern_guide"
OUT = ROOT / "outputs/workshop/wyvern_8dir"
RES = ROOT / "resources" / PID
N = 12
KINDS = {"idle": ("待机", 6), "fly": ("飞行", 14)}
LABELS = ["正面", "右前", "右侧", "右后", "背面", "左后", "左侧", "左前"]
INK = "#16172c"
# Each solid uses a highlight, base colour and underside tone.
BODY = ["#a1f5aa", "#52d596", "#208f7a"]
NECK = ["#c1ffb2", "#74e295", "#34af85"]
HEAD = ["#b4efff", "#66b8ff", "#3676ca"]
JAW = ["#fff3a5", "#ffcd69", "#d37b4e"]
TAIL = ["#e6aeff", "#bb81f4", "#8051c8"]
LEG = ["#709bfc", "#4863c6", "#303678"]
ARM = ["#ffa7d5", "#f660a8", "#ad366f"]
HORN = ["#fff2c4", "#ffd37c", "#db8a47"]


def rgb(code):
    return tuple(bytes.fromhex(code[1:]))


def mix(a, b, f):
    return tuple(x + (y - x) * f for x, y in zip(a, b))


class Raster:
    def __init__(self, d):
        self.s = sin(d * pi / 4)
        self.c = cos(d * pi / 4)
        self.depth = np.full((64, 64), -100.0)
        self.color = np.zeros((64, 64, 4), dtype=np.uint8)
        self.back = d > 2

    def project(self, p):
        x, y, z = p
        dist = x * self.c + y * self.s
        return 31.5 + x * self.s - y * self.c, 48 + 0.38 * dist - z, dist + 0.38 * z

    def put(self, x, y, z, col):
        if not (0 <= x < 64 and 0 <= y < 64):
            raise ValueError((x, y, z))
        if z >= self.depth[y, x]:
            self.depth[y, x] = z
            self.color[y, x] = (*rgb(col), 255)

    def ball(self, p, r, palette, bias=0):
        x, y, z = self.project(p)
        for u in range(round(x - r), round(x + r) + 1):
            for v in range(round(y - r), round(y + r) + 1):
                h = r * r - (u - x) ** 2 - (v - y) ** 2
                if h < 0:
                    continue
                light = (y - v + 0.35 * (x - u)) / r
                col = palette[0 if light > 0.48 else 2 if light < -0.27 else 1]
                self.put(u, v, z + sqrt(h) + bias, col)

    def bone(self, p, q, r, t, palette, bias=0):
        a, b = self.project(p), self.project(q)
        n = max(1, int(max(abs(i - j) for i, j in zip(a, b)) * 1.65))
        for i in range(n + 1):
            f = i / n
            self.ball(mix(p, q, f), r + (t - r) * f, palette, bias)

    def tri(self, a, b, c, col, bias=0):
        (x, y, z), (u, v, w), (j, k, l) = map(self.project, (a, b, c))
        det = (u - x) * (k - y) - (v - y) * (j - x)
        if abs(det) < 0.001:
            return
        for i in range(round(min(x, u, j)), round(max(x, u, j)) + 1):
            for h in range(round(min(y, v, k)), round(max(y, v, k)) + 1):
                f = ((i - x) * (k - y) - (h - y) * (j - x)) / det
                g = ((u - x) * (h - y) - (v - y) * (i - x)) / det
                if f >= 0 and g >= 0 and f + g <= 1:
                    self.put(i, h, z + f * (w - z) + g * (l - z) + bias, col)

    def line(self, a, b, col, bias=0.2):
        x, y, z = self.project(a)
        u, v, w = self.project(b)
        n = max(1, round(2 * max(abs(x - u), abs(y - v))))
        for i in range(n + 1):
            t = i / n
            self.put(
                round(x + (u - x) * t),
                round(y + (v - y) * t),
                z + (w - z) * t + bias,
                col,
            )

    def image(self):
        im = Image.fromarray(self.color)
        mask = im.getchannel("A")
        edge = Image.new("RGBA", im.size, "#e60000" if self.back else INK)
        edge.putalpha(mask.filter(ImageFilter.MaxFilter(3)))
        edge.alpha_composite(im)
        return edge


def wing(r, side, t, z, fly):
    def pt(x, y, h):
        return (x, side * y, z + h)

    shoulder = pt(4, 3, 2)
    if fly:
        # Wrist leads the outer wing. Span collapses on the recovery stroke.
        a = 0.21 + 0.91 * cos(t)
        b = 0.12 + 1.04 * cos(t - 0.65)
        elbow = pt(-1, 3 + 8 * cos(a), 2 + 8 * sin(a))
        wrist = pt(5, 3 + 14 * cos(a), 2 + 13 * sin(a))
        reach = abs(wrist[1])
        height = wrist[2] - z
        recovery = max(0, -sin(t))

        def finger(x, l, sag):
            return pt(
                x - recovery * 3,
                reach + l * cos(b) * (1 - 0.35 * recovery),
                height + l * sin(b) - sag * (0.75 + 0.25 * sin(a)),
            )

        fingers = [
            finger(-6, 12, 4),
            finger(-13, 7, 14),
            finger(-16, 1, 17),
            pt(-12, 7, -3 + 4 * sin(b)),
        ]
        thumb = pt(7, reach + 0.8, height + 2)
    else:
        stretch = 0.65 * sin(t - 0.65)
        elbow = pt(-3, 6, 3)
        wrist = pt(2, 11, 13 + stretch)
        fingers = [
            pt(-16, 12, 7 + stretch),
            pt(-15, 11, 2 + stretch),
            pt(-14, 9, -1 + stretch),
            pt(-9, 6, -2),
        ]
        thumb = pt(3, 11, 15 + stretch)
    root = pt(-5, 3, 0)
    palette = (
        ["#fe83b4", "#ef558d", "#d83f7e", "#bb396e"]
        if side > 0 or r.s < 0.1
        else ["#d45a9e", "#bd4588", "#ad397e", "#92316d"]
    )
    r.tri(shoulder, elbow, wrist, palette[2])
    r.tri(root, shoulder, wrist, palette[3])
    for j, (a, b) in enumerate(zip(fingers, fingers[1:] + [root])):
        scallop = mix(mix(a, b, 0.5), wrist, 0.21)
        r.tri(wrist, a, scallop, palette[j])
        r.tri(wrist, scallop, b, palette[min(3, j + 1)])
        r.line(wrist, a, "#852551", 0.55)
        r.line(a, scallop, "#782147")
        r.line(scallop, b, "#782147")
    r.bone(shoulder, elbow, 1.85, 1.4, ARM, 0.4)
    r.bone(elbow, wrist, 1.55, 1.4, ARM, 0.45)
    r.bone(wrist, fingers[0], 1.2, 0.45, ARM, 0.5)
    r.line(wrist, thumb, HORN[1], 1)
    r.ball(wrist, 1.6, ARM, 0.5)


def draw(kind, i, d):
    if d > 4:
        return ImageOps.mirror(draw(kind, i, 8 - d))
    r = Raster(d)
    t = i * 2 * pi / N
    fly = kind == "fly"
    z = 19 - 1.95 * cos(t - 0.8) if fly else 11 + 0.62 * sin(t)

    # Tail wave propagates from the pelvis to a triangular vane.
    def tail(u):
        return (
            -5 - (22 if fly else 19) * u,
            (4 if fly else 9) * u * sin(t - 3 * u + 0.5) + (-2 if fly else 6) * u,
            z
            - 1
            - (3 if fly else 11) * sin(u * pi * 0.78)
            + u * (2.6 * sin(t - 4 * u) + 2),
        )

    for j in range(17):
        u = j / 17
        r.bone(tail(u), tail(u + 1 / 17), 3.8 - 3 * u, 3.8 - 3 * (u + 1 / 17), TAIL)
    x, y, h = tail(1)
    for s in [-1, 1]:
        r.tri(
            (x - 1, y, h),
            (x + 4, y + s * 1.8, h + s * 2.5),
            (x + 6, y, h),
            TAIL[0 if s == 1 else 2],
            0.8,
        )
    for s in (-1, 1):
        hip = (-4, s * 3, z - 0.4)
        if fly:
            knee = (-2, s * 4, z - 4)
            heel = (-9, s * 4, z - 6 + 0.8 * sin(t - 0.5))
            toe = (-10, s * 4, z - 8 + sin(t - 1))
        else:
            knee = (-0.5 + s * 1.5, s * 4, z - 3)
            heel = (-5 + s * 2, s * 4, 3)
            toe = (-3 + s * 2.6, s * 4, 1.4)
        r.bone(hip, knee, 3.1, 2.1, LEG)
        r.bone(knee, heel, 1.85, 1.35, LEG)
        r.bone(heel, toe, 1.4, 1.35, LEG)
        for k in (-1, 1):
            tip = (toe[0] + (1.7 if fly else 3), toe[1] + k, toe[2] - 0.6)
            r.bone(toe, tip, 1.35, 0.65, LEG)
            r.ball(tip, 0.82, HORN, 0.2)
        wing(r, s, t, z, fly)
    r.bone((-5, 0, z - 1), (4, 0, z), 4.6, 5.5, BODY)
    hx = 16 if fly else 12
    hz = z + (5 + 0.75 * sin(t - 0.8) if fly else 12 + 0.4 * sin(t - 0.6))
    neck = [(4, 0, z), (8, 0, z + (1 if fly else 4)), (hx - 4, 0, hz - 1), (hx, 0, hz)]
    for j, (a, b) in enumerate(zip(neck, neck[1:])):
        r.bone(a, b, 4.1 - j * 0.6, 3.5 - j * 0.6, NECK)
        r.bone(
            (a[0] + 1, 0, a[2] - 2),
            (b[0] + 1, 0, b[2] - 2),
            2.5 - j * 0.3,
            2.3 - j * 0.3,
            JAW,
            -0.3,
        )
    for x in [-9, -6, -3, 0, 3]:
        base = z + 4 - abs(x - 3) * 0.26
        r.tri((x - 2, 0, base), (x + 1, 0, base), (x - 1.7, 0, base + 3), TAIL[0], 0.3)

    def head(x, y, h):
        return (hx + x, y, hz + h)

    r.ball(head(0, 0, 0), 5.2, HEAD)
    r.bone(head(2, 0, -1.3), head(6.6, 0, -1.7), 3.7, 2.65, JAW)
    r.ball(head(5.6, 0, -0.5), 2.55, HEAD, 0.35)
    for s in [-1, 1]:
        r.bone(head(-1, s * 2.9, 3), head(-5.8, s * 4.8, 8), 1.85, 0.45, HORN)
        r.bone(head(-2, s * 3, 0), head(-6, s * 6.4, 2), 1.8, 0.38, HEAD)
        if d < 3 and (s > 0 or d == 0):

            def dot(p, c):
                x, y, w = r.project(p)
                r.put(round(x), round(y), w + 5, c)

            dot(head(3, s * 3, 1), INK)
            dot(head(7.8, s * 1.5, -1.3), INK)
    return r.image()


def check():
    OUT.mkdir(parents=True, exist_ok=True)
    im = Image.new("RGB", (512, 448), "#bdd1cc")
    for j, (kind, i) in enumerate(
        [
            ("idle", 0),
            ("idle", 8),
            ("fly", 0),
            ("fly", 3),
            ("fly", 6),
            ("fly", 8),
            ("fly", 10),
        ]
    ):
        for d in range(8):
            f = draw(kind, i, d)
            im.paste(f, (64 * d, 64 * j), f)
    im.resize((1024, 896), 0).save(OUT / "check.png")


ORDER = [5, 4, 3, 6, None, 2, 7, 0, 1]


def board(views, transparent=False):
    im = (
        Image.new("RGBA", (192, 192))
        if transparent
        else Image.new("RGB", (192, 192), "#223343")
    )
    pen = ImageDraw.Draw(im)
    for j, d in enumerate(ORDER):
        x = j % 3 * 64
        y = j // 3 * 64
        if d is None:
            if not transparent:
                pen.polygon(
                    [
                        (96, 79),
                        (100, 92),
                        (113, 96),
                        (100, 100),
                        (96, 113),
                        (92, 100),
                        (79, 96),
                        (92, 92),
                    ],
                    "#ffd386",
                )
                pen.polygon([(96, 86), (99, 96), (96, 106), (93, 96)], "#223343")
            continue
        if not transparent:
            pen.rectangle((x, y, x + 63, y + 63), "#b7cfd2" if j % 2 else "#abc4cc")
            pen.ellipse((x + 22, y + 49, x + 42, y + 52), "#8ea9b6")
        im.paste(views[d], (x, y), views[d])
    return im


def register():
    actions = {}
    groups = {k: [] for k in ("base", "idle", "fly", "movement", "diagonal")}
    aliases = {
        "idle": "idle_side",
        "fly": "fly_side",
        "idle_down": "stand_front",
        "idle_up": "stand_back",
    }
    (RES / "3view").mkdir(exist_ok=True, parents=True)
    for kind, (name, fps) in KINDS.items():
        atlas = Image.new("RGBA", (N * 64, 512))
        folder = RES / "strips" / kind
        folder.mkdir(exist_ok=True, parents=True)
        clips = []
        for d, direction in enumerate(
            ["down", "se", "side", "ne", "up", "nw", "w", "sw"]
        ):
            key = kind + "_" + direction
            if kind == "idle":
                key = {0: "stand_front", 4: "stand_back"}.get(d, key)
            else:
                # The studio sandbox uses walk/run controls for all locomotion.
                for k in ["walk", "run"]:
                    aliases[k + "_" + direction] = key
            frames = (
                [draw(kind, i, d) for i in range(N)]
                if d <= 4
                else [ImageOps.mirror(f) for f in clips[8 - d]]
            )
            assert len(set(f.tobytes() for f in frames)) == N, (kind, d)
            strip = Image.new("RGBA", (64 * N, 64))
            for i, f in enumerate(frames):
                left, top, right, bottom = f.getbbox()
                assert min(left, top, 64 - right, 64 - bottom) > 0, (
                    kind,
                    d,
                    i,
                    f.getbbox(),
                )
                strip.paste(f, (i * 64, 0))
            rel = f"{kind}/{kind}-{45 * d}.png"
            strip.save(RES / "strips" / rel)
            atlas.paste(strip, (0, 64 * d))
            clips.append(frames)
            actions[key] = dict(
                label=name + "·" + LABELS[d],
                frame_count=N,
                fps=fps,
                strip=rel,
                loop=True,
                back=d in (3, 4, 5),
            )
            for group in (
                ["base", kind]
                + (["movement"] if kind == "fly" else [])
                + (["diagonal"] if d % 2 else [])
            ):
                groups[group].append(key)
        atlas.save(OUT / (kind + "_guide.png"))
        if kind == "idle":
            three = Image.new("RGBA", (192, 64))
            for j, d in enumerate([0, 2, 4]):
                three.paste(clips[d][0], (64 * j, 0))
            three.save(RES / "3view" / (PID + "_3view_1x.png"))
            board([f[0] for f in clips], True).resize((2048, 2048), 0).save(
                RES / "8view.webp", lossless=True
            )
        seq = [board(row).resize((384, 384), 0) for row in zip(*clips)]
        seq[0].save(
            OUT / (kind + "_guide.gif"),
            save_all=True,
            append_images=seq[1:],
            loop=0,
            disposal=2,
            duration=[
                10 * (round((i + 1) * 100 / fps) - round(i * 100 / fps))
                for i in range(N)
            ],
        )
    groups["core"] = ["stand_front", "idle_side", "stand_back", "fly_side"]
    data = dict(
        preset_id=PID,
        name=PID,
        label="64px 双足翼龙 · 飞龙素体",
        bundled_cache="resources/" + PID,
        three_view=f"resources/{PID}/3view/{PID}_3view_1x.png",
        default_ref_action="idle_side",
        foot_y=49,
        species_preset="wyvern",
        style_desc="双足飞龙，前肢为两扇粉色膜翼，蓝头、金角、黄吻、绿色长颈和躯干、紫色长尾、深蓝后足。待机收翼站立，飞行时后腿收起，背向红描边。无骑手。",
        grid=dict(cell_width=64, cell_height=64, cols=N, rows=len(actions)),
        groups=groups,
        actions=actions,
        aliases=aliases,
    )
    (ROOT / "presets" / (PID + ".json")).write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    )
    print(PID, len(actions), "clips", len(actions) * N, "frames")


def bundle():
    import io, zipfile

    with zipfile.ZipFile(OUT / "wyvern_8dir.zip", "w", zipfile.ZIP_DEFLATED) as z:
        for f in [
            ROOT / "presets" / (PID + ".json"),
            Path(__file__).resolve(),
            *RES.rglob("*"),
        ]:
            if f.is_file() and f.suffix in (".json", ".py", ".png", ".webp"):
                z.write(f, f.relative_to(ROOT))
        for f in [
            OUT / "index.html",
            *OUT.glob("*_guide.gif"),
            *OUT.glob("*_guide.png"),
        ]:
            z.write(f, f.name)
        for kind in KINDS:
            im = Image.open(OUT / (kind + "_guide.png"))
            for d, key in enumerate(["s", "se", "e", "ne", "n", "nw", "w", "sw"]):
                for i in range(N):
                    buf = io.BytesIO()
                    im.crop((i * 64, d * 64, i * 64 + 64, d * 64 + 64)).save(buf, "PNG")
                    z.writestr(f"frames/{kind}/{key}/{i + 1:02d}.png", buf.getvalue())
    with zipfile.ZipFile(OUT / "wyvern_8dir.zip") as z:
        assert z.testzip() is None


if __name__ == "__main__":
    check()
    register()
    bundle()
