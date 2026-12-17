#!/usr/bin/env python3
"""One-shot custom skeleton onboarding pipeline for `sprite-action-studio`.

Supports two rendering styles (`--render-style pixel|hd`) and three source input modes (`--mode auto`):
  - pixel (default, 64x64):
    - 3view    : 3-view character turnaround / 3D clay mannequin image -> LibTV General Image 3 3-view
                 -> native pitch detection -> 3 programmatic breathing+blink idles + 7 dynamic actions
    - aseprite : Folder containing layered .aseprite files (Idle/Walk/Run with Head/Arm/Body layers)
                 -> lossless semantic recoloring of all directions + LibTV General Image 3 combat actions
    - single   : Single front-view pixel sprite (or tiled sheet) -> lossless Front/Back anchors
                 -> LibTV General Image 3 middle Side 90 view -> 3 idles + 7 dynamic actions
  - hd (non-pixel smooth 2D lineart, default 256x256, footY=246):
    - Any character illustration / turnaround -> LibTV General Image 3 smooth 2D 3-view
      -> anti-aliased white-bg matte un-premultiplication + LANCZOS optical-ruler scaling
      -> 3 Live2D-style smooth squash/blink idles + 7 HD dynamic actions (0 color quantization)

All generated strips pass through Slot-0 optical-ruler calibration, cleanup, and `check_sequence_order.py`
QA gating before optional installation into `resources/<skeleton>/`, `presets/<skeleton>.json`, and `preview.html`.
"""
from __future__ import annotations

import collections
import concurrent.futures
import json
import os
import shutil
import struct
import subprocess
import sys
import urllib.request
import zlib
from typing import Any

import numpy as np
from PIL import Image, ImageDraw

SKILL_DIR = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))

# Semantic color constants
C_OUT_FRONT = np.array([0, 0, 0, 255], dtype=np.uint8)
C_SEAM_FRONT = np.array([65, 65, 65, 255], dtype=np.uint8)
C_OUT_BACK = np.array([230, 0, 0, 255], dtype=np.uint8)
C_SEAM_BACK = np.array([150, 35, 35, 255], dtype=np.uint8)
C_HEAD = np.array([102, 184, 255, 255], dtype=np.uint8)
C_FACE = np.array([255, 230, 128, 255], dtype=np.uint8)
C_TORSO = np.array([112, 216, 136, 255], dtype=np.uint8)
C_HAND = np.array([255, 119, 204, 255], dtype=np.uint8)
C_LEGS = np.array([194, 136, 255, 255], dtype=np.uint8)
C_FEET = np.array([61, 98, 214, 255], dtype=np.uint8)

PALETTE_FRONT = np.array([
    [0, 0, 0],
    [65, 65, 65],
    [102, 184, 255],
    [255, 230, 128],
    [255, 119, 204],
    [112, 216, 136],
    [194, 136, 255],
    [61, 98, 214],
], dtype=np.float32)

PALETTE_BACK = np.array([
    [230, 0, 0],
    [150, 35, 35],
    [102, 184, 255],
    [255, 119, 204],
    [112, 216, 136],
    [194, 136, 255],
    [61, 98, 214],
], dtype=np.float32)


# ---------------------------------------------------------------------------
# LibTV & Generic Helpers
# ---------------------------------------------------------------------------

def _parse_last_json(text: str) -> dict[str, Any]:
    dec = json.JSONDecoder()
    idx, objs, n = 0, [], len(text)
    while idx < n:
        pos = text.find("{", idx)
        if pos == -1:
            break
        try:
            obj, end = dec.raw_decode(text, pos)
            objs.append(obj)
            idx = end
        except json.JSONDecodeError:
            idx = pos + 1
    if not objs:
        raise RuntimeError(f"Failed to parse JSON:\n{text[:800]}")
    return objs[-1]


def _run_cli(cmd: list[str]) -> str:
    print("[cmd]", " ".join(cmd[:8]), ("..." if len(cmd) > 8 else ""), flush=True)
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        raise RuntimeError(
            f"Command failed ({proc.returncode}): {' '.join(cmd)}\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
        )
    return proc.stdout


def _ensure_group(name: str, project_uuid: str = "") -> str:
    pflag = ["-p", project_uuid] if project_uuid else []
    out = _parse_last_json(_run_cli(["libtv", "group", "list"] + pflag))
    for g in out.get("groups", []):
        if g.get("name") == name:
            return g.get("groupNodeKey") or g.get("nodeKey") or g.get("id") or name
    created = _parse_last_json(_run_cli(["libtv", "group", "create", name] + pflag))
    return created.get("groupNodeKey") or created.get("groupId") or created.get("nodeKey") or name


def _extract_output_url(node_info: dict[str, Any]) -> str:
    data = node_info.get("data") or {}
    u = data.get("url")
    if isinstance(u, list) and u and isinstance(u[0], str) and u[0].startswith("http"):
        return u[0]
    if isinstance(u, str) and u.startswith("http"):
        return u
    raise RuntimeError(f"No data.url found on node response: {json.dumps(data, ensure_ascii=False)[:600]}")


def _default_style_ref_path() -> str:
    """Return an existing crisp semantic 3-view white-bg reference plate for General Image 3 style transfer."""
    candidates = [
        os.path.join(SKILL_DIR, "resources", "64px_chibi_f", "3view", "chibi_f_3view_safe_8x_white.png"),
        os.path.join(SKILL_DIR, "resources", "64px_chibi_2h", "3view", "chibi_2h_3view_safe_8x_white.png"),
    ]
    for p in candidates:
        if os.path.exists(p):
            return p
    # Fallback: compose a 3-view plate from 64px_3h strips on the fly
    fallback_dir = os.path.join(SKILL_DIR, "resources", "64px_3h", "strips")
    plate = Image.new("RGBA", (240, 80), (255, 255, 255, 255))
    for i, rel in enumerate(("idle/idle-0.png", "walk/walk-90.png", "idle/idle-180.png")):
        sp = os.path.join(fallback_dir, rel.replace("/", os.sep))
        if os.path.exists(sp):
            c64 = Image.open(sp).convert("RGBA").crop((0, 0, 64, 64))
            plate.alpha_composite(c64, (i * 80 + 8, 4))
    tmp = os.path.join(SKILL_DIR, "resources", "64px_3h", "_tmp_style_3view_8x.png")
    plate.resize((1920, 640), Image.NEAREST).convert("RGB").save(tmp)
    return tmp


# ---------------------------------------------------------------------------
# Mode Auto-Detection
# ---------------------------------------------------------------------------

def detect_source_mode(src_path: str) -> str:
    """Auto-detect input type: 'aseprite' | 'single' | '3view'."""
    if os.path.isdir(src_path):
        for root, _, files in os.walk(src_path):
            if any(fn.lower().endswith(".aseprite") for fn in files):
                return "aseprite"
        raise ValueError(f"Directory '{src_path}' contains no .aseprite files. Pass an image path or --mode explicitly.")
    if src_path.lower().endswith(".aseprite"):
        return "aseprite"

    im = Image.open(src_path).convert("RGBA")
    w, h = im.size
    arr = np.array(im)
    has_alpha = bool((arr[:, :, 3] < 128).any())
    # Small pixel-art sprite or uniform tiled pixel template (e.g. 160x160 5x5 of 32x32)
    if max(w, h) <= 256 and has_alpha:
        if w == h and (w % 32 == 0) and w >= 64:
            # Check if tiled identical 32x32 or 64x64 cells
            for cs in (32, 64):
                if w >= cs * 2 and np.array_equal(arr[:cs, :cs], arr[:cs, cs : cs * 2]):
                    return "single"
        if w <= 96 and h <= 96:
            return "single"
    # Otherwise assume 3-view turnaround / 3D clay / illustration
    return "3view"


# ---------------------------------------------------------------------------
# Pixel Sampling, Quantization & Cleanup Utilities
# ---------------------------------------------------------------------------

def white_fg(rgb: np.ndarray, thresh: int = 234) -> np.ndarray:
    return ~((rgb[:, :, 0] >= thresh) & (rgb[:, :, 1] >= thresh) & (rgb[:, :, 2] >= thresh))


def is_boundary_4(mask: np.ndarray) -> np.ndarray:
    pad = np.pad(mask, 1, mode="constant", constant_values=False)
    interior = pad[1:-1, 1:-1] & pad[:-2, 1:-1] & pad[2:, 1:-1] & pad[1:-1, :-2] & pad[1:-1, 2:]
    return mask & (~interior)


def quantize_1x(cell: np.ndarray, is_back: bool) -> np.ndarray:
    pal = PALETTE_BACK if is_back else PALETTE_FRONT
    out = cell.copy()
    m = out[:, :, 3] > 0
    if not m.any():
        return out
    pts = out[m, :3].astype(np.float32)
    d2 = ((pts[:, None, :] - pal[None, :, :]) ** 2).sum(axis=2)
    out[m, :3] = pal[np.argmin(d2, axis=1)].astype(np.uint8)
    out[m, 3] = 255
    return out


def clean_1x(cell: np.ndarray, min_blob: int = 5) -> np.ndarray:
    out = cell.copy()
    m = out[:, :, 3] > 0
    H, W = m.shape
    vis = np.zeros((H, W), dtype=bool)
    keep = np.zeros((H, W), dtype=bool)
    for y in range(H):
        for x in range(W):
            if m[y, x] and not vis[y, x]:
                comp = []
                q = collections.deque([(y, x)])
                vis[y, x] = True
                while q:
                    cy, cx = q.popleft()
                    comp.append((cy, cx))
                    for dy, dx in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                        ny, nx = cy + dy, cx + dx
                        if 0 <= ny < H and 0 <= nx < W and m[ny, nx] and not vis[ny, nx]:
                            vis[ny, nx] = True
                            q.append((ny, nx))
                if len(comp) >= min_blob:
                    for cy, cx in comp:
                        keep[cy, cx] = True
    out[~keep] = 0
    return out


def clean_semantic_artifacts(cell: np.ndarray, is_back: bool) -> np.ndarray:
    out = cell.copy()
    H, W, _ = out.shape
    a = out[:, :, 3] > 0
    rgb = out[:, :, :3]
    if is_back:
        is_pink = a & (rgb[:, :, 0] == 255) & (rgb[:, :, 1] == 119) & (rgb[:, :, 2] == 204)
        is_blue = a & (rgb[:, :, 0] == 102) & (rgb[:, :, 1] == 184) & (rgb[:, :, 2] == 255)
        for y in range(H):
            for x in range(W):
                if is_pink[y, x] and is_blue[max(0, y - 1) : y + 2, max(0, x - 1) : x + 2].any():
                    out[y, x, :3] = [230, 0, 0]
    else:
        is_green = a & (rgb[:, :, 0] == 112) & (rgb[:, :, 1] == 216) & (rgb[:, :, 2] == 136)
        is_yellow = a & (rgb[:, :, 0] == 255) & (rgb[:, :, 1] == 230) & (rgb[:, :, 2] == 128)
        for y in range(1, H - 1):
            for x in range(1, W - 1):
                if is_green[y, x] and is_yellow[y - 1 : y + 2, x - 1 : x + 2].sum() >= 3:
                    out[y, x, :3] = [255, 230, 128]
    return out


def detect_native_grid_height(rgb_crop: np.ndarray, min_h: int = 24, max_h: int = 56) -> int:
    """Detect the true native square-pixel row count of a high-res sprite crop.
    Uses both horizontal and vertical edge periodicity so sub-harmonics (e.g. 27 instead of 54)
    are rejected in favor of the finest square-pixel fundamental grid."""
    sub = rgb_crop.astype(np.float32)
    H, W, _ = sub.shape
    dy = np.abs(np.diff(sub, axis=0)).mean(axis=(1, 2))
    dx = np.abs(np.diff(sub, axis=1)).mean(axis=(0, 2))

    # Score candidate pitches using combined X + Y edge alignment at the same square pitch
    scored: list[tuple[float, int]] = []
    for nh in range(min_h, max_h + 1):
        pitch = H / float(nh)
        nw = max(4, int(round(W / pitch)))
        pitch_x = W / float(nw)
        # Reject candidates whose implied X/Y pixel aspect deviates > 6% from square
        if abs(pitch_x - pitch) / max(1.0, pitch) > 0.06:
            continue
        py = np.round(np.arange(1, nh) * pitch).astype(int) - 1
        py = py[(py >= 0) & (py < len(dy))]
        px = np.round(np.arange(1, nw) * pitch_x).astype(int) - 1
        px = px[(px >= 0) & (px < len(dx))]
        if len(py) == 0 or len(px) == 0:
            continue
        score = float(dy[py].mean() + dx[px].mean())
        scored.append((score, nh))
    if not scored:
        return 44
    peak = max(s for s, _ in scored)
    # Pick the finest (largest nh) strong square-pixel fundamental >= 75% of peak (rejects 1/2 sub-harmonics)
    strong = [nh for s, nh in scored if s >= peak * 0.75]
    return max(strong) if strong else max(scored)[1]


def save_qa_strip(strip_rgba: Image.Image, out_qa: str, scale: int = 4) -> None:
    w, h = strip_rgba.size
    pw, ph = w * scale, h * scale
    qa = Image.new("RGB", (pw, ph * 2 + 6), (110, 115, 130))
    for idx, bgc in enumerate([(244, 246, 250), (24, 28, 43)]):
        bg = Image.new("RGBA", (w, h), (*bgc, 255))
        bg.alpha_composite(strip_rgba)
        up = bg.convert("RGB").resize((pw, ph), Image.NEAREST)
        dr = ImageDraw.Draw(up)
        by = 62 * scale + scale // 2
        dr.line([(0, by), (pw - 1, by)], fill=(90, 160, 255), width=1)
        for c in range(1, max(1, w // 64)):
            dr.line([(c * 64 * scale, 0), (c * 64 * scale, ph - 1)], fill=(120, 130, 150), width=1)
        qa.paste(up, (0, idx * (ph + 6)))
    qa.save(out_qa)


# ---------------------------------------------------------------------------
# Mode B: Layered .aseprite Lossless Semantic Converter
# ---------------------------------------------------------------------------

def _read_aseprite(path: str) -> tuple[list[dict[str, Any]], list[dict[int, np.ndarray]], int, int]:
    with open(path, "rb") as f:
        data = f.read()
    _fsize, _magic, n_frames, W, H, _bpp = struct.unpack_from("<IHHHHH", data, 0)
    layers: list[dict[str, Any]] = []
    frames_data: list[dict[int, np.ndarray]] = [{} for _ in range(n_frames)]
    pos = 128
    for fi in range(n_frames):
        fr_bytes, _fr_magic, old_chunks, _dur, _, new_chunks = struct.unpack_from("<IHHH2sI", data, pos)
        n_chunks = new_chunks if new_chunks else old_chunks
        cpos = pos + 16
        for _ in range(n_chunks):
            csize, ctype = struct.unpack_from("<IH", data, cpos)
            if ctype == 0x2004:
                _flags, ltype, child_lvl, _, _, _blend, _opacity = struct.unpack_from("<HHHHHHB", data, cpos + 6)
                nlen = struct.unpack_from("<H", data, cpos + 6 + 16)[0]
                name = data[cpos + 6 + 18 : cpos + 6 + 18 + nlen].decode("utf-8", errors="replace").strip()
                layers.append({"idx": len(layers), "lvl": child_lvl, "type": ltype, "name": name})
            elif ctype == 0x2005:
                lidx, cx, cy, _copac, cel_type = struct.unpack_from("<HhhBH", data, cpos + 6)
                if cel_type == 2:
                    cw, ch = struct.unpack_from("<HH", data, cpos + 6 + 16)
                    raw = zlib.decompress(data[cpos + 6 + 20 : cpos + csize])
                    arr = np.frombuffer(raw, dtype=np.uint8).reshape((ch, cw, 4))
                    canvas = np.zeros((H, W, 4), dtype=np.uint8)
                    x0, y0 = max(0, cx), max(0, cy)
                    x1, y1 = min(W, cx + cw), min(H, cy + ch)
                    if x1 > x0 and y1 > y0:
                        canvas[y0:y1, x0:x1] = arr[y0 - cy : y1 - cy, x0 - cx : x1 - cx]
                    frames_data[fi][lidx] = canvas
                elif cel_type == 1:
                    link_fr = struct.unpack_from("<H", data, cpos + 6 + 16)[0]
                    if lidx in frames_data[link_fr]:
                        frames_data[fi][lidx] = frames_data[link_fr][lidx].copy()
            cpos += csize
        pos += fr_bytes
    return layers, frames_data, W, H


def _is_dark_outline(rgb: np.ndarray) -> np.ndarray:
    return (0.299 * rgb[..., 0] + 0.587 * rgb[..., 1] + 0.114 * rgb[..., 2]) < 85.0


def _recolor_ase_head(arr: np.ndarray, angle: int, is_back: bool) -> np.ndarray:
    out = np.zeros_like(arr)
    m = arr[:, :, 3] > 0
    if not m.any():
        return out
    rgb = arr[:, :, :3].astype(np.float32)
    dark = m & _is_dark_outline(rgb)
    ob = is_boundary_4(m)
    if is_back:
        out[m] = C_HEAD
        out[dark & (~ob)] = C_SEAM_BACK
        out[ob] = C_OUT_BACK
        return out
    ys, xs = np.where(m)
    y0, y1, x0, x1 = int(ys.min()), int(ys.max()), int(xs.min()), int(xs.max())
    h, w = y1 - y0 + 1, x1 - x0 + 1
    face_mask = np.zeros_like(m)
    fy0, fy1 = y0 + int(round(h * 0.42)), y1 - 1
    if angle == 0:
        face_mask[fy0 : fy1 + 1, x0 + 3 : x1 - 2] = True
    elif angle == 45:
        face_mask[fy0 : fy1 + 1, x0 + int(round(w * 0.28)) : x1] = True
    else:
        face_mask[fy0 : fy1 + 1, x0 + int(round(w * 0.48)) : x1] = True
    interior_dark = dark & (~ob)
    out[m] = C_HEAD
    out[m & face_mask] = C_FACE
    out[interior_dark & face_mask] = C_OUT_FRONT
    out[interior_dark & (~face_mask)] = C_SEAM_FRONT
    out[ob] = C_OUT_FRONT
    return out


def _recolor_ase_arm(arr: np.ndarray, is_back: bool) -> np.ndarray:
    out = np.zeros_like(arr)
    m = arr[:, :, 3] > 0
    if not m.any():
        return out
    rgb = arr[:, :, :3].astype(np.float32)
    dark = m & _is_dark_outline(rgb)
    ob = is_boundary_4(m)
    out_c = C_OUT_BACK if is_back else C_OUT_FRONT
    H, W = m.shape
    vis = np.zeros((H, W), dtype=bool)
    for y in range(H):
        for x in range(W):
            if m[y, x] and not vis[y, x]:
                comp, q = [], collections.deque([(y, x)])
                vis[y, x] = True
                while q:
                    cy, cx = q.popleft()
                    comp.append((cy, cx))
                    for dy, dx in ((-1, 0), (1, 0), (0, -1), (0, 1)):
                        ny, nx = cy + dy, cx + dx
                        if 0 <= ny < H and 0 <= nx < W and m[ny, nx] and not vis[ny, nx]:
                            vis[ny, nx] = True
                            q.append((ny, nx))
                cys = [p[0] for p in comp]
                cy0, cy1 = min(cys), max(cys)
                hand_y = cy1 - max(2, int(round((cy1 - cy0 + 1) * 0.35)))
                for py, px in comp:
                    if ob[py, px] or dark[py, px]:
                        out[py, px] = out_c
                    elif py >= hand_y:
                        out[py, px] = C_HAND
                    else:
                        out[py, px] = C_TORSO
    return out


def _recolor_ase_body(arr: np.ndarray, is_back: bool) -> np.ndarray:
    out = np.zeros_like(arr)
    m = arr[:, :, 3] > 0
    if not m.any():
        return out
    rgb = arr[:, :, :3].astype(np.float32)
    dark = m & _is_dark_outline(rgb)
    ob = is_boundary_4(m)
    out_c = C_OUT_BACK if is_back else C_OUT_FRONT
    seam_c = C_SEAM_BACK if is_back else C_SEAM_FRONT
    ys, xs = np.where(m)
    by0, by1 = int(ys.min()), int(ys.max())
    bh = by1 - by0 + 1
    waist_y = by0 + int(round(bh * 0.44))
    col_bottom = np.full(arr.shape[1], -1, dtype=np.int32)
    for x in range(arr.shape[1]):
        cys = np.where(m[:, x])[0]
        if len(cys):
            col_bottom[x] = int(cys.max())
    for y, x in zip(ys.tolist(), xs.tolist()):
        if ob[y, x]:
            out[y, x] = out_c
        elif dark[y, x]:
            out[y, x] = seam_c
        elif y < waist_y:
            out[y, x] = C_TORSO
        elif y >= col_bottom[x] - 2 and y >= by0 + int(round(bh * 0.68)):
            out[y, x] = C_FEET
        else:
            out[y, x] = C_LEGS
    return out


def convert_aseprite_folder(src_dir: str, out_dir: str) -> tuple[dict[str, dict[str, Any]], Image.Image]:
    """Convert layered .aseprite files in src_dir into semantic strips and return (actions_meta, v3_1x)."""
    ase_paths: list[tuple[str, str]] = []
    if os.path.isfile(src_dir):
        stem = os.path.splitext(os.path.basename(src_dir))[0].lower()
        cat = "walk" if "walk" in stem else ("run" if "run" in stem else "idle")
        ase_paths.append((cat, src_dir))
    else:
        for root, _, files in os.walk(src_dir):
            for fn in sorted(files):
                if not fn.lower().endswith(".aseprite"):
                    continue
                low = (os.path.basename(root) + "_" + fn).lower()
                cat = "idle" if "idle" in low else ("walk" if "walk" in low else ("run" if "run" in low else os.path.splitext(fn)[0].lower()))
                ase_paths.append((cat, os.path.join(root, fn)))
    if not ase_paths:
        raise FileNotFoundError(f"No .aseprite files found under {src_dir}")

    cat_order = {"idle": 0, "walk": 1, "run": 2}
    ase_paths.sort(key=lambda kv: (cat_order.get(kv[0], 9), kv[1]))

    dir_specs = [
        ("Down",      0,   False, False, {"idle": ("stand_front", "正面待机"), "walk": ("walk_down", "步行·正面"), "run": ("run_down", "奔跑·正面")}),
        ("Side_Down", 45,  False, False, {"idle": ("diag_se_idle", "斜右下待机"), "walk": ("diag_se_walk", "步行·斜右下"), "run": ("diag_se_run", "奔跑·斜右下")}),
        ("Side",      90,  False, True,  {"idle": ("idle_left", "侧面待机"), "walk": ("walk_left", "步行·侧面"), "run": ("run_left", "奔跑·侧面")}),
        ("Side_Up",   135, True,  False, {"idle": ("diag_ne_idle", "斜右上待机(背面)"), "walk": ("diag_ne_walk", "步行·斜右上(背面)"), "run": ("diag_ne_run", "奔跑·斜右上(背面)")}),
        ("Up",        180, True,  False, {"idle": ("stand_back", "背面待机"), "walk": ("walk_up", "步行·背面"), "run": ("run_up", "奔跑·背面")}),
    ]
    fps_map = {"idle": 6, "walk": 8, "run": 10}

    strips_dir = os.path.join(out_dir, "strips")
    os.makedirs(strips_dir, exist_ok=True)
    actions_meta: dict[str, dict[str, Any]] = {}
    anchors: dict[int, Image.Image] = {}

    for cat, apath in ase_paths:
        layers, fdata, W, H = _read_aseprite(apath)
        grps: dict[str, list[dict[str, Any]]] = {}
        cur = None
        for lyr in layers:
            if lyr["lvl"] == 0 and lyr["type"] == 1:
                cur = lyr["name"].strip()
                grps[cur] = []
            elif cur is not None:
                grps[cur].append(lyr)
        if not grps:
            grps["Down"] = [l for l in layers if l["type"] == 0]

        n_frames = len(fdata)
        for gname, angle, is_back, flip_x, name_tbl in dir_specs:
            glyrs = next((v for k, v in grps.items() if k.strip().lower() == gname.lower()), None)
            if glyrs is None:
                continue
            # Detect vertical shift so frame 0 footY lands cleanly on 62
            shift_y = 0
            strip = Image.new("RGBA", (n_frames * 64, 64), (0, 0, 0, 0))
            for fi in range(n_frames):
                canvas = Image.new("RGBA", (W, H), (0, 0, 0, 0))
                for lyr in glyrs:
                    cel = fdata[fi].get(lyr["idx"])
                    if cel is None or not (cel[:, :, 3] > 0).any():
                        continue
                    nm = lyr["name"].lower()
                    if "head" in nm:
                        rc = _recolor_ase_head(cel, angle=angle, is_back=is_back)
                    elif "arm" in nm or "hand" in nm:
                        rc = _recolor_ase_arm(cel, is_back=is_back)
                    else:
                        rc = _recolor_ase_body(cel, is_back=is_back)
                    canvas.alpha_composite(Image.fromarray(rc, "RGBA"))
                arr = np.array(canvas)
                m = arr[:, :, 3] > 0
                if m.any():
                    arr[is_boundary_4(m)] = C_OUT_BACK if is_back else C_OUT_FRONT
                # Fit into 64x64 aligned to footY=62 (compute shift once on frame 0)
                if fi == 0 and m.any():
                    ys = np.where(m)[0]
                    shift_y = 62 - int(ys.max())
                cell64 = np.zeros((64, 64, 4), dtype=np.uint8)
                x_pad = (64 - W) // 2
                for yy in range(H):
                    ny = yy + shift_y
                    if 0 <= ny < 64:
                        for xx in range(W):
                            nx = xx + x_pad
                            if 0 <= nx < 64:
                                cell64[ny, nx] = arr[yy, xx]
                fim = Image.fromarray(cell64, "RGBA")
                if flip_x:
                    fim = fim.transpose(Image.FLIP_LEFT_RIGHT)
                strip.paste(fim, (fi * 64, 0))
                if angle not in anchors or cat == "idle":
                    if fi == 0:
                        anchors[angle] = fim

            akey, alabel = name_tbl.get(cat, (f"{cat}_{angle}", f"{cat}-{angle}"))
            rel = f"{cat}/{cat}-{angle}.png"
            dst = os.path.join(strips_dir, rel.replace("/", os.sep))
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            strip.save(dst)
            entry: dict[str, Any] = {
                "label": alabel,
                "frame_count": n_frames,
                "fps": fps_map.get(cat, 8),
                "strip": rel,
            }
            if is_back:
                entry["back"] = True
            actions_meta[akey] = entry
            print(f"[aseprite] {akey:14s} ({n_frames}f) -> {dst}", flush=True)

    # Assemble 3-view (Front 0, Side 90, Back 180)
    v3_1x = Image.new("RGBA", (192, 64), (0, 0, 0, 0))
    for i, ang in enumerate((0, 90, 180)):
        if ang in anchors:
            v3_1x.paste(anchors[ang], (i * 64, 0))
    return actions_meta, v3_1x


# ---------------------------------------------------------------------------
# Mode A (3view) & Mode C (single): Build Canonical 3-View Anchor
# ---------------------------------------------------------------------------

def _build_single_front_back(src_path: str) -> tuple[np.ndarray, np.ndarray, int]:
    """Extract single front sprite (from single image or tiled sheet) and convert to Front 0 & Back 180 64x64 cells."""
    im = Image.open(src_path).convert("RGBA")
    arr = np.array(im)
    w, h = im.size
    # If tiled identical cells (e.g. 160x160 of 32x32), crop cell 0
    for cs in (32, 48, 64):
        if w >= cs * 2 and h >= cs * 2 and w % cs == 0 and h % cs == 0:
            if np.array_equal(arr[:cs, :cs], arr[:cs, cs : cs * 2]):
                arr = arr[:cs, :cs]
                break

    m = arr[:, :, 3] > 0
    if not m.any():
        raise ValueError(f"No opaque foreground found in {src_path}")
    ys, xs = np.where(m)
    crop = arr[ys.min() : ys.max() + 1, xs.min() : xs.max() + 1]
    ch, cw, _ = crop.shape
    luma = 0.299 * crop[:, :, 0] + 0.587 * crop[:, :, 1] + 0.114 * crop[:, :, 2]
    cm = crop[:, :, 3] > 0
    dark = cm & (luma < 85.0)
    ob = is_boundary_4(cm)

    # Estimate head split (~55-60% height for mini chibi, ~38-45% for taller sprites)
    head_y_end = int(round(ch * (0.56 if ch <= 30 else 0.42)))
    face_y_start = int(round(head_y_end * 0.50))
    waist_y = head_y_end + max(2, int(round((ch - head_y_end) * 0.50)))
    foot_y_start = ch - max(2, int(round(ch * 0.08)))

    front = np.zeros_like(crop)
    back = np.zeros_like(crop)
    for y in range(ch):
        for x in range(cw):
            if not cm[y, x]:
                continue
            is_eye = bool(dark[y, x] and (not ob[y, x]) and (face_y_start <= y < head_y_end - 1))
            # Front
            if dark[y, x] or ob[y, x]:
                front[y, x] = C_OUT_FRONT
            elif y < face_y_start:
                front[y, x] = C_HEAD
            elif y < head_y_end:
                front[y, x] = C_FACE
            elif y < waist_y:
                # Distal arm ends on left/right edges -> Pink hands
                if (x <= 2 or x >= cw - 3) and y >= waist_y - 2:
                    front[y, x] = C_HAND
                else:
                    front[y, x] = C_TORSO
            elif y < foot_y_start:
                front[y, x] = C_LEGS
            else:
                front[y, x] = C_FEET

            # Back (red outline, NO face/eyes)
            if ob[y, x]:
                back[y, x] = C_OUT_BACK
            elif dark[y, x] and not is_eye:
                back[y, x] = C_SEAM_BACK
            elif y < head_y_end:
                back[y, x] = C_HEAD
            elif y < waist_y:
                if (x <= 2 or x >= cw - 3) and y >= waist_y - 2:
                    back[y, x] = C_HAND
                else:
                    back[y, x] = C_TORSO
            elif y < foot_y_start:
                back[y, x] = C_LEGS
            else:
                back[y, x] = C_FEET

    f64 = np.zeros((64, 64, 4), dtype=np.uint8)
    b64 = np.zeros((64, 64, 4), dtype=np.uint8)
    dx0 = (64 - cw) // 2
    dy0 = 62 - ch + 1
    f64[dy0 : dy0 + ch, dx0 : dx0 + cw] = front
    b64[dy0 : dy0 + ch, dx0 : dx0 + cw] = back
    return f64, b64, ch


def build_3view_anchor(
    skeleton_id: str,
    src_path: str,
    mode: str,
    out_dir: str,
    target_height: int = 0,
    group_name: str = "",
    project_uuid: str = "",
    dry_run: bool = False,
    repostprocess: bool = False,
) -> tuple[Image.Image, int]:
    """Build or recover canonical 192x64 3-view RGBA anchor and return (v3_1x, standing_h)."""
    v3_dir = os.path.join(out_dir, "3view")
    os.makedirs(v3_dir, exist_ok=True)
    raw_path = os.path.join(v3_dir, f"{skeleton_id}_3view_raw.png")
    pflag = ["-p", project_uuid] if project_uuid else []

    if mode == "single":
        front_64, back_64, stand_h = _build_single_front_back(src_path)
        plate_1x = Image.new("RGBA", (192, 108), (255, 255, 255, 255))
        plate_1x.alpha_composite(Image.fromarray(front_64, "RGBA"), (0, 22))
        plate_1x.alpha_composite(Image.fromarray(back_64, "RGBA"), (128, 22))
        plate_path = os.path.join(v3_dir, f"{skeleton_id}_3view_plate.png")
        plate_1x.resize((1920, 1080), Image.NEAREST).convert("RGB").save(plate_path)

        prompt = (
            f"严格按照 {{{{REF}}}} 的水平三等分隐形网格、{stand_h}px 像素小人尺寸、像素颗粒大小与脚底水平基准线：\n"
            "- 严格保持最左侧的【正面 0° 黑边素体】和最右侧的【背面 180° 亮红边素体】100% 原样不动！\n"
            f"- 仅在正中央空白处绘制同款、同像素颗粒、同 {stand_h}px 身高、同头身比的【朝左侧面 90° 素体小人】：\n"
            "  天蓝后脑勺 #66B8FF、左侧亮黄脸 #FFE680 + 纯黑像素单眼、薄荷绿上身与短臂 #70D888、粉红小手 #FF77CC、"
            "薰衣草紫双腿 #C288FF、钴蓝底脚 #3D62D6；1px 纯黑 #000000 闭合外描边（严禁红边）。\n"
            "- 严格 Perfect-Pixel 硬边缘低分辨率像素画，纯平填色无渐变、100% 纯白背景 #FFFFFF、无网格线无文字无阴影。"
        )
        if dry_run:
            print(f"[dry-run] mode=single 3view plate -> {plate_path} (standing_h={stand_h}px)")
            v3_preview = Image.new("RGBA", (192, 64), (0, 0, 0, 0))
            v3_preview.paste(Image.fromarray(front_64, "RGBA"), (0, 0))
            v3_preview.paste(Image.fromarray(front_64, "RGBA"), (64, 0))
            v3_preview.paste(Image.fromarray(back_64, "RGBA"), (128, 0))
            return v3_preview, stand_h

        if not repostprocess:
            gid = _ensure_group(group_name or f"素体骨架-{skeleton_id}", project_uuid=project_uuid)
            up = _parse_last_json(_run_cli(["libtv", "upload", f"plate_{skeleton_id}_3view", "-f", plate_path, *pflag, "-g", gid, "-t", "image", "--x", "40", "--y", "40"]))
            nid_ref = up["nodeKey"]
            created = _parse_last_json(_run_cli([
                "libtv", "node", "--x", "520", "--y", "40", "create", f"{skeleton_id}_3view_v1", *pflag, "-g", gid, "-t", "image",
                "--left", nid_ref, "--prompt", prompt.replace("{{REF}}", f"{{{{Node {nid_ref}}}}}"),
                "-s", "model=General Image 3", "-s", "modeType=image2image", "-s", "ratio=16:9",
                "-s", "resolution=2K", "-s", "thinking=HIGH", "-s", "outputType=png", "--run",
            ]))
            nid = created.get("newNodeKey") or created.get("nodeKey")
            info = _parse_last_json(_run_cli(["libtv", "node", nid, *pflag, "-g", gid]))
            urllib.request.urlretrieve(_extract_output_url(info), raw_path)

        # Sample middle panel at exact stand_h
        rgb = np.array(Image.open(raw_path).convert("RGB"))
        H, W, _ = rgb.shape
        fg = white_fg(rgb, thresh=234)
        c1_fg = fg[:, W // 3 : 2 * W // 3]
        ry = np.where(c1_fg.sum(axis=1) >= 4)[0]
        rx = np.where(c1_fg.sum(axis=0) >= 4)[0]
        y0, y1 = int(ry.min()), int(ry.max())
        x0, x1 = W // 3 + int(rx.min()), W // 3 + int(rx.max())
        side_64 = _sample_crop_to_64(rgb, fg, x0, y0, x1, y1, target_h=stand_h, is_back=False)
        v3_1x = Image.new("RGBA", (192, 64), (0, 0, 0, 0))
        for i, c in enumerate((front_64, side_64, back_64)):
            v3_1x.paste(Image.fromarray(c, "RGBA"), (i * 64, 0))
        return v3_1x, stand_h

    # Mode A: '3view' (3D clay / 2D turnaround illustration)
    style_ref = _default_style_ref_path()
    prompt = (
        "请将 {{SHAPE}} 中的角色素体三视图（正面、朝左侧面、背面）"
        "严格转换为与 {{STYLE}} 同一套画风与语义色板规范的【64×64 硬边像素艺术区块化语义色块素体三视图】。\n"
        "- 忠实还原 {{SHAPE}} 的头身比、头部相对大小、颈长、腰臀比与修长腿部比例（严禁擅自压缩成 Q 版大头短腿！）；彻底丢弃 {{SHAPE}} 原图的拓扑网格线与原始分组配色；\n"
        "- 站姿统一为自然垂手站立（双臂自然下垂微离体侧，不张开大字 A-pose，便于作为游戏待机/走路标准锚点），三视角身高严格 100% 等高，脚底精准踩在同一水平基准线。\n"
        "- 纯白色背景（#FFFFFF），从左到右等距并排 3 个独立视图（互不重叠）：\n"
        "  1. 左图（正面 0°）：天蓝头 #66B8FF、亮黄脸 #FFE680 + 纯黑像素双眼、1px 纯黑 #000000 闭合外描边。\n"
        "  2. 中图（朝左侧面 90°）：完整朝左正侧面、亮黄脸带纯黑像素单眼、1px 纯黑 #000000 闭合外描边。\n"
        "  3. 右图（背面 180° 红边）：纯背面朝上，整颗后脑勺全为天蓝 #66B8FF（严禁画黄脸与眼睛），1px 亮红 #E60000 外描边 + 暗红 #962323 内线。\n"
        "- 6 色纯平语义色块（无渐变/网格/衣物/头发/武器/阴影，中性 SFW 不漏点，双臂统一薄荷绿、双腿统一薰衣草紫，严禁左右肢体不同色）：天蓝头 #66B8FF、亮黄脸 #FFE680、薄荷绿上身双臂 #70D888、粉红双手 #FF77CC、薰衣草紫骨盆双腿 #C288FF、钴蓝双脚 #3D62D6。\n"
        "- 严格 Perfect-Pixel 硬边缘低分辨率像素画，100% 纯白背景 #FFFFFF，无网格线无文字。"
    )
    if dry_run:
        print(f"[dry-run] mode=3view src={src_path}, style_ref={style_ref}")
        return Image.new("RGBA", (192, 64), (0, 0, 0, 0)), (target_height or 44)

    if not repostprocess:
        gid = _ensure_group(group_name or f"素体骨架-{skeleton_id}", project_uuid=project_uuid)
        up_s = _parse_last_json(_run_cli(["libtv", "upload", f"ref_{skeleton_id}_shape", "-f", os.path.abspath(src_path), *pflag, "-g", gid, "-t", "image", "--x", "40", "--y", "40"]))
        up_t = _parse_last_json(_run_cli(["libtv", "upload", f"ref_{skeleton_id}_style", "-f", os.path.abspath(style_ref), *pflag, "-g", gid, "-t", "image", "--x", "40", "--y", "320"]))
        snid, tnid = up_s["nodeKey"], up_t["nodeKey"]
        final_p = prompt.replace("{{SHAPE}}", f"{{{{Node {snid}}}}}").replace("{{STYLE}}", f"{{{{Node {tnid}}}}}")
        created = _parse_last_json(_run_cli([
            "libtv", "node", "--x", "520", "--y", "120", "create", f"{skeleton_id}_3view_v1", *pflag, "-g", gid, "-t", "image",
            "--left", snid, "--left", tnid, "--prompt", final_p,
            "-s", "model=General Image 3", "-s", "modeType=image2image", "-s", "ratio=16:9",
            "-s", "resolution=2K", "-s", "thinking=HIGH", "-s", "outputType=png", "--run",
        ]))
        nid = created.get("newNodeKey") or created.get("nodeKey")
        info = _parse_last_json(_run_cli(["libtv", "node", nid, *pflag, "-g", gid]))
        urllib.request.urlretrieve(_extract_output_url(info), raw_path)

    rgb = np.array(Image.open(raw_path).convert("RGB"))
    H, W, _ = rgb.shape
    fg = white_fg(rgb, thresh=234)
    thirds = [(0, W // 3, False), (W // 3, 2 * W // 3, False), (2 * W // 3, W, True)]
    boxes = []
    for tx0, tx1, is_b in thirds:
        sub_fg = fg[:, tx0:tx1]
        vx = np.where(sub_fg.sum(axis=0) >= 5)[0]
        vy = np.where(sub_fg.sum(axis=1) >= 5)[0]
        if len(vx) == 0 or len(vy) == 0:
            raise RuntimeError(f"Empty panel in raw 3view: {raw_path}")
        boxes.append((tx0 + int(vx.min()), int(vy.min()), tx0 + int(vx.max()), int(vy.max()), is_b))

    if target_height > 0:
        stand_h = target_height
    else:
        fx0, fy0, fx1, fy1, _ = boxes[0]
        stand_h = detect_native_grid_height(rgb[fy0 : fy1 + 1, fx0 : fx1 + 1], min_h=24, max_h=56)
        print(f"[3view] Auto-detected native standing height = {stand_h}px", flush=True)

    v3_1x = Image.new("RGBA", (192, 64), (0, 0, 0, 0))
    for i, (x0, y0, x1, y1, is_b) in enumerate(boxes):
        c64 = _sample_crop_to_64(rgb, fg, x0, y0, x1, y1, target_h=stand_h, is_back=is_b)
        v3_1x.paste(Image.fromarray(c64, "RGBA"), (i * 64, 0))
    return v3_1x, stand_h


def _sample_crop_to_64(
    rgb: np.ndarray, fg: np.ndarray, x0: int, y0: int, x1: int, y1: int, target_h: int, is_back: bool
) -> np.ndarray:
    hi_h, hi_w = y1 - y0 + 1, x1 - x0 + 1
    step = hi_h / float(target_h)
    w_1x = max(1, int(round(hi_w / step)))
    H_img, W_img, _ = rgb.shape
    cell = np.zeros((64, 64, 4), dtype=np.uint8)
    dst_x0 = (64 - w_1x) // 2
    dst_y0 = 62 - target_h + 1
    for py in range(target_h):
        r0 = max(0, min(H_img - 1, int(round(y0 + py * step))))
        r1 = max(r0 + 1, min(H_img, int(round(y0 + (py + 1) * step))))
        ya, yb = r0 + (r1 - r0) // 4, max(r0 + (r1 - r0) // 4 + 1, r1 - (r1 - r0) // 4)
        for px in range(w_1x):
            c0 = max(0, min(W_img - 1, int(round(x0 + px * step))))
            c1 = max(c0 + 1, min(W_img, int(round(x0 + (px + 1) * step))))
            xa, xb = c0 + (c1 - c0) // 4, max(c0 + (c1 - c0) // 4 + 1, c1 - (c1 - c0) // 4)
            sub_fg = fg[ya:yb, xa:xb]
            if sub_fg.mean() < 0.40:
                continue
            sub_rgb = rgb[ya:yb, xa:xb][sub_fg]
            if not is_back:
                is_dark = (sub_rgb[:, 0] < 75) & (sub_rgb[:, 1] < 75) & (sub_rgb[:, 2] < 75)
                med = np.median(sub_rgb[is_dark], axis=0) if is_dark.mean() >= 0.30 else np.median(sub_rgb, axis=0)
            else:
                is_red = (sub_rgb[:, 0] > 145) & (sub_rgb[:, 1] < 85) & (sub_rgb[:, 2] < 85)
                med = np.median(sub_rgb[is_red], axis=0) if is_red.mean() >= 0.30 else np.median(sub_rgb, axis=0)
            dy, dx = dst_y0 + py, dst_x0 + px
            if 0 <= dy < 64 and 0 <= dx < 64:
                cell[dy, dx, :3] = np.clip(np.round(med), 0, 255).astype(np.uint8)
                cell[dy, dx, 3] = 255
    cell = quantize_1x(cell, is_back=is_back)
    cell = clean_1x(cell, min_blob=5)
    cell = clean_semantic_artifacts(cell, is_back=is_back)
    return cell


# ---------------------------------------------------------------------------
# Programmatic Idle Builder (3 directions, 4 frames each, footY=62 locked)
# ---------------------------------------------------------------------------

def _make_breathe(base: np.ndarray, dy: int, split_y: int) -> np.ndarray:
    out = np.zeros_like(base)
    out[split_y:, :] = base[split_y:, :]
    if dy == 1:
        upper = base[:split_y, :]
        mask = upper[:, :, 3] > 0
        for y in range(split_y):
            if y + 1 < 64:
                out[y + 1, mask[y]] = upper[y, mask[y]]
    elif dy == -1:
        out[split_y - 1, :] = base[split_y - 1, :]
        out[: split_y - 1, :] = base[1:split_y, :]
    else:
        out = base.copy()
    return out


def _make_blink(base: np.ndarray, is_side: bool = False) -> np.ndarray:
    out = base.copy()
    a = out[:, :, 3] > 0
    is_black = a & (out[:, :, 0] == 0) & (out[:, :, 1] == 0) & (out[:, :, 2] == 0)
    is_yellow = a & (out[:, :, 0] == 255) & (out[:, :, 1] == 230) & (out[:, :, 2] == 128)
    is_trans = ~a
    eyes = []
    for y in range(1, 63):
        for x in range(1, 63):
            if is_black[y, x] and not is_trans[y - 1 : y + 2, x - 1 : x + 2].any():
                if is_yellow[y - 1 : y + 2, x - 1 : x + 2].sum() >= 3:
                    eyes.append((y, x))
    if eyes:
        max_y = max(y for y, _ in eyes)
        for y, x in eyes:
            if y < max_y:
                out[y, x] = [255, 230, 128, 255]
        if is_side:
            xs_row = [x for y, x in eyes if y == max_y]
            if len(xs_row) == 1 and xs_row[0] + 1 < 64 and is_yellow[max_y, xs_row[0] + 1]:
                out[max_y, xs_row[0] + 1] = [0, 0, 0, 255]
    return out


def _make_back_sway(base: np.ndarray, split_y: int) -> np.ndarray:
    out = base.copy()
    ys, xs = np.where(base[:, :, 3] > 0)
    if len(xs) == 0:
        return out
    x0, x1 = int(xs.min()), int(xs.max())
    arm_w = max(2, (x1 - x0 + 1) // 5)
    y_hi, y_lo = max(1, split_y - 5), min(63, split_y + 2)
    for col_rng in (range(x0, x0 + arm_w), range(x1 - arm_w + 1, x1 + 1)):
        cols = list(col_rng)
        sub = out[y_hi:y_lo, cols].copy()
        if sub.shape[0] > 1:
            out[y_hi - 1 : y_lo - 1, cols] = sub
            out[y_lo - 1, cols] = 0
    return out


def build_programmatic_idles(v3_1x: Image.Image, out_dir: str, stand_h: int) -> dict[str, dict[str, Any]]:
    split_y = max(10, 62 - int(round(stand_h * 0.25)))
    front = np.array(v3_1x.crop((0, 0, 64, 64)))
    side = np.array(v3_1x.crop((64, 0, 128, 64)))
    back = np.array(v3_1x.crop((128, 0, 192, 64)))

    defs = [
        ("stand_front", "正面待机呼吸", "idle/idle-0.png", False, [
            front, _make_breathe(front, -1, split_y), _make_blink(front, False), _make_breathe(front, +1, split_y)
        ]),
        ("idle_left", "侧面待机呼吸", "idle/idle-90.png", False, [
            side, _make_breathe(side, -1, split_y), _make_blink(side, True), _make_breathe(side, +1, split_y)
        ]),
        ("stand_back", "背面待机呼吸", "idle/idle-180.png", True, [
            back, _make_breathe(back, -1, split_y), _make_back_sway(back, split_y), _make_breathe(back, +1, split_y)
        ]),
    ]
    meta: dict[str, dict[str, Any]] = {}
    for akey, alabel, rel, is_back, frames in defs:
        strip = Image.new("RGBA", (len(frames) * 64, 64), (0, 0, 0, 0))
        for i, fr in enumerate(frames):
            strip.paste(Image.fromarray(fr, "RGBA"), (i * 64, 0))
        dst = os.path.join(out_dir, "strips", rel.replace("/", os.sep))
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        strip.save(dst)
        entry: dict[str, Any] = {"label": alabel, "frame_count": len(frames), "fps": 6, "strip": rel}
        if is_back:
            entry["back"] = True
        meta[akey] = entry
        print(f"[idle] Built {akey:12s} (4f, split_y={split_y}) -> {dst}", flush=True)
    return meta


# ---------------------------------------------------------------------------
# Dynamic Action Generator (LibTV General Image 3 + Slot-0 Optical Calibration)
# ---------------------------------------------------------------------------

def _dynamic_action_specs(stand_h: int) -> dict[str, dict[str, Any]]:
    common_front = (
        f"【语义色块与完美像素硬约束（站立身高严格={stand_h}px）】\n"
        "- 100% 保持 {ANCHOR} 的骨架头身比、像素颗粒大小与 6 色语义平涂色块："
        "天蓝头 #66B8FF、亮黄脸 #FFE680 + 纯黑 #000000 像素眼、薄荷绿上身与双臂 #70D888、"
        "粉红双手 #FF77CC、薰衣草紫骨盆双腿 #C288FF、钴蓝双脚 #3D62D6；\n"
        "- 1px 纯黑 #000000 闭合外描边（严禁红边、严禁画头发/衣服/武器/光效/血迹/地面阴影）；\n"
        "- 严格 Perfect-Pixel 硬边缘像素画、100% 纯白背景 #FFFFFF、无网格线无文字。"
    )
    common_back = (
        f"【背面 180° 亮红描边铁律（站立身高严格={stand_h}px）】\n"
        "- 全部格均为纯背面朝上：整颗后脑勺全为天蓝 #66B8FF（严禁画黄脸与眼睛），1px 亮红 #E60000 外描边 + 暗红 #962323 内线（严禁黑边）；\n"
        "- 100% 保持 {ANCHOR} 的骨架体型与 6 色语义色块（天蓝头/薄荷绿背臂/粉红手/薰衣草紫腿/钴蓝脚）；\n"
        "- 严格 Perfect-Pixel 硬边缘像素画、100% 纯白背景 #FFFFFF、无网格线无文字。"
    )
    return {
        "walk_down": {
            "label": "步行·正面", "rel": "walk/walk-0.png", "view": "front", "is_back": False, "fps": 8,
            "cols": 3, "rows": 3, "ratio": "1:1", "dual_anchor": False, "slots": [1, 2, 3, 4, 5, 6],
            "prompt": (
                "严格按 {ANCHOR} 的 3×3 隐形网格与体型比例，以 {V3} 左侧【正面 0° 素体】为外观绘制 6 帧【正面 0° 原地步行循环】。\n"
                "- 格1 (r1c1)：保持 {ANCHOR} 不变（尺标）；格2–7 (r1c2..r3c1)：左右对称交替步行循环（格5–7 为格2–4 左右镜像）；格8–9 纯白留空。\n"
                + common_front
            ),
        },
        "walk_left": {
            "label": "步行·侧面", "rel": "walk/walk-90.png", "view": "side", "is_back": False, "fps": 8,
            "cols": 3, "rows": 3, "ratio": "1:1", "dual_anchor": False, "slots": [1, 2, 3, 4, 5, 6],
            "prompt": (
                "严格按 {ANCHOR} 的 3×3 隐形网格与体型比例，以 {V3} 中间【朝左侧面 90° 素体】为外观绘制 6 帧【朝左侧面原地步行循环】。\n"
                "- 格1 (r1c1)：保持 {ANCHOR} 不变（尺标）；格2–7 (r1c2..r3c1)：近远双腿清晰交替迈步循环（全程朝左不翻转）；格8–9 纯白留空。\n"
                + common_front
            ),
        },
        "walk_up": {
            "label": "步行·背面", "rel": "walk/walk-180.png", "view": "back", "is_back": True, "fps": 8,
            "cols": 3, "rows": 3, "ratio": "1:1", "dual_anchor": False, "slots": [1, 2, 3, 4, 5, 6],
            "prompt": (
                "严格按 {ANCHOR} 的 3×3 隐形网格与体型比例，以 {V3} 右侧【背面 180° 红边素体】为外观绘制 6 帧【纯背面原地步行循环】。\n"
                "- 格1 (r1c1)：保持 {ANCHOR} 不变（尺标）；格2–7 (r1c2..r3c1)：左右对称背面步行循环（格5–7 为格2–4 镜像）；格8–9 纯白留空。\n"
                + common_back
            ),
        },
        "run_left": {
            "label": "奔跑·侧面", "rel": "run/run-90.png", "view": "side", "is_back": False, "fps": 10,
            "cols": 3, "rows": 3, "ratio": "1:1", "dual_anchor": False, "slots": [1, 2, 3, 4, 5, 6],
            "prompt": (
                "严格按 {ANCHOR} 的 3×3 隐形网格与体型比例，以 {V3} 中间【朝左侧面 90° 素体】为外观绘制 6 帧【朝左侧面原地奔跑循环】。\n"
                "- 格1 (r1c1)：保持 {ANCHOR} 不变（尺标）；格2–7 (r1c2..r3c1)：身体微前倾、大步幅交替奔跑含腾空离地 2px 帧（全程朝左）；格8–9 纯白留空。\n"
                + common_front
            ),
        },
        "attack_left": {
            "label": "徒手攻击·侧面", "rel": "attack/attack-90.png", "view": "side", "is_back": False, "fps": 10,
            "cols": 3, "rows": 2, "ratio": "3:2", "dual_anchor": True, "slots": [0, 1, 2, 3, 4, 5],
            "prompt": (
                "严格按 {ANCHOR} 的 3×2 隐形网格与体型比例，以 {V3} 中间【朝左侧面 90° 素体】为外观绘制 6 帧【朝左侧面原地徒手直拳攻击】（纯空手严禁武器/特效）。\n"
                "- 格1 (r1c1) 与 格6 (r2c3)：保持 {ANCHOR} 不变；格2 蓄力拉拳 → 格3 跨步直拳前击峰值 → 格4 顿挫定格 → 格5 收拳回撤。\n"
                + common_front
            ),
        },
        "hurt": {
            "label": "受击·侧面", "rel": "hurt/hurt-90.png", "view": "side", "is_back": False, "fps": 10,
            "cols": 3, "rows": 2, "ratio": "3:2", "dual_anchor": True, "slots": [0, 1, 2, 3, 4, 5],
            "prompt": (
                "严格按 {ANCHOR} 的 3×2 隐形网格与体型比例，以 {V3} 中间【朝左侧面 90° 素体】为外观绘制 6 帧【朝左侧面原地受击后仰并回正】（严禁血迹/火花）。\n"
                "- 格1 (r1c1) 与 格6 (r2c3)：保持 {ANCHOR} 不变；格2 受击向右后仰 → 格3 后仰峰值 → 格4 踩稳缓冲 → 格5 起身回正。\n"
                + common_front
            ),
        },
        "downed": {
            "label": "倒地·侧面", "rel": "downed/downed-90.png", "view": "side", "is_back": False, "fps": 10,
            "cols": 3, "rows": 2, "ratio": "3:2", "dual_anchor": False, "slots": [0, 1, 2, 3, 4, 5],
            "prompt": (
                "严格按 {ANCHOR} 的 3×2 隐形网格与体型比例，以 {V3} 中间【朝左侧面 90° 素体】为外观绘制 6 帧【朝左侧面受重创向后仰倒平躺倒地】。\n"
                "【物理方向铁律】格1 保持 {ANCHOR} 不变；面向左受击向右后倒 → 平躺后**天蓝头恒在右侧、薄荷绿躯干居中、双腿双脚恒在左侧**，严禁翻转！\n"
                "- 格2 失衡后仰 → 格3 向后坐塌 45° → 格4 背臀着地 → 格5 仰卧弹震 → 格6 贴平基准线闭眼静止。\n"
                + common_front
            ),
        },
    }


def _dedup_stutter_frames(frames: list[np.ndarray], is_loop: bool, diff_thresh: int = 6) -> list[np.ndarray]:
    """Drop consecutive (or wrap-around) near-duplicate frames so animations never stutter."""
    if len(frames) <= 3:
        return frames
    out = [frames[0]]
    for fr in frames[1:]:
        diff = int((np.abs(fr.astype(np.int16) - out[-1].astype(np.int16)).max(axis=2) > 0).sum())
        if diff > diff_thresh:
            out.append(fr)
    if is_loop and len(out) > 3:
        wrap_diff = int((np.abs(out[-1].astype(np.int16) - out[0].astype(np.int16)).max(axis=2) > 0).sum())
        if wrap_diff <= diff_thresh:
            out.pop()
    return out


def _extract_calibrated_strip(
    act: str, cfg: dict[str, Any], raw_path: str, v3_1x: Image.Image, stand_h: int, cell_work: int, out_dir: str
) -> dict[str, Any]:
    rgb = np.array(Image.open(raw_path).convert("RGB"))
    H, W, _ = rgb.shape
    cols, rows = cfg["cols"], cfg["rows"]
    fg = white_fg(rgb, thresh=234)
    is_back = bool(cfg["is_back"])
    view_idx = {"front": 0, "side": 1, "back": 2}[cfg["view"]]
    anc_64 = np.array(v3_1x.crop((view_idx * 64, 0, (view_idx + 1) * 64, 64)))

    cell_hi_w, cell_hi_h = W / float(cols), H / float(rows)
    fg0 = fg[: int(round(cell_hi_h)), : int(round(cell_hi_w))]
    ry0 = np.where(fg0.sum(axis=1) >= 4)[0]
    if len(ry0):
        slot0_y0, slot0_y1 = int(ry0.min()), int(ry0.max())
        eff_step = (slot0_y1 - slot0_y0 + 1) / float(stand_h)
        slot0_foot_rel = slot0_y1
    else:
        eff_step = cell_hi_h / float(cell_work)
        slot0_foot_rel = int(round((cell_work - 2) * eff_step))

    frames_64: list[np.ndarray] = []
    slots = cfg["slots"]
    for idx_in_strip, slot in enumerate(slots):
        if slot == 0 or (cfg.get("dual_anchor") and idx_in_strip == len(slots) - 1):
            frames_64.append(anc_64.copy())
            continue
        sr, sc = divmod(slot, cols)
        ry_c0, ry_c1 = int(round(sr * cell_hi_h)), int(round((sr + 1) * cell_hi_h))
        rx_c0, rx_c1 = int(round(sc * cell_hi_w)), int(round((sc + 1) * cell_hi_w))
        sub = fg[ry_c0:ry_c1, rx_c0:rx_c1]
        rys = np.where(sub.sum(axis=1) >= 3)[0]
        rxs = np.where(sub.sum(axis=0) >= 3)[0]
        if len(rys) == 0 or len(rxs) == 0:
            continue
        sy0, sy1 = ry_c0 + int(rys.min()), ry_c0 + int(rys.max())
        sx0, sx1 = rx_c0 + int(rxs.min()), rx_c0 + int(rxs.max())
        w_1x = max(1, int(round((sx1 - sx0 + 1) / eff_step)))
        h_1x = max(1, int(round((sy1 - sy0 + 1) / eff_step)))
        crop = np.zeros((h_1x, w_1x, 4), dtype=np.uint8)
        for py in range(h_1x):
            r0 = max(0, min(H - 1, int(round(sy0 + py * eff_step))))
            r1 = max(r0 + 1, min(H, int(round(sy0 + (py + 1) * eff_step))))
            ya, yb = r0 + (r1 - r0) // 4, max(r0 + (r1 - r0) // 4 + 1, r1 - (r1 - r0) // 4)
            for px in range(w_1x):
                c0 = max(0, min(W - 1, int(round(sx0 + px * eff_step))))
                c1 = max(c0 + 1, min(W, int(round(sx0 + (px + 1) * eff_step))))
                xa, xb = c0 + (c1 - c0) // 4, max(c0 + (c1 - c0) // 4 + 1, c1 - (c1 - c0) // 4)
                pfg = fg[ya:yb, xa:xb]
                if pfg.mean() < 0.44:
                    continue
                prgb = rgb[ya:yb, xa:xb][pfg]
                if not is_back:
                    is_dark = (prgb[:, 0] < 70) & (prgb[:, 1] < 70) & (prgb[:, 2] < 70)
                    is_yel = (prgb[:, 0] > 200) & (prgb[:, 1] > 180) & (prgb[:, 2] < 160)
                    med = np.array([0, 0, 0], dtype=np.float32) if (is_dark.mean() >= 0.25 and is_yel.mean() >= 0.25) else np.median(prgb, axis=0)
                else:
                    med = np.median(prgb, axis=0)
                crop[py, px, :3] = np.clip(np.round(med), 0, 255).astype(np.uint8)
                crop[py, px, 3] = 255
        crop = clean_semantic_artifacts(clean_1x(quantize_1x(crop, is_back=is_back), min_blob=5), is_back=is_back)
        m = crop[:, :, 3] > 0
        if not m.any():
            continue
        ys, xs = np.where(m)
        tight = crop[ys.min() : ys.max() + 1, xs.min() : xs.max() + 1]
        th, tw, _ = tight.shape
        if tw > 62:
            new_w, new_h = 62, max(1, int(round(th * (62.0 / tw))))
            tight = np.array(Image.fromarray(tight, "RGBA").resize((new_w, new_h), Image.NEAREST))
            th, tw, _ = tight.shape
        foot_y = 62
        if act == "run_left":
            y_off = int(round(((sy1 - ry_c0) - slot0_foot_rel) / eff_step))
            if y_off < -1:
                foot_y = max(59, 62 + y_off)
        elif act == "downed" and idx_in_strip in (3, 4):
            foot_y = 61
        c64 = np.zeros((64, 64, 4), dtype=np.uint8)
        dx = max(1, min(63 - tw, (64 - tw) // 2))
        dy = max(1, min(63 - th, foot_y - th + 1))
        c64[dy : dy + th, dx : dx + tw] = tight
        frames_64.append(c64)

    is_loop = act not in ("attack_left", "hurt", "downed")
    frames_64 = _dedup_stutter_frames(frames_64, is_loop=is_loop)
    strip = Image.new("RGBA", (len(frames_64) * 64, 64), (0, 0, 0, 0))
    for i, c64 in enumerate(frames_64):
        strip.paste(Image.fromarray(c64, "RGBA"), (i * 64, 0))
    dst = os.path.join(out_dir, "strips", cfg["rel"].replace("/", os.sep))
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    strip.save(dst)
    adir = os.path.join(out_dir, act)
    os.makedirs(adir, exist_ok=True)
    save_qa_strip(strip, os.path.join(adir, f"{act}_qa.png"))
    entry: dict[str, Any] = {"label": cfg["label"], "frame_count": len(frames_64), "fps": cfg["fps"], "strip": cfg["rel"]}
    if is_back:
        entry["back"] = True
    print(f"[extract:{act}] {len(frames_64)}f -> {dst}", flush=True)
    return entry


def generate_dynamic_actions(
    skeleton_id: str,
    v3_1x: Image.Image,
    stand_h: int,
    action_names: list[str],
    out_dir: str,
    group_name: str = "",
    project_uuid: str = "",
    max_workers: int = 4,
    dry_run: bool = False,
    repostprocess: bool = False,
) -> dict[str, dict[str, Any]]:
    specs = _dynamic_action_specs(stand_h)
    selected = [a for a in action_names if a in specs]
    if not selected:
        return {}

    cell_work = 48 if stand_h <= 30 else 80
    up_scale = 12 if cell_work == 48 else 8
    v3_dir = os.path.join(out_dir, "3view")
    os.makedirs(v3_dir, exist_ok=True)

    def _to_work(view: str) -> Image.Image:
        idx = {"front": 0, "side": 1, "back": 2}[view]
        c64 = v3_1x.crop((idx * 64, 0, (idx + 1) * 64, 64))
        if cell_work == 48:
            return c64.crop((8, 16, 56, 64))
        c80 = Image.new("RGBA", (80, 80), (0, 0, 0, 0))
        c80.alpha_composite(c64, (8, 4))
        return c80

    v3_work = Image.new("RGBA", (cell_work * 3, cell_work), (255, 255, 255, 255))
    for i, vw in enumerate(("front", "side", "back")):
        v3_work.alpha_composite(_to_work(vw), (i * cell_work, 0))
    v3_work_path = os.path.join(v3_dir, f"{skeleton_id}_3view_work_white.png")
    v3_work.resize((cell_work * 3 * up_scale, cell_work * up_scale), Image.NEAREST).convert("RGB").save(v3_work_path)

    if dry_run:
        print(f"[dry-run] Would generate {len(selected)} dynamic action(s) {selected} (cell_work={cell_work}px, stand_h={stand_h}px)")
        return {}

    pflag = ["-p", project_uuid] if project_uuid else []
    if not repostprocess:
        gid = _ensure_group(group_name or f"素体骨架-{skeleton_id}", project_uuid=project_uuid)
        up_v3 = _parse_last_json(_run_cli(["libtv", "upload", f"{skeleton_id}_3view_work", "-f", v3_work_path, *pflag, "-g", gid, "-t", "image", "--x", "40", "--y", "400"]))
        v3_nid = up_v3["nodeKey"]

        jobs = []
        for idx, act in enumerate(selected):
            cfg = specs[act]
            adir = os.path.join(out_dir, act)
            os.makedirs(adir, exist_ok=True)
            plate = Image.new("RGBA", (cfg["cols"] * cell_work, cfg["rows"] * cell_work), (255, 255, 255, 255))
            anc = _to_work(cfg["view"])
            plate.alpha_composite(anc, (0, 0))
            if cfg["dual_anchor"]:
                plate.alpha_composite(anc, ((cfg["cols"] - 1) * cell_work, (cfg["rows"] - 1) * cell_work))
            anc_path = os.path.join(adir, f"{act}_anchor.png")
            plate.resize((cfg["cols"] * cell_work * up_scale, cfg["rows"] * cell_work * up_scale), Image.NEAREST).convert("RGB").save(anc_path)

            y_pos = 760 + idx * 420
            up_anc = _parse_last_json(_run_cli(["libtv", "upload", f"anc_{skeleton_id}_{act}", "-f", anc_path, *pflag, "-g", gid, "-t", "image", "--x", "40", "--y", str(y_pos)]))
            anc_nid = up_anc["nodeKey"]
            prompt = cfg["prompt"].replace("{ANCHOR}", f"{{{{Node {anc_nid}}}}}").replace("{V3}", f"{{{{Node {v3_nid}}}}}")
            created = _parse_last_json(_run_cli([
                "libtv", "node", "--x", "520", "--y", str(y_pos), "create", f"{skeleton_id}_{act}_v1", *pflag, "-g", gid, "-t", "image",
                "--left", v3_nid, "--left", anc_nid, "--prompt", prompt,
                "-s", "model=General Image 3", "-s", "modeType=image2image", "-s", f"ratio={cfg['ratio']}",
                "-s", "resolution=2K", "-s", "thinking=HIGH", "-s", "outputType=png",
            ]))
            nid = created.get("newNodeKey") or created.get("nodeKey")
            jobs.append((act, nid, gid, os.path.join(adir, f"{act}_raw.png")))
            print(f"[queue] {act:12s} -> {nid}", flush=True)

        def _run_one(j: tuple[str, str, str, str]) -> None:
            act_, nid_, g_, rpath_ = j
            _run_cli(["libtv", "node", nid_, *pflag, "-g", g_, "--run"])
            info = _parse_last_json(_run_cli(["libtv", "node", nid_, *pflag, "-g", g_]))
            urllib.request.urlretrieve(_extract_output_url(info), rpath_)
            print(f"[done-gen] {act_:12s} -> {rpath_}", flush=True)

        with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, max_workers)) as ex:
            for f in concurrent.futures.as_completed([ex.submit(_run_one, j) for j in jobs]):
                f.result()

    out_meta: dict[str, dict[str, Any]] = {}
    for act in selected:
        raw_path = os.path.join(out_dir, act, f"{act}_raw.png")
        out_meta[act] = _extract_calibrated_strip(act, specs[act], raw_path, v3_1x, stand_h, cell_work, out_dir)
    return out_meta


# ---------------------------------------------------------------------------
# HD Non-Pixel 2D Smooth-Lineart Pipeline (default 256x256, footY=246)
# ---------------------------------------------------------------------------

def remove_white_bg_smooth(rgb: np.ndarray, is_back: bool = False, bg_thresh: int = 244) -> np.ndarray:
    """Anti-aliased white background removal (border flood-fill + interior pure-white holes + edge matte un-premultiplication).
    Eliminates white halos on both light and dark backgrounds while preserving crisp smooth ink edges."""
    H, W, _ = rgb.shape
    f = rgb.astype(np.float32)
    near_white = (rgb[:, :, 0] >= bg_thresh) & (rgb[:, :, 1] >= bg_thresh) & (rgb[:, :, 2] >= bg_thresh)

    bg = np.zeros((H, W), dtype=bool)
    q: collections.deque[tuple[int, int]] = collections.deque()
    for x in range(W):
        if near_white[0, x] and not bg[0, x]:
            bg[0, x] = True
            q.append((0, x))
        if near_white[H - 1, x] and not bg[H - 1, x]:
            bg[H - 1, x] = True
            q.append((H - 1, x))
    for y in range(H):
        if near_white[y, 0] and not bg[y, 0]:
            bg[y, 0] = True
            q.append((y, 0))
        if near_white[y, W - 1] and not bg[y, W - 1]:
            bg[y, W - 1] = True
            q.append((y, W - 1))
    while q:
        y, x = q.popleft()
        if y > 0 and near_white[y - 1, x] and not bg[y - 1, x]:
            bg[y - 1, x] = True
            q.append((y - 1, x))
        if y + 1 < H and near_white[y + 1, x] and not bg[y + 1, x]:
            bg[y + 1, x] = True
            q.append((y + 1, x))
        if x > 0 and near_white[y, x - 1] and not bg[y, x - 1]:
            bg[y, x - 1] = True
            q.append((y, x - 1))
        if x + 1 < W and near_white[y, x + 1] and not bg[y, x + 1]:
            bg[y, x + 1] = True
            q.append((y, x + 1))

    # Semantic 6-color palette has no white -> mark enclosed armpit/leg gaps as background
    bg |= (rgb[:, :, 0] >= 248) & (rgb[:, :, 1] >= 248) & (rgb[:, :, 2] >= 248)

    # 2px anti-aliased fringe band touching background
    pad = np.pad(bg, 1, mode="constant", constant_values=True)
    adj1 = (~bg) & (pad[:-2, 1:-1] | pad[2:, 1:-1] | pad[1:-1, :-2] | pad[1:-1, 2:])
    pad2 = np.pad(bg | adj1, 1, mode="constant", constant_values=True)
    adj2 = (~bg) & (~adj1) & (pad2[:-2, 1:-1] | pad2[2:, 1:-1] | pad2[1:-1, :-2] | pad2[1:-1, 2:])
    edge_band = adj1 | adj2

    rgba = np.zeros((H, W, 4), dtype=np.uint8)
    rgba[:, :, :3] = rgb
    rgba[~bg, 3] = 255

    if edge_band.any():
        ef = f[edge_band]
        if not is_back:
            luma = 0.299 * ef[:, 0] + 0.587 * ef[:, 1] + 0.114 * ef[:, 2]
            sat = ef.max(axis=1) - ef.min(axis=1)
            is_aa = (luma > 105.0) & (sat < 55.0)
            a_vals = np.ones(len(ef), dtype=np.float32)
            a_vals[is_aa] = np.clip((255.0 - luma[is_aa]) / (255.0 - 45.0), 0.0, 1.0)
        else:
            gb = 0.5 * (ef[:, 1] + ef[:, 2])
            is_aa = (ef[:, 0] > 180.0) & (gb > 95.0)
            a_vals = np.ones(len(ef), dtype=np.float32)
            a_vals[is_aa] = np.clip((255.0 - gb[is_aa]) / (255.0 - 25.0), 0.0, 1.0)
        new_rgb = ef.copy()
        if is_aa.any():
            safe_a = np.maximum(a_vals[is_aa], 0.08)[:, None]
            unpre = (ef[is_aa] - (1.0 - a_vals[is_aa])[:, None] * 255.0) / safe_a
            new_rgb[is_aa] = np.clip(unpre, 0.0, 255.0)
        out_slice = np.zeros((len(ef), 4), dtype=np.uint8)
        out_slice[:, :3] = np.round(new_rgb).astype(np.uint8)
        out_slice[:, 3] = np.round(a_vals * 255.0).astype(np.uint8)
        rgba[edge_band] = out_slice

    return rgba


def _fit_hd_panel(rgba: np.ndarray, cell_size: int, target_h: int, foot_y: int) -> Image.Image:
    """Smoothly LANCZOS-resize an HD RGBA character crop into cell_size x cell_size, feet locked to foot_y."""
    m = rgba[:, :, 3] > 24
    min_run = max(3, int(round(6 * cell_size / 256.0)))
    vy = np.where(m.sum(axis=1) >= min_run)[0]
    vx = np.where(m.sum(axis=0) >= min_run)[0]
    if len(vy) == 0 or len(vx) == 0:
        return Image.new("RGBA", (cell_size, cell_size), (0, 0, 0, 0))
    y0, y1 = int(vy.min()), int(vy.max())
    x0, x1 = int(vx.min()), int(vx.max())
    crop = Image.fromarray(rgba[y0 : y1 + 1, x0 : x1 + 1], "RGBA")
    cw, ch = crop.size
    scale = target_h / float(ch)
    nw = max(1, int(round(cw * scale)))
    nh = target_h
    pad_margin = max(4, int(round(8 * cell_size / 256.0)))
    if nw > cell_size - pad_margin:
        scale = (cell_size - pad_margin) / float(cw)
        nw = cell_size - pad_margin
        nh = max(1, int(round(ch * scale)))
    resized = crop.resize((nw, nh), Image.LANCZOS)
    canvas = Image.new("RGBA", (cell_size, cell_size), (0, 0, 0, 0))
    dx = (cell_size - nw) // 2
    dy = max(4, foot_y - nh + 1)
    canvas.alpha_composite(resized, (dx, dy))
    return canvas


def save_hd_qa_strip(strip_rgba: Image.Image, out_qa: str, cell_size: int, foot_y: int) -> None:
    """Save 1x HD QA sheet (light + dark stacked) with foot baseline & cell borders."""
    w, h = strip_rgba.size
    qa = Image.new("RGB", (w, h * 2 + 6), (110, 115, 130))
    for idx, bgc in enumerate([(244, 246, 250), (24, 28, 43)]):
        bg = Image.new("RGBA", (w, h), (*bgc, 255))
        bg.alpha_composite(strip_rgba)
        im_rgb = bg.convert("RGB")
        dr = ImageDraw.Draw(im_rgb)
        dr.line([(0, foot_y), (w - 1, foot_y)], fill=(90, 160, 255), width=1)
        for c in range(1, max(1, w // cell_size)):
            dr.line([(c * cell_size, 0), (c * cell_size, h - 1)], fill=(120, 130, 150), width=1)
        qa.paste(im_rgb, (0, idx * (h + 6)))
    qa.save(out_qa)


def build_hd_3view_anchor(
    skeleton_id: str,
    src_path: str,
    out_dir: str,
    cell_size: int = 256,
    target_height: int = 0,
    foot_y: int = 246,
    group_name: str = "",
    project_uuid: str = "",
    dry_run: bool = False,
    repostprocess: bool = False,
) -> tuple[Image.Image, int]:
    """Generate and extract a smooth high-fidelity 2D non-pixel 3-view anchor (3*cell_size x cell_size)."""
    stand_h = target_height if target_height > 0 else int(round(cell_size * 0.796875))  # 204 for 256
    v3_dir = os.path.join(out_dir, "3view")
    os.makedirs(v3_dir, exist_ok=True)
    raw_path = os.path.join(v3_dir, f"{skeleton_id}_3view_raw.png")

    if dry_run:
        print(
            f"[dry-run] HD 3-view plan: skeleton={skeleton_id}, cell={cell_size}x{cell_size}, "
            f"stand_h={stand_h}px, footY={foot_y}, src={src_path}",
            flush=True,
        )
        return Image.new("RGBA", (cell_size * 3, cell_size), (0, 0, 0, 0)), stand_h

    if not repostprocess:
        pflag = ["-p", project_uuid] if project_uuid else []
        gid = _ensure_group(group_name or f"素体骨架-{skeleton_id}", project_uuid=project_uuid)
        up = _parse_last_json(
            _run_cli(["libtv", "upload", f"ref_hd_{skeleton_id}", "-f", src_path, *pflag, "-g", gid, "-t", "image", "--x", "40", "--y", "40"])
        )
        nid_ref = up["nodeKey"]
        prompt = (
            f"严格按照 {{{{Node {nid_ref}}}}} 的角色体态比例、轮廓线条质感与造型特征，"
            "绘制一组【高保真高清 2D 平涂插画风·区块化语义色块素体三视图】（**严禁画成像素画、严禁马赛克锯齿、必须保持与原图一致的光滑清晰高清 2D 矢量级流畅细线稿**！）。\n"
            "【水平三等分干净排版（纯白背景 #FFFFFF，彻底去除原图水印、文字、衣物、头发与腮红渐变）】\n"
            "- 三视图从左到右等距并排、身高 100% 严格等高、脚底精准踩在同一水平地面基准线上、四周留足纯白安全留白：\n"
            "  1. 左图（正面 0°）：完全沿用原图的正面自然站姿轮廓（双臂自然略向下垂、双腿清晰分离），清晰流畅深棕黑细线稿（#231F20），天蓝色光滑头部 #66B8FF，亮黄色脸部 #FFE680 上点缀一对简洁清晰的纯黑圆豆眼（无嘴无鼻），无任何衣物头发。\n"
            "  2. 中图（朝左侧面 90°）：完整朝左正侧面，与左图完全一致的头身比与线条粗细，流畅深棕黑细线稿（#231F20），左侧亮黄色脸部 #FFE680 带一颗简洁纯黑圆豆眼。\n"
            "  3. 右图（背面 180° 红边）：纯背面朝上，与左图完全一致的对称轮廓，**整颗后脑勺与双耳全部为天蓝色 #66B8FF（严禁画亮黄色脸部或眼睛！）**，全部线条轮廓改用**光滑清晰亮红色细线稿 #E60000**（严禁黑边！）。\n"
            "【6 色纯平语义体块填充规范（高保真 2D 矢量平涂，绝对中性 SFW 不漏点）】\n"
            "- 天蓝 #66B8FF = 头与双耳；亮黄 #FFE680 = 脸部（仅正面与侧面）；"
            "薄荷绿 #70D888 = 上躯干与双臂；粉红 #FF77CC = 双手；"
            "薰衣草紫 #C288FF = 骨盆与双腿；钴蓝 #3D62D6 = 双脚。\n"
            "- 100% 纯平鲜明色块无渐变阴影、无腮红、无地面投影、无网格线、无文字水印、100% 纯白背景 #FFFFFF。"
        )
        created = _parse_last_json(
            _run_cli([
                "libtv", "node", "--x", "520", "--y", "40",
                "create", f"{skeleton_id}_3view_hd_v1", *pflag, "-g", gid, "-t", "image",
                "--left", nid_ref,
                "--prompt", prompt,
                "-s", "model=General Image 3",
                "-s", "modeType=image2image",
                "-s", "ratio=16:9",
                "-s", "resolution=2K",
                "-s", "thinking=HIGH",
                "-s", "outputType=png",
                "--run",
            ])
        )
        nid = created.get("newNodeKey") or created.get("nodeKey")
        info = _parse_last_json(_run_cli(["libtv", "node", nid, *pflag, "-g", gid]))
        urllib.request.urlretrieve(_extract_output_url(info), raw_path)
        print(f"[libtv] Downloaded HD 3view raw -> {raw_path}", flush=True)

    if not os.path.exists(raw_path):
        raise FileNotFoundError(f"Expected HD 3view raw image at {raw_path} (run without --repostprocess first)")

    rgb = np.array(Image.open(raw_path).convert("RGB"))
    _, W, _ = rgb.shape
    panels = [(0, W // 3, False, "front"), (W // 3, 2 * W // 3, False, "side"), (2 * W // 3, W, True, "back")]
    v3 = Image.new("RGBA", (cell_size * 3, cell_size), (0, 0, 0, 0))
    for idx, (x0, x1, is_back, name) in enumerate(panels):
        sub_rgba = remove_white_bg_smooth(rgb[:, x0:x1], is_back=is_back)
        c_cell = _fit_hd_panel(sub_rgba, cell_size=cell_size, target_h=stand_h, foot_y=foot_y)
        v3.paste(c_cell, (idx * cell_size, 0))
        print(f"[3view:hd] Extracted {name} -> {cell_size}x{cell_size} (stand_h={stand_h}, footY={foot_y})", flush=True)

    v3.save(os.path.join(v3_dir, f"{skeleton_id}_3view_1x.png"))
    wbg = Image.new("RGBA", v3.size, (255, 255, 255, 255))
    wbg.alpha_composite(v3)
    wbg.convert("RGB").resize((cell_size * 3 * 2, cell_size * 2), Image.LANCZOS).save(
        os.path.join(v3_dir, f"{skeleton_id}_3view_white.png")
    )
    save_hd_qa_strip(v3, os.path.join(v3_dir, f"{skeleton_id}_3view_qa.png"), cell_size=cell_size, foot_y=foot_y)
    return v3, stand_h


def _make_hd_breathe(cell_rgba: Image.Image, cell_size: int, scale_y: float, scale_x: float = 1.0) -> Image.Image:
    """Smooth LANCZOS vertical squash-and-stretch breathing anchored strictly at feet."""
    arr = np.array(cell_rgba)
    ys, xs = np.where(arr[:, :, 3] > 24)
    if len(ys) == 0:
        return cell_rgba.copy()
    x0, x1, y0, y1 = int(xs.min()), int(xs.max()), int(ys.min()), int(ys.max())
    crop = cell_rgba.crop((x0, y0, x1 + 1, y1 + 1))
    cw, ch = crop.size
    nw = max(1, int(round(cw * scale_x)))
    nh = max(1, int(round(ch * scale_y)))
    resized = crop.resize((nw, nh), Image.LANCZOS)
    out = Image.new("RGBA", (cell_size, cell_size), (0, 0, 0, 0))
    cx = 0.5 * (x0 + x1 + 1)
    dx = int(round(cx - nw * 0.5))
    dy = int(round((y1 + 1) - nh))
    out.alpha_composite(resized, (dx, dy))
    return out


def _make_hd_blink(cell_rgba: Image.Image, cell_size: int) -> Image.Image:
    """Replace dark round eyes inside yellow face region with crisp curved closed-eye dashes."""
    arr = np.array(cell_rgba).copy()
    a = arr[:, :, 3] > 200
    rgb = arr[:, :, :3].astype(np.float32)
    luma = 0.299 * rgb[:, :, 0] + 0.587 * rgb[:, :, 1] + 0.114 * rgb[:, :, 2]
    is_yel = a & (rgb[:, :, 0] > 220) & (rgb[:, :, 1] > 200) & (rgb[:, :, 2] < 165)
    fys, fxs = np.where(is_yel)
    if len(fys) == 0:
        return cell_rgba.copy()
    pad_y = max(3, int(round(6 * cell_size / 256.0)))
    pad_x = max(2, int(round(4 * cell_size / 256.0)))
    fy0, fy1 = int(fys.min()) + pad_y, int(fys.max()) - pad_y
    fx0, fx1 = int(fxs.min()) + pad_x, int(fxs.max()) - pad_x
    if fy1 <= fy0 or fx1 <= fx0:
        return cell_rgba.copy()

    dark_in_face = np.zeros((cell_size, cell_size), dtype=bool)
    dark_in_face[fy0:fy1, fx0:fx1] = a[fy0:fy1, fx0:fx1] & (luma[fy0:fy1, fx0:fx1] < 110.0)
    ys, xs = np.where(dark_in_face)
    if len(ys) == 0:
        return cell_rgba.copy()

    min_pts = max(4, int(round(12 * (cell_size / 256.0) ** 2)))
    vis = np.zeros_like(dark_in_face)
    blobs = []
    for y0_, x0_ in zip(ys.tolist(), xs.tolist()):
        if vis[y0_, x0_]:
            continue
        q = [(y0_, x0_)]
        vis[y0_, x0_] = True
        pts = []
        while q:
            cy, cx = q.pop()
            pts.append((cy, cx))
            for dy in (-2, -1, 0, 1, 2):
                for dx in (-2, -1, 0, 1, 2):
                    ny, nx = cy + dy, cx + dx
                    if 0 <= ny < cell_size and 0 <= nx < cell_size and dark_in_face[ny, nx] and not vis[ny, nx]:
                        vis[ny, nx] = True
                        q.append((ny, nx))
        if len(pts) >= min_pts:
            blobs.append(pts)

    if not blobs:
        return cell_rgba.copy()
    face_rgb = np.median(arr[is_yel, :3], axis=0).astype(np.uint8)
    out_im = Image.fromarray(arr, "RGBA")
    dr = ImageDraw.Draw(out_im)
    dash_half = max(1, int(round(1 * cell_size / 256.0)))
    for pts in blobs:
        bys = [p[0] for p in pts]
        bxs = [p[1] for p in pts]
        ex0, ex1 = min(bxs) - 2, max(bxs) + 2
        ey0, ey1 = min(bys) - 2, max(bys) + 2
        dr.rectangle([ex0, ey0, ex1, ey1], fill=(int(face_rgb[0]), int(face_rgb[1]), int(face_rgb[2]), 255))
        mid_y = (ey0 + ey1) // 2 + 1
        dr.rounded_rectangle([ex0 + 1, mid_y - dash_half, ex1 - 1, mid_y + dash_half], radius=dash_half, fill=(35, 31, 32, 255))
    return out_im


def build_hd_programmatic_idles(v3_1x: Image.Image, out_dir: str, cell_size: int, foot_y: int) -> dict[str, dict[str, Any]]:
    front = v3_1x.crop((0, 0, cell_size, cell_size))
    side = v3_1x.crop((cell_size, 0, cell_size * 2, cell_size))
    back = v3_1x.crop((cell_size * 2, 0, cell_size * 3, cell_size))

    defs = [
        ("stand_front", "正面待机呼吸", "idle/idle-0.png", False, [
            front,
            _make_hd_breathe(front, cell_size, scale_y=1.018, scale_x=0.992),
            _make_hd_blink(front, cell_size),
            _make_hd_breathe(front, cell_size, scale_y=0.982, scale_x=1.008),
        ]),
        ("idle_left", "侧面待机呼吸", "idle/idle-90.png", False, [
            side,
            _make_hd_breathe(side, cell_size, scale_y=1.018, scale_x=0.992),
            _make_hd_blink(side, cell_size),
            _make_hd_breathe(side, cell_size, scale_y=0.982, scale_x=1.008),
        ]),
        ("stand_back", "背面待机呼吸", "idle/idle-180.png", True, [
            back,
            _make_hd_breathe(back, cell_size, scale_y=1.018, scale_x=0.992),
            _make_hd_breathe(back, cell_size, scale_y=1.008, scale_x=1.008),
            _make_hd_breathe(back, cell_size, scale_y=0.982, scale_x=1.008),
        ]),
    ]
    meta: dict[str, dict[str, Any]] = {}
    for akey, alabel, rel, is_back, frames in defs:
        strip = Image.new("RGBA", (len(frames) * cell_size, cell_size), (0, 0, 0, 0))
        for i, fr in enumerate(frames):
            strip.paste(fr, (i * cell_size, 0))
        dst = os.path.join(out_dir, "strips", rel.replace("/", os.sep))
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        strip.save(dst)
        adir = os.path.join(out_dir, akey)
        os.makedirs(adir, exist_ok=True)
        save_hd_qa_strip(strip, os.path.join(adir, f"{akey}_qa.png"), cell_size=cell_size, foot_y=foot_y)
        entry: dict[str, Any] = {"label": alabel, "frame_count": len(frames), "fps": 6, "strip": rel}
        if is_back:
            entry["back"] = True
        meta[akey] = entry
        print(f"[idle:hd] Built {akey:12s} (4f) -> {dst}", flush=True)
    return meta


def _hd_dynamic_action_specs() -> dict[str, dict[str, Any]]:
    common_hd_front = (
        "【高保真高清 2D 平涂矢量细线稿规范（严禁像素画、严禁锯齿马赛克！）】\n"
        "- 必须 100% 保持 {ANCHOR} 的骨架头身比、造型比例与光滑清晰深棕黑细线稿（#231F20）；\n"
        "- 6 色纯平语义色块（无渐变/腮红/衣服/头发/武器/光效/地面阴影，中性 SFW）：天蓝头与双耳 #66B8FF、亮黄脸 #FFE680 + 纯黑圆豆眼、"
        "薄荷绿上身与双臂 #70D888、粉红双手 #FF77CC、薰衣草紫骨盆双腿 #C288FF、钴蓝脚掌末端 #3D62D6；\n"
        "- 100% 纯白背景 #FFFFFF，无网格线、无编号、无文字、无投影。"
    )
    common_hd_back = (
        "【背面 180° 光滑亮红细线稿铁律（严禁像素画、严禁黑边、严禁画脸！）】\n"
        "- 全部格均为纯背面朝上：**整颗后脑勺与双耳全部为天蓝色 #66B8FF（严禁画亮黄色脸部或眼睛！）**；\n"
        "- 全部轮廓与内部线必须使用**光滑清晰亮红色细线稿 #E60000**（严禁画成黑色线稿！）；\n"
        "- 100% 保持 {ANCHOR} 的骨架体型与 6 色纯平语义色块（天蓝头/薄荷绿背臂/粉红手/薰衣草紫腿/钴蓝脚）；\n"
        "- 100% 纯白背景 #FFFFFF，无网格线、无编号、无文字、无投影。"
    )
    return {
        "walk_down": {
            "label": "步行·正面", "rel": "walk/walk-0.png", "view": "front", "is_back": False, "fps": 8,
            "cols": 3, "rows": 3, "ratio": "1:1", "dual_anchor": False, "slots": [1, 2, 3, 4, 5, 6],
            "prompt": (
                "严格按照 {ANCHOR} 的 3列×3行 隐形等距正方形网格布局、骨架比例与脚底水平基准线，"
                "并以 {V3} 最左侧的【正面 0° 高清 2D 语义素体】为唯一外观，绘制 6 帧【正面 0°·原地步行循环】高清 2D 动画序列图。\n"
                "- 格1 (r1c1)：100% 保持 {ANCHOR} 站立锚点不变（身高与线宽尺标）。\n"
                "- 格2–7 (r1c2..r3c1 共 6 帧)：流畅对称的 6 帧正面步行循环（左右双腿交替抬步迈出、双手前后轻摆、格5–7 为格2–4 精确左右镜像，格7无缝衔接格2）。\n"
                "- **格8 (r3c2) 与 格9 (r3c3) 必须保持 100% 纯白完全留空！**\n"
                + common_hd_front
            ),
        },
        "walk_left": {
            "label": "步行·侧面", "rel": "walk/walk-90.png", "view": "side", "is_back": False, "fps": 8,
            "cols": 3, "rows": 3, "ratio": "1:1", "dual_anchor": False, "slots": [1, 2, 3, 4, 5, 6],
            "prompt": (
                "严格按照 {ANCHOR} 的 3列×3行 隐形等距正方形网格布局、骨架比例与脚底水平基准线，"
                "并以 {V3} 中间的【朝左侧面 90° 高清 2D 语义素体】为唯一外观，绘制 6 帧【朝左侧面 90°·原地步行循环】高清 2D 动画序列图。\n"
                "- 格1 (r1c1)：100% 保持 {ANCHOR} 站立锚点不变（尺标）。\n"
                "- 格2–7 (r1c2..r3c1 共 6 帧)：流畅的朝左侧面 6 帧步行循环（近远双腿清晰前后交替跨步、粉红双手交替前后摆动，全程朝左不翻转，格7无缝衔接格2）。\n"
                "- **格8 (r3c2) 与 格9 (r3c3) 必须保持 100% 纯白完全留空！**\n"
                + common_hd_front
            ),
        },
        "walk_up": {
            "label": "步行·背面", "rel": "walk/walk-180.png", "view": "back", "is_back": True, "fps": 8,
            "cols": 3, "rows": 3, "ratio": "1:1", "dual_anchor": False, "slots": [1, 2, 3, 4, 5, 6],
            "prompt": (
                "严格按照 {ANCHOR} 的 3列×3行 隐形等距正方形网格布局、骨架比例与脚底水平基准线，"
                "并以 {V3} 最右侧的【背面 180° 红线高清 2D 语义素体】为唯一外观，绘制 6 帧【纯背面 180°·原地步行循环】高清 2D 动画序列图。\n"
                "- 格1 (r1c1)：100% 保持 {ANCHOR} 背面红线锚点不变（尺标）。\n"
                "- 格2–7 (r1c2..r3c1 共 6 帧)：左右对称交替的 6 帧背面步行循环（左右双腿交替微抬迈步、双臂轻摆、格5–7 为格2–4 精确左右镜像，格7无缝衔接格2）。\n"
                "- **格8 (r3c2) 与 格9 (r3c3) 必须保持 100% 纯白完全留空！**\n"
                + common_hd_back
            ),
        },
        "run_left": {
            "label": "奔跑·侧面", "rel": "run/run-90.png", "view": "side", "is_back": False, "fps": 10,
            "cols": 3, "rows": 3, "ratio": "1:1", "dual_anchor": False, "slots": [1, 2, 3, 4, 5, 6],
            "prompt": (
                "严格按照 {ANCHOR} 的 3列×3行 隐形等距正方形网格布局、骨架比例与脚底水平基准线，"
                "并以 {V3} 中间的【朝左侧面 90° 高清 2D 语义素体】为唯一外观，绘制 6 帧【朝左侧面 90°·原地轻快奔跑循环】高清 2D 动画序列图。\n"
                "- 格1 (r1c1)：100% 保持 {ANCHOR} 站立锚点不变（尺标）。\n"
                "- 格2–7 (r1c2..r3c1 共 6 帧)：朝左轻快奔跑循环（身体微前倾、双腿大步交替迈开含轻盈腾空帧、粉红双手前后有力摆动，全程朝左不翻转，格7无缝衔接格2）。\n"
                "- **格8 (r3c2) 与 格9 (r3c3) 必须保持 100% 纯白完全留空！**\n"
                + common_hd_front
            ),
        },
        "attack_left": {
            "label": "徒手攻击·侧面", "rel": "attack/attack-90.png", "view": "side", "is_back": False, "fps": 10,
            "cols": 3, "rows": 2, "ratio": "3:2", "dual_anchor": True, "slots": [0, 1, 2, 3, 4, 5],
            "prompt": (
                "严格按照 {ANCHOR} 的 3列×2行 隐形等距正方形网格布局、骨架比例与脚底水平基准线，"
                "并以 {V3} 中间的【朝左侧面 90° 高清 2D 语义素体】为唯一外观，绘制 6 帧【朝左侧面 90°·原地徒手直拳攻击】高清 2D 动画序列图（纯空手素体严禁武器/特效！）。\n"
                "- 格1 (r1c1) 与 格6 (r2c3)：100% 保持 {ANCHOR} 站立锚点不变。\n"
                "- 格2 (r1c2·蓄力拉手) → 格3 (r1c3·爆发前击峰值，粉红手向正左前方全力挥拳) → 格4 (r2c1·出拳顿挫定格) → 格5 (r2c2·收手回正衔接格6)。\n"
                + common_hd_front
            ),
        },
        "hurt": {
            "label": "受击·侧面", "rel": "hurt/hurt-90.png", "view": "side", "is_back": False, "fps": 10,
            "cols": 3, "rows": 2, "ratio": "3:2", "dual_anchor": True, "slots": [0, 1, 2, 3, 4, 5],
            "prompt": (
                "严格按照 {ANCHOR} 的 3列×2行 隐形等距正方形网格布局、骨架比例与脚底水平基准线，"
                "并以 {V3} 中间的【朝左侧面 90° 高清 2D 语义素体】为唯一外观，绘制 6 帧【朝左侧面 90°·原地受击后仰震退并回正】高清 2D 动画序列图（严禁血迹/火花/阴影！）。\n"
                "- 格1 (r1c1) 与 格6 (r2c3)：100% 保持 {ANCHOR} 站立锚点不变。\n"
                "- 格2 (r1c2·受击冲击向右后仰) → 格3 (r1c3·后仰约 22° 峰值) → 格4 (r2c1·落地缓冲稳住重心) → 格5 (r2c2·起身回正衔接格6)。\n"
                + common_hd_front
            ),
        },
        "downed": {
            "label": "倒地·侧面", "rel": "downed/downed-90.png", "view": "side", "is_back": False, "fps": 10,
            "cols": 3, "rows": 2, "ratio": "3:2", "dual_anchor": False, "slots": [0, 1, 2, 3, 4, 5],
            "prompt": (
                "严格按照 {ANCHOR} 的 3列×2行 隐形等距正方形网格布局、骨架比例与脚底水平基准线，"
                "并以 {V3} 中间的【朝左侧面 90° 高清 2D 语义素体】为唯一外观，绘制 6 帧【朝左侧面 90°·受重创向右后方仰倒平躺倒地】高清 2D 动画序列图（严禁血迹/晕眩星星/阴影！）。\n"
                "【物理方向铁律（严禁头脚翻转！）】\n"
                "- 格1 (r1c1)：100% 保持 {ANCHOR} 站立锚点不变。\n"
                "- 角色面向左方受重击 → 向右后方仰倒 → 平躺后**天蓝头部与亮黄脸恒在格子右侧，薄荷绿躯干居中，薰衣草紫双腿与钴蓝脚掌恒在格子左侧**！\n"
                "- 格2 (r1c2·失衡后仰) → 格3 (r1c3·向后坐塌 45°) → 格4 (r2c1·臀背着地倒下) → 格5 (r2c2·仰躺落地弹震，头右脚左) → 格6 (r2c3·贴平地面基准线闭眼昏迷静止，头右脚左)。\n"
                + common_hd_front
            ),
        },
    }


def _extract_hd_calibrated_strip(
    act: str,
    cfg: dict[str, Any],
    raw_path: str,
    v3_1x: Image.Image,
    cell_size: int,
    stand_h: int,
    foot_y: int,
    out_dir: str,
) -> dict[str, Any]:
    rgb = np.array(Image.open(raw_path).convert("RGB"))
    H, W, _ = rgb.shape
    cols, rows = cfg["cols"], cfg["rows"]
    is_back = bool(cfg["is_back"])
    vidx = {"front": 0, "side": 1, "back": 2}[cfg["view"]]
    anc_cell = v3_1x.crop((vidx * cell_size, 0, (vidx + 1) * cell_size, cell_size))

    cell_hi_w, cell_hi_h = W / float(cols), H / float(rows)
    rgba0 = remove_white_bg_smooth(rgb[: int(round(cell_hi_h)), : int(round(cell_hi_w))], is_back=is_back)
    m0 = rgba0[:, :, 3] > 24
    vy0 = np.where(m0.sum(axis=1) >= 8)[0]
    if len(vy0):
        slot0_y0, slot0_y1 = int(vy0.min()), int(vy0.max())
        slot0_hi_h = slot0_y1 - slot0_y0 + 1
        scale = stand_h / float(slot0_hi_h)
        slot0_foot_rel = slot0_y1
        print(f"[extract:hd:{act}] raw={W}x{H}, slot0 hi_h={slot0_hi_h} -> scale={scale:.4f}", flush=True)
    else:
        scale = cell_size / cell_hi_h
        slot0_foot_rel = int(round(cell_hi_h * 0.87))

    pad_margin = max(4, int(round(8 * cell_size / 256.0)))
    min_run = max(3, int(round(6 * cell_size / 256.0)))
    max_jump = max(4, int(round(14 * cell_size / 256.0)))
    downed_bounce = max(1, int(round(4 * cell_size / 256.0)))

    frames: list[Image.Image] = []
    slots = cfg["slots"]
    for idx_in_strip, slot in enumerate(slots):
        if slot == 0 or (cfg["dual_anchor"] and idx_in_strip == len(slots) - 1):
            frames.append(anc_cell.copy())
            continue
        sr, sc = divmod(slot, cols)
        y_c0, y_c1 = int(round(sr * cell_hi_h)), int(round((sr + 1) * cell_hi_h))
        x_c0, x_c1 = int(round(sc * cell_hi_w)), int(round((sc + 1) * cell_hi_w))
        cell_rgba = remove_white_bg_smooth(rgb[y_c0:y_c1, x_c0:x_c1], is_back=is_back)
        m = cell_rgba[:, :, 3] > 24
        vy = np.where(m.sum(axis=1) >= min_run)[0]
        vx = np.where(m.sum(axis=0) >= min_run)[0]
        if len(vy) == 0 or len(vx) == 0:
            frames.append(Image.new("RGBA", (cell_size, cell_size), (0, 0, 0, 0)))
            continue
        sy0, sy1 = int(vy.min()), int(vy.max())
        sx0, sx1 = int(vx.min()), int(vx.max())
        crop = Image.fromarray(cell_rgba[sy0 : sy1 + 1, sx0 : sx1 + 1], "RGBA")
        nw = max(1, int(round(crop.size[0] * scale)))
        nh = max(1, int(round(crop.size[1] * scale)))
        max_dim = cell_size - pad_margin
        if nw > max_dim:
            fit_r = max_dim / float(nw)
            nw = max_dim
            nh = max(1, int(round(nh * fit_r)))
        if nh > max_dim:
            fit_r = max_dim / float(nh)
            nh = max_dim
            nw = max(1, int(round(nw * fit_r)))
        resized = crop.resize((nw, nh), Image.LANCZOS)

        cur_foot_y = foot_y
        if act == "run_left":
            y_off = int(round((sy1 - slot0_foot_rel) * scale))
            if y_off < -max(2, int(round(4 * cell_size / 256.0))):
                cur_foot_y = max(foot_y - max_jump, foot_y + y_off)
        elif act == "downed" and idx_in_strip in (3, 4):
            cur_foot_y = foot_y - downed_bounce

        out_c = Image.new("RGBA", (cell_size, cell_size), (0, 0, 0, 0))
        dx = max(4, min(cell_size - nw - 4, (cell_size - nw) // 2))
        dy = max(4, min(cell_size - nh - 2, cur_foot_y - nh + 1))
        out_c.alpha_composite(resized, (dx, dy))
        frames.append(out_c)

    strip = Image.new("RGBA", (len(frames) * cell_size, cell_size), (0, 0, 0, 0))
    for i, fr in enumerate(frames):
        strip.paste(fr, (i * cell_size, 0))
    dst = os.path.join(out_dir, "strips", cfg["rel"].replace("/", os.sep))
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    strip.save(dst)
    adir = os.path.join(out_dir, act)
    os.makedirs(adir, exist_ok=True)
    save_hd_qa_strip(strip, os.path.join(adir, f"{act}_qa.png"), cell_size=cell_size, foot_y=foot_y)
    entry: dict[str, Any] = {"label": cfg["label"], "frame_count": len(frames), "fps": cfg["fps"], "strip": cfg["rel"]}
    if is_back:
        entry["back"] = True
    print(f"[extract:hd:{act}] {len(frames)}f -> {dst}", flush=True)
    return entry


def generate_hd_dynamic_actions(
    skeleton_id: str,
    v3_1x: Image.Image,
    cell_size: int,
    stand_h: int,
    foot_y: int,
    action_names: list[str],
    out_dir: str,
    group_name: str = "",
    project_uuid: str = "",
    max_workers: int = 4,
    dry_run: bool = False,
    repostprocess: bool = False,
) -> dict[str, dict[str, Any]]:
    specs = _hd_dynamic_action_specs()
    selected = [a for a in action_names if a in specs]
    if not selected:
        return {}

    cw = int(round(cell_size * 1.25))  # 320px safe-margin cell for 256px
    if dry_run:
        print(
            f"[dry-run] Would generate {len(selected)} HD dynamic action(s) {selected} "
            f"(cell={cell_size}x{cell_size}, anchor_cell={cw}px, stand_h={stand_h}px, footY={foot_y})",
            flush=True,
        )
        return {}

    v3_dir = os.path.join(out_dir, "3view")
    v3_white = os.path.join(v3_dir, f"{skeleton_id}_3view_white.png")
    if not os.path.exists(v3_white):
        os.makedirs(v3_dir, exist_ok=True)
        wbg = Image.new("RGBA", v3_1x.size, (255, 255, 255, 255))
        wbg.alpha_composite(v3_1x)
        wbg.convert("RGB").resize((cell_size * 3 * 2, cell_size * 2), Image.LANCZOS).save(v3_white)

    pflag = ["-p", project_uuid] if project_uuid else []
    if not repostprocess:
        gid = _ensure_group(group_name or f"素体骨架-{skeleton_id}", project_uuid=project_uuid)
        up_v3 = _parse_last_json(
            _run_cli(["libtv", "upload", f"{skeleton_id}_3view_white", "-f", v3_white, *pflag, "-g", gid, "-t", "image", "--x", "40", "--y", "400"])
        )
        v3_nid = up_v3["nodeKey"]

        jobs = []
        pad = (cw - cell_size) // 2
        for idx, act in enumerate(selected):
            cfg = specs[act]
            adir = os.path.join(out_dir, act)
            os.makedirs(adir, exist_ok=True)
            vidx = {"front": 0, "side": 1, "back": 2}[cfg["view"]]
            anc = v3_1x.crop((vidx * cell_size, 0, (vidx + 1) * cell_size, cell_size))
            plate = Image.new("RGBA", (cfg["cols"] * cw, cfg["rows"] * cw), (255, 255, 255, 255))
            plate.alpha_composite(anc, (pad, pad))
            if cfg["dual_anchor"]:
                plate.alpha_composite(anc, ((cfg["cols"] - 1) * cw + pad, (cfg["rows"] - 1) * cw + pad))
            anc_path = os.path.join(adir, f"{act}_anchor.png")
            plate.convert("RGB").save(anc_path)

            y_pos = 760 + idx * 420
            up_anc = _parse_last_json(
                _run_cli(["libtv", "upload", f"anc_hd_{skeleton_id}_{act}", "-f", anc_path, *pflag, "-g", gid, "-t", "image", "--x", "40", "--y", str(y_pos)])
            )
            anc_nid = up_anc["nodeKey"]
            prompt = cfg["prompt"].replace("{ANCHOR}", f"{{{{Node {anc_nid}}}}}").replace("{V3}", f"{{{{Node {v3_nid}}}}}")
            created = _parse_last_json(
                _run_cli([
                    "libtv", "node", "--x", "520", "--y", str(y_pos), "create", f"{skeleton_id}_{act}_hd_v1", *pflag, "-g", gid, "-t", "image",
                    "--left", v3_nid, "--left", anc_nid, "--prompt", prompt,
                    "-s", "model=General Image 3", "-s", "modeType=image2image", "-s", f"ratio={cfg['ratio']}",
                    "-s", "resolution=2K", "-s", "thinking=HIGH", "-s", "outputType=png",
                ])
            )
            nid = created.get("newNodeKey") or created.get("nodeKey")
            jobs.append((act, nid, gid, os.path.join(adir, f"{act}_raw.png")))
            print(f"[queue:hd] {act:12s} -> {nid}", flush=True)

        def _run_one(j: tuple[str, str, str, str]) -> None:
            act_, nid_, g_, rpath_ = j
            _run_cli(["libtv", "node", nid_, *pflag, "-g", g_, "--run"])
            info = _parse_last_json(_run_cli(["libtv", "node", nid_, *pflag, "-g", g_]))
            urllib.request.urlretrieve(_extract_output_url(info), rpath_)
            print(f"[done-gen:hd] {act_:12s} -> {rpath_}", flush=True)

        with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, max_workers)) as ex:
            for f in concurrent.futures.as_completed([ex.submit(_run_one, j) for j in jobs]):
                f.result()

    out_meta: dict[str, dict[str, Any]] = {}
    for act in selected:
        raw_path = os.path.join(out_dir, act, f"{act}_raw.png")
        out_meta[act] = _extract_hd_calibrated_strip(act, specs[act], raw_path, v3_1x, cell_size, stand_h, foot_y, out_dir)
    return out_meta


# ---------------------------------------------------------------------------
# QA Gate + Auto-Install + Preview Rebuild
# ---------------------------------------------------------------------------

def run_qa_gate(
    strips_dir: str,
    actions_meta: dict[str, dict[str, Any]],
    cell_size: int = 64,
    render_style: str = "pixel",
) -> tuple[int, int]:
    chk = os.path.join(SCRIPTS_DIR, "check_sequence_order.py")
    scale_f = cell_size / 64.0
    is_hd = render_style == "hd" or cell_size >= 128

    def _sc(v: int) -> str:
        return str(max(1, int(round(v * scale_f)))) if is_hd else str(v)

    passed, failed = 0, 0
    for akey, info in actions_meta.items():
        spath = os.path.join(strips_dir, info["strip"].replace("/", os.sep))
        cmd = [sys.executable, chk, spath, "--cell-w", str(cell_size), "--cell-h", str(cell_size)]
        if is_hd:
            cmd.extend(["--dup-thresh", str(max(6, int(round(6 * scale_f))))])
        if info.get("back"):
            cmd.append("--back")
        if akey in ("attack_left", "hurt", "downed"):
            cmd.append("--no-loop")
        if akey == "downed":
            cmd.extend(["--mode", "no-flip", "--max-foot-drift", _sc(2)])
        elif akey.startswith("stand_") or akey.startswith("idle") or akey.endswith("_idle"):
            cmd.extend(["--max-height-delta", _sc(3), "--max-foot-drift", _sc(1)])
        elif akey == "hurt":
            cmd.extend(["--max-height-delta", _sc(8), "--max-foot-drift", _sc(2)])
        elif "run" in akey:
            cmd.extend(["--max-height-delta", _sc(6), "--max-foot-drift", _sc(4)])
        else:
            cmd.extend(["--max-height-delta", _sc(6), "--max-foot-drift", _sc(2)])
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
        if proc.returncode == 0:
            passed += 1
            print(f"[QA PASS] {akey:14s} ({info['frame_count']}f)", flush=True)
        else:
            failed += 1
            print(f"[QA FAIL] {akey:14s}\n{proc.stdout.strip()}", flush=True)
    return passed, failed


def install_skeleton_library(
    skeleton_id: str,
    label: str,
    src_path: str,
    out_dir: str,
    v3_1x: Image.Image,
    stand_h: int,
    actions_meta: dict[str, dict[str, Any]],
    style_desc: str = "",
    cell_size: int = 64,
    foot_y: int = 62,
    render_style: str = "pixel",
) -> str:
    """Install strips, 3-view, combined sheet, source archive, preset JSON, and rebuild preview.html."""
    is_hd = render_style == "hd" or cell_size >= 128
    dst_res = os.path.join(SKILL_DIR, "resources", skeleton_id)
    dst_strips = os.path.join(dst_res, "strips")
    dst_3view = os.path.join(dst_res, "3view")
    os.makedirs(dst_3view, exist_ok=True)
    os.makedirs(os.path.join(SKILL_DIR, "resources", "source"), exist_ok=True)

    # Archive source reference
    default_src_rel = ""
    if os.path.isfile(src_path):
        ext = os.path.splitext(src_path)[1].lower()
        if ext in (".jfif", ".jpeg"):
            ext = ".jpg"
        default_src_rel = f"resources/source/{skeleton_id}_ref{ext}"
        dst_src = os.path.join(SKILL_DIR, default_src_rel.replace("/", os.sep))
        if ext == ".jpg":
            Image.open(src_path).convert("RGB").save(dst_src, quality=95)
        else:
            shutil.copy2(src_path, dst_src)
    else:
        default_src_rel = f"resources/source/{skeleton_id}_ref.png"
        resample = Image.LANCZOS if is_hd else Image.NEAREST
        scale_src = 1 if is_hd else 4
        v3_1x.resize((v3_1x.size[0] * scale_src, v3_1x.size[1] * scale_src), resample).save(
            os.path.join(SKILL_DIR, default_src_rel.replace("/", os.sep))
        )

    # Save 3-view anchors
    v3_rel = f"resources/{skeleton_id}/3view/{skeleton_id}_3view_1x.png"
    v3_1x.save(os.path.join(SKILL_DIR, v3_rel.replace("/", os.sep)))
    if is_hd:
        wbg = Image.new("RGBA", v3_1x.size, (255, 255, 255, 255))
        wbg.alpha_composite(v3_1x)
        wbg.convert("RGB").resize((v3_1x.size[0] * 2, v3_1x.size[1] * 2), Image.LANCZOS).save(
            os.path.join(dst_3view, f"{skeleton_id}_3view_white.png")
        )
    else:
        v3_8x = v3_1x.resize((v3_1x.size[0] * 8, v3_1x.size[1] * 8), Image.NEAREST)
        v3_8x.save(os.path.join(dst_3view, f"{skeleton_id}_3view_8x_rgba.png"))
        wbg = Image.new("RGBA", v3_8x.size, (255, 255, 255, 255))
        wbg.alpha_composite(v3_8x)
        wbg.convert("RGB").save(os.path.join(dst_3view, f"{skeleton_id}_3view_8x_white.png"))

    # Copy all strips & build combined sheet + QA previews
    rows_im = []
    for akey, info in actions_meta.items():
        rel = info["strip"]
        sp = os.path.join(out_dir, "strips", rel.replace("/", os.sep))
        dp = os.path.join(dst_strips, rel.replace("/", os.sep))
        os.makedirs(os.path.dirname(dp), exist_ok=True)
        shutil.copy2(sp, dp)
        rows_im.append(Image.open(dp).convert("RGBA"))

    if rows_im:
        max_w = max(im.size[0] for im in rows_im)
        sheet = Image.new("RGBA", (max_w, len(rows_im) * cell_size), (0, 0, 0, 0))
        for r, im in enumerate(rows_im):
            sheet.paste(im, (0, r * cell_size))
        sheet.save(os.path.join(dst_res, f"{skeleton_id}_mannequin_sheet.png"))
        for tag, bgc in (("qa_light", (240, 242, 246)), ("qa_dark", (24, 28, 43))):
            bg = Image.new("RGBA", sheet.size, (*bgc, 255))
            bg.alpha_composite(sheet)
            if is_hd:
                qa_im = bg.convert("RGB").resize((max(1, sheet.size[0] // 2), max(1, sheet.size[1] // 2)), Image.LANCZOS)
            else:
                qa_im = bg.convert("RGB").resize((sheet.size[0] * 3, sheet.size[1] * 3), Image.NEAREST)
            qa_im.save(os.path.join(dst_res, f"{skeleton_id}_mannequin_{tag}.png"))

    # Build groups & aliases automatically from installed action keys
    akeys = list(actions_meta.keys())
    groups: dict[str, list[str]] = {
        "core": [k for k in ("idle_left", "run_left", "attack_left", "hurt", "downed") if k in actions_meta],
        "idle": [k for k in akeys if "idle" in k or k.startswith("stand_")],
        "movement": [k for k in akeys if any(t in k for t in ("idle", "stand_", "walk", "run"))],
        "combat": [k for k in ("idle_left", "attack_left", "hurt", "downed") if k in actions_meta],
        "base": akeys,
    }
    aliases: dict[str, str] = {}
    for alias, target in (
        ("idle", "idle_left"), ("idle_down", "stand_front"), ("idle_side", "idle_left"),
        ("idle_up", "stand_back"), ("walk", "walk_down"), ("run", "run_left"), ("attack", "attack_left"),
    ):
        if target in actions_meta:
            aliases[alias] = target
    for k, info in actions_meta.items():
        stem = os.path.splitext(os.path.basename(info["strip"]))[0]
        if stem != k:
            aliases[stem] = k

    default_ref = "idle_left" if "idle_left" in actions_meta else akeys[0]
    if style_desc:
        auto_style = style_desc
    elif is_hd:
        auto_style = (
            f"高保真高清 2D 矢量级流畅细线稿区块化语义色块素体（{label}，严禁像素画、严禁锯齿！"
            f"{cell_size}×{cell_size} 单格、站立身高 {stand_h}px、footY={foot_y}；"
            f"天蓝头 #66B8FF、正/侧面亮黄脸 #FFE680 + 纯黑圆豆眼、薄荷绿上身双臂 #70D888、粉红双手 #FF77CC、"
            f"薰衣草紫骨盆双腿 #C288FF、钴蓝双脚 #3D62D6；正/侧面光滑深棕黑细线稿 #231F20，"
            f"背面光滑亮红细线稿 #E60000 且整颗后脑勺全为天蓝严禁画脸；纯平填色、SFW 中性绝对不漏点）"
        )
    else:
        auto_style = (
            f"自定义区块化语义色块素体小人（{label}，站立身高 {stand_h}px，天蓝头 #66B8FF、正/侧面亮黄脸 #FFE680 + 纯黑像素眼、"
            f"薄荷绿上身双臂 #70D888、粉红双手 #FF77CC、薰衣草紫骨盆双腿 #C288FF、钴蓝双脚 #3D62D6；"
            f"正/侧面 1px 纯黑 #000000 描边，背面 1px 亮红 #E60000 描边且整颗后脑勺全为天蓝严禁画脸；纯平填色、SFW 中性绝对不漏点）"
        )
    preset_obj: dict[str, Any] = {
        "preset_id": skeleton_id,
        "name": skeleton_id,
        "label": label,
    }
    if is_hd:
        preset_obj["render_style"] = "hd"
        preset_obj["foot_y"] = foot_y
    preset_obj.update({
        "default_src": default_src_rel,
        "bundled_cache": f"resources/{skeleton_id}",
        "three_view": v3_rel,
        "default_ref_action": default_ref,
        "style_desc": auto_style,
        "grid": {"cell_width": cell_size, "cell_height": cell_size, "cols": 6, "rows": len(akeys)},
        "groups": {gk: gv for gk, gv in groups.items() if gv},
        "actions": actions_meta,
        "aliases": aliases,
    })
    preset_path = os.path.join(SKILL_DIR, "presets", f"{skeleton_id}.json")
    with open(preset_path, "w", encoding="utf-8") as f:
        json.dump(preset_obj, f, ensure_ascii=False, indent=2)
        f.write("\n")

    print(f"[install] Registered skeleton '{skeleton_id}' ({len(akeys)} actions, style={render_style}, {cell_size}px) -> {preset_path}", flush=True)
    return preset_path


# ---------------------------------------------------------------------------
# Entry Point called by `sprite_to_mannequin.py init-skeleton`
# ---------------------------------------------------------------------------

def run_init_skeleton(args: Any) -> None:
    skeleton_id = args.skeleton.strip()
    src_path = os.path.abspath(args.src)
    if not os.path.exists(src_path):
        raise FileNotFoundError(f"Source path not found: {src_path}")

    render_style = (getattr(args, "render_style", "pixel") or "pixel").strip().lower()
    req_cell = int(getattr(args, "cell_size", 0) or 0)
    cell_size = req_cell if req_cell > 0 else (256 if render_style == "hd" else 64)
    foot_y = (cell_size - max(2, int(round(cell_size * 0.04)))) if render_style == "hd" else 62

    mode = detect_source_mode(src_path) if args.mode == "auto" else args.mode
    out_dir = os.path.abspath(args.out_dir or os.path.join("gen", "mannequin", f"init_{skeleton_id}"))
    os.makedirs(out_dir, exist_ok=True)
    default_label = (
        f"{cell_size}px 高保真2D自定义素体 ({skeleton_id})"
        if render_style == "hd"
        else f"64px 自定义素体 ({skeleton_id})"
    )
    label = args.label or default_label

    print(
        f"[init-skeleton] id={skeleton_id} | style={render_style} | cell={cell_size}px | footY={foot_y} "
        f"| mode={mode} | src={src_path} | out={out_dir}",
        flush=True,
    )

    actions_meta: dict[str, dict[str, Any]] = {}
    if render_style == "hd":
        if mode == "aseprite":
            raise ValueError("--render-style hd expects an illustration/turnaround image, not a pixel .aseprite folder.")
        v3_1x, stand_h = build_hd_3view_anchor(
            skeleton_id=skeleton_id, src_path=src_path, out_dir=out_dir,
            cell_size=cell_size, target_height=args.target_height, foot_y=foot_y,
            group_name=args.group, project_uuid=args.project,
            dry_run=args.dry_run, repostprocess=args.repostprocess,
        )
        if not args.dry_run:
            actions_meta.update(build_hd_programmatic_idles(v3_1x, out_dir, cell_size=cell_size, foot_y=foot_y))
        dyn_list = ["walk_down", "walk_left", "walk_up", "run_left"]
        if not args.skip_combat:
            dyn_list.extend(["attack_left", "hurt", "downed"])
        dyn_meta = generate_hd_dynamic_actions(
            skeleton_id=skeleton_id, v3_1x=v3_1x, cell_size=cell_size, stand_h=stand_h, foot_y=foot_y,
            action_names=dyn_list, out_dir=out_dir, group_name=args.group, project_uuid=args.project,
            max_workers=args.max_workers, dry_run=args.dry_run, repostprocess=args.repostprocess,
        )
        actions_meta.update(dyn_meta)
    elif mode == "aseprite":
        ase_actions, v3_1x = convert_aseprite_folder(src_path, out_dir)
        actions_meta.update(ase_actions)
        # Measure standing height from front/side anchor
        arr0 = np.array(v3_1x.crop((0, 0, 64, 64)))
        ys0 = np.where(arr0[:, :, 3] > 0)[0]
        stand_h = int(ys0.max() - ys0.min() + 1) if len(ys0) else 42
        if not args.skip_combat:
            combat_meta = generate_dynamic_actions(
                skeleton_id=skeleton_id, v3_1x=v3_1x, stand_h=stand_h,
                action_names=["attack_left", "hurt", "downed"],
                out_dir=out_dir, group_name=args.group, project_uuid=args.project,
                max_workers=args.max_workers, dry_run=args.dry_run, repostprocess=args.repostprocess,
            )
            actions_meta.update(combat_meta)
    else:
        v3_1x, stand_h = build_3view_anchor(
            skeleton_id=skeleton_id, src_path=src_path, mode=mode, out_dir=out_dir,
            target_height=args.target_height, group_name=args.group, project_uuid=args.project,
            dry_run=args.dry_run, repostprocess=args.repostprocess,
        )
        v3_dir = os.path.join(out_dir, "3view")
        os.makedirs(v3_dir, exist_ok=True)
        v3_1x.save(os.path.join(v3_dir, f"{skeleton_id}_3view_1x.png"))
        if not args.dry_run:
            actions_meta.update(build_programmatic_idles(v3_1x, out_dir, stand_h=stand_h))
        dyn_list = ["walk_down", "walk_left", "walk_up", "run_left"]
        if not args.skip_combat:
            dyn_list.extend(["attack_left", "hurt", "downed"])
        dyn_meta = generate_dynamic_actions(
            skeleton_id=skeleton_id, v3_1x=v3_1x, stand_h=stand_h,
            action_names=dyn_list, out_dir=out_dir, group_name=args.group, project_uuid=args.project,
            max_workers=args.max_workers, dry_run=args.dry_run, repostprocess=args.repostprocess,
        )
        actions_meta.update(dyn_meta)

    if args.dry_run:
        print(
            f"[dry-run] Plan complete for skeleton '{skeleton_id}' "
            f"(style={render_style}, cell={cell_size}px, mode={mode}, stand_h={stand_h}px)."
        )
        return

    passed, failed = run_qa_gate(
        os.path.join(out_dir, "strips"), actions_meta, cell_size=cell_size, render_style=render_style
    )
    print(f"[QA Summary] {passed} PASS / {failed} FAIL (total {len(actions_meta)} actions)", flush=True)

    if args.no_install:
        print(f"[done] Staging complete (not installed due to --no-install): {out_dir}", flush=True)
        return

    if failed > 0 and not args.force_install:
        raise RuntimeError(
            f"QA gate reported {failed} failure(s); fix staged strips in {out_dir} or pass --force-install to override."
        )

    install_skeleton_library(
        skeleton_id=skeleton_id, label=label, src_path=src_path, out_dir=out_dir,
        v3_1x=v3_1x, stand_h=stand_h, actions_meta=actions_meta, style_desc=args.style_desc,
        cell_size=cell_size, foot_y=foot_y, render_style=render_style,
    )
