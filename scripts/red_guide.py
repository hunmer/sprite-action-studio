#!/usr/bin/env python3
"""Code-driven red bounding boxes & 6-row anchor-guided migration sheet utilities.

Provides two core visual-constraint builders for sprite-action-studio:
  1. render_red_bordered_sheet(): Adds crisp code-drawn red bounding boxes (and optional
     row head/foot horizontal guide lines) to any preset sprite sheet to strictly constrain
     AI drawing bounds during downstream character transfer / outfit dressing.
  2. build_row_migration_sheet() + extract_row_migration_sheet(): Inspired by
     sprite-style-transfer, builds an N-row (default 6-row) migration canvas where:
       - Column 0 on EVERY row contains the current semantic Octopath mannequin anchor
         matching that row's facing direction (front / 45° / side / back).
       - Two red horizontal guide lines run from the anchor's head top and foot bottom
         all the way to the rightmost edge of the canvas.
       - Columns 1..M on the right hold the source action frames to migrate, each framed
         by its own red grid box strictly bounded within (never exceeding) the two
         horizontal guide lines.
"""
from __future__ import annotations

import collections
import json
import math
import os
from typing import Any

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

RED_GUIDE_RGB = (225, 45, 45)  # #E12D2D crisp red guide color (matches sprite-style-transfer)

# Official Octopath semantic color-block palette (with crisp black eyes on front/side)
PALETTE_FRONT = np.array([
    [0,   0,   0  ],  # Black outer outline & eyes
    [65,  65,  65 ],  # Dark gray interior seam
    [102, 184, 255],  # Sky blue head
    [255, 230, 128],  # Yellow face
    [255, 119, 204],  # Pink hands
    [112, 216, 136],  # Mint green torso
    [194, 136, 255],  # Lavender legs
    [61,  98,  214],  # Cobalt blue feet
], dtype=np.float32)

PALETTE_BACK = np.array([
    [230, 0,   0  ],  # Bright red outer outline
    [150, 35,  35 ],  # Dark red interior seam
    [102, 184, 255],  # Sky blue head
    [255, 119, 204],  # Pink hands
    [112, 216, 136],  # Mint green torso
    [194, 136, 255],  # Lavender legs
    [61,  98,  214],  # Cobalt blue feet
], dtype=np.float32)

LIBTV_RATIOS = [
    ("1:1",  1.0),
    ("4:3",  4.0 / 3.0),
    ("3:4",  3.0 / 4.0),
    ("3:2",  3.0 / 2.0),
    ("2:3",  2.0 / 3.0),
    ("5:4",  5.0 / 4.0),
    ("4:5",  4.0 / 5.0),
    ("16:9", 16.0 / 9.0),
    ("9:16", 9.0 / 16.0),
]


def closest_libtv_ratio(width: int, height: int) -> str:
    aspect = width / max(1.0, float(height))
    return min(LIBTV_RATIOS, key=lambda kv: abs(math.log(aspect / kv[1])))[0]


def sprite_vertical_bounds(cell_rgba: np.ndarray) -> tuple[int, int, int, int] | None:
    """Return (x_min, y_min, x_max, y_max) inclusive in 1x cell coordinates, or None if empty."""
    m = cell_rgba[:, :, 3] > 0
    if not m.any():
        return None
    ys, xs = np.where(m)
    return int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())


def render_red_bordered_sheet(
    sheet_rgba: Image.Image,
    cols: int,
    rows: int,
    cell_w: int = 64,
    cell_h: int = 64,
    scale: int = 4,
    line_width: int = 2,
    pad_x_1x: int = 1,
    pad_y_1x: int = 1,
    draw_row_lines: bool = True,
    bg_rgb: tuple[int, int, int] = (255, 255, 255),
    box_rgb: tuple[int, int, int] = RED_GUIDE_RGB,
) -> tuple[Image.Image, dict[str, Any]]:
    """Render an upscaled preset sprite sheet with code-drawn red boxes matching actual character width/height.

    For each row:
      - Computes the actual sprite width & height bounds (tight to the sprite's real pixel width,
        not the full cell width) with minimal clearance outside the outline.
      - Optionally draws two horizontal red guide lines across the row at [y_line_top, y_line_bot].
      - Draws a crisp red bounding box around every non-empty sprite matching actual character width
        and strictly bounded within [y_line_top, y_line_bot].
    """
    arr = np.array(sheet_rgba.convert("RGBA"))
    W_up, H_up = cols * cell_w * scale, rows * cell_h * scale
    canvas = Image.new("RGBA", (W_up, H_up), (*bg_rgb, 255))
    up_sprites = sheet_rgba.convert("RGBA").resize((W_up, H_up), Image.NEAREST)
    canvas.alpha_composite(up_sprites)
    out = canvas.convert("RGB")
    dr = ImageDraw.Draw(out)

    rows_meta: list[dict[str, Any]] = []
    for r in range(rows):
        row_boxes_1x: list[tuple[int, tuple[int, int, int, int]]] = []
        for c in range(cols):
            cell = arr[r * cell_h : (r + 1) * cell_h, c * cell_w : (c + 1) * cell_w]
            bb = sprite_vertical_bounds(cell)
            if bb is not None:
                row_boxes_1x.append((c, bb))
        if not row_boxes_1x:
            continue

        # Reference vertical bounds from the first sprite on the row (or row median/tight bounds)
        row_top_1x = min(bb[1] for _, bb in row_boxes_1x)
        row_bot_1x = max(bb[3] for _, bb in row_boxes_1x)
        y_cell0 = r * cell_h * scale
        y_line_top = max(y_cell0 + 2, y_cell0 + row_top_1x * scale - line_width - pad_y_1x * scale)
        y_line_bot = min((r + 1) * cell_h * scale - 2, y_cell0 + (row_bot_1x + 1) * scale + pad_y_1x * scale)

        if draw_row_lines:
            first_c, first_bb = row_boxes_1x[0]
            x_left = max(4, first_c * cell_w * scale + first_bb[0] * scale - pad_x_1x * scale)
            x_right = W_up - 6
            for d in range(line_width):
                dr.line([(x_left, y_line_top + d), (x_right, y_line_top + d)], fill=box_rgb)
                dr.line([(x_left, y_line_bot - d), (x_right, y_line_bot - d)], fill=box_rgb)

        cell_boxes_px = []
        for c, bb in row_boxes_1x:
            x_cell0 = c * cell_w * scale
            x_cell1 = (c + 1) * cell_w * scale
            # Tight to actual character width (bb[0]..bb[2]) + minimal 1 art-px outline clearance
            bx0 = max(x_cell0 + 2, x_cell0 + bb[0] * scale - line_width - pad_x_1x * scale)
            bx1 = min(x_cell1 - 3, x_cell0 + (bb[2] + 1) * scale + pad_x_1x * scale + line_width - 1)
            for d in range(line_width):
                dr.rectangle([bx0 + d, y_line_top + d, bx1 - d, y_line_bot - d], outline=box_rgb)
            cell_boxes_px.append({"col": c, "box_px": [int(bx0), int(y_line_top), int(bx1), int(y_line_bot)]})

        rows_meta.append({
            "row": r,
            "y_line_top": int(y_line_top),
            "y_line_bot": int(y_line_bot),
            "cells": cell_boxes_px,
        })

    meta = {
        "cols": cols,
        "rows": rows,
        "cell_width": cell_w,
        "cell_height": cell_h,
        "scale": scale,
        "size_px": [W_up, H_up],
        "ratio": closest_libtv_ratio(W_up, H_up),
        "box_color": "#%02X%02X%02X" % box_rgb,
        "rows_guide": rows_meta,
    }
    return out, meta


def pick_anchor_for_action(
    strips_dir: str,
    action_key: str,
    ainfo: dict[str, Any],
) -> tuple[Image.Image, str]:
    """Pick the matching current semantic mannequin anchor frame (64x64 RGBA) for a row."""
    rel = str(ainfo.get("strip") or f"{action_key}.png").replace("\\", "/")
    is_back = bool(ainfo.get("back")) or any(t in rel for t in ("-135", "-180")) or ("_ne_" in action_key) or action_key.endswith("_up")
    if is_back:
        cands = [("idle/idle-180.png", 0), ("walk/walk-180.png", 0)]
    elif "-0" in rel or action_key.endswith("_down") or action_key in ("cheer_jump", "stretch", "victory", "shrug", "wave"):
        cands = [("idle/idle-0.png", 0), ("idle/idle-0.png", 1), ("walk/walk-0.png", 0)]
    elif "-90" in rel or action_key.endswith("_left") or action_key in ("jump_slash", "hurt", "guard", "ready", "crouch", "downed"):
        cands = [("idle/idle-90.png", 0), ("walk/walk-90.png", 0), ("idle/idle-45-breath.png", 0)]
    else:
        cands = [("idle/idle-45-breath.png", 0), ("idle/idle-90.png", 0), ("walk/walk-90.png", 0), ("idle/idle-0.png", 0)]

    chosen: tuple[str, int] | None = None
    for c_rel, c_idx in cands:
        if os.path.exists(os.path.join(strips_dir, c_rel.replace("/", os.sep))):
            chosen = (c_rel, c_idx)
            break
    if chosen is None:
        # Final fallback: any existing png inside strips_dir
        for root, _, files in os.walk(strips_dir):
            for fn in sorted(files):
                if fn.endswith(".png"):
                    chosen = (os.path.relpath(os.path.join(root, fn), strips_dir).replace("\\", "/"), 0)
                    break
            if chosen is not None:
                break
    if chosen is None:
        raise FileNotFoundError(f"No anchor strip found inside {strips_dir}")

    path = os.path.join(strips_dir, chosen[0].replace("/", os.sep))
    im = Image.open(path).convert("RGBA")
    fidx = min(chosen[1], max(0, im.size[0] // 64 - 1))
    cell = im.crop((fidx * 64, 0, (fidx + 1) * 64, 64))
    # Flip left-facing 45° anchor horizontally for SE (front-right diagonal) rows so gaze direction matches
    if "_se_" in action_key and chosen[0] in ("idle/idle-45-breath.png", "idle/idle-90.png"):
        cell = cell.transpose(Image.FLIP_LEFT_RIGHT)
        return cell, f"{chosen[0]}#{fidx}:flipX"
    return cell, f"{chosen[0]}#{fidx}"


def fit_source_frame_between_lines(
    cell_rgba: Image.Image,
    target_top_1x: int,
    target_bot_1x: int,
    cell_w: int = 64,
    cell_h: int = 64,
) -> Image.Image:
    """Ensure a source action frame sits cleanly within [target_top_1x, target_bot_1x]
    without exceeding the anchor's head/foot horizontal guide lines.
    """
    arr = np.array(cell_rgba.convert("RGBA"))
    bb = sprite_vertical_bounds(arr)
    if bb is None:
        return cell_rgba
    x0, y0, x1, y1 = bb
    sp_h = y1 - y0 + 1
    sp_w = x1 - x0 + 1
    avail_h = max(8, target_bot_1x - target_top_1x + 1)

    # Only adjust if sprite protrudes above target_top_1x or below target_bot_1x
    if y0 >= target_top_1x and y1 <= target_bot_1x:
        return cell_rgba

    crop = cell_rgba.crop((x0, y0, x1 + 1, y1 + 1))
    if sp_h > avail_h:
        # Uniformly downscale just enough to stay inside [target_top_1x, target_bot_1x]
        ratio = avail_h / float(sp_h)
        new_h = avail_h
        new_w = max(1, int(round(sp_w * ratio)))
        crop = crop.resize((new_w, new_h), Image.NEAREST)
        cx = int(round((x0 + x1 + 1) * 0.5))
        dst_x = max(2, min(cell_w - new_w - 2, cx - new_w // 2))
        dst_y = target_bot_1x - new_h + 1
    else:
        # Shift vertically into [target_top_1x, target_bot_1x]
        dst_x = x0
        if y1 > target_bot_1x:
            dst_y = target_bot_1x - sp_h + 1
        else:
            dst_y = target_top_1x

    out = Image.new("RGBA", (cell_w, cell_h), (0, 0, 0, 0))
    out.paste(crop, (dst_x, dst_y), crop)
    return out


def measure_head_width_1x(cell_rgba: np.ndarray) -> int:
    """Measure horizontal width of the top 30% (head zone) of a 1x RGBA sprite."""
    m = cell_rgba[:, :, 3] > 0
    if not m.any():
        return 0
    ys, xs = np.where(m)
    y0, y1 = int(ys.min()), int(ys.max())
    h = max(1, y1 - y0 + 1)
    head_m = m[y0 : y0 + max(4, int(round(h * 0.30))), :]
    hxs = np.where(head_m)[1]
    return int(hxs.max() - hxs.min() + 1) if len(hxs) else 0


def slim_ghost_to_anchor(
    cell_rgba: Image.Image,
    scale_x: float,
    scale_y: float,
    anchor_bot_1x: int,
    cell_w: int = 64,
    cell_h: int = 64,
) -> Image.Image:
    """Proportion-normalize a bulky legacy pose sprite to match Column-0 Octopath slenderness,
    keeping bottom-center anchored cleanly at the sprite's original foot Y (clamped to anchor_bot_1x).
    """
    if abs(scale_x - 1.0) < 0.02 and abs(scale_y - 1.0) < 0.02:
        return cell_rgba
    arr = np.array(cell_rgba.convert("RGBA"))
    bb = sprite_vertical_bounds(arr)
    if bb is None:
        return cell_rgba
    x0, y0, x1, y1 = bb
    sp_w, sp_h = x1 - x0 + 1, y1 - y0 + 1
    crop = cell_rgba.crop((x0, y0, x1 + 1, y1 + 1))
    # For lying-flat/horizontal frames (sp_w > sp_h * 1.1), scale uniformly so limbs don't squish
    if sp_w > sp_h * 1.1:
        u = min(scale_x, scale_y) if scale_y < 1.0 else max(0.84, scale_x)
        new_w = max(1, int(round(sp_w * u)))
        new_h = max(1, int(round(sp_h * u)))
    else:
        new_w = max(1, int(round(sp_w * scale_x)))
        new_h = max(1, int(round(sp_h * scale_y)))
    resized = crop.resize((new_w, new_h), Image.NEAREST)
    cx = int(round((x0 + x1 + 1) * 0.5))
    dst_x = max(1, min(cell_w - new_w - 1, cx - new_w // 2))
    dst_y = max(1, min(cell_h - new_h - 1, min(y1, anchor_bot_1x) - new_h + 1))
    out = Image.new("RGBA", (cell_w, cell_h), (0, 0, 0, 0))
    out.paste(resized, (dst_x, dst_y), resized)
    return out


def apply_ghost_opacity(
    cell_rgba: Image.Image,
    opacity: float = 0.22,
    scale: int = 4,
    blur_radius: float = 0.0,
) -> Image.Image:
    """Render source pose sprite as a soft, low-weight translucent pose ghost so it conveys posture
    and limb angles WITHOUT dominating body proportions or color weight.
    """
    arr = np.array(cell_rgba.convert("RGBA")).copy()
    alpha_m = arr[:, :, 3] > 0
    if alpha_m.any():
        rgb = arr[:, :, :3].astype(np.float32)
        luma = 0.299 * rgb[:, :, 0] + 0.587 * rgb[:, :, 1] + 0.114 * rgb[:, :, 2]
        soft = np.clip(95.0 + (luma / 255.0) * 85.0, 95.0, 180.0)
        arr[alpha_m, 0] = soft[alpha_m].astype(np.uint8)
        arr[alpha_m, 1] = soft[alpha_m].astype(np.uint8)
        arr[alpha_m, 2] = soft[alpha_m].astype(np.uint8)
    arr[:, :, 3] = np.round(arr[:, :, 3].astype(np.float32) * float(np.clip(opacity, 0.04, 1.0))).astype(np.uint8)
    up = Image.fromarray(arr, "RGBA").resize((cell_rgba.width * scale, cell_rgba.height * scale), Image.NEAREST)
    if blur_radius > 0:
        up = up.filter(ImageFilter.GaussianBlur(radius=blur_radius))
    return up


def build_row_migration_sheet(
    row_specs: list[dict[str, Any]],
    strips_dir: str,
    out_png_path: str,
    cell_w: int = 64,
    cell_h: int = 64,
    scale: int = 4,
    min_cols: int = 0,
    line_width: int = 2,
    ghost_opacity: float = 0.22,
    ghost_blur: float = 0.0,
    normalize_ghost: bool = True,
    bg_rgb: tuple[int, int, int] = (255, 255, 255),
    box_rgb: tuple[int, int, int] = RED_GUIDE_RGB,
) -> dict[str, Any]:
    """Build an N-row (typically 6-row) anchor-guided action migration reference sheet.

    Design rules:
      - Column 0 on EVERY row contains the full-opacity current semantic Octopath mannequin anchor.
      - Two red horizontal guide lines extend from the Column-0 anchor's head top and foot bottom
        all the way to the rightmost edge.
      - Columns 1..M on the right contain the source pose sprites at LOW opacity (ghost_opacity)
        so they act strictly as faint posture guides without pulling body width/head size toward
        the legacy bulky proportions; ghost sprites may freely extend beyond the red boxes.
      - Each right-side action frame gets a red box whose WIDTH equals the Column-0 anchor's
        ACTUAL character width (not the full 64px cell width) and whose TOP/BOTTOM strictly sit on
        the two horizontal guide lines (never exceeding the two lines).
    """
    n_rows = len(row_specs)
    if n_rows == 0:
        raise ValueError("row_specs cannot be empty.")

    loaded_rows = []
    max_action_frames = 1
    for spec in row_specs:
        src_im = Image.open(spec["strip_path"]).convert("RGBA")
        total_f = max(1, src_im.size[0] // cell_w)
        s0, s1 = spec.get("frame_slice") or (0, total_f)
        s0, s1 = max(0, int(s0)), min(total_f, int(s1))
        frames = [src_im.crop((i * cell_w, 0, (i + 1) * cell_w, cell_h)) for i in range(s0, s1)]
        max_action_frames = max(max_action_frames, len(frames))
        loaded_rows.append((spec, frames, (s0, s1)))

    total_cols = max(min_cols, 1 + max_action_frames)
    W_up = total_cols * cell_w * scale
    H_up = n_rows * cell_h * scale
    canvas_rgba = Image.new("RGBA", (W_up, H_up), (*bg_rgb, 255))

    rows_meta: list[dict[str, Any]] = []
    guide_draw_ops: list[dict[str, Any]] = []

    for r_idx, (spec, frames, fslice) in enumerate(loaded_rows):
        anchor_im = spec["anchor_rgba"]
        anchor_arr = np.array(anchor_im.convert("RGBA"))
        abb = sprite_vertical_bounds(anchor_arr)
        if abb is None:
            a_x0, a_top, a_x1, a_bot = 23, 25, 40, 62
        else:
            a_x0, a_top, a_x1, a_bot = abb

        anchor_w_1x = a_x1 - a_x0 + 1
        y_cell0 = r_idx * cell_h * scale

        # Paste Column 0 anchor mannequin at 100% opacity
        anchor_up = anchor_im.resize((cell_w * scale, cell_h * scale), Image.NEAREST)
        canvas_rgba.alpha_composite(anchor_up, (0, y_cell0))

        # Horizontal guide lines aligned right outside Column 0 anchor head top & foot bottom
        y_line_top = max(y_cell0 + 2, y_cell0 + a_top * scale - line_width - 1)
        y_line_bot = min((r_idx + 1) * cell_h * scale - 2, y_cell0 + (a_bot + 1) * scale + 1)

        # Compute automatic horizontal slimming factor if legacy source head/body is bulkier than Column-0 anchor
        ghost_sx = 1.0
        if normalize_ghost:
            anc_hw = measure_head_width_1x(anchor_arr)
            upright_hws = []
            for frm in frames:
                fa = np.array(frm.convert("RGBA"))
                fbb = sprite_vertical_bounds(fa)
                if fbb is not None and (fbb[3] - fbb[1] + 1) >= (fbb[2] - fbb[0] + 1):
                    hw = measure_head_width_1x(fa)
                    if hw > 0:
                        upright_hws.append(hw)
            if anc_hw > 0 and upright_hws:
                med_hw = float(np.median(upright_hws))
                if med_hw > anc_hw * 1.05:
                    ghost_sx = max(0.76, min(1.0, anc_hw / med_hw))

        # Paste Columns 1..len(frames) proportion-normalized, low-opacity pose ghost sprites (may freely exceed red box!)
        boxes_px = []
        for fi, frm in enumerate(frames):
            col = fi + 1
            x_cell0 = col * cell_w * scale
            if ghost_opacity > 0:
                norm_frm = slim_ghost_to_anchor(frm, scale_x=ghost_sx, scale_y=1.0, anchor_bot_1x=a_bot, cell_w=cell_w, cell_h=cell_h)
                frm_up = apply_ghost_opacity(norm_frm, opacity=ghost_opacity, scale=scale, blur_radius=ghost_blur)
                canvas_rgba.alpha_composite(frm_up, (x_cell0, y_cell0))

            # Red box width = ACTUAL character width of Column-0 anchor (centered at anchor's X position in cell)
            bx0 = x_cell0 + a_x0 * scale - line_width
            bx1 = x_cell0 + (a_x1 + 1) * scale + line_width - 1
            boxes_px.append([int(bx0), int(y_line_top), int(bx1), int(y_line_bot)])

        guide_draw_ops.append({
            "x_anchor_start": max(2, a_x0 * scale - line_width),
            "y_line_top": int(y_line_top),
            "y_line_bot": int(y_line_bot),
            "boxes_px": boxes_px,
        })
        rows_meta.append({
            "row": r_idx,
            "action": spec["action"],
            "label": spec["label"],
            "strip_rel": spec.get("strip_rel", ""),
            "strip_path": os.path.abspath(spec["strip_path"]),
            "frame_slice": list(fslice),
            "frame_count": len(frames),
            "is_back": bool(spec.get("is_back", False)),
            "anchor_ref": spec.get("anchor_ref", ""),
            "anchor_bbox_1x": [a_x0, a_top, a_x1, a_bot],
            "anchor_width_1x": int(anchor_w_1x),
            "ghost_opacity": float(ghost_opacity),
            "y_line_top_px": int(y_line_top),
            "y_line_bot_px": int(y_line_bot),
            "boxes_px": boxes_px,
        })

    out_rgb = canvas_rgba.convert("RGB")
    dr = ImageDraw.Draw(out_rgb)
    for op in guide_draw_ops:
        x0 = op["x_anchor_start"]
        x1 = W_up - 6
        yt = op["y_line_top"]
        yb = op["y_line_bot"]
        # 1) Top & bottom horizontal red guide lines from anchor head top / foot bottom to rightmost edge
        for d in range(line_width):
            dr.line([(x0, yt + d), (x1, yt + d)], fill=box_rgb)
            dr.line([(x0, yb - d), (x1, yb - d)], fill=box_rgb)
        # 2) Per-frame red box matching Column-0 anchor's ACTUAL width, strictly between the two lines
        for bx0, byt, bx1, byb in op["boxes_px"]:
            for d in range(line_width):
                dr.rectangle([bx0 + d, byt + d, bx1 - d, byb - d], outline=box_rgb)

    os.makedirs(os.path.dirname(os.path.abspath(out_png_path)), exist_ok=True)
    out_rgb.save(out_png_path)

    meta = {
        "image": os.path.abspath(out_png_path),
        "cols": total_cols,
        "rows": n_rows,
        "cell_width": cell_w,
        "cell_height": cell_h,
        "scale": scale,
        "ghost_opacity": float(ghost_opacity),
        "size_px": [W_up, H_up],
        "ratio": closest_libtv_ratio(W_up, H_up),
        "box_color": "#%02X%02X%02X" % box_rgb,
        "row_items": rows_meta,
    }
    meta_path = os.path.splitext(out_png_path)[0] + ".meta.json"
    with open(meta_path, "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)
        f.write("\n")
    meta["meta_path"] = os.path.abspath(meta_path)
    return meta


# ---------------------------------------------------------------------------
# 1x Transparent RGBA Recovery & Semantic Palette Snapping for Migration Output
# ---------------------------------------------------------------------------

def flood_bg_mask(arr: np.ndarray, thresh: int = 232, sat_thresh: int = 24) -> np.ndarray:
    H, W, _ = arr.shape
    r = arr[:, :, 0].astype(np.int16)
    g = arr[:, :, 1].astype(np.int16)
    b = arr[:, :, 2].astype(np.int16)
    cmax = np.maximum(np.maximum(r, g), b)
    cmin = np.minimum(np.minimum(r, g), b)
    sat = cmax - cmin
    is_bg_cand = (cmin >= thresh) & (sat <= sat_thresh)

    bg = np.zeros((H, W), dtype=bool)
    q: collections.deque[tuple[int, int]] = collections.deque()
    for x in range(W):
        for y in (0, H - 1):
            if is_bg_cand[y, x] and not bg[y, x]:
                bg[y, x] = True
                q.append((y, x))
    for y in range(H):
        for x in (0, W - 1):
            if is_bg_cand[y, x] and not bg[y, x]:
                bg[y, x] = True
                q.append((y, x))
    while q:
        y, x = q.popleft()
        for ny, nx in ((y - 1, x), (y + 1, x), (y, x - 1), (y, x + 1)):
            if 0 <= ny < H and 0 <= nx < W and is_bg_cand[ny, nx] and not bg[ny, nx]:
                bg[ny, nx] = True
                q.append((ny, nx))
    fg = ~bg
    bright_neutral = (cmin >= thresh - 24) & (sat <= sat_thresh + 10)
    for _ in range(2):
        adj_bg = np.zeros_like(bg)
        adj_bg[1:, :] |= bg[:-1, :]
        adj_bg[:-1, :] |= bg[1:, :]
        adj_bg[:, 1:] |= bg[:, :-1]
        adj_bg[:, :-1] |= bg[:, 1:]
        strip = fg & bright_neutral & adj_bg
        if not strip.any():
            break
        bg |= strip
        fg = ~bg
    return fg


def erase_residual_guide_lines(arr: np.ndarray, meta: dict[str, Any]) -> np.ndarray:
    """Safely erase any leftover straight red horizontal/vertical guide lines near box edges
    without ever touching the sprite pixels inside.
    """
    out = arr.copy()
    H, W, _ = out.shape
    ref_w, ref_h = meta["size_px"]
    sx, sy = W / float(ref_w), H / float(ref_h)

    r = out[:, :, 0].astype(np.int16)
    g = out[:, :, 1].astype(np.int16)
    b = out[:, :, 2].astype(np.int16)
    is_red = (r >= 165) & (g <= 95) & (b <= 95) & ((r - np.maximum(g, b)) >= 80)

    # Clear straight red runs along the known horizontal guide lines (within +-4px band)
    for rinfo in meta["row_items"]:
        for y_ref in (rinfo["y_line_top_px"], rinfo["y_line_bot_px"]):
            yc = int(round(y_ref * sy))
            y0, y1 = max(0, yc - 5), min(H, yc + 6)
            band = is_red[y0:y1, :]
            # Erase red pixels in thin horizontal strips where >20% of row is red (clearly a guide line)
            for yy in range(y0, y1):
                if is_red[yy, :].mean() > 0.12:
                    out[yy, is_red[yy, :]] = 255

        # Clear vertical red box sides (within +-5px of each box's left/right x)
        for bx0, byt, bx1, byb in rinfo["boxes_px"]:
            ry0 = max(0, int(round(byt * sy)) - 6)
            ry1 = min(H, int(round(byb * sy)) + 7)
            for x_ref in (bx0, bx1):
                xc = int(round(x_ref * sx))
                x0, x1 = max(0, xc - 5), min(W, xc + 6)
                for xx in range(x0, x1):
                    col_red = is_red[ry0:ry1, xx]
                    if col_red.mean() > 0.35:
                        out[ry0:ry1, xx][col_red] = 255
    return out


def sample_cell_1x(
    arr: np.ndarray,
    fg_hi: np.ndarray,
    r: int,
    c: int,
    cell_w: int,
    cell_h: int,
    step_y: float,
    step_x: float,
) -> np.ndarray:
    H, W, _ = arr.shape
    ty_start, tx_start = r * cell_h, c * cell_w
    hy0 = max(0, int(ty_start * step_y))
    hy1 = min(H, int(round((ty_start + cell_h) * step_y)))
    hx0 = max(0, int(tx_start * step_x))
    hx1 = min(W, int(round((tx_start + cell_w) * step_x)))
    if not fg_hi[hy0:hy1, hx0:hx1].any():
        return np.zeros((cell_h, cell_w, 4), dtype=np.uint8)

    cell_rgb_f = arr[hy0:hy1, hx0:hx1].astype(np.float32)
    cell_fg = fg_hi[hy0:hy1, hx0:hx1]
    gx = np.abs(np.diff(cell_rgb_f, axis=1, prepend=cell_rgb_f[:, :1, :])).mean(axis=2)
    gy = np.abs(np.diff(cell_rgb_f, axis=0, prepend=cell_rgb_f[:1, :, :])).mean(axis=2)
    grad = gx + gy

    offsets = np.linspace(-0.4, 0.4, 9)
    ty_idx = np.arange(cell_h, dtype=np.float32)
    tx_idx = np.arange(cell_w, dtype=np.float32)
    ch, cw = cell_fg.shape
    best_ox, best_oy = 0.0, 0.0
    best_score = float("inf")
    for oy in offsets:
        ys = np.clip(np.round((ty_idx + 0.5 + oy) * step_y).astype(int) - (hy0 - int(ty_start * step_y)), 0, ch - 1)
        for ox in offsets:
            xs = np.clip(np.round((tx_idx + 0.5 + ox) * step_x).astype(int) - (hx0 - int(tx_start * step_x)), 0, cw - 1)
            sub_fg = cell_fg[np.ix_(ys, xs)]
            if sub_fg.sum() < 16:
                continue
            score = float(grad[np.ix_(ys, xs)][sub_fg].mean())
            if score < best_score:
                best_score = score
                best_ox, best_oy = float(ox), float(oy)

    out = np.zeros((cell_h, cell_w, 4), dtype=np.uint8)
    for dy in range(cell_h):
        ty = ty_start + dy
        y0 = max(0, int(round((ty + 0.25 + best_oy) * step_y)))
        y1 = min(H, max(y0 + 1, int(round((ty + 0.75 + best_oy) * step_y))))
        for dx in range(cell_w):
            tx = tx_start + dx
            x0 = max(0, int(round((tx + 0.25 + best_ox) * step_x)))
            x1 = min(W, max(x0 + 1, int(round((tx + 0.75 + best_ox) * step_x))))
            patch_fg = fg_hi[y0:y1, x0:x1]
            if patch_fg.mean() >= 0.5:
                pts = arr[y0:y1, x0:x1][patch_fg]
                if len(pts) > 2:
                    med = np.median(pts, axis=0)
                    dists = np.sum((pts.astype(np.float32) - med) ** 2, axis=1)
                    out[dy, dx, :3] = pts[int(np.argmin(dists))]
                else:
                    out[dy, dx, :3] = np.median(pts, axis=0).astype(np.uint8)
                out[dy, dx, 3] = 255
    return out


def keep_main_sprite_components(cell: np.ndarray, min_blob: int = 12) -> np.ndarray:
    """Drop tiny stray pixels and thin border-touching red-line fragments."""
    H, W, _ = cell.shape
    alpha = cell[:, :, 3] > 0
    if not alpha.any():
        return cell
    vis = np.zeros((H, W), dtype=bool)
    comps = []
    for y in range(H):
        for x in range(W):
            if alpha[y, x] and not vis[y, x]:
                comp = []
                q = collections.deque([(y, x)])
                vis[y, x] = True
                while q:
                    cy, cx = q.popleft()
                    comp.append((cy, cx))
                    for dy in (-1, 0, 1):
                        for dx in (-1, 0, 1):
                            if dy == 0 and dx == 0:
                                continue
                            ny, nx = cy + dy, cx + dx
                            if 0 <= ny < H and 0 <= nx < W and alpha[ny, nx] and not vis[ny, nx]:
                                vis[ny, nx] = True
                                q.append((ny, nx))
                comps.append(comp)
    if not comps:
        return cell
    max_sz = max(len(c) for c in comps)
    keep = np.zeros((H, W), dtype=bool)
    for comp in comps:
        if len(comp) < min_blob:
            continue
        ys = [p[0] for p in comp]
        xs = [p[1] for p in comp]
        bh = max(ys) - min(ys) + 1
        bw = max(xs) - min(xs) + 1
        # Reject thin straight guide-line leftovers (e.g. 1-2px tall or 1-2px wide detached bars)
        if len(comp) < max_sz * 0.35 and (bh <= 2 or bw <= 2):
            continue
        for py, px in comp:
            keep[py, px] = True
    out = cell.copy()
    out[~keep] = 0
    return out


def snap_cell_semantic_palette(cell: np.ndarray, is_back: bool) -> np.ndarray:
    out = keep_main_sprite_components(cell, min_blob=10)
    alpha = out[:, :, 3] > 0
    if not alpha.any():
        return out
    pal = PALETTE_BACK if is_back else PALETTE_FRONT
    pts = out[alpha, :3].astype(np.float32)
    d2 = ((pts[:, None, :] - pal[None, :, :]) ** 2).sum(axis=2)
    nearest = np.argmin(d2, axis=1)
    out[alpha, :3] = pal[nearest].astype(np.uint8)
    pad = np.pad(alpha, 1, mode="constant", constant_values=False)
    eroded = pad[1:-1, 1:-1] & pad[:-2, 1:-1] & pad[2:, 1:-1] & pad[1:-1, :-2] & pad[1:-1, 2:]
    outer = alpha & (~eroded)
    out[outer, :3] = (230, 0, 0) if is_back else (0, 0, 0)
    return out


def extract_row_migration_sheet(
    raw_png_path: str,
    meta_json_path: str,
    out_dir: str,
    white_thresh: int = 232,
) -> dict[str, Any]:
    """Recover crisp 1x transparent RGBA strips from a generated N-row migration sheet."""
    with open(meta_json_path, "r", encoding="utf-8") as f:
        meta = json.load(f)

    cols = int(meta["cols"])
    rows = int(meta["rows"])
    cell_w = int(meta["cell_width"])
    cell_h = int(meta["cell_height"])

    raw_arr = np.array(Image.open(raw_png_path).convert("RGB"))
    cleaned_arr = erase_residual_guide_lines(raw_arr, meta)
    H, W, _ = cleaned_arr.shape
    fg_hi = flood_bg_mask(cleaned_arr, thresh=white_thresh)
    step_y = H / float(rows * cell_h)
    step_x = W / float(cols * cell_w)

    os.makedirs(out_dir, exist_ok=True)
    strips_out_dir = os.path.join(out_dir, "strips")
    os.makedirs(strips_out_dir, exist_ok=True)

    full_1x = np.zeros((rows * cell_h, cols * cell_w, 4), dtype=np.uint8)
    extracted_rows = []

    for rinfo in meta["row_items"]:
        r = int(rinfo["row"])
        is_back = bool(rinfo["is_back"])
        n_frames = int(rinfo["frame_count"])
        action = rinfo["action"]

        # Recover Column 0 anchor too (for visual comparison on full_1x)
        anc = snap_cell_semantic_palette(
            sample_cell_1x(cleaned_arr, fg_hi, r, 0, cell_w, cell_h, step_y, step_x),
            is_back=is_back,
        )
        full_1x[r * cell_h : (r + 1) * cell_h, 0:cell_w] = anc

        strip_im = Image.new("RGBA", (n_frames * cell_w, cell_h), (0, 0, 0, 0))
        heights, foots = [], []
        for fi in range(n_frames):
            col = fi + 1
            cell = sample_cell_1x(cleaned_arr, fg_hi, r, col, cell_w, cell_h, step_y, step_x)
            snapped = snap_cell_semantic_palette(cell, is_back=is_back)
            full_1x[r * cell_h : (r + 1) * cell_h, col * cell_w : (col + 1) * cell_w] = snapped
            strip_im.paste(Image.fromarray(snapped, "RGBA"), (fi * cell_w, 0))
            bb = sprite_vertical_bounds(snapped)
            if bb is not None:
                heights.append(bb[3] - bb[1] + 1)
                foots.append(bb[3])

        rel = rinfo.get("strip_rel") or f"{action}.png"
        fslice = rinfo.get("frame_slice")
        if fslice and fslice[0] > 0:
            dst = os.path.join(strips_out_dir, f"_row{r:02d}_{action}_{fslice[0]}_{fslice[1]}.png")
        else:
            dst = os.path.join(strips_out_dir, f"_row{r:02d}_{action}.png")
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        strip_im.save(dst)
        extracted_rows.append({
            "row": r,
            "action": action,
            "label": rinfo["label"],
            "is_back": is_back,
            "frame_count": n_frames,
            "strip_rel": rel,
            "strip_out": os.path.abspath(dst),
            "heights": heights,
            "foots": foots,
            "med_height": round(float(np.median(heights)), 1) if heights else 0.0,
            "med_foot_y": round(float(np.median(foots)), 1) if foots else 0.0,
        })

    full_1x_im = Image.fromarray(full_1x, "RGBA")
    full_1x_path = os.path.join(out_dir, "migrated_full_1x_rgba.png")
    full_1x_im.save(full_1x_path)

    for bg_name, bg_rgb in [("light", (240, 242, 246)), ("dark", (24, 28, 43))]:
        bg = Image.new("RGBA", full_1x_im.size, (*bg_rgb, 255))
        bg.alpha_composite(full_1x_im)
        bg.convert("RGB").resize((full_1x_im.width * 3, full_1x_im.height * 3), Image.NEAREST).save(
            os.path.join(out_dir, f"migrated_qa_{bg_name}.png")
        )

    summary = {
        "full_1x_rgba": os.path.abspath(full_1x_path),
        "qa_light": os.path.abspath(os.path.join(out_dir, "migrated_qa_light.png")),
        "qa_dark": os.path.abspath(os.path.join(out_dir, "migrated_qa_dark.png")),
        "rows": extracted_rows,
    }
    with open(os.path.join(out_dir, "extract_summary.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)
        f.write("\n")
    return summary


def detect_row_and_col_sprites(fg_mask: np.ndarray, expected_rows: int) -> list[tuple[int, int, list[tuple[int, int]]]]:
    """Detect horizontal row bands and per-row sprite x-spans in a generated sheet."""
    H, W = fg_mask.shape
    row_proj = fg_mask.sum(axis=1) > 8
    raw_bands: list[tuple[int, int]] = []
    in_b = False
    y0 = 0
    for y, v in enumerate(row_proj):
        if v and not in_b:
            y0 = y
            in_b = True
        elif not v and in_b:
            if y - y0 >= 20:
                raw_bands.append((y0, y - 1))
            in_b = False
    if in_b and H - y0 >= 20:
        raw_bands.append((y0, H - 1))

    # Fallback to uniform row bands if projection merged/split rows unexpectedly
    if len(raw_bands) != expected_rows:
        raw_bands = [
            (int(round(r * H / expected_rows)), int(round((r + 1) * H / expected_rows)) - 1)
            for r in range(expected_rows)
        ]

    out = []
    for by0, by1 in raw_bands:
        sub = fg_mask[by0 : by1 + 1, :]
        col_proj = sub.sum(axis=0) > 2
        cbands: list[tuple[int, int]] = []
        in_c = False
        x0 = 0
        for x, v in enumerate(col_proj):
            if v and not in_c:
                x0 = x
                in_c = True
            elif not v and in_c:
                if x - x0 >= 14:
                    cbands.append((x0, x - 1))
                in_c = False
        if in_c and W - x0 >= 14:
            cbands.append((x0, W - 1))
        out.append((by0, by1, cbands))
    return out


def resample_crop_to_1x_cell(
    rgb_arr: np.ndarray,
    fg_hi: np.ndarray,
    x0: int,
    y0: int,
    x1: int,
    y1: int,
    step: float,
    target_foot_y: int,
    y_foot_offset_1x: int = 0,
    cell_w: int = 64,
    cell_h: int = 64,
    is_back: bool = False,
) -> np.ndarray:
    """Downsample a single detected sprite crop using exact per-row optical step (from Col-0 anchor),
    snap to semantic Octopath palette, and bottom-center into a 64x64 transparent RGBA cell.
    """
    H, W, _ = rgb_arr.shape
    bw_hi = max(1, x1 - x0 + 1)
    bh_hi = max(1, y1 - y0 + 1)
    w_1x = max(1, min(cell_w - 2, int(round(bw_hi / step))))
    h_1x = max(1, min(cell_h - 2, int(round(bh_hi / step))))

    # Core-medoid sample each 1x pixel in [0..w_1x, 0..h_1x]
    sp = np.zeros((h_1x, w_1x, 4), dtype=np.uint8)
    for dy in range(h_1x):
        hy0 = max(0, int(round(y0 + (dy + 0.22) * step)))
        hy1 = min(H, max(hy0 + 1, int(round(y0 + (dy + 0.78) * step))))
        for dx in range(w_1x):
            hx0 = max(0, int(round(x0 + (dx + 0.22) * step)))
            hx1 = min(W, max(hx0 + 1, int(round(x0 + (dx + 0.78) * step))))
            p_fg = fg_hi[hy0:hy1, hx0:hx1]
            if p_fg.mean() >= 0.48:
                pts = rgb_arr[hy0:hy1, hx0:hx1][p_fg]
                if len(pts) > 2:
                    med = np.median(pts, axis=0)
                    dists = np.sum((pts.astype(np.float32) - med) ** 2, axis=1)
                    sp[dy, dx, :3] = pts[int(np.argmin(dists))]
                else:
                    sp[dy, dx, :3] = np.median(pts, axis=0).astype(np.uint8)
                sp[dy, dx, 3] = 255

    # Place bottom-centered in 64x64 cell at target_foot_y + y_foot_offset_1x
    cell = np.zeros((cell_h, cell_w, 4), dtype=np.uint8)
    dst_x0 = max(1, min(cell_w - w_1x - 1, (cell_w - w_1x) // 2))
    foot_y = max(h_1x, min(cell_h - 1, target_foot_y + y_foot_offset_1x))
    dst_y0 = max(1, foot_y - h_1x + 1)
    cell[dst_y0 : dst_y0 + h_1x, dst_x0 : dst_x0 + w_1x] = sp
    return snap_cell_semantic_palette(cell, is_back=is_back)


def measure_crop_head_and_body_hi(
    rgb_arr: np.ndarray,
    fg_hi: np.ndarray,
    x0: int,
    y0: int,
    x1: int,
    y1: int,
) -> tuple[float, float, float]:
    """Measure (sqrt_body_area, sqrt_head_area, head_to_body_ratio) in high-res pixels
    using our semantic sky-blue (#66B8FF) + yellow (#FFE680) color channels.
    """
    sub_fg = fg_hi[y0 : y1 + 1, x0 : x1 + 1]
    body_area = float(sub_fg.sum())
    if body_area <= 1.0:
        return 0.0, 0.0, 0.0
    sub_rgb = rgb_arr[y0 : y1 + 1, x0 : x1 + 1].astype(np.int16)
    r, g, b = sub_rgb[:, :, 0], sub_rgb[:, :, 1], sub_rgb[:, :, 2]
    # Sky blue head (~102,184,255): b high, g mid-high, b - r >= 60
    is_sky = sub_fg & (b >= 180) & (g >= 130) & ((b - r) >= 55)
    # Yellow face (~255,230,128): r high, g high, r - b >= 60, g - b >= 45
    is_yel = sub_fg & (r >= 200) & (g >= 180) & ((r - b) >= 60) & ((g - b) >= 45)
    head_area = float((is_sky | is_yel).sum())
    return math.sqrt(body_area), math.sqrt(head_area), head_area / body_area


def extract_row_migration_sheet_calibrated(
    raw_png_path: str,
    meta_json_path: str,
    out_dir: str,
    white_thresh: int = 232,
    target_foot_y: int = 62,
    normalize_frame_scale: bool = True,
) -> dict[str, Any]:
    """Band-aware, Column-0 optical-ruler calibrated 1x RGBA extractor (ideal for Lib Image 2.6 Pro).

    Uses each row's actual Column-0 anchor rendered height divided by its known 1x height (37-38px)
    as the base optical step, and (when normalize_frame_scale=True) further applies an occlusion-proof
    per-frame scale adjustment comparing each sprite's high-res head+body area against Column-0's
    anchor head+body area BEFORE core-medoid 1x sampling — ensuring uniform character size across
    every single frame with unbroken 1px outlines.
    """
    with open(meta_json_path, "r", encoding="utf-8") as f:
        meta = json.load(f)

    cols = int(meta["cols"])
    rows = int(meta["rows"])
    cell_w = int(meta["cell_width"])
    cell_h = int(meta["cell_height"])

    raw_arr = np.array(Image.open(raw_png_path).convert("RGB"))
    cleaned_arr = erase_residual_guide_lines(raw_arr, meta)
    H, W, _ = cleaned_arr.shape
    fg_hi = flood_bg_mask(cleaned_arr, thresh=white_thresh)
    detected = detect_row_and_col_sprites(fg_hi, expected_rows=rows)

    os.makedirs(out_dir, exist_ok=True)
    strips_out_dir = os.path.join(out_dir, "strips")
    os.makedirs(strips_out_dir, exist_ok=True)

    full_1x = np.zeros((rows * cell_h, cols * cell_w, 4), dtype=np.uint8)
    extracted_rows = []
    default_step = W / float(cols * cell_w)

    for rinfo in meta["row_items"]:
        r = int(rinfo["row"])
        is_back = bool(rinfo["is_back"])
        n_frames = int(rinfo["frame_count"])
        action = rinfo["action"]
        abb = rinfo.get("anchor_bbox_1x") or [23, 25, 40, 62]
        anchor_1x_h = max(20, int(abb[3] - abb[1] + 1))

        by0, by1, cbands = detected[r]
        anc_body_sq_1x = 0.0
        anc_head_sq_1x = 0.0
        # Calibrate exact per-row optical step from Column-0 anchor sprite (leftmost detected band)
        if cbands:
            ax0, ax1 = cbands[0]
            ays = np.where(fg_hi[by0 : by1 + 1, ax0 : ax1 + 1])[0]
            if len(ays) > 0:
                ay0 = by0 + int(ays.min())
                ay1 = by0 + int(ays.max())
                anchor_hi_h = max(20, ay1 - ay0 + 1)
                row_step = anchor_hi_h / float(anchor_1x_h)
                anchor_foot_hi = ay1
                ab_hi, ah_hi, _ = measure_crop_head_and_body_hi(cleaned_arr, fg_hi, ax0, ay0, ax1, ay1)
                anc_body_sq_1x = ab_hi / row_step
                anc_head_sq_1x = ah_hi / row_step
            else:
                ay0, ay1 = by0, by1
                row_step = default_step
                anchor_foot_hi = by1
            anc_1x = resample_crop_to_1x_cell(
                cleaned_arr, fg_hi, ax0, ay0, ax1, ay1, row_step,
                target_foot_y=target_foot_y, y_foot_offset_1x=0, cell_w=cell_w, cell_h=cell_h, is_back=is_back,
            )
            full_1x[r * cell_h : (r + 1) * cell_h, 0:cell_w] = anc_1x
            action_bands = cbands[1:]
        else:
            row_step = default_step
            anchor_foot_hi = by1
            action_bands = []

        # Preserve genuine airborne jump lift (only for jump/airborne actions); ground actions lock to target_foot_y
        is_airborne = any(k in action.lower() for k in ("jump", "cheer_jump", "fall", "hammer", "slam"))
        strip_im = Image.new("RGBA", (n_frames * cell_w, cell_h), (0, 0, 0, 0))
        heights, foots, scales_applied = [], [], []
        last_valid_cell: np.ndarray | None = None

        for fi in range(n_frames):
            col = fi + 1
            if fi < len(action_bands):
                sx0, sx1 = action_bands[fi]
                sys_ = np.where(fg_hi[by0 : by1 + 1, sx0 : sx1 + 1])[0]
                if len(sys_) > 0:
                    sy0 = by0 + int(sys_.min())
                    sy1 = by0 + int(sys_.max())

                    # Global canonical Octopath occlusion-proof per-frame step calibration
                    # Locks every frame directly to canonical Octopath head/body mass (bodySq=20.8, headSq=11.0)
                    # directly in high-res space so neither row-level Column-0 drift nor per-frame zoom breaks uniformity.
                    eff_step = row_step
                    frame_scale = 1.0
                    if normalize_frame_scale:
                        # Use Column-0 anchor's measured head/body mass when available (works for any skeleton size),
                        # falling back to canonical 64px_3h values (24.8 / 13.1).
                        TARGET_BODY_SQ = anc_body_sq_1x if anc_body_sq_1x > 10.0 else 24.8
                        TARGET_HEAD_SQ = anc_head_sq_1x if anc_head_sq_1x > 5.0 else 13.1
                        fb_hi, fh_hi, h_ratio = measure_crop_head_and_body_hi(cleaned_arr, fg_hi, sx0, sy0, sx1, sy1)
                        if fb_hi > 20.0:
                            step_body = fb_hi / TARGET_BODY_SQ
                            if h_ratio >= 0.19 and fh_hi > 12.0:
                                step_head = fh_hi / TARGET_HEAD_SQ
                                desired_step = 0.65 * step_head + 0.35 * step_body
                            else:
                                # Head partially occluded by raised hands/arms -> rely on whole-body mass
                                desired_step = step_body
                            # Clamp smoothly around default/row step to avoid extreme distortion
                            eff_step = float(np.clip(desired_step, row_step * 0.65, row_step * 1.65))
                            frame_scale = row_step / eff_step

                    scales_applied.append(round(frame_scale, 3))
                    y_off = int(round((sy1 - anchor_foot_hi) / eff_step)) if is_airborne else 0
                    if is_airborne and abs(y_off) <= 2:
                        y_off = 0
                    cell = resample_crop_to_1x_cell(
                        cleaned_arr, fg_hi, sx0, sy0, sx1, sy1, eff_step,
                        target_foot_y=target_foot_y, y_foot_offset_1x=y_off,
                        cell_w=cell_w, cell_h=cell_h, is_back=is_back,
                    )
                    last_valid_cell = cell
                else:
                    cell = last_valid_cell.copy() if last_valid_cell is not None else np.zeros((cell_h, cell_w, 4), dtype=np.uint8)
            else:
                cell = last_valid_cell.copy() if last_valid_cell is not None else np.zeros((cell_h, cell_w, 4), dtype=np.uint8)

            full_1x[r * cell_h : (r + 1) * cell_h, col * cell_w : (col + 1) * cell_w] = cell
            strip_im.paste(Image.fromarray(cell, "RGBA"), (fi * cell_w, 0))
            bb = sprite_vertical_bounds(cell)
            if bb is not None:
                heights.append(bb[3] - bb[1] + 1)
                foots.append(bb[3])

        rel = rinfo.get("strip_rel") or f"{action}.png"
        fslice = rinfo.get("frame_slice")
        if fslice and fslice[0] > 0:
            dst = os.path.join(strips_out_dir, f"_row{r:02d}_{action}_{fslice[0]}_{fslice[1]}.png")
        else:
            dst = os.path.join(strips_out_dir, f"_row{r:02d}_{action}.png")
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        strip_im.save(dst)
        extracted_rows.append({
            "row": r,
            "action": action,
            "label": rinfo["label"],
            "is_back": is_back,
            "frame_count": n_frames,
            "detected_action_sprites": len(action_bands),
            "row_step": round(float(row_step), 3),
            "frame_scales": scales_applied,
            "strip_rel": rel,
            "strip_out": os.path.abspath(dst),
            "heights": heights,
            "foots": foots,
            "med_height": round(float(np.median(heights)), 1) if heights else 0.0,
            "med_foot_y": round(float(np.median(foots)), 1) if foots else 0.0,
        })

    full_1x_im = Image.fromarray(full_1x, "RGBA")
    full_1x_path = os.path.join(out_dir, "migrated_full_1x_rgba.png")
    full_1x_im.save(full_1x_path)

    for bg_name, bg_rgb in [("light", (240, 242, 246)), ("dark", (24, 28, 43))]:
        bg = Image.new("RGBA", full_1x_im.size, (*bg_rgb, 255))
        bg.alpha_composite(full_1x_im)
        bg.convert("RGB").resize((full_1x_im.width * 3, full_1x_im.height * 3), Image.NEAREST).save(
            os.path.join(out_dir, f"migrated_qa_{bg_name}.png")
        )

    summary = {
        "calibrated": True,
        "full_1x_rgba": os.path.abspath(full_1x_path),
        "qa_light": os.path.abspath(os.path.join(out_dir, "migrated_qa_light.png")),
        "qa_dark": os.path.abspath(os.path.join(out_dir, "migrated_qa_dark.png")),
        "rows": extracted_rows,
    }
    with open(os.path.join(out_dir, "extract_summary.json"), "w", encoding="utf-8") as f:
        json.dump(summary, f, ensure_ascii=False, indent=2)
        f.write("\n")
    return summary
