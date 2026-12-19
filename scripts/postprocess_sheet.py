#!/usr/bin/env python3
"""Post-process generated 2K 6x6 sprite sheets into pixel-perfect 1x RGBA (384x384 / 384x832).

Perfect Pixel Pipeline:
  1. High-res border flood-fill background removal (strips white + bright neutral off-white halo
     connected to the exterior while preserving interior white/silver hair & cream highlights).
  2. Per-cell sub-pixel grid-phase optimization: searches fractional offsets (ox, oy) in [-0.4, +0.4]
     to minimize intra-block color variance so sampling hits dead-center on the AI's pixel grid
     (eliminating straddling mixels and double-thick outlines).
  3. Core-region medoid sampling (2048 -> 384): picks the actual pixel closest to the core median,
     preventing blended/synthetic colors.
  4. Detached-blob cleanup + outer halo defringe + 1px dark-outline closure:
     - Peels off bright neutral halo pixels sticking outside existing dark outlines.
     - Darkens washed-out outline gaps into hue-matched 1px dark outlines (zero white halo on dark maps).
     - Prunes isolated/dangling pale spurs while keeping sharp intentional tips (e.g., elf ears).
  5. Per-cell foot-anchor Y & centroid X micro-snap (±max_snap px) against ground-truth masks.
  6. Unified perceptual palette quantization across all frames (Farthest-Point + K-Means in weighted
     perceptual space, zero dithering) so rare accents (eyes, runes, potions) stay crisp while
     slashing 20k+ noisy RGBs down to a clean N-color (default 40) pixel-art palette.
  7. Outputs 1x RGBA PNGs + Light & Dark-dungeon previews + pixel-purity QA metrics.
"""

from __future__ import annotations

import argparse
import json
import os
from collections import deque
import numpy as np
from PIL import Image


def flood_bg_mask(rgb: np.ndarray, thresh: int = 228, neutral_thresh: int = 208, neutral_chroma: int = 18) -> np.ndarray:
    """Flood-fill exterior white AND bright neutral off-white haze from image borders."""
    h, w, _ = rgb.shape
    cmax = rgb.max(axis=2)
    cmin = rgb.min(axis=2)
    chroma = cmax.astype(np.int16) - cmin.astype(np.int16)
    is_bg_cand = (cmin >= thresh) | ((cmin >= neutral_thresh) & (chroma <= neutral_chroma))

    bg = np.zeros((h, w), dtype=bool)
    q = deque()
    for x in range(w):
        if is_bg_cand[0, x]:
            bg[0, x] = True
            q.append((0, x))
        if is_bg_cand[h - 1, x]:
            bg[h - 1, x] = True
            q.append((h - 1, x))
    for y in range(h):
        if is_bg_cand[y, 0] and not bg[y, 0]:
            bg[y, 0] = True
            q.append((y, 0))
        if is_bg_cand[y, w - 1] and not bg[y, w - 1]:
            bg[y, w - 1] = True
            q.append((y, w - 1))

    while q:
        y, x = q.popleft()
        for ny, nx in ((y - 1, x), (y + 1, x), (y, x - 1), (y, x + 1)):
            if 0 <= ny < h and 0 <= nx < w and not bg[ny, nx] and is_bg_cand[ny, nx]:
                bg[ny, nx] = True
                q.append((ny, nx))
    return ~bg


def sample_cell_with_phase(arr: np.ndarray, fg_hi: np.ndarray, r: int, c: int,
                           step_y: float, step_x: float, perfect_pixel: bool = True) -> np.ndarray:
    """Find optimal sub-pixel grid phase (ox, oy) for cell (r, c), then medoid-sample 64x64."""
    H, W, _ = arr.shape
    ty_start, tx_start = r * 64, c * 64

    # Quick check if cell has any foreground at all
    hy0 = max(0, int(ty_start * step_y))
    hy1 = min(H, int(round((ty_start + 64) * step_y)))
    hx0 = max(0, int(tx_start * step_x))
    hx1 = min(W, int(round((tx_start + 64) * step_x)))
    if not fg_hi[hy0:hy1, hx0:hx1].any():
        return np.zeros((64, 64, 4), dtype=np.uint8)

    best_ox, best_oy = 0.0, 0.0
    if perfect_pixel:
        # Estimate optimal grid phase by minimizing intra-block color variance on foreground pixels
        cell_rgb_f = arr[hy0:hy1, hx0:hx1].astype(np.float32)
        cell_fg = fg_hi[hy0:hy1, hx0:hx1]
        # Compute local gradient magnitude (edges between pixel tiles have high gradient; tile centers have low gradient)
        gx = np.abs(np.diff(cell_rgb_f, axis=1, prepend=cell_rgb_f[:, :1, :])).mean(axis=2)
        gy = np.abs(np.diff(cell_rgb_f, axis=0, prepend=cell_rgb_f[:1, :, :])).mean(axis=2)
        grad = gx + gy

        # Sample centers of the 64x64 grid at candidate phases and pick the phase with lowest mean gradient
        # (dead-center of AI pixel tiles has minimal gradient; straddling tile borders has high gradient)
        offsets = np.linspace(-0.4, 0.4, 9)
        ty_idx = np.arange(64, dtype=np.float32)
        tx_idx = np.arange(64, dtype=np.float32)
        ch, cw = cell_fg.shape

        best_score = float("inf")
        for oy in offsets:
            ys = np.clip(np.round((ty_idx + 0.5 + oy) * step_y).astype(int) - (hy0 - int(ty_start * step_y)), 0, ch - 1)
            for ox in offsets:
                xs = np.clip(np.round((tx_idx + 0.5 + ox) * step_x).astype(int) - (hx0 - int(tx_start * step_x)), 0, cw - 1)
                sub_fg = cell_fg[np.ix_(ys, xs)]
                cnt = sub_fg.sum()
                if cnt < 20:
                    continue
                score = float(grad[np.ix_(ys, xs)][sub_fg].mean())
                if score < best_score:
                    best_score = score
                    best_ox, best_oy = float(ox), float(oy)

    out = np.zeros((64, 64, 4), dtype=np.uint8)
    for dy in range(64):
        ty = ty_start + dy
        y0 = max(0, int(round((ty + 0.25 + best_oy) * step_y)))
        y1 = min(H, max(y0 + 1, int(round((ty + 0.75 + best_oy) * step_y))))
        for dx in range(64):
            tx = tx_start + dx
            x0 = max(0, int(round((tx + 0.25 + best_ox) * step_x)))
            x1 = min(W, max(x0 + 1, int(round((tx + 0.75 + best_ox) * step_x))))
            patch_fg = fg_hi[y0:y1, x0:x1]
            if patch_fg.mean() >= 0.5:
                pts = arr[y0:y1, x0:x1][patch_fg]
                if perfect_pixel and len(pts) > 2:
                    # Medoid: actual pixel in the core closest to median (avoids synthesized blended colors)
                    med = np.median(pts, axis=0)
                    dists = np.sum((pts.astype(np.float32) - med) ** 2, axis=1)
                    out[dy, dx, :3] = pts[int(np.argmin(dists))]
                else:
                    out[dy, dx, :3] = np.median(pts, axis=0).astype(np.uint8)
                out[dy, dx, 3] = 255
    return out


def keep_main_components(cell_rgba: np.ndarray, max_drop_size: int = 40) -> np.ndarray:
    a = cell_rgba[:, :, 3] > 0
    if not a.any():
        return cell_rgba
    h, w = a.shape
    vis = np.zeros_like(a)
    comps = []
    for y in range(h):
        for x in range(w):
            if a[y, x] and not vis[y, x]:
                q = deque([(y, x)])
                vis[y, x] = True
                pts = []
                while q:
                    cy, cx = q.popleft()
                    pts.append((cy, cx))
                    for dy in (-1, 0, 1):
                        for dx in (-1, 0, 1):
                            ny, nx = cy + dy, cx + dx
                            if 0 <= ny < h and 0 <= nx < w and a[ny, nx] and not vis[ny, nx]:
                                vis[ny, nx] = True
                                q.append((ny, nx))
                comps.append(pts)
    largest = max(len(c) for c in comps)
    cleaned = cell_rgba.copy()
    for c in comps:
        if len(c) < largest and len(c) < max_drop_size:
            for py, px in c:
                cleaned[py, px] = [0, 0, 0, 0]
    return cleaned


def _detect_1d_native_period(grad_1d: np.ndarray, lo: float, hi: float, steps: int = 161) -> float:
    """Estimate native virtual-pixel pitch from 1D gradient profile via harmonic comb energy."""
    n = len(grad_1d)
    if n < 16 or hi <= lo:
        return (lo + hi) * 0.5
    g = grad_1d.astype(np.float32)
    g = g - float(g.mean())
    best_p = (lo + hi) * 0.5
    best_score = -1e18
    for p in np.linspace(lo, hi, steps):
        # Evaluate peak alignment across 8 phase offsets for period p
        n_ticks = int((n - 2) / p)
        if n_ticks < 6:
            continue
        base = np.arange(1, n_ticks, dtype=np.float32) * float(p)
        phase_best = -1e18
        for ph in np.linspace(0.0, float(p) * 0.875, 8):
            idx = np.clip(np.round(base + ph).astype(int), 0, n - 1)
            sc = float(g[idx].mean())
            if sc > phase_best:
                phase_best = sc
        if phase_best > best_score:
            best_score = phase_best
            best_p = float(p)
    return best_p


def detect_native_pitch(arr: np.ndarray, nom_step_x: float, nom_step_y: float) -> tuple[float, float]:
    """Detect AI's actual virtual-pixel pitch (step_x, step_y) via gradient autocorrelation."""
    arr_f = arr.astype(np.float32)
    gx = np.abs(np.diff(arr_f, axis=1)).mean(axis=(0, 2))
    gy = np.abs(np.diff(arr_f, axis=0)).mean(axis=(1, 2))
    step_x = _detect_1d_native_period(gx, max(2.0, nom_step_x * 0.85), nom_step_x * 1.15)
    step_y = _detect_1d_native_period(gy, max(2.0, nom_step_y * 0.85), nom_step_y * 1.15)
    return step_x, step_y


def prune_border_slivers(cell_rgba: np.ndarray, max_ratio: float = 0.12, max_area: int = 45) -> np.ndarray:
    """Drop small detached fragments touching the left/right cell cut seam (neighbor frame bleed)."""
    a = cell_rgba[:, :, 3] > 0
    if not a.any():
        return cell_rgba
    h, w = a.shape
    vis = np.zeros((h, w), dtype=bool)
    comps: list[tuple[int, bool, list[tuple[int, int]]]] = []
    for y in range(h):
        for x in range(w):
            if a[y, x] and not vis[y, x]:
                q = deque([(y, x)])
                vis[y, x] = True
                pts: list[tuple[int, int]] = []
                touches_lr = False
                while q:
                    cy, cx = q.popleft()
                    pts.append((cy, cx))
                    if cx == 0 or cx == w - 1:
                        touches_lr = True
                    for dy in (-1, 0, 1):
                        for dx in (-1, 0, 1):
                            if dy == 0 and dx == 0:
                                continue
                            ny, nx = cy + dy, cx + dx
                            if 0 <= ny < h and 0 <= nx < w and a[ny, nx] and not vis[ny, nx]:
                                vis[ny, nx] = True
                                q.append((ny, nx))
                comps.append((len(pts), touches_lr, pts))
    if len(comps) <= 1:
        return cell_rgba
    max_comp = max(c[0] for c in comps)
    thresh = max(max_area, int(max_comp * max_ratio))
    out = cell_rgba.copy()
    for area, touches_lr, pts in comps:
        if touches_lr and area < max_comp and area < thresh:
            for py, px in pts:
                out[py, px] = [0, 0, 0, 0]
    return out


def despill_outer_outline(cell_rgba: np.ndarray) -> np.ndarray:
    """Suppress magenta/red-border chroma bleed on dark/warm outer 1px outline pixels touching bg."""
    out = cell_rgba.copy()
    bg = out[:, :, 3] == 0
    if not (~bg).any() or not bg.any():
        return out
    pad = np.pad(bg, 1, mode="constant", constant_values=True)
    adj_bg = pad[:-2, 1:-1] | pad[2:, 1:-1] | pad[1:-1, :-2] | pad[1:-1, 2:]
    fg_edge = (~bg) & adj_bg
    er = out[:, :, 0].astype(np.int16)
    eg = out[:, :, 1].astype(np.int16)
    eb = out[:, :, 2].astype(np.int16)
    # Purple/magenta cast on dark outline pixels
    purple_outline = fg_edge & (eb > eg + 14) & (eg < 105) & (er < 170) & (er > eg + 14)
    out[purple_outline, 2] = np.minimum(eb[purple_outline], eg[purple_outline] + 6).astype(np.uint8)
    hot_outline = purple_outline & (er > 115) & (eg < 60)
    out[hot_outline, 0] = np.minimum(er[hot_outline], 92).astype(np.uint8)
    return out


def defringe_and_clean_outline(cell_rgba: np.ndarray) -> np.ndarray:
    """Remove white-background halo pixels on the outer 1px silhouette and close faded outline gaps."""
    out = cell_rgba.copy()
    h, w, _ = out.shape

    # Pass 1: Peel off bright neutral halo pixels sticking OUTSIDE an existing dark outline (up to 2 rounds)
    for _ in range(2):
        fg = out[:, :, 3] > 0
        if not fg.any():
            return out
        pad = np.pad(fg, 1, mode="constant", constant_values=False)
        eroded = pad[1:-1, 1:-1] & pad[:-2, 1:-1] & pad[2:, 1:-1] & pad[1:-1, :-2] & pad[1:-1, 2:]
        border = fg & (~eroded)
        rgb = out[:, :, :3].astype(np.float32)
        lum = 0.299 * rgb[:, :, 0] + 0.587 * rgb[:, :, 1] + 0.114 * rgb[:, :, 2]
        chroma = rgb.max(axis=2) - rgb.min(axis=2)

        to_peel = []
        by, bx = np.where(border)
        for y, x in zip(by, bx):
            # Check 4-neighbors
            n_fg = 0
            has_dark_nbr = False
            for ny, nx in ((y - 1, x), (y + 1, x), (y, x - 1), (y, x + 1)):
                if 0 <= ny < h and 0 <= nx < w and fg[ny, nx]:
                    n_fg += 1
                    if lum[ny, nx] < 92:
                        has_dark_nbr = True
            # (a) Bright near-white pixel sitting outside a dark outline -> pure background halo -> peel!
            if has_dark_nbr and lum[y, x] > 145 and chroma[y, x] < 45:
                to_peel.append((y, x))
            # (b) Very bright pale outer pixel (>190) with <=2 fg neighbors -> halo -> peel!
            elif lum[y, x] > 190 and chroma[y, x] < 38 and n_fg <= 2:
                to_peel.append((y, x))
            # (c) Dangling 1-neighbor pale spur -> peel!
            elif n_fg <= 1 and lum[y, x] > 115:
                to_peel.append((y, x))

        if not to_peel:
            break
        for y, x in to_peel:
            out[y, x] = [0, 0, 0, 0]

    # Pass 2: Close any remaining washed-out gaps on the outer 1px outline into hue-matched dark outline
    fg = out[:, :, 3] > 0
    if not fg.any():
        return out
    pad = np.pad(fg, 1, mode="constant", constant_values=False)
    eroded = pad[1:-1, 1:-1] & pad[:-2, 1:-1] & pad[2:, 1:-1] & pad[1:-1, :-2] & pad[1:-1, 2:]
    border = fg & (~eroded)
    rgb = out[:, :, :3].astype(np.float32)
    lum = 0.299 * rgb[:, :, 0] + 0.587 * rgb[:, :, 1] + 0.114 * rgb[:, :, 2]

    # Compute character's typical dark-outline tint from existing dark border pixels
    dark_b = border & (lum < 68)
    if dark_b.sum() >= 5:
        base_outline_rgb = np.median(rgb[dark_b], axis=0)
    else:
        base_outline_rgb = np.array([28.0, 22.0, 32.0], dtype=np.float32)

    by, bx = np.where(border)
    for y, x in zip(by, bx):
        if lum[y, x] > 105:
            # Blend hue from local interior neighbor with dark outline target (Octopath colored dark outline)
            nbr_cols = []
            for ny, nx in ((y - 1, x), (y + 1, x), (y, x - 1), (y, x + 1)):
                if 0 <= ny < h and 0 <= nx < w and eroded[ny, nx]:
                    nbr_cols.append(rgb[ny, nx])
            if nbr_cols:
                tint = np.mean(nbr_cols, axis=0) * 0.28 + base_outline_rgb * 0.45
            else:
                tint = base_outline_rgb
            out[y, x, :3] = np.clip(tint, 12, 68).astype(np.uint8)

    # Pass 3: Remove any newly orphaned 0-neighbor pixels
    fg = out[:, :, 3] > 0
    pad = np.pad(fg, 1, mode="constant", constant_values=False)
    nbrs = pad[:-2, 1:-1].astype(int) + pad[2:, 1:-1].astype(int) + pad[1:-1, :-2].astype(int) + pad[1:-1, 2:].astype(int)
    out[fg & (nbrs == 0)] = [0, 0, 0, 0]
    return out


def quantize_sprite_palette(rgba_arr: np.ndarray, n_colors: int = 40, iters: int = 18) -> np.ndarray:
    """Unified perceptual palette quantization across all frames (zero dithering).

    Uses Farthest-Point seeding on a saturation-boosted color sample so small vivid accents
    (eyes, gold clasps, glowing potions) always get dedicated palette entries, then refines
    via K-Means in perceptual weighted RGB space (R:2, G:4, B:3).
    """
    if n_colors <= 0:
        return rgba_arr
    out = rgba_arr.copy()
    fg = out[:, :, 3] > 0
    if not fg.any():
        return out

    pts = out[fg, :3].astype(np.float32)
    uniq, counts = np.unique(pts, axis=0, return_counts=True)
    if len(uniq) <= n_colors:
        return out

    # Perceptual weights (Redmean approximation)
    W = np.array([1.41, 2.0, 1.73], dtype=np.float32)
    u_w = uniq * W

    # Build a candidate pool for farthest-point seeding: top frequent colors + vivid accent colors
    sat = (uniq.max(axis=1) - uniq.min(axis=1)) / np.maximum(uniq.max(axis=1), 1.0)
    lum = 0.299 * uniq[:, 0] + 0.587 * uniq[:, 1] + 0.114 * uniq[:, 2]
    # Keep colors appearing >=2 times OR distinct vivid/bright accents
    cand_mask = (counts >= 2) | (sat > 0.35) | (lum < 50)
    cands = u_w[cand_mask]
    c_counts = counts[cand_mask].astype(np.float32)
    if len(cands) < n_colors:
        cands = u_w
        c_counts = counts.astype(np.float32)

    # Cap candidate pool to 4000 highest-priority points for speed
    if len(cands) > 4000:
        # Keep top 2500 by frequency + top 1500 by saturation*sqrt(count)
        idx_freq = np.argsort(-c_counts)[:2500]
        c_rgb = cands / W
        c_sat = (c_rgb.max(axis=1) - c_rgb.min(axis=1)) / np.maximum(c_rgb.max(axis=1), 1.0)
        idx_sat = np.argsort(-(c_sat * np.sqrt(c_counts)))[:1500]
        keep = np.unique(np.concatenate([idx_freq, idx_sat]))
        cands = cands[keep]
        c_counts = c_counts[keep]

    # Farthest-point (MaxMin) deterministic seeding starting from most frequent dark pixel
    dark_idx = int(np.argmax(c_counts * ((cands[:, 0] / W[0]) < 80)))
    centers = np.zeros((n_colors, 3), dtype=np.float32)
    centers[0] = cands[dark_idx]
    min_d2 = np.sum((cands - centers[0]) ** 2, axis=1)
    # Weight distance gently by log(1 + count) so true colors beat 1px noise outliers
    freq_bonus = np.log1p(c_counts) ** 0.35
    for k in range(1, n_colors):
        next_i = int(np.argmax(min_d2 * freq_bonus))
        centers[k] = cands[next_i]
        d2 = np.sum((cands - centers[k]) ** 2, axis=1)
        min_d2 = np.minimum(min_d2, d2)

    # Weighted K-Means refinement on all unique colors
    u_counts = counts.astype(np.float32)
    for _ in range(iters):
        # Assign in chunks to keep memory tiny
        labels = np.empty(len(u_w), dtype=np.int32)
        chunk = 4096
        for i in range(0, len(u_w), chunk):
            diff = u_w[i:i + chunk, None, :] - centers[None, :, :]
            labels[i:i + chunk] = np.argmin(np.sum(diff * diff, axis=2), axis=1)
        changed = False
        for k in range(n_colors):
            m = labels == k
            if m.any():
                w_sum = u_counts[m].sum()
                new_c = (u_w[m] * u_counts[m, None]).sum(axis=0) / w_sum
                if np.sum((new_c - centers[k]) ** 2) > 0.25:
                    changed = True
                centers[k] = new_c
        if not changed:
            break

    palette_rgb = np.clip(np.round(centers / W), 0, 255).astype(np.uint8)

    # Map every foreground pixel to nearest palette color
    pts_w = pts * W
    mapped = np.empty((len(pts), 3), dtype=np.uint8)
    chunk = 8192
    for i in range(0, len(pts_w), chunk):
        diff = pts_w[i:i + chunk, None, :] - centers[None, :, :]
        idx = np.argmin(np.sum(diff * diff, axis=2), axis=1)
        mapped[i:i + chunk] = palette_rgb[idx]

    out[fg, :3] = mapped
    return out


def compute_purity_metrics(rgba_arr: np.ndarray) -> dict:
    fg = rgba_arr[:, :, 3] > 0
    if not fg.any():
        return {"uniqColors": 0, "borderDarkPct": 0.0, "borderHaloPct": 0.0, "orphanPx": 0}
    rgb_fg = rgba_arr[fg, :3]
    uniq_colors = int(len(np.unique(rgb_fg, axis=0)))
    pad = np.pad(fg, 1, mode="constant", constant_values=False)
    eroded = pad[1:-1, 1:-1] & pad[:-2, 1:-1] & pad[2:, 1:-1] & pad[1:-1, :-2] & pad[1:-1, 2:]
    border = fg & (~eroded)
    b_rgb = rgba_arr[border, :3].astype(np.float32)
    b_lum = 0.299 * b_rgb[:, 0] + 0.587 * b_rgb[:, 1] + 0.114 * b_rgb[:, 2]
    nbrs = pad[:-2, 1:-1].astype(int) + pad[2:, 1:-1].astype(int) + pad[1:-1, :-2].astype(int) + pad[1:-1, 2:].astype(int)
    return {
        "uniqColors": uniq_colors,
        "borderDarkPct": round(float((b_lum < 75).mean() * 100), 1),
        "borderLightPct": round(float((b_lum > 140).mean() * 100), 1),
        "borderHaloPct": round(float((b_lum > 180).mean() * 100), 1),
        "orphanPx": int((fg & (nbrs == 0)).sum()),
        "tip1Px": int((fg & (nbrs == 1)).sum()),
    }


def pixelize_6x6(img_path: str, gt_mask: np.ndarray, white_thresh: int = 228,
                 max_snap: int = 2, perfect_pixel: bool = True):
    im = Image.open(img_path).convert("RGB")
    arr = np.array(im)
    H, W, _ = arr.shape
    fg_hi = flood_bg_mask(
        arr,
        thresh=white_thresh,
        neutral_thresh=208 if perfect_pixel else white_thresh,
        neutral_chroma=18 if perfect_pixel else 0,
    )

    target = 384
    out = np.zeros((target, target, 4), dtype=np.uint8)
    step_y, step_x = H / target, W / target

    for r in range(6):
        for c in range(6):
            cell = sample_cell_with_phase(arr, fg_hi, r, c, step_y, step_x, perfect_pixel=perfect_pixel)
            cell = keep_main_components(cell)
            if perfect_pixel:
                cell = defringe_and_clean_outline(cell)
            out[r * 64:(r + 1) * 64, c * 64:(c + 1) * 64] = cell

    # Spatial & leak metrics BEFORE micro-snap
    fg_384 = out[:, :, 3] > 0
    iou = float((fg_384 & gt_mask).sum() / max((fg_384 | gt_mask).sum(), 1))
    area_ratio = float(fg_384.sum() / max(gt_mask.sum(), 1))
    fg_rgb = out[fg_384, :3]
    red_leak = int(((fg_rgb[:, 0] > 165) & (fg_rgb[:, 1] < 75) & (fg_rgb[:, 2] < 75)).sum()) if len(fg_rgb) else 0
    pink_leak = int(((fg_rgb[:, 0] > 210) & (fg_rgb[:, 1] < 150) & (fg_rgb[:, 2] > 170)).sum()) if len(fg_rgb) else 0

    drifts, foot_drifts = [], []
    border_touch = 0
    for r in range(6):
        for c in range(6):
            g_cell = gt_mask[r * 64:(r + 1) * 64, c * 64:(c + 1) * 64]
            f_cell = fg_384[r * 64:(r + 1) * 64, c * 64:(c + 1) * 64]
            gy, gx = np.where(g_cell)
            fy, fx = np.where(f_cell)
            if len(fy) == 0:
                drifts.append(99.0)
                foot_drifts.append(99.0)
                continue
            drifts.append(float(np.hypot(fx.mean() - gx.mean(), fy.mean() - gy.mean())))
            foot_drifts.append(float(abs(int(fy.max()) - int(gy.max()))))
            if fx.min() == 0 or fx.max() == 63 or fy.min() == 0 or fy.max() == 63:
                border_touch += 1

    metrics = {
        "inputSize": f"{W}x{H}",
        "iou": round(iou, 3),
        "areaRatio": round(area_ratio, 2),
        "meanDriftPx": round(float(np.mean(drifts)), 2),
        "maxDriftPx": round(float(np.max(drifts)), 2),
        "footDriftPx": round(float(np.mean(foot_drifts)), 2),
        "redLeakPx": red_leak,
        "pinkLeakPx": pink_leak,
        "borderTouchCells": border_touch,
    }

    if max_snap <= 0:
        return out, metrics

    snapped = np.zeros_like(out)
    for r in range(6):
        for c in range(6):
            cell = out[r * 64:(r + 1) * 64, c * 64:(c + 1) * 64]
            g_cell = gt_mask[r * 64:(r + 1) * 64, c * 64:(c + 1) * 64]
            gy, gx = np.where(g_cell)
            fy, fx = np.where(cell[:, :, 3] > 0)
            if len(fy) == 0:
                continue
            dx = max(-max_snap, min(max_snap, int(round(gx.mean() - fx.mean()))))
            dy = max(-max_snap, min(max_snap, int(round(gy.max() - fy.max()))))
            for y, x in zip(fy, fx):
                ny, nx = y + dy, x + dx
                if 0 <= ny < 64 and 0 <= nx < 64:
                    snapped[r * 64 + ny, c * 64 + nx] = cell[y, x]

    return snapped, metrics


def save_preview(rgba_arr: np.ndarray, out_path: str, scale: int = 4, bg_rgb=(242, 242, 246)):
    h, w, _ = rgba_arr.shape
    bg = Image.new("RGBA", (w, h), (*bg_rgb, 255))
    bg.alpha_composite(Image.fromarray(rgba_arr, "RGBA"))
    bg.resize((w * scale, h * scale), Image.NEAREST).save(out_path)


def main():
    script_dir = os.path.dirname(os.path.abspath(__file__))
    default_gt = os.path.abspath(os.path.join(script_dir, "..", "resources", "gt_mask_reference.npz"))

    ap = argparse.ArgumentParser(description="Post-process 2K 6x6 sheets to pixel-perfect 1x 384x384 / 384x832 RGBA.")
    ap.add_argument("--sheet-a", help="Path to generated 2K Sheet A (actions/emotes 6x6)")
    ap.add_argument("--sheet-b", help="Path to generated 2K Sheet B (locomotion 6x6)")
    ap.add_argument("--out-dir", required=True, help="Output directory")
    ap.add_argument("--prefix", default="character", help="Output filename prefix")
    ap.add_argument("--gt-npz", default=default_gt, help="Path to gt_mask_reference.npz")
    ap.add_argument("--white-thresh", type=int, default=228, help="Background white threshold (default: 228)")
    ap.add_argument("--max-snap", type=int, default=2, help="Max per-cell micro-snap in px (0 to disable, default: 2)")
    ap.add_argument("--colors", type=int, default=40, help="Unified palette color count (0 disables quantization, default: 40)")
    ap.add_argument("--no-perfect-pixel", action="store_true", help="Disable phase alignment, defringe, and palette quantization")
    args = ap.parse_args()

    if not args.sheet_a and not args.sheet_b:
        raise ValueError("Provide at least one of --sheet-a or --sheet-b")

    perfect = not args.no_perfect_pixel
    n_colors = 0 if args.no_perfect_pixel else args.colors

    os.makedirs(args.out_dir, exist_ok=True)
    gt = np.load(args.gt_npz)
    mask_a = gt["mask_a"]
    mask_b = gt["mask_b"]
    sheet_a_map = gt["sheet_a_map"]

    result = {"ok": True, "prefix": args.prefix, "perfectPixel": perfect, "paletteColors": n_colors, "outputs": {}, "metrics": {}}
    arr_a = arr_b = None

    if args.sheet_a:
        arr_a, met_a = pixelize_6x6(args.sheet_a, mask_a, args.white_thresh, args.max_snap, perfect_pixel=perfect)
        result["metrics"]["sheetA"] = met_a
    if args.sheet_b:
        arr_b, met_b = pixelize_6x6(args.sheet_b, mask_b, args.white_thresh, args.max_snap, perfect_pixel=perfect)
        result["metrics"]["sheetB"] = met_b

    # Assemble full 72-frame sheet BEFORE palette quantization so Sheet A & Sheet B share one unified palette!
    if arr_a is not None and arr_b is not None:
        full_72 = np.zeros((832, 384, 4), dtype=np.uint8)
        for rn in range(6):
            for cn in range(6):
                ro, co = int(sheet_a_map[rn, cn, 0]), int(sheet_a_map[rn, cn, 1])
                full_72[ro * 64:(ro + 1) * 64, co * 64:(co + 1) * 64] = arr_a[rn * 64:(rn + 1) * 64, cn * 64:(cn + 1) * 64]
        full_72[7 * 64:13 * 64, :, :] = arr_b

        if n_colors > 0:
            full_72 = quantize_sprite_palette(full_72, n_colors=n_colors)
            # Slice quantized frames back into arr_a / arr_b so individual sheets match full_72 identically
            for rn in range(6):
                for cn in range(6):
                    ro, co = int(sheet_a_map[rn, cn, 0]), int(sheet_a_map[rn, cn, 1])
                    arr_a[rn * 64:(rn + 1) * 64, cn * 64:(cn + 1) * 64] = full_72[ro * 64:(ro + 1) * 64, co * 64:(co + 1) * 64]
            arr_b = full_72[7 * 64:13 * 64, :, :].copy()

        p_full = os.path.join(args.out_dir, f"{args.prefix}_frames64_384x832.png")
        p_prev_l = os.path.join(args.out_dir, f"{args.prefix}_frames64_2x_preview.png")
        p_prev_d = os.path.join(args.out_dir, f"{args.prefix}_frames64_2x_dark_preview.png")
        Image.fromarray(full_72, "RGBA").save(p_full)
        save_preview(full_72, p_prev_l, scale=2, bg_rgb=(242, 242, 246))
        save_preview(full_72, p_prev_d, scale=2, bg_rgb=(24, 28, 43))
        result["outputs"]["full_72_1x"] = os.path.abspath(p_full)
        result["outputs"]["full_72_preview"] = os.path.abspath(p_prev_l)
        result["outputs"]["full_72_dark_preview"] = os.path.abspath(p_prev_d)
        result["metrics"]["purity_full72"] = compute_purity_metrics(full_72)
    else:
        if arr_a is not None and n_colors > 0:
            arr_a = quantize_sprite_palette(arr_a, n_colors=n_colors)
        if arr_b is not None and n_colors > 0:
            arr_b = quantize_sprite_palette(arr_b, n_colors=n_colors)

    if arr_a is not None:
        p_1x = os.path.join(args.out_dir, f"{args.prefix}_sheetA_384x384.png")
        p_4x = os.path.join(args.out_dir, f"{args.prefix}_sheetA_4x_preview.png")
        p_4x_d = os.path.join(args.out_dir, f"{args.prefix}_sheetA_4x_dark_preview.png")
        Image.fromarray(arr_a, "RGBA").save(p_1x)
        save_preview(arr_a, p_4x, scale=4, bg_rgb=(242, 242, 246))
        save_preview(arr_a, p_4x_d, scale=4, bg_rgb=(24, 28, 43))
        result["outputs"]["sheetA_1x"] = os.path.abspath(p_1x)
        result["outputs"]["sheetA_preview"] = os.path.abspath(p_4x)
        result["outputs"]["sheetA_dark_preview"] = os.path.abspath(p_4x_d)
        result["metrics"]["sheetA"].update(compute_purity_metrics(arr_a))

    if arr_b is not None:
        p_1x = os.path.join(args.out_dir, f"{args.prefix}_sheetB_384x384.png")
        p_4x = os.path.join(args.out_dir, f"{args.prefix}_sheetB_4x_preview.png")
        p_4x_d = os.path.join(args.out_dir, f"{args.prefix}_sheetB_4x_dark_preview.png")
        Image.fromarray(arr_b, "RGBA").save(p_1x)
        save_preview(arr_b, p_4x, scale=4, bg_rgb=(242, 242, 246))
        save_preview(arr_b, p_4x_d, scale=4, bg_rgb=(24, 28, 43))
        result["outputs"]["sheetB_1x"] = os.path.abspath(p_1x)
        result["outputs"]["sheetB_preview"] = os.path.abspath(p_4x)
        result["outputs"]["sheetB_dark_preview"] = os.path.abspath(p_4x_d)
        result["metrics"]["sheetB"].update(compute_purity_metrics(arr_b))

    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
