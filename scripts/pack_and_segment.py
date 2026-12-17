#!/usr/bin/env python3
"""Universal sprite-sheet packer & semantic body-region template extractor.

Accepts EITHER:
  1. --src-dir <dir>   : folder of horizontal animation strips (e.g. Idle.png, Run.png, Attack01.png)
  2. --src-sheet <png> : an existing grid sprite sheet (auto-extracts non-empty frames)

Packs all frames into a LibTV-friendly grid (e.g. 8x6 -> 4:3, 6x6 -> 1:1, 7x7 -> 1:1),
generates a 1px-outlined semantic color-block pose template, and saves:
  - merged_1x.png          (1x RGBA merged sprite sheet)
  - merged_preview.png     (upscaled preview on light gray)
  - tmpl_seg_1x.png        (1x RGB semantic template)
  - tmpl_seg_<scale>x.png  (upscaled nearest-neighbor template for LibTV)
  - gt_mask.npz            (ground-truth silhouette mask)
  - manifest.json          (grid, ratio, animations, and per-cell mapping)

Semantic color legend (compatible with octopath-sprite-sheet-72):
  - Black #000000      : 1px outer silhouette (front / side facing)
  - Bright Red #E60000 : 1px outer silhouette (back facing; no face drawn)
  - Dark Gray #414141  : interior contour/seam (front / side)
  - Dark Red #962323   : interior contour/seam (back)
  - Sky Blue #66B8FF   : head / hair / hat
  - Yellow #FFE680     : face (front / side only)
  - Pink #FF77CC       : hands / wrists
  - Mint Green #70D888 : torso / upper body / arms
  - Lavender #C288FF   : lower body / legs
  - Cobalt Blue #3D62D6: feet / boots
  - Teal #2EC4B6       : optional weapon / held prop (when --has-weapon is enabled)
"""

from __future__ import annotations

import argparse
import colorsys
import json
import math
import os
from collections import deque
import numpy as np
from PIL import Image

COL_OUT_FRONT = np.array([0,   0,   0  ], dtype=np.uint8)
COL_OUT_BACK  = np.array([230, 0,   0  ], dtype=np.uint8)
COL_SEAM_F    = np.array([65,  65,  65 ], dtype=np.uint8)
COL_SEAM_B    = np.array([150, 35,  35 ], dtype=np.uint8)

COL_HEAD      = np.array([102, 184, 255], dtype=np.uint8)  # Sky blue
COL_FACE      = np.array([255, 230, 128], dtype=np.uint8)  # Yellow
COL_HAND      = np.array([255, 119, 204], dtype=np.uint8)  # Pink
COL_TORSO     = np.array([112, 216, 136], dtype=np.uint8)  # Mint green
COL_LEGS      = np.array([194, 136, 255], dtype=np.uint8)  # Lavender
COL_FEET      = np.array([61,  98,  214], dtype=np.uint8)  # Cobalt blue
COL_WEAPON    = np.array([46,  196, 182], dtype=np.uint8)  # Teal

# Native LibTV aspect ratios (name -> numeric width/height)
LIBTV_RATIOS = [
    ("1:1",  1.0),
    ("4:3",  4.0 / 3.0),
    ("3:4",  3.0 / 4.0),
    ("3:2",  3.0 / 2.0),
    ("2:3",  2.0 / 3.0),
    ("16:9", 16.0 / 9.0),
    ("9:16", 9.0 / 16.0),
]

DEFAULT_STRIP_ORDER = [
    "idle", "walk", "run", "jump", "fall",
    "attack", "attack01", "attack1", "attack02", "attack2", "attack03", "attack3",
    "skill", "cast", "block", "defend", "hurt", "hit", "damage", "death", "die",
]


def parse_cell_size(spec: str):
    if "x" in spec.lower():
        w, h = spec.lower().split("x", 1)
        return int(w), int(h)
    v = int(spec)
    return v, v


def parse_grid(spec: str):
    c, r = spec.lower().split("x", 1)
    return int(c), int(r)


def choose_best_grid(n_frames: int, cell_w: int, cell_h: int):
    """Pick (cols, rows, ratio_str) that fits n_frames with minimal empty cells and closest LibTV aspect ratio."""
    best = None
    max_side = max(1, int(math.ceil(math.sqrt(n_frames))) + 4)
    for cols in range(1, max_side + 1):
        rows = int(math.ceil(n_frames / cols))
        empty = cols * rows - n_frames
        aspect = (cols * cell_w) / max(1, rows * cell_h)
        for rname, rval in LIBTV_RATIOS:
            ratio_err = abs(math.log(aspect / rval))
            # Prefer exact LibTV ratio match first, then zero/fewer empty cells, then near-square
            score = ratio_err * 20.0 + (empty / max(1, n_frames)) * 4.5 + abs(math.log(rval)) * 0.12
            cand = (score, cols, rows, rname, ratio_err, empty)
            if best is None or cand[0] < best[0]:
                best = cand
    return best[1], best[2], best[3]


def closest_libtv_ratio(width: int, height: int) -> str:
    aspect = width / max(1, height)
    return min(LIBTV_RATIOS, key=lambda kv: abs(math.log(aspect / kv[1])))[0]


def connected_components(mask: np.ndarray):
    h, w = mask.shape
    vis = np.zeros_like(mask, dtype=bool)
    comps = []
    for y in range(h):
        for x in range(w):
            if mask[y, x] and not vis[y, x]:
                q = deque([(y, x)])
                vis[y, x] = True
                pts = []
                while q:
                    cy, cx = q.popleft()
                    pts.append((cy, cx))
                    for dy in (-1, 0, 1):
                        for dx in (-1, 0, 1):
                            ny, nx = cy + dy, cx + dx
                            if 0 <= ny < h and 0 <= nx < w and mask[ny, nx] and not vis[ny, nx]:
                                vis[ny, nx] = True
                                q.append((ny, nx))
                comps.append(pts)
    return comps


def segment_generic_cell(
    cell_rgba: np.ndarray,
    is_back: bool = False,
    has_weapon: bool = False,
    anim_name: str = "",
    frame_idx: int = 0,
) -> np.ndarray:
    """Palette-agnostic semantic body-region segmentation with 1px outline & interior seams."""
    h, w, _ = cell_rgba.shape
    alpha = cell_rgba[:, :, 3] > 128
    out = np.full((h, w, 3), 255, dtype=np.uint8)
    if not alpha.any():
        return out

    # 1px outer silhouette border (4-connected erosion)
    pad = np.pad(alpha, 1, mode="constant", constant_values=False)
    eroded = pad[1:-1, 1:-1] & pad[:-2, 1:-1] & pad[2:, 1:-1] & pad[1:-1, :-2] & pad[1:-1, 2:]
    outer_border = alpha & (~eroded)
    interior = alpha & eroded

    ys, xs = np.where(alpha)
    y_min, y_max = int(ys.min()), int(ys.max())
    x_min, x_max = int(xs.min()), int(xs.max())
    spr_h = max(1, y_max - y_min + 1)
    spr_w = max(1, x_max - x_min + 1)
    body_cx = float(np.median(xs))

    rgb = cell_rgba[:, :, :3].astype(np.float32) / 255.0
    lum = 0.299 * rgb[:, :, 0] + 0.587 * rgb[:, :, 1] + 0.114 * rgb[:, :, 2]

    anim_low = anim_name.lower()
    is_hurt = any(k in anim_low for k in ("hurt", "hit", "damage"))
    is_fallen = any(k in anim_low for k in ("death", "die", "ko", "down")) and (spr_w > spr_h * 1.15)

    # Part IDs: 1=HEAD, 2=FACE, 3=HAND, 4=TORSO, 5=LEGS, 6=FEET, 7=WEAPON, 9=SEAM
    part_map = np.zeros((h, w), dtype=np.int32)
    skin_mask = np.zeros((h, w), dtype=bool)
    weapon_mask = np.zeros((h, w), dtype=bool)

    # Optional weapon/prop heuristic: thin or outlying pixels far from body center, or bright metallic/orb accents
    # We detect horizontal column thickness per x to spot thin vertical staffs/swords sticking out
    col_counts = alpha.sum(axis=0)
    row_counts = alpha.sum(axis=1)

    for y in range(y_min, y_max + 1):
        rel_y = (y - y_min) / spr_h
        for x in range(x_min, x_max + 1):
            if not interior[y, x]:
                continue
            r, g, b = rgb[y, x]
            hh, ss, vv = colorsys.rgb_to_hsv(r, g, b)
            hd = hh * 360.0

            # Neutralize bright-red hit-flash lines on hurt frames so they become interior seams
            is_hurt_red = is_hurt and r > 0.82 and g < 0.18 and b < 0.18
            if vv < 0.23 or lum[y, x] < 0.17 or is_hurt_red:
                if is_back and rel_y < 0.34:
                    part_map[y, x] = 1
                else:
                    part_map[y, x] = 9
                continue

            # Skin heuristic (warm peach/pink/tan tones, high value, low-to-mid saturation)
            is_skin = ((hd <= 46 or hd >= 346) and (0.06 <= ss <= 0.48) and (vv >= 0.58))

            # Optional weapon protrusion detection:
            # Pixels far from horizontal median (|x - body_cx| > spr_h * 0.34) OR on thin extended shafts/blades
            is_protrusion = False
            if has_weapon:
                dist_x = abs(x - body_cx)
                if dist_x > max(7.0, spr_h * 0.36):
                    is_protrusion = True
                elif (not is_fallen) and dist_x > max(5.5, spr_h * 0.26) and (col_counts[x] <= 6 or row_counts[y] <= 5):
                    is_protrusion = True

            if is_protrusion:
                weapon_mask[y, x] = True
                part_map[y, x] = 7
            elif is_fallen:
                # Prone/fallen frame: head/hat on one side, torso middle, legs other side
                if has_weapon and (x >= x_max - max(6, int(spr_w * 0.22))):
                    part_map[y, x] = 7
                elif x <= x_min + max(4, int(spr_w * 0.20)):
                    part_map[y, x] = 5
                else:
                    part_map[y, x] = 4 if rel_y > 0.55 else 1
            elif is_skin and not is_back:
                skin_mask[y, x] = True
                part_map[y, x] = 3  # Hand by default; largest upper component promoted to Face
            else:
                if rel_y < 0.44:
                    part_map[y, x] = 1
                elif rel_y < 0.72:
                    part_map[y, x] = 4
                elif rel_y < 0.88:
                    part_map[y, x] = 5
                else:
                    part_map[y, x] = 6

    if (not is_back) and (not is_fallen) and skin_mask.any():
        comps = connected_components(skin_mask)
        upper_comps = [
            c for c in comps
            if 0.15 <= (np.mean([p[0] for p in c]) - y_min) / spr_h <= 0.66
        ]
        face_ys = []
        face_pts = set()
        if upper_comps:
            face_comp = max(upper_comps, key=len)
            for py, px in face_comp:
                part_map[py, px] = 2
                face_ys.append(py)
                face_pts.add((py, px))

        # Skin pixels at very bottom are bare feet, not hands
        for c in comps:
            if np.mean([p[0] for p in c]) >= y_max - 3.0:
                for py, px in c:
                    if (py, px) not in face_pts:
                        part_map[py, px] = 6

        # Use detected chin/neck line to refine Head vs Torso split
        if len(face_ys) >= 4:
            neck_y = max(face_ys) + 1
            for y in range(y_min, y_max + 1):
                for x in range(x_min, x_max + 1):
                    if part_map[y, x] in (1, 4):
                        part_map[y, x] = 1 if y <= neck_y else 4

    # Ensure bottom 2-3px of legs are marked as FEET (6)
    if not is_fallen:
        foot_band = max(2, min(4, int(round(spr_h * 0.10))))
        for y in range(max(y_min, y_max - foot_band + 1), y_max + 1):
            for x in range(x_min, x_max + 1):
                if part_map[y, x] == 5:
                    part_map[y, x] = 6

    out[part_map == 1] = COL_HEAD
    out[part_map == 2] = COL_FACE
    out[part_map == 3] = COL_HAND
    out[part_map == 4] = COL_TORSO
    out[part_map == 5] = COL_LEGS
    out[part_map == 6] = COL_FEET
    out[part_map == 7] = COL_WEAPON
    out[part_map == 9] = COL_SEAM_B if is_back else COL_SEAM_F
    out[outer_border]  = COL_OUT_BACK if is_back else COL_OUT_FRONT
    return out


def sort_strip_files(files, custom_order=None):
    if custom_order:
        order_idx = {name.lower(): i for i, name in enumerate(custom_order)}
        return sorted(files, key=lambda f: (order_idx.get(os.path.splitext(f)[0].lower(), 999), f.lower()))
    order_idx = {name: i for i, name in enumerate(DEFAULT_STRIP_ORDER)}
    return sorted(files, key=lambda f: (order_idx.get(os.path.splitext(f)[0].lower(), 999), f.lower()))


def load_from_dir(src_dir: str, cell_spec: str | None, order_spec: str | None):
    pngs = [
        f for f in os.listdir(src_dir)
        if f.lower().endswith(".png") and os.path.isfile(os.path.join(src_dir, f))
    ]
    if not pngs:
        raise ValueError(f"No PNG files found in {src_dir}")
    custom_order = [s.strip() for s in order_spec.split(",") if s.strip()] if order_spec else None
    pngs = sort_strip_files(pngs, custom_order)

    first = Image.open(os.path.join(src_dir, pngs[0])).convert("RGBA")
    if cell_spec:
        cell_w, cell_h = parse_cell_size(cell_spec)
    else:
        # Auto-detect square cell size from strip height
        cell_h = first.height
        cell_w = cell_h

    frames = []
    anim_groups = []
    for fname in pngs:
        anim_name = os.path.splitext(fname)[0]
        im = Image.open(os.path.join(src_dir, fname)).convert("RGBA")
        arr = np.array(im)
        if arr.shape[0] != cell_h or arr.shape[1] % cell_w != 0:
            raise ValueError(
                f"Strip {fname} size {im.size} is incompatible with cell {cell_w}x{cell_h}"
            )
        n = arr.shape[1] // cell_w
        start_idx = len(frames)
        for fi in range(n):
            cell = arr[:, fi * cell_w:(fi + 1) * cell_w]
            frames.append((anim_name, fi, cell))
        anim_groups.append((anim_name, fname, start_idx, n))
    return frames, anim_groups, cell_w, cell_h, "strips"


def load_from_sheet(src_sheet: str, cell_spec: str):
    cell_w, cell_h = parse_cell_size(cell_spec)
    im = Image.open(src_sheet).convert("RGBA")
    arr = np.array(im)
    if arr.shape[0] % cell_h != 0 or arr.shape[1] % cell_w != 0:
        raise ValueError(f"Sheet size {im.size} is not divisible by cell {cell_w}x{cell_h}")
    src_rows = arr.shape[0] // cell_h
    src_cols = arr.shape[1] // cell_w

    frames = []
    anim_groups = []
    for r in range(src_rows):
        row_start = len(frames)
        row_cnt = 0
        for c in range(src_cols):
            cell = arr[r * cell_h:(r + 1) * cell_h, c * cell_w:(c + 1) * cell_w]
            if (cell[:, :, 3] > 128).any():
                frames.append((f"row{r + 1}", row_cnt, cell))
                row_cnt += 1
        if row_cnt > 0:
            anim_groups.append((f"row{r + 1}", os.path.basename(src_sheet), row_start, row_cnt))
    return frames, anim_groups, cell_w, cell_h, "sheet"


def main():
    ap = argparse.ArgumentParser(description="Pack any sprite strips or sheet into a LibTV grid + semantic pose template.")
    src_g = ap.add_mutually_exclusive_group(required=True)
    src_g.add_argument("--src-dir", help="Folder of horizontal animation strip PNGs (e.g. Idle.png, Run.png)")
    src_g.add_argument("--src-sheet", help="Single grid sprite sheet PNG")
    ap.add_argument("--cell", default=None, help="Cell size W or WxH (required for --src-sheet; auto-detected for --src-dir)")
    ap.add_argument("--order", default=None, help="Comma-separated strip order (e.g. Idle,Run,Attack01,Attack02,Hurt,Death)")
    ap.add_argument("--grid", default=None, help="Override target grid CxR (e.g. 8x6, 6x6). Default: auto-pick best LibTV ratio")
    ap.add_argument("--ratio", default=None, help="Override LibTV aspect ratio string (e.g. 4:3, 1:1). Default: auto")
    ap.add_argument("--has-weapon", action="store_true", help="Annotate held weapon/staff protrusions in teal (#2EC4B6)")
    ap.add_argument("--back-anims", default="", help="Comma-separated animation names that are back-facing (red outline)")
    ap.add_argument("--back-cells", default="", help="Comma-separated 1-based r:c cells that are back-facing (e.g. 3:4,6:1)")
    ap.add_argument("--out-dir", required=True, help="Output directory")
    ap.add_argument("--scale", type=int, default=4, help="Nearest-neighbor upscale factor for template (default: 4)")
    args = ap.parse_args()

    os.makedirs(args.out_dir, exist_ok=True)
    if args.src_dir:
        frames, anim_groups, cell_w, cell_h, src_mode = load_from_dir(args.src_dir, args.cell, args.order)
    else:
        if not args.cell:
            raise ValueError("--cell is required when using --src-sheet")
        frames, anim_groups, cell_w, cell_h, src_mode = load_from_sheet(args.src_sheet, args.cell)

    n_frames = len(frames)
    if args.grid:
        cols, rows = parse_grid(args.grid)
        if cols * rows < n_frames:
            raise ValueError(f"Grid {cols}x{rows} ({cols * rows} cells) cannot hold {n_frames} frames")
        ratio = args.ratio or closest_libtv_ratio(cols * cell_w, rows * cell_h)
    else:
        cols, rows, auto_ratio = choose_best_grid(n_frames, cell_w, cell_h)
        ratio = args.ratio or auto_ratio

    back_anims = {s.strip().lower() for s in args.back_anims.split(",") if s.strip()}
    back_cells = set()
    for token in args.back_cells.split(","):
        token = token.strip()
        if ":" in token:
            rr, cc = token.split(":", 1)
            back_cells.add((int(rr) - 1, int(cc) - 1))

    W, H = cols * cell_w, rows * cell_h
    merged_rgba = np.zeros((H, W, 4), dtype=np.uint8)
    tmpl_rgb = np.full((H, W, 3), 255, dtype=np.uint8)
    gt_mask = np.zeros((H, W), dtype=bool)

    cells_meta = []
    for idx, (anim_name, fi, cell) in enumerate(frames):
        r, c = idx // cols, idx % cols
        y0, y1 = r * cell_h, (r + 1) * cell_h
        x0, x1 = c * cell_w, (c + 1) * cell_w
        is_back = (anim_name.lower() in back_anims) or ((r, c) in back_cells)
        merged_rgba[y0:y1, x0:x1] = cell
        tmpl_rgb[y0:y1, x0:x1] = segment_generic_cell(
            cell, is_back=is_back, has_weapon=args.has_weapon, anim_name=anim_name, frame_idx=fi
        )
        gt_mask[y0:y1, x0:x1] = cell[:, :, 3] > 128
        cells_meta.append({
            "index": idx, "row": r, "col": c, "anim": anim_name, "frame": fi, "isBack": is_back
        })

    anims_meta = []
    for anim_name, fname, start_idx, cnt in anim_groups:
        anim_cells = [
            {"row": cells_meta[i]["row"], "col": cells_meta[i]["col"], "frame": cells_meta[i]["frame"]}
            for i in range(start_idx, start_idx + cnt)
        ]
        anims_meta.append({"name": anim_name, "file": fname, "count": cnt, "cells": anim_cells})

    manifest = {
        "sourceMode": src_mode,
        "hasWeapon": bool(args.has_weapon),
        "hasBackFrames": any(cm["isBack"] for cm in cells_meta),
        "grid": {"cols": cols, "rows": rows, "cellW": cell_w, "cellH": cell_h, "ratio": ratio},
        "frameCount": n_frames,
        "animations": anims_meta,
        "cells": cells_meta,
    }

    # Save outputs
    merged_path = os.path.join(args.out_dir, "merged_1x.png")
    merged_prev = os.path.join(args.out_dir, "merged_preview.png")
    tmpl_1x_path = os.path.join(args.out_dir, "tmpl_seg_1x.png")
    tmpl_scaled_path = os.path.join(args.out_dir, f"tmpl_seg_{args.scale}x.png")
    gt_path = os.path.join(args.out_dir, "gt_mask.npz")
    manifest_path = os.path.join(args.out_dir, "manifest.json")

    merged_im = Image.fromarray(merged_rgba, "RGBA")
    merged_im.save(merged_path)
    bg = Image.new("RGBA", (W, H), (240, 240, 245, 255))
    bg.alpha_composite(merged_im)
    bg.convert("RGB").resize((W * args.scale, H * args.scale), Image.NEAREST).save(merged_prev)

    tmpl_im = Image.fromarray(tmpl_rgb, "RGB")
    tmpl_im.save(tmpl_1x_path)
    tmpl_im.resize((W * args.scale, H * args.scale), Image.NEAREST).save(tmpl_scaled_path)

    np.savez_compressed(gt_path, mask=gt_mask)
    with open(manifest_path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)

    print(json.dumps({
        "ok": True,
        "frames": n_frames,
        "grid": f"{cols}x{rows}",
        "ratio": ratio,
        "size1x": [W, H],
        "sizeScaled": [W * args.scale, H * args.scale],
        "merged": os.path.abspath(merged_path),
        "mergedPreview": os.path.abspath(merged_prev),
        "tmpl1x": os.path.abspath(tmpl_1x_path),
        "tmplScaled": os.path.abspath(tmpl_scaled_path),
        "gtMask": os.path.abspath(gt_path),
        "manifest": os.path.abspath(manifest_path),
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
