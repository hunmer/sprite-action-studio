#!/usr/bin/env python3
"""Zero-Boil Rigid Head/Hat Stabilizer & Honest Gait Physics QC for sprite-action-studio.

Adapted and extended from nb3-pixel-character-craft's stabilize_strip.py to support
all sprite-action-studio cell sizes (32 / 48 / 64 / 128 / 256px) and non-square cells.

Capabilities:
  1. Honest Gait Physics & Stability QC (`measure_strip_qc`):
     - torsoCxWobblePx, hatTipWobblePx, headWidthJitterPx
     - bob-compensated headPixelBoilPct
     - floatingFootAlert (for 8-frame walk/run cycles)
     - neckShearSpanPx (head-vs-torso horizontal shear / chicken-head detection)
  2. Whole-body 2D Core-Band Horizontal Alignment (`find_core_dx`):
     - aligns face + upper-torso band (35%..72% from top) against reference frame,
       immune to oversized hats, capes, weapons, and striding feet.
  3. Optional Rigid Head+Hat Lock (`--lock-head` + `auto_detect_neck_y`):
     - composites ref frame's head/hat onto frames 2..N at each frame's exact bob Y,
       eliminating 1px AI pixel-boiling on pixel-art sprites.
"""

from __future__ import annotations

import argparse
import json
import os
from typing import Any

import numpy as np
from PIL import Image


ARCH_HEAD_RATIO: dict[int, float] = {
    32: 0.50,
    48: 0.52,
    64: 0.36,
    128: 0.30,
    256: 0.36,
}


def measure_strip_qc(
    arr: np.ndarray,
    cell_w: int,
    cell_h: int | None = None,
    neck_rel: float | None = None,
) -> dict[str, Any]:
    """Pixel-level stability & gait physics audit for a 1xN horizontal RGBA strip."""
    if cell_h is None:
        cell_h = arr.shape[0]
    if neck_rel is None:
        neck_rel = ARCH_HEAD_RATIO.get(cell_h, 0.38)
    n = max(1, arr.shape[1] // cell_w)
    frames = [arr[:cell_h, i * cell_w : (i + 1) * cell_w] for i in range(n)]
    return measure_frames_qc(frames, neck_rel=neck_rel)


def measure_frames_qc(
    frames: list[np.ndarray],
    neck_rel: float | None = None,
) -> dict[str, Any]:
    """Pixel-level stability & gait physics audit for a list of RGBA frame arrays."""
    n = len(frames)
    if n == 0:
        return {"frames": 0, "emptyFrames": 0, "clipFrames": 0}
    cell_h, cell_w = frames[0].shape[:2]
    if neck_rel is None:
        neck_rel = ARCH_HEAD_RATIO.get(cell_h, 0.38)

    y0s, y1s, hs = [], [], []
    tip_xs, head_ws, torso_cxs, head_cxs, foot_spans = [], [], [], [], []
    clips, empties = 0, 0
    valid_frames: list[tuple[int, np.ndarray]] = []

    for idx, fr in enumerate(frames):
        a = fr[..., 3] > 0
        ys, xs = np.where(a)
        if len(ys) == 0:
            empties += 1
            continue
        valid_frames.append((idx, fr))
        y0, y1, x0, x1 = int(ys.min()), int(ys.max()), int(xs.min()), int(xs.max())
        h = y1 - y0 + 1
        y0s.append(y0)
        y1s.append(y1)
        hs.append(h)
        if y0 == 0 or y1 == cell_h - 1 or x0 == 0 or x1 == cell_w - 1:
            clips += 1
        tip_row = np.where(a[y0, :])[0]
        tip_xs.append(float(np.median(tip_row)))
        head_h = max(4, int(round(h * neck_rel)))
        row_ws = [int(a[y, :].sum()) for y in range(y0, min(cell_h, y0 + head_h))]
        head_ws.append(max(row_ws) if row_ws else 0)
        _, hxs = np.where(a[y0 : min(cell_h, y0 + max(4, int(round(h * min(0.32, neck_rel))))), :])
        head_cxs.append(float(np.median(hxs)) if len(hxs) else float(np.median(xs)))
        ty0 = min(cell_h - 1, y0 + int(round(h * 0.42)))
        ty1 = min(cell_h, y0 + int(round(h * 0.72)))
        _, txs = np.where(a[ty0:ty1, :])
        torso_cxs.append(float(np.median(txs)) if len(txs) else float(np.median(xs)))
        foot_rows = a[max(y0, y1 - 3) : y1 + 1, :]
        fxs = np.where(foot_rows.any(axis=0))[0]
        foot_spans.append(int(fxs.max() - fxs.min() + 1) if len(fxs) else 0)

    boil_pcts: list[float] = []
    if len(valid_frames) >= 2:
        ref = valid_frames[0][1]
        ref_y0 = y0s[0]
        ref_h = hs[0]
        band_h = max(4, int(round(ref_h * neck_rel)))
        ref_patch = ref[ref_y0 : min(cell_h, ref_y0 + band_h), :]
        for k in range(1, len(valid_frames)):
            fy0 = y0s[k]
            cur_patch = valid_frames[k][1][fy0 : min(cell_h, fy0 + band_h), :]
            mh = min(ref_patch.shape[0], cur_patch.shape[0])
            if mh <= 0:
                continue
            rp = ref_patch[:mh]
            cp = cur_patch[:mh]
            union = (rp[..., 3] > 0) | (cp[..., 3] > 0)
            if np.any(union):
                diff_a = (rp[..., 3] > 0) != (cp[..., 3] > 0)
                diff_rgb = np.abs(rp[..., :3].astype(np.int16) - cp[..., :3].astype(np.int16)).mean(axis=-1) > 16
                changed = (diff_a | diff_rgb) & union
                boil_pcts.append(float(changed.sum() / union.sum() * 100.0))

    f4_to_f5 = int(y1s[4] - y1s[3]) if len(y1s) == 8 else None
    f8_to_f1 = int(y1s[0] - y1s[7]) if len(y1s) == 8 else None
    floating_foot = bool(len(y1s) == 8 and (f4_to_f5 < 0 or f8_to_f1 < 0))
    bob_span = int(max(y0s) - min(y0s)) if len(y0s) >= 2 else 0
    bh_diffs = [t - h for t, h in zip(torso_cxs, head_cxs)]
    neck_shear = round(float(max(bh_diffs) - min(bh_diffs)), 2) if len(bh_diffs) >= 2 else 0.0

    return {
        "frames": n,
        "emptyFrames": empties,
        "clipFrames": clips,
        "minH": min(hs) if hs else 0,
        "maxH": max(hs) if hs else 0,
        "bobSpanPx": bob_span,
        "y0PerFrame": y0s,
        "y1PerFrame": y1s,
        "footPlantF4toF5Px": f4_to_f5,
        "footPlantF8toF1Px": f8_to_f1,
        "floatingFootAlert": floating_foot,
        "neckShearSpanPx": neck_shear,
        "minFootSpanPx": min(foot_spans) if foot_spans else 0,
        "maxFootSpanPx": max(foot_spans) if foot_spans else 0,
        "hatTipWobblePx": round(max(tip_xs) - min(tip_xs), 2) if len(tip_xs) >= 2 else 0.0,
        "headWidthJitterPx": int(max(head_ws) - min(head_ws)) if len(head_ws) >= 2 else 0,
        "torsoCxWobblePx": round(max(torso_cxs) - min(torso_cxs), 2) if len(torso_cxs) >= 2 else 0.0,
        "headPixelBoilPct": round(float(np.mean(boil_pcts)), 2) if boil_pcts else 0.0,
    }


def shift_frame(fr: np.ndarray, dx: int, dy: int) -> np.ndarray:
    """Integer-pixel shift with transparent fill (zero interpolation blur)."""
    H, W = fr.shape[:2]
    out = np.zeros_like(fr)
    src_y0 = max(0, -dy)
    src_y1 = min(H, H - dy)
    src_x0 = max(0, -dx)
    src_x1 = min(W, W - dx)
    dst_y0 = max(0, dy)
    dst_y1 = dst_y0 + (src_y1 - src_y0)
    dst_x0 = max(0, dx)
    dst_x1 = dst_x0 + (src_x1 - src_x0)
    if src_y1 > src_y0 and src_x1 > src_x0:
        out[dst_y0:dst_y1, dst_x0:dst_x1] = fr[src_y0:src_y1, src_x0:src_x1]
    return out


def find_core_dx(
    ref: np.ndarray,
    cur: np.ndarray,
    y0_ref: int,
    y0_cur: int,
    h_ref: int,
    max_shift: int = 2,
) -> int:
    """Find optimal integer dx aligning cur's face+upper-torso core band (35%..72%) to ref."""
    H = ref.shape[0]
    band_start = int(round(h_ref * 0.35))
    band_end = int(round(h_ref * 0.72))
    ry0 = max(0, y0_ref + band_start)
    ry1 = min(H, y0_ref + band_end)
    cy0 = max(0, y0_cur + band_start)
    cy1 = min(H, y0_cur + band_end)
    bh = min(ry1 - ry0, cy1 - cy0)
    if bh < 4:
        return 0
    r_band = ref[ry0 : ry0 + bh, :]
    c_band = cur[cy0 : cy0 + bh, :]

    best_dx = 0
    best_cost = 1e18
    for dx in range(-max_shift, max_shift + 1):
        shifted = shift_frame(c_band, dx, 0)
        ra = r_band[..., 3] > 0
        ca = shifted[..., 3] > 0
        union = ra | ca
        if not np.any(union):
            continue
        alpha_pen = float(np.logical_xor(ra, ca).sum()) * 140.0
        inter = ra & ca
        rgb_diff = 0.0
        if np.any(inter):
            rgb_diff = float(
                np.abs(r_band[inter, :3].astype(np.float32) - shifted[inter, :3].astype(np.float32))
                .mean(axis=-1)
                .sum()
            )
        cost = (alpha_pen + rgb_diff) / max(1, int(union.sum())) + abs(dx) * 0.15
        if cost < best_cost:
            best_cost = cost
            best_dx = dx
    return best_dx


def auto_detect_neck_y(
    frames: list[np.ndarray],
    y0s: list[int],
    h_ref: int,
    default_ratio: float = 0.38,
    ref_frame: int = 0,
) -> int:
    """Detect chin/collar seam row on ref frame via local width constriction."""
    ref = frames[ref_frame]
    H = ref.shape[0]
    y0 = y0s[ref_frame]
    lo_frac = max(0.24, default_ratio - 0.10)
    hi_frac = min(0.58, default_ratio + 0.08)
    search_lo = max(y0 + 4, y0 + int(round(h_ref * lo_frac)))
    search_hi = min(H - 4, y0 + int(round(h_ref * hi_frac)))
    a0 = ref[..., 3] > 0

    best_y = y0 + int(round(h_ref * default_ratio))
    best_score = 1e18
    target_y = y0 + h_ref * default_ratio

    for y in range(search_lo, search_hi + 1):
        w_cur = int(a0[y, :].sum())
        w_above = float(np.mean([a0[yy, :].sum() for yy in range(max(y0, y - 3), y)])) if y > y0 else w_cur
        w_below = float(np.mean([a0[yy, :].sum() for yy in range(y + 1, min(H, y + 4))])) if y + 1 < H else w_cur
        pinch = w_cur - 0.5 * (w_above + w_below)
        dist_pen = abs(y - target_y) * 0.45
        score = pinch + dist_pen
        if score < best_score:
            best_score = score
            best_y = y
    return best_y


def stabilize_strip_array(
    arr: np.ndarray,
    cell_w: int,
    cell_h: int | None = None,
    lock_head: bool = False,
    neck_y_override: int | None = None,
    head_ratio: float | None = None,
    ref_frame: int = 0,
    symmetric_bob: bool = False,
    max_shift: int = 2,
) -> tuple[np.ndarray, dict[str, Any]]:
    """Stabilize a 1xN RGBA strip array in memory and return (out_arr, report)."""
    if cell_h is None:
        cell_h = arr.shape[0]
    n = arr.shape[1] // cell_w
    if n < 2:
        qc = measure_strip_qc(arr, cell_w, cell_h, neck_rel=head_ratio)
        return arr.copy(), {"frames": n, "beforeQC": qc, "afterQC": qc, "appliedDxPerFrame": [0] * n}
    if head_ratio is None:
        head_ratio = ARCH_HEAD_RATIO.get(cell_h, 0.38)

    before_qc = measure_strip_qc(arr, cell_w, cell_h, neck_rel=head_ratio)
    frames = [arr[:cell_h, i * cell_w : (i + 1) * cell_w].copy() for i in range(n)]

    y0s, hs = [], []
    for fr in frames:
        ys = np.where(fr[..., 3] > 0)[0]
        if len(ys):
            y0s.append(int(ys.min()))
            hs.append(int(ys.max() - ys.min() + 1))
        else:
            y0s.append(0)
            hs.append(0)

    if hs[ref_frame] == 0:
        return arr.copy(), {"frames": n, "beforeQC": before_qc, "afterQC": before_qc, "appliedDxPerFrame": [0] * n}

    ref = frames[ref_frame]
    y0_ref, h_ref = y0s[ref_frame], hs[ref_frame]

    applied_dxs: list[int] = []
    aligned: list[np.ndarray] = []
    for i, fr in enumerate(frames):
        if i == ref_frame or hs[i] == 0:
            applied_dxs.append(0)
            aligned.append(fr.copy())
            continue
        dx = find_core_dx(ref, fr, y0_ref, y0s[i], h_ref, max_shift=max_shift)
        applied_dxs.append(dx)
        aligned.append(shift_frame(fr, dx, 0))

    bobs = [y0s[i] - y0_ref for i in range(n)]
    if symmetric_bob and n == 8:
        sym_bobs = bobs[:4] + bobs[:4]
        for i in range(4, 8):
            dy_adj = sym_bobs[i] - bobs[i]
            if dy_adj != 0:
                aligned[i] = shift_frame(aligned[i], 0, dy_adj)
                bobs[i] = sym_bobs[i]

    neck_y = None
    if lock_head:
        neck_y = (
            neck_y_override
            if neck_y_override is not None
            else auto_detect_neck_y(aligned, [y0_ref + b for b in bobs], h_ref, default_ratio=head_ratio, ref_frame=ref_frame)
        )
        head_tmpl = np.zeros_like(ref)
        head_tmpl[: neck_y + 1, :] = aligned[ref_frame][: neck_y + 1, :]
        for i in range(n):
            if i == ref_frame or hs[i] == 0:
                continue
            bob = bobs[i]
            cur = aligned[i].copy()
            clear_end = max(0, min(cell_h, neck_y + bob))
            cur[:clear_end, :] = (0, 0, 0, 0)
            shifted_head = shift_frame(head_tmpl, 0, bob)
            hm = shifted_head[..., 3] > 0
            cur[hm] = shifted_head[hm]
            aligned[i] = cur

    out_arr = np.concatenate(aligned, axis=1)
    after_qc = measure_strip_qc(out_arr, cell_w, cell_h, neck_rel=head_ratio)
    report = {
        "cellW": cell_w,
        "cellH": cell_h,
        "frames": n,
        "lockHead": lock_head,
        "symmetricBob": symmetric_bob,
        "neckY": neck_y,
        "appliedDxPerFrame": applied_dxs,
        "bobYPerFrame": bobs,
        "beforeQC": before_qc,
        "afterQC": after_qc,
    }
    return out_arr, report


def stabilize_strip(
    in_path: str,
    out_path: str,
    cell_w: int | None = None,
    lock_head: bool = False,
    neck_y_override: int | None = None,
    head_ratio: float | None = None,
    ref_frame: int = 0,
    symmetric_bob: bool = False,
    max_shift: int = 2,
) -> dict[str, Any]:
    im = Image.open(in_path).convert("RGBA")
    arr = np.array(im)
    cell_h = im.height
    cw = cell_w if cell_w is not None else cell_h
    out_arr, rep = stabilize_strip_array(
        arr,
        cell_w=cw,
        cell_h=cell_h,
        lock_head=lock_head,
        neck_y_override=neck_y_override,
        head_ratio=head_ratio,
        ref_frame=ref_frame,
        symmetric_bob=symmetric_bob,
        max_shift=max_shift,
    )
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    Image.fromarray(out_arr, "RGBA").save(out_path)
    rep["input"] = in_path
    rep["output"] = out_path
    return rep


def main() -> None:
    ap = argparse.ArgumentParser(description="Ground-Safe Stabilizer & Gait Physics QC for pixel sprite strips.")
    ap.add_argument("--input", required=True, help="Input multi-frame horizontal sprite strip PNG")
    ap.add_argument("--output", required=True, help="Output stabilized sprite strip PNG")
    ap.add_argument("--cell-w", type=int, default=None, help="Cell width in px (defaults to strip height)")
    ap.add_argument("--lock-head", action="store_true", help="Rigid Head+Hat Lock (best for 32/48/64px pixel art)")
    ap.add_argument("--neck-y", type=int, default=None, help="Explicit chin/collar seam row Y on ref frame")
    ap.add_argument("--head-ratio", type=float, default=None, help="Expected head+hat height fraction")
    ap.add_argument("--ref-frame", type=int, default=0, help="0-based reference frame index (default: 0)")
    ap.add_argument("--max-shift", type=int, default=2, help="Max integer horizontal shift in px (default: 2)")
    ap.add_argument("--sym-bob", action="store_true", help="Force symmetric F1..F4 == F5..F8 head-top Y (off by default)")
    args = ap.parse_args()

    rep = stabilize_strip(
        in_path=args.input,
        out_path=args.output,
        cell_w=args.cell_w,
        lock_head=args.lock_head,
        neck_y_override=args.neck_y,
        head_ratio=args.head_ratio,
        ref_frame=args.ref_frame,
        symmetric_bob=args.sym_bob,
        max_shift=args.max_shift,
    )
    print(json.dumps(rep, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
