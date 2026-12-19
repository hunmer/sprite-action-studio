#!/usr/bin/env python3
"""Game-Engine Sprite Sheet Auto-Mirroring Assembler & Gait QC Tool for sprite-action-studio.

Stitches canonical-direction horizontal RGBA strips into a complete game-ready sprite sheet
with automatic horizontal mirroring (saving 37.5% - 50% generation cost):

  - iso8 / quad_iso8 (8 rows):
      Canonical : S, SE, E, NE, N (5 dirs)
      Mirrored  : NW <- flip(NE), W <- flip(E), SW <- flip(SE)
      Row order : 0:S, 1:SE, 2:E, 3:NE, 4:N, 5:NW, 6:W, 7:SW

  - topdown4 (4 rows):
      Canonical : S, E, N (3 dirs)  [also accepts walk-0/walk-90/walk-180 aliases]
      Mirrored  : W <- flip(E)
      Row order : 0:S, 1:E, 2:N, 3:W

  - side2 (2 rows):
      Canonical : R (1 dir) [or L if --mirror-source L]
      Mirrored  : L <- flip(R)
      Row order : 0:R, 1:L

  - action2 (2 rows):
      Canonical : SE -> Mirrored: SW <- flip(SE)

  - action4 (4 rows):
      Canonical : SE, NE -> Mirrored: SW <- flip(SE), NW <- flip(NE)
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Any

import numpy as np
from PIL import Image

THIS_DIR = os.path.dirname(os.path.abspath(__file__))
if THIS_DIR not in sys.path:
    sys.path.insert(0, THIS_DIR)
from stabilize_strip import measure_strip_qc, stabilize_strip_array


PERSPECTIVE_SPECS: dict[str, dict[str, Any]] = {
    "iso8": {
        "recommendedFps": 9.0,
        "rows": [
            ("S", "S", False),
            ("SE", "SE", False),
            ("E", "E", False),
            ("NE", "NE", False),
            ("N", "N", False),
            ("NW", "NE", True),
            ("W", "E", True),
            ("SW", "SE", True),
        ],
    },
    "quad_iso8": {
        "recommendedFps": 8.7,
        "rows": [
            ("S", "S", False),
            ("SE", "SE", False),
            ("E", "E", False),
            ("NE", "NE", False),
            ("N", "N", False),
            ("NW", "NE", True),
            ("W", "E", True),
            ("SW", "SE", True),
        ],
    },
    "topdown4": {
        "recommendedFps": 9.0,
        "rows": [
            ("S", "S", False),
            ("E", "E", False),
            ("N", "N", False),
            ("W", "E", True),
        ],
    },
    "side2": {
        "recommendedFps": 6.0,
        "rows": [
            ("R", "R", False),
            ("L", "R", True),
        ],
    },
    "action2": {
        "recommendedFps": 6.0,
        "rows": [
            ("SE", "SE", False),
            ("SW", "SE", True),
        ],
    },
    "action4": {
        "recommendedFps": 6.0,
        "rows": [
            ("SE", "SE", False),
            ("SW", "SE", True),
            ("NE", "NE", False),
            ("NW", "NE", True),
        ],
    },
}

# Direction code aliases matching sprite-action-studio angle conventions
DIR_ALIASES: dict[str, list[str]] = {
    "S": ["S", "s", "0", "down", "front"],
    "SE": ["SE", "se", "45", "diag_se"],
    "E": ["E", "e", "90", "right", "side"],
    "NE": ["NE", "ne", "135", "diag_ne"],
    "N": ["N", "n", "180", "up", "back"],
    "R": ["R", "r", "90", "right", "side"],
    "L": ["L", "l", "270", "left"],
}


def flip_strip_cells_h(strip_im: Image.Image, cell_w: int) -> Image.Image:
    """Horizontally mirror each cell in place while preserving frame order F1..FN."""
    n_frames = max(1, strip_im.width // cell_w)
    out = Image.new("RGBA", strip_im.size, (0, 0, 0, 0))
    for i in range(n_frames):
        fr = strip_im.crop((i * cell_w, 0, (i + 1) * cell_w, strip_im.height))
        out.paste(fr.transpose(Image.FLIP_LEFT_RIGHT), (i * cell_w, 0))
    return out


def resolve_strip_path(input_dir: str, prefix: str, dir_code: str, pattern: str | None = None) -> str:
    """Locate matching strip PNG using custom pattern or standard/angle naming conventions."""
    if pattern:
        rel = pattern.format(prefix=prefix, dir=dir_code)
        return rel if os.path.isabs(rel) else os.path.join(input_dir, rel)

    aliases = DIR_ALIASES.get(dir_code, [dir_code, dir_code.lower()])
    candidates: list[str] = []
    for a in aliases:
        if prefix:
            candidates.extend([
                f"{prefix}_{a}.png",
                f"{prefix}-{a}.png",
                f"{prefix}_{a}_2x4.png",
            ])
        candidates.append(f"{a}.png")
    if prefix and dir_code in ("SE", "R"):
        candidates.append(f"{prefix}.png")

    for name in candidates:
        p = os.path.join(input_dir, name)
        if os.path.exists(p):
            return p
    return os.path.join(input_dir, candidates[0])


def assemble_sheet(
    perspective: str,
    input_dir: str,
    prefix: str,
    output_path: str,
    cell_w: int | None = None,
    foot_y: int | None = None,
    pattern: str | None = None,
    emit_meta: bool = False,
    stabilize: bool = False,
    lock_head: bool = False,
    head_ratio: float | None = None,
) -> dict[str, Any]:
    spec = PERSPECTIVE_SPECS[perspective]
    needed_sources: list[str] = []
    for _, src_dir, _ in spec["rows"]:
        if src_dir not in needed_sources:
            needed_sources.append(src_dir)

    canonical_rows: dict[str, Image.Image] = {}
    missing: list[str] = []
    inferred_cell_h: int | None = None
    inferred_cell_w: int | None = cell_w
    max_frames = 0

    for src_dir in needed_sources:
        p = resolve_strip_path(input_dir, prefix, src_dir, pattern)
        if not os.path.exists(p):
            missing.append(f"{src_dir} ({p})")
            continue
        im = Image.open(p).convert("RGBA")
        if inferred_cell_h is None:
            inferred_cell_h = im.height
        if inferred_cell_w is None:
            inferred_cell_w = inferred_cell_h
        nf = max(1, im.width // inferred_cell_w)
        max_frames = max(max_frames, nf)
        if stabilize and nf >= 2:
            arr = np.array(im)
            arr, _ = stabilize_strip_array(
                arr,
                cell_w=inferred_cell_w,
                cell_h=inferred_cell_h,
                lock_head=lock_head,
                head_ratio=head_ratio,
            )
            im = Image.fromarray(arr, "RGBA")
        canonical_rows[src_dir] = im

    if missing:
        raise FileNotFoundError(f"Missing canonical strips for {perspective}: {', '.join(missing)}")

    assert inferred_cell_h is not None and inferred_cell_w is not None
    cw, ch = inferred_cell_w, inferred_cell_h
    n_rows = len(spec["rows"])
    sheet = Image.new("RGBA", (cw * max_frames, ch * n_rows), (0, 0, 0, 0))
    row_meta: list[dict[str, Any]] = []

    for r_idx, (out_dir, src_dir, mirrored) in enumerate(spec["rows"]):
        row_im = canonical_rows[src_dir]
        if mirrored:
            row_im = flip_strip_cells_h(row_im, cw)
        sheet.paste(row_im, (0, r_idx * ch))
        qc = measure_strip_qc(np.array(row_im), cw, ch, neck_rel=head_ratio)
        row_meta.append({
            "row": r_idx,
            "dir": out_dir,
            "source": src_dir,
            "mirrored": mirrored,
            "frames": max(1, row_im.width // cw),
            "qc": {
                "headPixelBoilPct": qc.get("headPixelBoilPct", 0.0),
                "torsoCxWobblePx": qc.get("torsoCxWobblePx", 0.0),
                "neckShearSpanPx": qc.get("neckShearSpanPx", 0.0),
                "floatingFootAlert": qc.get("floatingFootAlert", False),
                "clipFrames": qc.get("clipFrames", 0),
            },
        })

    os.makedirs(os.path.dirname(os.path.abspath(output_path)), exist_ok=True)
    sheet.save(output_path)

    effective_foot_y = foot_y if foot_y is not None else (ch - 2 if ch == 64 else int(round(ch * 0.96)))
    meta = {
        "perspective": perspective,
        "sheet": os.path.abspath(output_path),
        "sheetSize": [sheet.width, sheet.height],
        "cellSize": [cw, ch],
        "cols": max_frames,
        "rows": n_rows,
        "footY": effective_foot_y,
        "groundPivotNormalized": [0.5, round(effective_foot_y / float(ch), 5)],
        "recommendedFps": spec["recommendedFps"],
        "canonicalDirs": needed_sources,
        "mirroredCount": sum(1 for _, _, m in spec["rows"] if m),
        "stabilized": stabilize,
        "lockHead": lock_head,
        "rowLayout": row_meta,
    }
    if emit_meta:
        meta_path = os.path.splitext(output_path)[0] + ".meta.json"
        with open(meta_path, "w", encoding="utf-8") as f:
            json.dump(meta, f, ensure_ascii=False, indent=2)
        meta["metaPath"] = os.path.abspath(meta_path)
    return meta


def main() -> None:
    ap = argparse.ArgumentParser(description="Auto-mirroring sprite sheet assembler with Gait QC.")
    ap.add_argument("--perspective", required=True, choices=list(PERSPECTIVE_SPECS.keys()))
    ap.add_argument("--input-dir", required=True, help="Directory containing canonical direction strips")
    ap.add_argument("--prefix", default="", help="Strip filename prefix (e.g. walk, hero_walk)")
    ap.add_argument("--output", required=True, help="Output assembled sprite sheet PNG")
    ap.add_argument("--cell-w", type=int, default=None, help="Cell width in px (defaults to strip height)")
    ap.add_argument("--foot-y", type=int, default=None, help="Ground baseline footY in px (default: 62 for 64px)")
    ap.add_argument("--pattern", default=None, help="Optional filename pattern using {prefix} and {dir}")
    ap.add_argument("--stabilize", action="store_true", help="Run core-band horizontal stabilization per row")
    ap.add_argument("--lock-head", action="store_true", help="Enable rigid head/hat lock when --stabilize is set")
    ap.add_argument("--head-ratio", type=float, default=None, help="Optional head ratio for stabilization/QC")
    ap.add_argument("--emit-meta", action="store_true", help="Write companion .meta.json for game engines")
    args = ap.parse_args()

    meta = assemble_sheet(
        perspective=args.perspective,
        input_dir=args.input_dir,
        prefix=args.prefix,
        output_path=args.output,
        cell_w=args.cell_w,
        foot_y=args.foot_y,
        pattern=args.pattern,
        emit_meta=args.emit_meta,
        stabilize=args.stabilize,
        lock_head=args.lock_head,
        head_ratio=args.head_ratio,
    )
    print(json.dumps(meta, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
