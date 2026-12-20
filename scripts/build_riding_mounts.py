"""Build 64px mount, near-surface and far-leg masks. Rows follow the action library."""
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageOps

from action_library import library

ROOT = Path(__file__).resolve().parents[1]
VIEWS = ("front", "se", "right", "ne", "back", "nw", "left", "sw")
MIRROR = {"right": "left", "nw": "ne", "sw": "se"}


def leg_gap(pose):
    """Find the split between boots and the first row where they separate."""
    left, _, right, bottom = pose.getbbox()
    gaps = []
    for y in range(bottom - 10, bottom - 2):
        xs = [x for x in range(left, right) if pose.getpixel((x, y))]
        if not xs:
            continue
        gap = [x for x in range(xs[0], xs[-1]) if not pose.getpixel((x, y))]
        if gap:
            gaps.append(((gap[0] + gap[-1] + 1) // 2, y))
    if not gaps:
        return (left + right) // 2, bottom - 7
    return sorted(x for x, _ in gaps)[len(gaps)//2], gaps[0][1]


def raised_wing(view, i, frame):
    """Trace the near wing on the upstroke, including the leading edge above the saddle."""
    wing = Image.new("L",frame.size)
    pen = ImageDraw.Draw(wing)
    if view == "left":
        if i in (0,1,2,10,11):
            root = [31,31,32,0,0,0,0,0,0,0,29,30][i]
            pen.polygon([(22,6),(45,6),(45,24),(35,root-1),(26,root),(22,20)],255)
        elif i == 9:
            pen.polygon([(23,18),(35,22),(36,26),(27,28),(23,24)],255)
    elif view == "se":
        # The wing to the right of the head is on the far side.
        edge = [32,33,34,34,32,31,31,31,31,31,32,31][i]
        pen.polygon([(7,14),(edge-2,22),(edge,34),(edge-2,42),(6,48)],255)
    elif view == "ne" and i in (0,1,2,10,11):
        edge = [31,32,33,0,0,0,0,0,0,0,32,33][i]
        pen.polygon([(8,6),(edge,6),(edge-1,22),(edge+1,29),(edge-4,32),(8,35)],255)
    elif view in ("front","back") and i in (0,1,2,10,11):
        # Frontal views show the wings on either side of the chest.
        for x in (0,40):
            pen.rectangle((x,0,x+23,31),255)
    return ImageChops.multiply(wing,frame.getchannel("A"))


def profile_wing(frame, i):
    """Separate the overlapping wings at the shoulder; keep the original far wing."""
    alpha = raised_wing("left", i, frame)
    if not alpha.getbbox():
        return frame, alpha
    near = frame.copy()
    near.putalpha(alpha)
    shoulder = (27, [31,31,32,0,0,0,0,0,0,27,29,30][i])
    angle = [36,34,38,0,0,0,0,0,0,12,38,36][i]
    near = near.rotate(-angle, center=shoulder, resample=Image.Resampling.NEAREST)
    return Image.alpha_composite(frame, near), near.getchannel("A")


def masks(action, view, i, mount, rider):
    # A far boot may extend outside the mount. Keep that cutout attached to the
    # source pose, while the head, rump and wing masks follow the target animal.
    pose = rider.getchannel("A")
    split, knee = leg_gap(pose)
    _, top, _, bottom = pose.getbbox()
    surface = Image.new("L", pose.size)
    clip = Image.new("L", pose.size)
    draw, far = ImageDraw.Draw(surface), ImageDraw.Draw(clip)
    dragon = action in ("idle", "fly")
    if view == "front":
        # Taper from brow to muzzle, leaving both stirrups exposed.
        x = 32
        y = top + (15 if dragon else 17)
        draw.polygon([(x-4,y),(x+3,y),(x+5,y+4),(x+3,y+11),
                      (x+2,y+17),(x-3,y+17),(x-4,y+11),(x-6,y+4)], 255)
    elif view == "back":
        # Central croup / tail root in front of the inside edges of the thighs.
        y = bottom - (5 if action == "idle" else 8)
        draw.polygon([(29,y),(34,y),(36,y+3),(35,y+11),(28,y+11),(27,y+3)],255)
        if dragon:
            # The two folded or upstroking wings flank the saddle.
            for x in (24, 39):
                draw.rectangle((x-2,bottom-9,x+2,bottom+1),255)
    elif view == "se":
        far.rectangle((split,knee-1,63,63),255)
        # Behind the neck, with the hand over the reins, not behind the far wing.
        draw.polygon([(split+3,knee-9),(split,knee-3),(split,knee+8),
                      (55,knee+8),(55,knee-9)],255)
        if dragon:
            y = bottom - (4 if action == "idle" else 6)
            draw.polygon([(split-8,y-3),(split-3,y),(split-3,y+6),(split-12,y+6)],255)
    elif view == "ne":
        far.rectangle((0,knee-1,split-1,63),255)
        draw.polygon([(split-9,knee-2),(split-2,knee-2),(split,knee+2),
                      (split,knee+8),(split-11,knee+8)],255)
        if action == "idle":
            draw.polygon([(43,28),(36,35),(30,41),(30,48),(45,48)],255)
        if action == "fly" and 2 <= i <= 10:
            # Leading edge descends in front of the boot, then rises again.
            y = [0,0,33,34,34,31,32,32,30,30,31,0][i]
            draw.polygon([(41,y-4),(36,y),(32,y+5),(32,49),(48,49),(48,y-4)],255)
    elif view == "left":
        # Horse and flying profile poses have only one visible leg.
        if action == "idle":
            far.rectangle((0,knee-1,split-1,63),255)
            draw.polygon([(24,41),(29,44),(37,42),(38,50),(24,50)],255)
        if action == "fly" and 2 <= i <= 10:
            y = [0,0,38,36,35,34,33,33,33,34,37,0][i]
            draw.polygon([(29,y+3),(34,y),(41,y+1),(41,48),(28,48)],255)
    if action == "fly" and view != "left":
        surface = ImageChops.lighter(surface,raised_wing(view,i,mount))
    return ImageChops.multiply(surface,mount.getchannel("A")), ImageChops.multiply(clip,pose)


def build():
    source = ROOT / "outputs/hero/mounted8"
    dest = ROOT / "resources/64px_3h/mounts"
    dest.mkdir(exist_ok=True)
    for animal, motions in (("horse", ("walk", "run")), ("wyvern", ("idle", "fly"))):
        atlas = Image.new("RGBA", (768, 16*192))
        for group, motion in enumerate(motions):
            for row, view in enumerate(VIEWS):
                base = MIRROR.get(view,view)
                folder = source / motion / base
                mount, rider = [Image.open(folder / (name+".png")).convert("RGBA")
                                for name in ("mount", "rider")]
                if motion == "run" and base == "ne":
                    # The library pose was centred on the saddle after the original transfer.
                    rider = Image.open(library() / "64px_3h/ride_horse_run_ne/ride_horse_run_ne-135.png").convert("RGBA")
                assert mount.size == rider.size == (768,64)
                for i in range(12):
                    box = (i*64,0,i*64+64,64)
                    frame = mount.crop(box)
                    surface, clip = masks(motion,base,i,frame,rider.crop(box))
                    if motion == "fly" and base == "left":
                        frame, wing = profile_wing(frame, i)
                        surface = ImageChops.lighter(surface, wing)
                    layers = [frame]
                    for alpha in (surface, clip):
                        mask = Image.new("RGBA",(64,64),"white")
                        mask.putalpha(alpha)
                        layers.append(mask)
                    for layer, image in enumerate(layers):
                        if view != base:
                            image = ImageOps.mirror(image)
                        atlas.paste(image,(i*64,(group*8+row)*192+layer*64))
        atlas.save(dest / (animal + ".png"), optimize=True)


if __name__ == "__main__":
    build()
