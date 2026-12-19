#!/usr/bin/env python3
"""Universal Perfect-Pixel 1x post-processor for any cols x rows (cellW x cellH) generated sprite sheet.

Reads manifest.json + gt_mask.npz produced by pack_and_segment.py, recovers crisp 1x RGBA pixel art
(phase-aligned medoid downsampling, defringe, 1px dark-outline closure, optional foot-Y snap, and
unified perceptual palette quantization), outputs light/dark QA previews, and automatically slices
back into individual animation strips when the source was a strip folder.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import numpy as np
from PIL import Image

THIS_DIR = os.path.dirname(os.path.abspath(__file__))
if THIS_DIR not in sys.path:
    sys.path.insert(0, THIS_DIR)

from postprocess_sheet import (
    flood_bg_mask,
    keep_main_components,
    detect_native_pitch,
    prune_border_slivers,
    despill_outer_outline,
    defringe_and_clean_outline,
    quantize_sprite_palette,
    compute_purity_metrics,
)
from stabilize_strip import stabilize_strip_array


def sample_cell_rect(
    arr: np.ndarray,
    fg_hi: np.ndarray,
    r: int,
    c: int,
    cell_w: int,
    cell_h: int,
    step_y: float,
    step_x: float,
    perfect_pixel: bool = True,
) -> np.ndarray:
    """Sub-pixel grid-phase optimization + core-region medoid sampling for arbitrary cellW x cellH."""
    H, W, _ = arr.shape
    ty_start, tx_start = r * cell_h, c * cell_w

    hy0 = max(0, int(ty_start * step_y))
    hy1 = min(H, int(round((ty_start + cell_h) * step_y)))
    hx0 = max(0, int(tx_start * step_x))
    hx1 = min(W, int(round((tx_start + cell_w) * step_x)))
    if not fg_hi[hy0:hy1, hx0:hx1].any():
        return np.zeros((cell_h, cell_w, 4), dtype=np.uint8)

    best_ox, best_oy = 0.0, 0.0
    if perfect_pixel:
        cell_rgb_f = arr[hy0:hy1, hx0:hx1].astype(np.float32)
        cell_fg = fg_hi[hy0:hy1, hx0:hx1]
        gx = np.abs(np.diff(cell_rgb_f, axis=1, prepend=cell_rgb_f[:, :1, :])).mean(axis=2)
        gy = np.abs(np.diff(cell_rgb_f, axis=0, prepend=cell_rgb_f[:1, :, :])).mean(axis=2)
        grad = gx + gy

        offsets = np.linspace(-0.4, 0.4, 9)
        ty_idx = np.arange(cell_h, dtype=np.float32)
        tx_idx = np.arange(cell_w, dtype=np.float32)
        ch, cw = cell_fg.shape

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
                if perfect_pixel and len(pts) > 2:
                    med = np.median(pts, axis=0)
                    dists = np.sum((pts.astype(np.float32) - med) ** 2, axis=1)
                    out[dy, dx, :3] = pts[int(np.argmin(dists))]
                else:
                    out[dy, dx, :3] = np.median(pts, axis=0).astype(np.uint8)
                out[dy, dx, 3] = 255
    return out


def save_preview(rgba_arr: np.ndarray, path: str, scale: int = 4, bg_rgb=(240, 240, 245)):
    h, w, _ = rgba_arr.shape
    bg = Image.new("RGBA", (w, h), (*bg_rgb, 255))
    fg = Image.fromarray(rgba_arr, "RGBA")
    bg.alpha_composite(fg)
    bg.convert("RGB").resize((w * scale, h * scale), Image.NEAREST).save(path)


def main():
    ap = argparse.ArgumentParser(description="Post-process any generated cols x rows sprite sheet to 1x RGBA + strips.")
    ap.add_argument("--raw", required=True, help="Raw 2K generated image path")
    ap.add_argument("--manifest", required=True, help="manifest.json produced by pack_and_segment.py")
    ap.add_argument("--gt-mask", required=True, help="gt_mask.npz produced by pack_and_segment.py")
    ap.add_argument("--out-dir", required=True, help="Output directory")
    ap.add_argument("--prefix", required=True, help="Output filename prefix")
    ap.add_argument("--white-thresh", type=int, default=228, help="Exterior white flood-fill threshold (default: 228)")
    ap.add_argument("--min-blob", type=int, default=8, help="Drop detached blobs smaller than this px count (default: 8)")
    ap.add_argument("--max-snap", type=int, default=2, help="Per-cell foot-Y / center-X micro-snap clamp in px (0 disables)")
    ap.add_argument("--colors", type=int, default=40, help="Unified perceptual palette count (0 disables, default: 40)")
    ap.add_argument("--preview-scale", type=int, default=4, help="Nearest-neighbor preview scale (default: 4)")
    ap.add_argument("--auto-pitch", action="store_true", help="Detect native virtual-pixel pitch via gradient autocorrelation")
    ap.add_argument("--stabilize", action="store_true", help="Apply core-band horizontal alignment to sliced strips")
    ap.add_argument("--lock-head", action="store_true", help="Apply rigid head/hat lock when --stabilize is active (pixel art)")
    ap.add_argument("--head-ratio", type=float, default=None, help="Optional head height fraction for --lock-head")
    ap.add_argument("--no-perfect-pixel", action="store_true", help="Disable phase alignment, defringe, and quantization")
    args = ap.parse_args()

    os.makedirs(args.out_dir, exist_ok=True)
    with open(args.manifest, "r", encoding="utf-8") as f:
        manifest = json.load(f)
    gt_mask = np.load(args.gt_mask)["mask"]

    grid = manifest["grid"]
    cols, rows = int(grid["cols"]), int(grid["rows"])
    cell_w, cell_h = int(grid["cellW"]), int(grid["cellH"])
    perfect_pixel = not args.no_perfect_pixel

    im = Image.open(args.raw).convert("RGBA")
    arr = np.array(im.convert("RGB"))
    H, W, _ = arr.shape
    alpha = np.asarray(im.getchannel("A"))
    if (alpha < 128).any():
        # Sample only visible pixels. Transparent RGB often contains black.
        fg_hi = alpha >= 128
    else:
        fg_hi = flood_bg_mask(
            arr,
            thresh=args.white_thresh,
            neutral_thresh=208 if perfect_pixel else args.white_thresh,
            neutral_chroma=18 if perfect_pixel else 0,
        )

    target_w, target_h = cols * cell_w, rows * cell_h
    out = np.zeros((target_h, target_w, 4), dtype=np.uint8)
    step_y, step_x = H / target_h, W / target_w
    detected_pitch = None
    if args.auto_pitch:
        det_x, det_y = detect_native_pitch(arr, step_x, step_y)
        detected_pitch = [round(det_x, 3), round(det_y, 3)]
        step_x, step_y = det_x, det_y

    active_cells = {(c["row"], c["col"]) for c in manifest["cells"]}
    for r in range(rows):
        for c in range(cols):
            if (r, c) not in active_cells:
                continue
            cell = sample_cell_rect(arr, fg_hi, r, c, cell_w, cell_h, step_y, step_x, perfect_pixel=perfect_pixel)
            cell = keep_main_components(cell, max_drop_size=args.min_blob)
            if perfect_pixel:
                cell = prune_border_slivers(cell)
                cell = defringe_and_clean_outline(cell)
                cell = despill_outer_outline(cell)
            out[r * cell_h:(r + 1) * cell_h, c * cell_w:(c + 1) * cell_w] = cell

    # Metrics before snap
    fg_1x = out[:, :, 3] > 0
    iou = float((fg_1x & gt_mask).sum() / max((fg_1x | gt_mask).sum(), 1))
    area_ratio = float(fg_1x.sum() / max(gt_mask.sum(), 1))
    fg_rgb = out[fg_1x, :3]
    red_leak = int(((fg_rgb[:, 0] > 165) & (fg_rgb[:, 1] < 75) & (fg_rgb[:, 2] < 75)).sum()) if len(fg_rgb) else 0
    pink_leak = int(((fg_rgb[:, 0] > 210) & (fg_rgb[:, 1] < 150) & (fg_rgb[:, 2] > 170)).sum()) if len(fg_rgb) else 0

    drifts, foot_drifts = [], []
    border_touch = 0
    for cm in manifest["cells"]:
        r, c = cm["row"], cm["col"]
        g_cell = gt_mask[r * cell_h:(r + 1) * cell_h, c * cell_w:(c + 1) * cell_w]
        f_cell = fg_1x[r * cell_h:(r + 1) * cell_h, c * cell_w:(c + 1) * cell_w]
        gy, gx = np.where(g_cell)
        fy, fx = np.where(f_cell)
        if len(fy) == 0:
            drifts.append(99.0)
            foot_drifts.append(99.0)
            continue
        drifts.append(float(np.hypot(fx.mean() - gx.mean(), fy.mean() - gy.mean())))
        foot_drifts.append(float(abs(int(fy.max()) - int(gy.max()))))
        if fx.min() == 0 or fx.max() == cell_w - 1 or fy.min() == 0 or fy.max() == cell_h - 1:
            border_touch += 1

    # Optional micro-snap foot-Y & center-X
    if args.max_snap > 0:
        snapped = np.zeros_like(out)
        for cm in manifest["cells"]:
            r, c = cm["row"], cm["col"]
            cell = out[r * cell_h:(r + 1) * cell_h, c * cell_w:(c + 1) * cell_w]
            g_cell = gt_mask[r * cell_h:(r + 1) * cell_h, c * cell_w:(c + 1) * cell_w]
            gy, gx = np.where(g_cell)
            fy, fx = np.where(cell[:, :, 3] > 0)
            if len(fy) == 0 or len(gy) == 0:
                snapped[r * cell_h:(r + 1) * cell_h, c * cell_w:(c + 1) * cell_w] = cell
                continue
            dy = int(np.clip(int(gy.max()) - int(fy.max()), -args.max_snap, args.max_snap))
            dx = int(np.clip(int(round(gx.mean() - fx.mean())), -args.max_snap, args.max_snap))
            shifted = np.zeros_like(cell)
            for y in range(cell_h):
                ny = y + dy
                if 0 <= ny < cell_h:
                    for x in range(cell_w):
                        nx = x + dx
                        if 0 <= nx < cell_w:
                            shifted[ny, nx] = cell[y, x]
            snapped[r * cell_h:(r + 1) * cell_h, c * cell_w:(c + 1) * cell_w] = shifted
        out = snapped

    # Unified perceptual palette quantization
    if perfect_pixel and args.colors > 0:
        out = quantize_sprite_palette(out, n_colors=args.colors)

    purity = compute_purity_metrics(out)

    sheet_path = os.path.join(args.out_dir, f"{args.prefix}_{target_w}x{target_h}.png")
    light_prev = os.path.join(args.out_dir, f"{args.prefix}_{args.preview_scale}x_light_preview.png")
    dark_prev = os.path.join(args.out_dir, f"{args.prefix}_{args.preview_scale}x_dark_preview.png")
    Image.fromarray(out, "RGBA").save(sheet_path)
    save_preview(out, light_prev, scale=args.preview_scale, bg_rgb=(240, 240, 245))
    save_preview(out, dark_prev, scale=args.preview_scale, bg_rgb=(24, 28, 43))

    # Automatically slice back into strips if source was a strip folder
    strip_paths = {}
    stabilize_qc = {}
    if manifest.get("sourceMode") == "strips":
        strips_dir = os.path.join(args.out_dir, "strips")
        os.makedirs(strips_dir, exist_ok=True)
        for anim in manifest["animations"]:
            name = anim["name"]
            cells = anim["cells"]
            strip = np.zeros((cell_h, len(cells) * cell_w, 4), dtype=np.uint8)
            for i, ci in enumerate(cells):
                r, c = ci["row"], ci["col"]
                strip[:, i * cell_w:(i + 1) * cell_w] = out[r * cell_h:(r + 1) * cell_h, c * cell_w:(c + 1) * cell_w]
            if args.stabilize and len(cells) >= 2:
                strip, stab_rep = stabilize_strip_array(
                    strip,
                    cell_w=cell_w,
                    cell_h=cell_h,
                    lock_head=args.lock_head,
                    head_ratio=args.head_ratio,
                )
                stabilize_qc[name] = {
                    "appliedDx": stab_rep.get("appliedDxPerFrame"),
                    "boilBefore": stab_rep["beforeQC"].get("headPixelBoilPct"),
                    "boilAfter": stab_rep["afterQC"].get("headPixelBoilPct"),
                    "torsoWobbleAfter": stab_rep["afterQC"].get("torsoCxWobblePx"),
                }
            sp = os.path.join(strips_dir, f"{name}.png")
            Image.fromarray(strip, "RGBA").save(sp)
            strip_paths[name] = os.path.abspath(sp)

    result = {
        "ok": True,
        "inputSize": f"{W}x{H}",
        "outputSize": f"{target_w}x{target_h}",
        "grid": f"{cols}x{rows}",
        "iou": round(iou, 3),
        "areaRatio": round(area_ratio, 2),
        "meanDriftPx": round(float(np.mean(drifts)), 2),
        "maxDriftPx": round(float(np.max(drifts)), 2),
        "footDriftPx": round(float(np.mean(foot_drifts)), 2),
        "redLeakPx": red_leak,
        "pinkLeakPx": pink_leak,
        "borderTouchCells": border_touch,
        "purity": purity,
        "sheet": os.path.abspath(sheet_path),
        "lightPreview": os.path.abspath(light_prev),
        "darkPreview": os.path.abspath(dark_prev),
    }
    if detected_pitch is not None:
        result["detectedPitch"] = detected_pitch
    if strip_paths:
        result["strips"] = strip_paths
    if stabilize_qc:
        result["stabilizeQc"] = stabilize_qc
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
