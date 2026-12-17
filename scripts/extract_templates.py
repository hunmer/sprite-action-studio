#!/usr/bin/env python3
"""Extract 6x6 semantic color-block + red back-outline templates from a 6x13 (384x832) frames64 sprite sheet.

Packs all 72 non-empty frames (rows 0..6 with rows 4 & 6 having 3 frames each, plus rows 7..12)
into two exact 1:1 (384x384 -> 4x nearest-neighbor 1536x1536) sheets:
  - Sheet A: 36 action / combat / idle / sitting / emote frames
  - Sheet B: 36 locomotion frames (front/side/back run & walk)

Color legend (chosen to avoid semantic color hallucinations like orange->fireball):
  - Black #000000 outline  : front / side facing
  - Bright Red #E60000     : back facing (no face drawn)
  - Sky Blue #66B8FF       : head / hair
  - Yellow #FFE680         : face (front/side only)
  - Pink #FF77CC           : hands / wrists (replaces orange to avoid fireball hallucination on attack frames)
  - Mint Green #70D888     : torso / upper arms
  - Lavender #C288FF       : lower body / legs
  - Cobalt Blue #3D62D6    : feet / boots
"""

import argparse
import colorsys
import json
import os
from collections import deque
import numpy as np
from PIL import Image

COL_OUT_FRONT = np.array([0,   0,   0  ], dtype=np.uint8)
COL_OUT_BACK  = np.array([230, 0,   0  ], dtype=np.uint8)
COL_SEAM_F    = np.array([65,  65,  65 ], dtype=np.uint8)
COL_SEAM_B    = np.array([150, 35,  35 ], dtype=np.uint8)

COL_HEAD      = np.array([102, 184, 255], dtype=np.uint8)  # Sky blue: head/hair
COL_FACE      = np.array([255, 230, 128], dtype=np.uint8)  # Yellow: face
COL_HAND      = np.array([255, 119, 204], dtype=np.uint8)  # Pink: hands/wrists
COL_TORSO     = np.array([112, 216, 136], dtype=np.uint8)  # Mint green: torso/upper arms
COL_LEGS      = np.array([194, 136, 255], dtype=np.uint8)  # Lavender: lower body/legs
COL_FEET      = np.array([61,  98,  214], dtype=np.uint8)  # Cobalt blue: feet/boots

# Standard 6x13 (72-frame) packing map -> Sheet A (6x6) + Sheet B (6x6)
SHEET_A_MAP = [
    [(0, c) for c in range(6)],
    [(1, c) for c in range(6)],
    [(2, c) for c in range(6)],
    [(3, c) for c in range(6)],
    [(4, 0), (4, 1), (4, 2), (6, 0), (6, 1), (6, 2)],
    [(5, c) for c in range(6)],
]
SHEET_B_MAP = [[(r, c) for c in range(6)] for r in range(7, 13)]
BACK_CELLS_A = {(2, 3)}
BACK_ROWS_B = {9, 12}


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


def segment_cell(cell_rgba: np.ndarray, is_back: bool = False) -> np.ndarray:
    h, w, _ = cell_rgba.shape
    alpha = cell_rgba[:, :, 3] > 128
    out = np.full((h, w, 3), 255, dtype=np.uint8)
    if not alpha.any():
        return out

    pad = np.pad(alpha, 1, mode='constant', constant_values=False)
    eroded = pad[1:-1, 1:-1] & pad[:-2, 1:-1] & pad[2:, 1:-1] & pad[1:-1, :-2] & pad[1:-1, 2:]
    outer_border = alpha & (~eroded)
    interior = alpha & eroded

    ys, xs = np.where(alpha)
    y_min, y_max = int(ys.min()), int(ys.max())
    x_min, x_max = int(xs.min()), int(xs.max())
    spr_h = max(1, y_max - y_min + 1)

    rgb = cell_rgba[:, :, :3].astype(np.float32) / 255.0
    lum = 0.299 * rgb[:, :, 0] + 0.587 * rgb[:, :, 1] + 0.114 * rgb[:, :, 2]

    skin_mask = np.zeros((h, w), dtype=bool)
    part_map = np.zeros((h, w), dtype=np.int32)

    for y in range(y_min, y_max + 1):
        rel_y = (y - y_min) / spr_h
        for x in range(x_min, x_max + 1):
            if not interior[y, x]:
                continue
            r, g, b = rgb[y, x]
            hh, ss, vv = colorsys.rgb_to_hsv(r, g, b)
            hd = hh * 360.0

            if vv < 0.21 or lum[y, x] < 0.17:
                # Erase headband / hair-knot creases on back of head
                if is_back and rel_y < 0.34:
                    part_map[y, x] = 1
                else:
                    part_map[y, x] = 9
                continue

            is_skin = (8 <= hd <= 48) and (vv >= 0.50) and (ss >= 0.15)
            is_green = (58 <= hd <= 170)
            is_brown = (5 <= hd <= 58) and (vv < 0.50)

            if is_skin:
                skin_mask[y, x] = True
                part_map[y, x] = 3  # Hand by default; largest upper component promoted to Face
            elif is_green:
                part_map[y, x] = 1 if rel_y < 0.43 else 4
            elif is_brown:
                if rel_y < 0.28:
                    part_map[y, x] = 1  # Remove headband bias
                elif rel_y > 0.83:
                    part_map[y, x] = 6
                else:
                    part_map[y, x] = 5
            else:
                if rel_y < 0.42:
                    part_map[y, x] = 1
                elif rel_y < 0.65:
                    part_map[y, x] = 4
                elif rel_y < 0.84:
                    part_map[y, x] = 5
                else:
                    part_map[y, x] = 6

    face_ys = []
    if not is_back and skin_mask.any():
        comps = connected_components(skin_mask)
        upper_comps = [c for c in comps if (np.mean([p[0] for p in c]) - y_min) / spr_h < 0.48]
        if upper_comps:
            face_comp = max(upper_comps, key=len)
            for py, px in face_comp:
                part_map[py, px] = 2
                face_ys.append(py)

    if (not is_back) and len(face_ys) >= 4:
        neck_y = max(face_ys) + 1
        for y in range(y_min, y_max + 1):
            for x in range(x_min, x_max + 1):
                if part_map[y, x] in (1, 4):
                    part_map[y, x] = 1 if y <= neck_y else 4

    for y in range(max(y_min, y_max - 4), y_max + 1):
        for x in range(x_min, x_max + 1):
            if part_map[y, x] == 5:
                part_map[y, x] = 6

    out[part_map == 1] = COL_HEAD
    out[part_map == 2] = COL_FACE
    out[part_map == 3] = COL_HAND
    out[part_map == 4] = COL_TORSO
    out[part_map == 5] = COL_LEGS
    out[part_map == 6] = COL_FEET
    out[part_map == 9] = COL_SEAM_B if is_back else COL_SEAM_F
    out[outer_border]  = COL_OUT_BACK if is_back else COL_OUT_FRONT
    return out


def main():
    ap = argparse.ArgumentParser(description="Extract semantic color-block 6x6 templates from a 384x832 frames64 sprite sheet.")
    ap.add_argument("--source", required=True, help="Path to 384x832 RGBA frames64 source sprite sheet")
    ap.add_argument("--out-dir", required=True, help="Directory to write templates and gt_mask_reference.npz")
    ap.add_argument("--scale", type=int, default=4, help="Nearest-neighbor upscale factor (default: 4 -> 1536x1536)")
    args = ap.parse_args()

    os.makedirs(args.out_dir, exist_ok=True)
    im = Image.open(args.source).convert("RGBA")
    arr = np.array(im)
    if arr.shape[:2] != (832, 384):
        raise ValueError(f"Expected 384x832 sprite sheet (6x13 of 64x64 cells), got {im.size}")

    sheet_a = np.full((384, 384, 3), 255, dtype=np.uint8)
    gt_mask_a = np.zeros((384, 384), dtype=bool)
    for rn, cells in enumerate(SHEET_A_MAP):
        for cn, (ro, co) in enumerate(cells):
            cell = arr[ro*64:(ro+1)*64, co*64:(co+1)*64]
            sheet_a[rn*64:(rn+1)*64, cn*64:(cn+1)*64] = segment_cell(cell, is_back=((ro, co) in BACK_CELLS_A))
            gt_mask_a[rn*64:(rn+1)*64, cn*64:(cn+1)*64] = cell[:, :, 3] > 128

    sheet_b = np.full((384, 384, 3), 255, dtype=np.uint8)
    gt_mask_b = np.zeros((384, 384), dtype=bool)
    for rn, cells in enumerate(SHEET_B_MAP):
        for cn, (ro, co) in enumerate(cells):
            cell = arr[ro*64:(ro+1)*64, co*64:(co+1)*64]
            sheet_b[rn*64:(rn+1)*64, cn*64:(cn+1)*64] = segment_cell(cell, is_back=(ro in BACK_ROWS_B))
            gt_mask_b[rn*64:(rn+1)*64, cn*64:(cn+1)*64] = cell[:, :, 3] > 128

    for name, img_arr in [("tmpl_seg_sheetA", sheet_a), ("tmpl_seg_sheetB", sheet_b)]:
        im_1x = Image.fromarray(img_arr, "RGB")
        im_1x.save(os.path.join(args.out_dir, f"{name}_1x.png"))
        im_1x.resize((384 * args.scale, 384 * args.scale), Image.NEAREST).save(
            os.path.join(args.out_dir, f"{name}_{args.scale}x.png")
        )

    np.savez_compressed(
        os.path.join(args.out_dir, "gt_mask_reference.npz"),
        mask_a=gt_mask_a,
        mask_b=gt_mask_b,
        sheet_a_map=np.array(SHEET_A_MAP, dtype=np.int32),
        sheet_b_map=np.array(SHEET_B_MAP, dtype=np.int32),
    )

    print(json.dumps({
        "ok": True,
        "outDir": os.path.abspath(args.out_dir),
        "sheetA": os.path.abspath(os.path.join(args.out_dir, f"tmpl_seg_sheetA_{args.scale}x.png")),
        "sheetB": os.path.abspath(os.path.join(args.out_dir, f"tmpl_seg_sheetB_{args.scale}x.png")),
        "gtMask": os.path.abspath(os.path.join(args.out_dir, "gt_mask_reference.npz")),
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
