#!/usr/bin/env python3
"""Sequence-Frame Order, Duplicate, Baseline & Semantic-Palette QA Checker for sprite-action-studio.

Catches common AI sprite-sheet generation failures BEFORE committing an action:
  1. Consecutive duplicate / wrap-around stutter frames (--dup-thresh, --loop)
  2. Cyclic motion order reversals / flip-flops (--track-part feet|head|... --mode ccw|cw)
     - e.g. bicycle pedaling (feet CCW), somersault roll (head CCW)
     - auto-suggests monotonic circular slot reordering when poses are valid but out of order
  3. Horizontal head/feet flip-flop on directional actions (--mode no-flip, e.g. downed/hurt)
  4. Baseline (footY) drift, horizontal center (cx) drift, height rubber-band stretch (--max-height-delta)
  5. Border clipping and front/back semantic outline compliance (--back)

Exit code: 0 = PASS, 1 = FAIL (suitable as a pre-commit gate).
"""
from __future__ import annotations

import argparse
import json
import math
import os
import sys
from collections import deque
from typing import Any

import numpy as np
from PIL import Image

THIS_DIR = os.path.dirname(os.path.abspath(__file__))
if THIS_DIR not in sys.path:
    sys.path.insert(0, THIS_DIR)
from stabilize_strip import measure_frames_qc

PART_RGB: dict[str, tuple[int, int, int]] = {
    "head":  (0x66, 0xB8, 0xFF),
    "face":  (0xFF, 0xE6, 0x80),
    "torso": (0x70, 0xD8, 0x88),
    "hands": (0xFF, 0x77, 0xCC),
    "legs":  (0xC2, 0x88, 0xFF),
    "feet":  (0x3D, 0x62, 0xD6),
}

OUTLINE_BLACK = (0x00, 0x00, 0x00)
OUTLINE_RED = (0xE6, 0x00, 0x00)


def extract_frames(
    im: Image.Image,
    cell_w: int,
    cell_h: int,
    grid: str = "",
    slots: str = "",
    white_bg_thresh: int = 236,
) -> list[np.ndarray]:
    """Slice a horizontal 1xN RGBA strip or a cols x rows grid into RGBA frame arrays."""
    rgba = im.convert("RGBA")
    arr = np.array(rgba)
    H, W, _ = arr.shape

    # If opaque white-background raw sheet, convert pure white background to alpha=0 for analysis
    if (arr[..., 3] == 255).all():
        is_white = (arr[..., 0] >= white_bg_thresh) & (arr[..., 1] >= white_bg_thresh) & (arr[..., 2] >= white_bg_thresh)
        arr = arr.copy()
        arr[is_white, 3] = 0

    frames: list[np.ndarray] = []
    if grid:
        cols, rows = [int(x) for x in grid.lower().split("x", 1)]
        cw_f, ch_f = W / float(cols), H / float(rows)
        total = cols * rows
        slot_list = [int(s.strip()) for s in slots.split(",") if s.strip()] if slots else list(range(total))
        for s in slot_list:
            r, c = divmod(s, cols)
            y0, y1 = int(round(r * ch_f)), int(round((r + 1) * ch_f))
            x0, x1 = int(round(c * cw_f)), int(round((c + 1) * cw_f))
            frames.append(arr[y0:y1, x0:x1])
    else:
        n = max(1, W // cell_w)
        slot_list = [int(s.strip()) for s in slots.split(",") if s.strip()] if slots else list(range(n))
        for s in slot_list:
            frames.append(arr[0:min(H, cell_h), s * cell_w : (s + 1) * cell_w])
    return frames


def color_mask(cell: np.ndarray, rgb: tuple[int, int, int], tol: int = 28) -> np.ndarray:
    """Boolean mask of opaque pixels within Chebyshev tolerance of target RGB."""
    a = cell[..., 3] > 0
    dr = np.abs(cell[..., 0].astype(np.int32) - rgb[0])
    dg = np.abs(cell[..., 1].astype(np.int32) - rgb[1])
    db = np.abs(cell[..., 2].astype(np.int32) - rgb[2])
    return a & (dr <= tol) & (dg <= tol) & (db <= tol)


def largest_blob_centroid(mask: np.ndarray, y_min: int = 0, y_max: int = -1) -> tuple[float, float, int] | None:
    """Find (cx, cy, pixel_count) of the largest 4-connected component in mask within [y_min, y_max)."""
    H, W = mask.shape
    if y_max < 0:
        y_max = H
    sub = np.zeros_like(mask, dtype=bool)
    sub[max(0, y_min) : min(H, y_max), :] = mask[max(0, y_min) : min(H, y_max), :]
    ys, xs = np.where(sub)
    if len(ys) == 0:
        return None
    vis = np.zeros((H, W), dtype=bool)
    best: tuple[float, float, int] | None = None
    for y0, x0 in zip(ys.tolist(), xs.tolist()):
        if vis[y0, x0]:
            continue
        q: deque[tuple[int, int]] = deque([(y0, x0)])
        vis[y0, x0] = True
        sx = 0
        sy = 0
        cnt = 0
        while q:
            cy, cx = q.popleft()
            sx += cx
            sy += cy
            cnt += 1
            if cy > 0 and sub[cy - 1, cx] and not vis[cy - 1, cx]:
                vis[cy - 1, cx] = True
                q.append((cy - 1, cx))
            if cy + 1 < H and sub[cy + 1, cx] and not vis[cy + 1, cx]:
                vis[cy + 1, cx] = True
                q.append((cy + 1, cx))
            if cx > 0 and sub[cy, cx - 1] and not vis[cy, cx - 1]:
                vis[cy, cx - 1] = True
                q.append((cy, cx - 1))
            if cx + 1 < W and sub[cy, cx + 1] and not vis[cy, cx + 1]:
                vis[cy, cx + 1] = True
                q.append((cy, cx + 1))
        if best is None or cnt > best[2]:
            best = (sx / float(cnt), sy / float(cnt), cnt)
    return best


def signed_angle_diff_deg(a_deg: float, b_deg: float) -> float:
    """Return signed shortest delta (b - a) in (-180, 180]."""
    return (b_deg - a_deg + 180.0) % 360.0 - 180.0


def analyze_sequence(
    frames: list[np.ndarray],
    *,
    is_back: bool = False,
    is_loop: bool = True,
    dup_thresh: int = 6,
    track_part: str = "",
    mode: str = "none",
    pivot: tuple[float, float] | None = None,
    y_min: int = 0,
    y_max: int = -1,
    angle_tol: float = 12.0,
    max_step_deg: float = 140.0,
    max_height_delta: int = -1,
    max_foot_drift: int = -1,
    max_cx_drift: float = -1.0,
    color_tol: int = 28,
    max_boil_pct: float = -1.0,
    max_neck_shear: float = -1.0,
    check_foot_plant: bool = False,
    head_ratio: float | None = None,
) -> dict[str, Any]:
    errors: list[str] = []
    warnings: list[str] = []
    frame_stats: list[dict[str, Any]] = []

    n = len(frames)
    if n == 0:
        return {"ok": False, "errors": ["No frames extracted"], "warnings": [], "frames": []}

    foot_ys: list[int] = []
    cxs: list[float] = []
    heights: list[int] = []
    tracked_pts: list[tuple[float, float, int] | None] = []
    head_minus_feet_xs: list[float | None] = []

    for i, cell in enumerate(frames):
        H, W, _ = cell.shape
        fg = cell[..., 3] > 0
        ys, xs = np.where(fg)
        if len(ys) == 0:
            errors.append(f"F{i + 1}: EMPTY frame")
            frame_stats.append({"frame": i + 1, "empty": True})
            tracked_pts.append(None)
            head_minus_feet_xs.append(None)
            continue

        x0, y0, x1, y1 = int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())
        w_sp, h_sp = x1 - x0 + 1, y1 - y0 + 1
        cx = (x0 + x1) / 2.0
        foot_ys.append(y1)
        cxs.append(cx)
        heights.append(h_sp)

        # Edge touch check
        touches = []
        if y0 == 0:
            touches.append("TOP")
        if x0 == 0 and w_sp < W:
            touches.append("LEFT")
        if x1 == W - 1 and w_sp < W:
            touches.append("RIGHT")
        if touches:
            warnings.append(f"F{i + 1}: touches cell border {touches}")

        # Semantic outline & back-view checks
        red_cnt = int(color_mask(cell, OUTLINE_RED, tol=35).sum())
        yel_cnt = int(color_mask(cell, PART_RGB["face"], tol=30).sum())
        if is_back:
            if yel_cnt >= 4:
                errors.append(f"F{i + 1}: back-facing strip has yellow face pixels ({yel_cnt}px)")
            if red_cnt < 10:
                errors.append(f"F{i + 1}: back-facing strip missing bright-red #E60000 outline ({red_cnt}px)")
        else:
            if red_cnt >= 6:
                errors.append(f"F{i + 1}: front/side strip leaked bright-red outline pixels ({red_cnt}px)")

        stat: dict[str, Any] = {
            "frame": i + 1,
            "bbox": [x0, y0, x1, y1],
            "size": [w_sp, h_sp],
            "cx": round(cx, 1),
            "foot_y": y1,
            "red_px": red_cnt,
            "yellow_px": yel_cnt,
        }

        if track_part:
            pt = largest_blob_centroid(color_mask(cell, PART_RGB[track_part], tol=color_tol), y_min=y_min, y_max=y_max)
            tracked_pts.append(pt)
            if pt is not None:
                stat[f"{track_part}_xy"] = [round(pt[0], 1), round(pt[1], 1)]
                stat[f"{track_part}_px"] = pt[2]
            else:
                warnings.append(f"F{i + 1}: tracked part '{track_part}' not found")
        else:
            tracked_pts.append(None)

        if mode == "no-flip":
            h_pt = largest_blob_centroid(color_mask(cell, PART_RGB["head"], tol=color_tol))
            f_pt = largest_blob_centroid(color_mask(cell, PART_RGB["feet"], tol=color_tol))
            if h_pt is not None and f_pt is not None:
                dx_hf = h_pt[0] - f_pt[0]
                head_minus_feet_xs.append(dx_hf)
                stat["head_minus_feet_x"] = round(dx_hf, 1)
            else:
                head_minus_feet_xs.append(None)
        else:
            head_minus_feet_xs.append(None)

        frame_stats.append(stat)

    # 1. Duplicate / stutter frame check
    pair_diffs: list[dict[str, Any]] = []
    if n >= 2:
        pairs = [(i, i + 1) for i in range(n - 1)]
        if is_loop and n >= 3:
            pairs.append((n - 1, 0))
        for a, b in pairs:
            if frames[a].shape == frames[b].shape:
                d_px = int((np.abs(frames[a].astype(np.int32) - frames[b].astype(np.int32)).max(axis=-1) > 12).sum())
                pair_diffs.append({"from": a + 1, "to": b + 1, "diff_px": d_px})
                if d_px <= dup_thresh:
                    tag = "wrap-around" if (a == n - 1 and b == 0) else "consecutive"
                    errors.append(f"Duplicate/stutter ({tag}): F{a + 1} -> F{b + 1} diff={d_px}px <= {dup_thresh}px")

    # 2. Height, baseline & center-X stability checks
    if heights and max_height_delta >= 0:
        dh = max(heights) - min(heights)
        if dh > max_height_delta:
            errors.append(f"Height stretch {dh}px ({min(heights)}..{max(heights)}) exceeds --max-height-delta {max_height_delta}px")
    if foot_ys and max_foot_drift >= 0:
        df = max(foot_ys) - min(foot_ys)
        if df > max_foot_drift:
            errors.append(f"footY drift {df}px ({min(foot_ys)}..{max(foot_ys)}) exceeds --max-foot-drift {max_foot_drift}px")
    if cxs and max_cx_drift >= 0:
        dcx = max(cxs) - min(cxs)
        if dcx > max_cx_drift:
            errors.append(f"Center-X drift {dcx:.1f}px exceeds --max-cx-drift {max_cx_drift:.1f}px")

    # 3. Cyclic rotation order check (ccw / cw)
    order_info: dict[str, Any] = {}
    if mode in ("ccw", "cw"):
        if not track_part:
            errors.append("--mode ccw/cw requires --track-part <feet|head|hands|torso|legs|face>")
        else:
            valid = [(i, pt) for i, pt in enumerate(tracked_pts) if pt is not None]
            if len(valid) < 3:
                errors.append(f"Too few frames ({len(valid)}) with tracked part '{track_part}' for cyclic check")
            else:
                if pivot is not None:
                    px, py = pivot
                else:
                    px = sum(pt[0] for _, pt in valid) / float(len(valid))
                    py = sum(pt[1] for _, pt in valid) / float(len(valid))
                # Angle in degrees CCW from 6 o'clock (0=bottom, 90=right/3h, 180=top/12h, 270=left/9h)
                angles: list[tuple[int, float]] = []
                for idx, pt in valid:
                    ang = (math.degrees(math.atan2(pt[0] - px, pt[1] - py)) + 360.0) % 360.0
                    angles.append((idx, ang))
                    frame_stats[idx]["angle_ccw_deg"] = round(ang, 1)

                expected_sign = 1.0 if mode == "ccw" else -1.0
                steps = []
                reversals = []
                large_jumps = []
                check_pairs = list(range(len(angles) - 1))
                if is_loop:
                    check_pairs.append(len(angles) - 1)
                for k in check_pairs:
                    i1, a1 = angles[k]
                    i2, a2 = angles[(k + 1) % len(angles)]
                    delta = signed_angle_diff_deg(a1, a2)
                    steps.append({"from": i1 + 1, "to": i2 + 1, "delta_deg": round(delta, 1)})
                    if delta * expected_sign < -angle_tol:
                        msg = f"Direction reversal ({mode.upper()}): F{i1 + 1}({a1:.1f} deg) -> F{i2 + 1}({a2:.1f} deg), delta={delta:+.1f} deg"
                        reversals.append(msg)
                        errors.append(msg)
                    elif abs(delta) > max_step_deg:
                        msg = f"Large angular jump: F{i1 + 1}({a1:.1f} deg) -> F{i2 + 1}({a2:.1f} deg), |delta|={abs(delta):.1f} deg > {max_step_deg}"
                        large_jumps.append(msg)
                        warnings.append(msg)

                # Suggested monotonic circular ordering (1-based frame indices)
                sorted_ang = sorted(angles, key=lambda t: t[1], reverse=(mode == "cw"))
                order_info = {
                    "pivot": [round(px, 1), round(py, 1)],
                    "mode": mode,
                    "track_part": track_part,
                    "steps": steps,
                    "suggested_order_1based": [idx + 1 for idx, _ in sorted_ang],
                    "suggested_angles_deg": [round(a, 1) for _, a in sorted_ang],
                }

    # 4. Directional no-flip check (e.g. downed head-vs-feet orientation)
    if mode == "no-flip":
        prev_idx: int | None = None
        prev_sign = 0
        for i, dx in enumerate(head_minus_feet_xs):
            if dx is None or abs(dx) < 4.0:
                continue
            sgn = 1 if dx > 0 else -1
            if prev_sign != 0 and sgn != prev_sign:
                errors.append(
                    f"Horizontal head/feet flip-flop: F{prev_idx + 1} (head-feet={head_minus_feet_xs[prev_idx]:+.1f}px) "
                    f"-> F{i + 1} (head-feet={dx:+.1f}px)"
                )
            prev_idx = i
            prev_sign = sgn

    # 5. Honest gait physics & pixel-boiling QC (from stabilize_strip)
    gait_qc = measure_frames_qc(frames, neck_rel=head_ratio)
    if max_boil_pct >= 0.0 and gait_qc.get("headPixelBoilPct", 0.0) > max_boil_pct:
        errors.append(
            f"Head pixel boil {gait_qc['headPixelBoilPct']:.2f}% exceeds --max-boil-pct {max_boil_pct:.2f}%"
        )
    if max_neck_shear >= 0.0 and gait_qc.get("neckShearSpanPx", 0.0) > max_neck_shear:
        errors.append(
            f"Neck shear span {gait_qc['neckShearSpanPx']:.2f}px exceeds --max-neck-shear {max_neck_shear:.2f}px"
        )
    if check_foot_plant and gait_qc.get("floatingFootAlert"):
        errors.append(
            f"Floating foot detected on 8f gait (F4->F5={gait_qc.get('footPlantF4toF5Px')}px, F8->F1={gait_qc.get('footPlantF8toF1Px')}px)"
        )

    return {
        "ok": len(errors) == 0,
        "frame_count": n,
        "errors": errors,
        "warnings": warnings,
        "pair_diffs": pair_diffs,
        "order_info": order_info,
        "gait_qc": gait_qc,
        "frames": frame_stats,
    }


def main() -> None:
    ap = argparse.ArgumentParser(description="Check sprite-sheet / strip sequence order, duplicates, alignment & palette.")
    ap.add_argument("image", help="Path to 1xN RGBA strip PNG or cols x rows grid sheet PNG")
    ap.add_argument("--cell-w", type=int, default=64, help="Strip cell width (default: 64)")
    ap.add_argument("--cell-h", type=int, default=64, help="Strip cell height (default: 64)")
    ap.add_argument("--grid", default="", help="Optional cols x rows grid (e.g. 3x3, 4x4) instead of 1xN strip")
    ap.add_argument("--slots", default="", help="Optional 0-based comma-separated slot indices (e.g. 1,2,3,4,5,6,7,8)")
    ap.add_argument("--back", action="store_true", help="Back-facing strip (enforces #E60000 red outline, forbids yellow face)")
    ap.add_argument("--no-loop", action="store_true", help="Non-looping action (skip wrap-around duplicate & angle checks)")
    ap.add_argument("--dup-thresh", type=int, default=6, help="Max differing pixels treated as duplicate stutter (default: 6)")
    ap.add_argument("--track-part", default="", choices=["", *PART_RGB.keys()], help="Semantic body part to track")
    ap.add_argument("--mode", default="none", choices=["none", "ccw", "cw", "no-flip"], help="Trajectory order check mode")
    ap.add_argument("--pivot", default="", help="Optional pivot x,y for ccw/cw angle calculation (default: auto centroid)")
    ap.add_argument("--y-min", type=int, default=0, help="Optional ROI y_min for tracked part blob")
    ap.add_argument("--y-max", type=int, default=-1, help="Optional ROI y_max for tracked part blob")
    ap.add_argument("--angle-tol", type=float, default=12.0, help="Allowed backward angle jitter in degrees (default: 12)")
    ap.add_argument("--max-step-deg", type=float, default=140.0, help="Warning threshold for single-frame angular jump")
    ap.add_argument("--max-height-delta", type=int, default=-1, help="Max allowed sprite height spread across frames (e.g. 2 for idle)")
    ap.add_argument("--max-foot-drift", type=int, default=-1, help="Max allowed footY spread across frames (e.g. 0 for grounded)")
    ap.add_argument("--max-cx-drift", type=float, default=-1.0, help="Max allowed horizontal center-X spread across frames")
    ap.add_argument("--color-tol", type=int, default=28, help="RGB tolerance for semantic part detection (default: 28)")
    ap.add_argument("--max-boil-pct", type=float, default=-1.0, help="Max allowed bob-compensated head pixel boiling %% (e.g. 5.0)")
    ap.add_argument("--max-neck-shear", type=float, default=-1.0, help="Max allowed head-vs-torso horizontal shear in px (e.g. 2.0)")
    ap.add_argument("--check-foot-plant", action="store_true", help="Fail if 8-frame walk/run exhibits floatingFootAlert")
    ap.add_argument("--head-ratio", type=float, default=None, help="Head height fraction for boil/neck-shear QC")
    ap.add_argument("--json", action="store_true", help="Output full JSON report")
    args = ap.parse_args()

    if not os.path.exists(args.image):
        print(f"[error] File not found: {args.image}", file=sys.stderr)
        sys.exit(2)

    im = Image.open(args.image)
    frames = extract_frames(im, args.cell_w, args.cell_h, grid=args.grid, slots=args.slots)
    piv = None
    if args.pivot:
        px, py = [float(v.strip()) for v in args.pivot.split(",", 1)]
        piv = (px, py)

    rep = analyze_sequence(
        frames,
        is_back=args.back,
        is_loop=not args.no_loop,
        dup_thresh=args.dup_thresh,
        track_part=args.track_part,
        mode=args.mode,
        pivot=piv,
        y_min=args.y_min,
        y_max=args.y_max,
        angle_tol=args.angle_tol,
        max_step_deg=args.max_step_deg,
        max_height_delta=args.max_height_delta,
        max_foot_drift=args.max_foot_drift,
        max_cx_drift=args.max_cx_drift,
        color_tol=args.color_tol,
        max_boil_pct=args.max_boil_pct,
        max_neck_shear=args.max_neck_shear,
        check_foot_plant=args.check_foot_plant,
        head_ratio=args.head_ratio,
    )

    if args.json:
        print(json.dumps(rep, ensure_ascii=False, indent=2))
    else:
        status = "PASS" if rep["ok"] else "FAIL"
        print(f"[{status}] {os.path.basename(args.image)} ({rep['frame_count']} frames)")
        for fs in rep["frames"]:
            if fs.get("empty"):
                print(f"  F{fs['frame']}: EMPTY")
                continue
            extra = []
            if args.track_part and f"{args.track_part}_xy" in fs:
                extra.append(f"{args.track_part}={tuple(fs[f'{args.track_part}_xy'])}")
            if "angle_ccw_deg" in fs:
                extra.append(f"ang={fs['angle_ccw_deg']}deg")
            if "head_minus_feet_x" in fs:
                extra.append(f"head-feet_x={fs['head_minus_feet_x']:+.1f}")
            ex_s = (" | " + " ".join(extra)) if extra else ""
            print(f"  F{fs['frame']}: size={fs['size'][0]:2d}x{fs['size'][1]:2d} cx={fs['cx']:4.1f} footY={fs['foot_y']:2d}{ex_s}")
        if rep["order_info"]:
            oi = rep["order_info"]
            print(f"  Suggested {oi['mode'].upper()} order (1-based): {oi['suggested_order_1based']} -> {oi['suggested_angles_deg']} deg")
        gqc = rep.get("gait_qc") or {}
        if gqc.get("frames", 0) >= 2:
            print(
                f"  GaitQC: boil={gqc.get('headPixelBoilPct', 0):.2f}% "
                f"torsoWobble={gqc.get('torsoCxWobblePx', 0):.2f}px "
                f"neckShear={gqc.get('neckShearSpanPx', 0):.2f}px "
                f"bob={gqc.get('bobSpanPx', 0)}px "
                f"floatingFoot={gqc.get('floatingFootAlert', False)}"
            )
        for w in rep["warnings"]:
            print(f"  [WARN] {w}")
        for e in rep["errors"]:
            print(f"  [ERR ] {e}")

    sys.exit(0 if rep["ok"] else 1)


if __name__ == "__main__":
    main()
