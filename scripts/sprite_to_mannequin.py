#!/usr/bin/env python3
"""Mannequin Sprite Library & New-Action Generator CLI (libtv General Image 3).

Subcommands:
  list           List all bundled mannequin actions, groups, and aliases (offline).
  pack           Export selected actions as 1xN strips and assemble a combined sprite sheet (offline, 0 libtv calls).
  new-action     Generate a NEW mannequin action via libtv General Image 3 -> strip PNG + animated GIF for review (staging only).
  commit-action  After user approves the staged strip + GIF, add the action into resources/<preset>/strips/ & preset JSON.
  unpack         Reverse-slice a finished character sprite sheet (using *_sheet.json) into 1x RGBA strips + preview GIFs.
  convert-sheet  Convert a new character sprite sheet into mannequin strips in chunks via libtv General Image 3.

Examples:
  # 1. List available actions & groups
  python .agents/skills/sprite-action-studio/scripts/sprite_to_mannequin.py list

  # 2. Pack multiple actions into strips + complete sprite sheet (offline, instant)
  python .agents/skills/sprite-action-studio/scripts/sprite_to_mannequin.py pack \
    --actions idle_breath,run_down,run_left,attack,hurt,downed --out-dir gen/mannequin/my_sheet

  # 3. Generate a NEW action via General Image 3 -> strip PNG + preview GIF for user review
  python .agents/skills/sprite-action-studio/scripts/sprite_to_mannequin.py new-action \
    --name cast_spell --label "施法咏唱" --frames 6 --fps 8 \
    --desc "朝左斜45度双手举起聚能施法：1-2帧抬手蓄力，3-4帧双手前推释放，5-6帧收势回位，纯素体动作无光效" \
    --out-dir gen/mannequin/staging/cast_spell

  # 4. After user confirms the GIF & strip look good, commit into skill resources & preset
  python .agents/skills/sprite-action-studio/scripts/sprite_to_mannequin.py commit-action \
    --staging gen/mannequin/staging/cast_spell --group combat
"""
from __future__ import annotations

import argparse
import collections
import hashlib
import json
import math
import random
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
import urllib.request
from typing import Any


SKILL_DIR = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))
if SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)
import action_library as library
# Catalog queries only need the standard library.
if __name__ != "__main__" or sys.argv[1:2] not in (["search"], ["list"], ["skeletons"]):
    import numpy as np
    from PIL import Image, ImageDraw
    import red_guide
    import init_skeleton

PRESETS_DIR = os.path.join(SKILL_DIR, "presets")

STYLE_PROMPTS = {
    "semantic": (
        "八方旅人3头身区块化语义色块素体小人（光滑圆头天蓝色 #66B8FF、正/侧面亮黄色 #FFE680 脸部带简洁纯黑 #000000 像素眼睛位置、薄荷绿 #70D888 上躯干与双臂、粉红色 #FF77CC 手掌手腕、薰衣草紫 #C288FF 平角骨盆与分离双腿、钴蓝色 #3D62D6 双脚；正/侧面 1px 纯黑 #000000 描边，背面 1px 亮红 #E60000 描边且整颗后脑勺为天蓝严禁画脸；纯平填色、SFW 中性绝对不漏点）"
    ),
    "smooth": (
        "中性光滑素体小人（浅暖灰米色光滑人偶素体，穿着极简浅灰色无袖紧身背心与平角短裤作为基础打底，绝对不要漏点、绝对不要任何裸露或解剖学私密细节）"
    ),
    "clay": (
        "中性浅灰白陶土素体人偶（光滑无五官、无毛发、无服装褶皱、关节处仅有极简明暗转折，完全无解剖学细节、绝对不漏点）"
    ),
    "wooden": (
        "中性木质关节素体小人（浅暖木色人偶，颈/肩/肘/腰/膝/踝带简洁圆球关节结构，无五官无毛发无衣物，完全无私密细节、绝对不漏点）"
    ),
}

# Exact LibTV aspect-ratio grid presets (cols/rows == ratio)
CHUNK_GRID_PRESETS = [
    (4, 2, 2, "1:1"),
    (6, 3, 2, "3:2"),
    (9, 3, 3, "1:1"),
    (12, 4, 3, "4:3"),
    (16, 4, 4, "1:1"),
    (20, 5, 4, "5:4"),
    (24, 6, 4, "3:2"),
    (25, 5, 5, "1:1"),
    (36, 6, 6, "1:1"),
]


# ---------------------------------------------------------------------------
# Helpers: CLI, LibTV, Preset Loading
# ---------------------------------------------------------------------------

def sha1_file(path: str) -> str:
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def parse_last_json(text: str) -> dict[str, Any]:
    dec = json.JSONDecoder()
    idx = 0
    objs = []
    n = len(text)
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
        raise RuntimeError(f"Failed to parse JSON from output:\n{text[:800]}")
    return objs[-1]


def run_cli(cmd: list[str]) -> str:
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        raise RuntimeError(
            f"Command failed ({proc.returncode}): {' '.join(cmd)}\n"
            f"STDERR: {proc.stderr}\nSTDOUT: {proc.stdout}"
        )
    return proc.stdout


def find_img_url(obj: Any) -> str | None:
    if isinstance(obj, dict):
        u = obj.get("url")
        if isinstance(u, list) and u:
            first = u[0]
            if isinstance(first, str) and first.startswith("http"):
                return first
            if isinstance(first, dict):
                for k in ("url", "imageUrl", "cdnUrl"):
                    if isinstance(first.get(k), str) and first[k].startswith("http"):
                        return first[k]
        elif isinstance(u, str) and u.startswith("http"):
            return u
        for k in ("cdnUrl", "imageUrl"):
            if isinstance(obj.get(k), str) and obj[k].startswith("http"):
                return obj[k]
        for v in obj.values():
            r = find_img_url(v)
            if r:
                return r
    elif isinstance(obj, list):
        for it in obj:
            r = find_img_url(it)
            if r:
                return r
    return None


def ensure_group(group_name: str, project_uuid: str = "") -> str:
    base = ["libtv", "group"]
    pflag = ["-p", project_uuid] if project_uuid else []
    out = run_cli(base + ["list"] + pflag)
    data = parse_last_json(out)
    for g in data.get("groups", []):
        if g.get("name") == group_name or g.get("groupNodeKey") == group_name:
            return g["groupNodeKey"]
    created = parse_last_json(run_cli(base + ["create", group_name] + pflag))
    return created["groupNodeKey"]


def upload_cached(label: str, path: str, group_id: str, cache_path: str, x: int, y: int, project_uuid: str = "") -> str:
    cache: dict[str, str] = {}
    if os.path.exists(cache_path):
        try:
            with open(cache_path, "r", encoding="utf-8") as f:
                cache = json.load(f)
        except Exception:
            cache = {}
    pflag = ["-p", project_uuid] if project_uuid else []
    gflag = ["-g", group_id] if group_id else []
    key = f"{project_uuid or 'cwd'}:{group_id}:{sha1_file(path)}"
    if key in cache:
        nid = cache[key]
        chk = subprocess.run(
            ["libtv", "node", nid] + pflag + gflag,
            capture_output=True, text=True, encoding="utf-8", errors="replace",
        )
        if chk.returncode == 0:
            return nid
    res = parse_last_json(
        run_cli(["libtv", "upload", label] + pflag + gflag + ["--x", str(x), "--y", str(y), "-f", os.path.abspath(path)])
    )
    nid = res["nodeKey"]
    cache[key] = nid
    os.makedirs(os.path.dirname(os.path.abspath(cache_path)), exist_ok=True)
    with open(cache_path, "w", encoding="utf-8") as f:
        json.dump(cache, f, ensure_ascii=False, indent=2)
    return nid


def resolve_strip_rel(action_key: str, ainfo: dict[str, Any]) -> str:
    """Return relative strip path inside strips/ (supports subfolder paths like 'idle/idle-0.png')."""
    return str(ainfo.get("strip") or f"{action_key}.png").replace("\\", "/")


def resolve_strip_path(strips_dir: str, action_key: str, ainfo: dict[str, Any]) -> str:
    rel = resolve_strip_rel(action_key, ainfo)
    p = os.path.join(strips_dir, rel.replace("/", os.sep))
    if os.path.exists(p):
        return p
    pid = os.path.basename(os.path.dirname(strips_dir))
    external = library.library() / library.relative(pid, action_key, rel)
    if external.is_file():
        return str(external)
    return os.path.join(strips_dir, f"{action_key}.png")


def list_available_skeletons() -> list[dict[str, Any]]:
    """Scan presets/*.json and return sorted metadata for all registered mannequin skeletons."""
    items: list[dict[str, Any]] = []
    if not os.path.isdir(PRESETS_DIR):
        return items
    for fn in sorted(os.listdir(PRESETS_DIR)):
        if not fn.endswith(".json"):
            continue
        pid = fn[:-5]
        ppath = os.path.join(PRESETS_DIR, fn)
        try:
            with open(ppath, "r", encoding="utf-8") as f:
                data = library.merge(json.load(f), pid)
        except Exception:
            continue
        grid = data.get("grid") or {}
        actions = data.get("actions") or {}
        bundled_cache = data.get("bundled_cache", f"resources/{pid}")
        strips_dir = os.path.join(resolve_skill_path(bundled_cache), "strips")
        ok_count = sum(1 for k, v in actions.items() if os.path.exists(resolve_strip_path(strips_dir, k, v)))
        items.append({
            "id": data.get("preset_id") or pid,
            "file": fn,
            "label": data.get("label", pid),
            "cell": f"{grid.get('cell_width', 64)}x{grid.get('cell_height', 64)}",
            "actions_total": len(actions),
            "actions_ok": ok_count,
            "bundled_cache": bundled_cache,
            "style_desc": data.get("style_desc", ""),
        })
    return items


def load_preset(preset_name: str) -> tuple[str, dict[str, Any]]:
    preset_path = os.path.join(PRESETS_DIR, f"{preset_name}.json")
    if not os.path.exists(preset_path):
        avail = [s["id"] for s in list_available_skeletons()]
        raise FileNotFoundError(
            f"Skeleton/preset not found: '{preset_name}' ({preset_path}). Available skeletons: {avail}"
        )
    with open(preset_path, "r", encoding="utf-8") as f:
        return preset_path, library.merge(json.load(f), preset_name)


def resolve_skill_path(rel_or_abs: str) -> str:
    if os.path.isabs(rel_or_abs):
        return rel_or_abs
    skill_rel = os.path.join(SKILL_DIR, rel_or_abs)
    return skill_rel if os.path.exists(skill_rel) else rel_or_abs


def flip_strip_cells_x(im: Image.Image, cell_w: int, cell_h: int) -> Image.Image:
    """Horizontally mirror each cell_w x cell_h frame in-place while preserving frame order 0..N-1."""
    n_frames = max(1, im.size[0] // cell_w)
    out = Image.new("RGBA", im.size, (0, 0, 0, 0))
    for i in range(n_frames):
        cell = im.crop((i * cell_w, 0, (i + 1) * cell_w, cell_h))
        out.paste(cell.transpose(Image.FLIP_LEFT_RIGHT), (i * cell_w, 0))
    return out


def expand_pack_requests(
    actions_arg: str,
    flip_arg: str,
    actions_catalog: dict[str, dict[str, Any]],
    action_groups: dict[str, list[str]],
    action_aliases: dict[str, str],
) -> list[tuple[str, str, bool]]:
    """Expand pack --actions (supporting inline ':flip' / ':flipx' suffix) and --flip into
    ordered (req_key, canonical_key, flip_x) tuples.
    - Inline ':flip' allows including both original and mirrored variants in the same sheet
      (e.g. '--actions idle_breath,idle_breath:flip').
    - '--flip a,b' or '--flip all' mirrors matching requested actions in place.
    """
    flip_all = flip_arg.strip().lower() == "all"
    flip_raw_set: set[str] = set()
    flip_canon_set: set[str] = set()
    if flip_arg.strip() and not flip_all:
        for ftok in [t.strip() for t in flip_arg.split(",") if t.strip()]:
            fitems = action_groups[ftok] if ftok in action_groups else [ftok]
            for fi in fitems:
                fcanon = action_aliases.get(fi, fi)
                if fcanon not in actions_catalog:
                    raise ValueError(f"Unknown action/group in --flip: '{fi}'. Run `list` to inspect available names.")
                flip_raw_set.add(fi)
                flip_canon_set.add(fcanon)

    if actions_arg.strip().lower() == "all":
        return [(k, k, flip_all or (k in flip_raw_set) or (k in flip_canon_set)) for k in actions_catalog.keys()]

    raw_tokens = [a.strip() for a in actions_arg.split(",") if a.strip()]
    triples: list[tuple[str, str, bool]] = []
    seen_req: set[str] = set()
    unknown: list[str] = []
    for tok in raw_tokens:
        inline_flip = False
        base_tok = tok
        for suf in (":flipx", ":flip"):
            if base_tok.lower().endswith(suf):
                inline_flip = True
                base_tok = base_tok[: -len(suf)].strip()
                break
        items = action_groups[base_tok] if base_tok in action_groups else [base_tok]
        for item in items:
            canonical = action_aliases.get(item, item)
            if canonical not in actions_catalog:
                unknown.append(item)
                continue
            do_flip = inline_flip or flip_all or (item in flip_raw_set) or (canonical in flip_canon_set)
            req_key = f"{item}_flip" if inline_flip else item
            if req_key not in seen_req:
                seen_req.add(req_key)
                triples.append((req_key, canonical, do_flip))
    if unknown:
        raise ValueError(f"Unknown action/group(s): {unknown}. Run `list` to inspect available names.")
    return triples


def expand_action_requests(
    actions_arg: str,
    actions_catalog: dict[str, dict[str, Any]],
    action_groups: dict[str, list[str]],
    action_aliases: dict[str, str],
) -> list[tuple[str, str]]:
    """Expand --actions into ordered (requested_key, canonical_strip_key) pairs, preserving distinct alias names."""
    if actions_arg.strip().lower() == "all":
        return [(k, k) for k in actions_catalog.keys()]
    raw_tokens = [a.strip() for a in actions_arg.split(",") if a.strip()]
    pairs: list[tuple[str, str]] = []
    seen_req: set[str] = set()
    unknown: list[str] = []
    for tok in raw_tokens:
        items = action_groups[tok] if tok in action_groups else [tok]
        for item in items:
            canonical = action_aliases.get(item, item)
            if canonical not in actions_catalog:
                unknown.append(item)
            elif item not in seen_req:
                seen_req.add(item)
                pairs.append((item, canonical))
    if unknown:
        raise ValueError(f"Unknown action/group(s): {unknown}. Run `list` to inspect available names.")
    return pairs


def expand_action_selection(
    actions_arg: str,
    actions_catalog: dict[str, dict[str, Any]],
    action_groups: dict[str, list[str]],
    action_aliases: dict[str, str],
) -> list[str]:
    pairs = expand_action_requests(actions_arg, actions_catalog, action_groups, action_aliases)
    out: list[str] = []
    seen: set[str] = set()
    for _, canonical in pairs:
        if canonical not in seen:
            seen.add(canonical)
            out.append(canonical)
    return out


def choose_chunk_grid(frame_count: int, max_per_chunk: int = 36) -> tuple[int, int, str]:
    n = min(frame_count, max_per_chunk)
    for cap, cols, rows, ratio in CHUNK_GRID_PRESETS:
        if n <= cap:
            return cols, rows, ratio
    return 6, 6, "1:1"


# ---------------------------------------------------------------------------
# Helpers: 1x Pixel Recovery, Palette Matching, GIF & QA Previews
# ---------------------------------------------------------------------------

def flood_bg_mask(arr: np.ndarray, thresh: int = 232, sat_thresh: int = 22) -> np.ndarray:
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
        if is_bg_cand[0, x] and not bg[0, x]:
            bg[0, x] = True
            q.append((0, x))
        if is_bg_cand[H - 1, x] and not bg[H - 1, x]:
            bg[H - 1, x] = True
            q.append((H - 1, x))
    for y in range(H):
        if is_bg_cand[y, 0] and not bg[y, 0]:
            bg[y, 0] = True
            q.append((y, 0))
        if is_bg_cand[y, W - 1] and not bg[y, W - 1]:
            bg[y, W - 1] = True
            q.append((y, W - 1))

    while q:
        y, x = q.popleft()
        if y > 0 and is_bg_cand[y - 1, x] and not bg[y - 1, x]:
            bg[y - 1, x] = True
            q.append((y - 1, x))
        if y + 1 < H and is_bg_cand[y + 1, x] and not bg[y + 1, x]:
            bg[y + 1, x] = True
            q.append((y + 1, x))
        if x > 0 and is_bg_cand[y, x - 1] and not bg[y, x - 1]:
            bg[y, x - 1] = True
            q.append((y, x - 1))
        if x + 1 < W and is_bg_cand[y, x + 1] and not bg[y, x + 1]:
            bg[y, x + 1] = True
            q.append((y, x + 1))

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


def clean_cell_1x(cell: np.ndarray, min_blob: int = 8) -> np.ndarray:
    H, W, _ = cell.shape
    alpha = cell[:, :, 3] > 0
    if not alpha.any():
        return cell

    visited = np.zeros((H, W), dtype=bool)
    keep = np.zeros((H, W), dtype=bool)
    for y in range(H):
        for x in range(W):
            if alpha[y, x] and not visited[y, x]:
                comp = []
                q = collections.deque([(y, x)])
                visited[y, x] = True
                while q:
                    cy, cx = q.popleft()
                    comp.append((cy, cx))
                    for dy in (-1, 0, 1):
                        for dx in (-1, 0, 1):
                            if dy == 0 and dx == 0:
                                continue
                            ny, nx = cy + dy, cx + dx
                            if 0 <= ny < H and 0 <= nx < W and alpha[ny, nx] and not visited[ny, nx]:
                                visited[ny, nx] = True
                                q.append((ny, nx))
                if len(comp) >= min_blob:
                    for py, px in comp:
                        keep[py, px] = True

    out = cell.copy()
    out[~keep] = 0

    a = out[:, :, 3] > 0
    trans = ~a
    adj_trans = np.zeros_like(trans)
    adj_trans[1:, :] |= trans[:-1, :]
    adj_trans[:-1, :] |= trans[1:, :]
    adj_trans[:, 1:] |= trans[:, :-1]
    adj_trans[:, :-1] |= trans[:, 1:]
    rgb = out[:, :, :3].astype(np.int16)
    cmin = rgb.min(axis=2)
    sat = rgb.max(axis=2) - cmin
    halo = a & adj_trans & (cmin >= 205) & (sat <= 26)
    out[halo] = 0
    return out


def quantize_to_palette(cells: dict[Any, np.ndarray], palette: np.ndarray) -> dict[Any, np.ndarray]:
    out_cells: dict[Any, np.ndarray] = {}
    for idx, arr in cells.items():
        res = arr.copy()
        m = res[:, :, 3] > 0
        if m.any():
            pts = res[m, :3].astype(np.float32)
            d2 = ((pts[:, None, :] - palette[None, :, :]) ** 2).sum(axis=2)
            nearest = np.argmin(d2, axis=1)
            res[m, :3] = palette[nearest].astype(np.uint8)
        out_cells[idx] = res
    return out_cells


def extract_palette(cells: list[np.ndarray], n_colors: int) -> np.ndarray | None:
    fg_pixels = []
    for arr in cells:
        m = arr[:, :, 3] > 0
        if m.any():
            fg_pixels.append(arr[m, :3])
    if not fg_pixels:
        return None
    all_rgb = np.concatenate(fg_pixels, axis=0)
    side = int(math.ceil(math.sqrt(len(all_rgb))))
    pad = np.zeros((side * side, 3), dtype=np.uint8)
    pad[: len(all_rgb)] = all_rgb
    pal_im = Image.fromarray(pad.reshape((side, side, 3)), "RGB").quantize(
        colors=n_colors, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE
    )
    pal_raw = pal_im.getpalette()[: n_colors * 3]
    return np.array(pal_raw, dtype=np.float32).reshape((-1, 3))


# Distinct high-contrast color palette for optional --color-code action tagging
ACTION_COLOR_PALETTE = [
    ("red", "红色", "#E85D5D"),
    ("blue", "蓝色", "#4F8EF7"),
    ("green", "绿色", "#4CC97A"),
    ("amber", "琥珀黄", "#F2B441"),
    ("purple", "紫色", "#A66CFF"),
    ("cyan", "青色", "#38C6D4"),
    ("pink", "粉色", "#F06EAA"),
    ("orange", "橙色", "#F28444"),
    ("lime", "嫩绿", "#8ED14B"),
    ("indigo", "靛蓝", "#6474E5"),
    ("coral", "珊瑚红", "#FF7A6B"),
    ("teal", "蓝绿", "#2EB8A6"),
    ("gold", "金色", "#E5C138"),
    ("magenta", "洋红", "#D95BCE"),
    ("sky", "天蓝", "#5AB9F5"),
    ("brown", "暖棕", "#C48A5A"),
]


def hex_to_rgb(hex_str: str) -> tuple[int, int, int]:
    h = hex_str.lstrip("#")
    return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)


def tint_mannequin_strip(strip_rgba: Image.Image, hex_color: str, strength: float = 0.52) -> Image.Image:
    """Apply luminance-preserving action color tint to a mannequin strip while keeping dark 1px outlines intact."""
    arr = np.array(strip_rgba.convert("RGBA")).copy()
    alpha = arr[:, :, 3] > 0
    if not alpha.any():
        return strip_rgba
    rgb = arr[:, :, :3].astype(np.float32)
    luma = 0.299 * rgb[:, :, 0] + 0.587 * rgb[:, :, 1] + 0.114 * rgb[:, :, 2]
    # Keep crisp dark outlines (luma < 72) untouched
    tint_mask = alpha & (luma >= 72.0)
    if not tint_mask.any():
        return strip_rgba
    tr, tg, tb = hex_to_rgb(hex_color)
    target = np.array([tr, tg, tb], dtype=np.float32)
    # Normalize luma around midtone (~195) so highlights stay bright and shadows stay shaded
    shade = np.clip(luma[tint_mask] / 200.0, 0.45, 1.18)[:, None]
    colored = np.clip(target[None, :] * shade, 0, 255)
    blended = np.clip(rgb[tint_mask] * (1.0 - strength) + colored * strength, 0, 255)
    arr[tint_mask, :3] = blended.astype(np.uint8)
    return Image.fromarray(arr, "RGBA")


def build_ai_prompt_guide(
    sheet_meta: dict[str, Any],
    rows_layout: list[dict[str, Any]],
    actions_catalog: dict[str, dict[str, Any]],
    req_pairs: list[tuple[str, str]],
    alias_labels: dict[str, str],
) -> str:
    """Build a ready-to-paste Chinese prompt guide listing exact 1-based (row, col) ranges, back-facing rules, and color tags."""
    cols = sheet_meta["cols"]
    rows = sheet_meta["rows"]
    used = sheet_meta.get("used_cells", sheet_meta["total_cells"])
    empty = sheet_meta.get("empty_cells", 0)
    color_coded = bool(sheet_meta.get("color_coded", False))

    # Map slot key (canonical or canonical:flip) -> requested Chinese labels
    strip_to_labels: dict[str, list[str]] = {}
    for req_key, canonical in req_pairs:
        base_canon = canonical[:-5] if canonical.endswith(":flip") else canonical
        lbl = alias_labels.get(req_key) or actions_catalog[base_canon].get("label", req_key)
        lst = strip_to_labels.setdefault(canonical, [])
        if lbl not in lst:
            lst.append(lbl)

    header_empty = f"共{used}帧，末尾{empty}格完全透明（Alpha=0），严禁画人" if empty > 0 else f"共{used}帧，全满无空位"
    title_tag = "动作与颜色标注" if color_coded else "动作坐标标注"
    lines = [f"【{cols}列×{rows}行 素体精灵表{title_tag}（{header_empty}）】"]

    for item in rows_layout:
        slot_key = item.get("slot_key") or item["strip"]
        canonical = item["strip"]
        n = item["frame_count"]
        frames = item["frames"]
        r0, c0 = frames[0] // cols + 1, frames[0] % cols + 1
        r1, c1 = frames[-1] // cols + 1, frames[-1] % cols + 1
        coord = f"({r0},{c0})" if n == 1 else f"({r0},{c0})-({r1},{c1})"
        color_part = ""
        if "color_tag" in item:
            ct = item["color_tag"]
            color_part = f" [{ct['label']} {ct['hex']}]"
        labels = "/".join(strip_to_labels.get(slot_key, [item["label"]]))
        flip_note = "，水平镜像反方向" if item.get("flip_x") else ""
        back_note = "，背面朝上严禁画脸" if actions_catalog.get(canonical, {}).get("back") else ""
        lines.append(f"- {coord}{color_part}：{labels}（{n}帧{flip_note}{back_note}）")

    if color_coded:
        lines.append("【重要】不同颜色仅用于区分相邻动作边界，成品须全部统一替换为目标角色真实配色，严禁残留素体色或标记色。")
    lines.append("【语义色块】天蓝=头部、亮黄=脸部(含黑点眼位)、粉红=手、薄荷绿=上身/手臂、薰衣草紫=双腿、钴蓝=双脚；黑边=正/侧面，亮红描边=背面朝上严禁画脸。成品须完全替换为目标角色真实配色，严禁残留模板色块。")
    if sheet_meta.get("red_border"):
        lines.append("【红框限制】每格红色矩形边框与行首尾水平参考线严格限定该帧小人的作画范围与头脚高度，绘制角色不得超出红框；输出成品图时彻底移除所有红色边框与参考线。")
    lines.append("【对齐】严格逐格对齐姿态、朝向、眼位与脚底基线，外观和配色以角色参考图为准。")
    lines.append("【输出】直接生成透明背景 RGBA PNG，背景及空格 Alpha=0。保留角色内部白色和高光，边缘不得混入底色。禁止白底、伪透明棋盘格、网格线、投影和文字。")
    return "\n".join(lines)


def save_qa_preview(rgba: Image.Image, path: str, bg_rgb: tuple[int, int, int], scale: int = 3) -> None:
    w, h = rgba.size
    bg = Image.new("RGBA", (w, h), (*bg_rgb, 255))
    bg.alpha_composite(rgba)
    bg.convert("RGB").resize((w * scale, h * scale), Image.NEAREST).save(path)


def save_strip_gif(
    strip_rgba: Image.Image,
    cell_w: int,
    cell_h: int,
    fps: float,
    out_gif_path: str,
    scale: int = 4,
    bg_rgb: tuple[int, int, int] = (240, 242, 246),
    draw_baseline: bool = True,
) -> None:
    """Render a 1-row x N-col RGBA strip as a crisp looping animated GIF for user review."""
    n_frames = max(1, strip_rgba.size[0] // cell_w)
    frames_pil: list[Image.Image] = []
    # Find common foot baseline across frames for visual stability reference
    foot_ys = []
    for i in range(n_frames):
        cell = strip_rgba.crop((i * cell_w, 0, (i + 1) * cell_w, cell_h))
        bb = cell.getbbox()
        if bb:
            foot_ys.append(bb[3])
    baseline_y = int(np.median(foot_ys)) if foot_ys else cell_h - 8

    for i in range(n_frames):
        cell = strip_rgba.crop((i * cell_w, 0, (i + 1) * cell_w, cell_h))
        bg = Image.new("RGBA", (cell_w, cell_h), (*bg_rgb, 255))
        bg.alpha_composite(cell)
        up = bg.convert("RGB").resize((cell_w * scale, cell_h * scale), Image.NEAREST)
        if draw_baseline:
            dr = ImageDraw.Draw(up)
            by = min(cell_h * scale - 2, baseline_y * scale)
            dr.line([(8, by), (cell_w * scale - 9, by)], fill=(190, 198, 212), width=1)
        frames_pil.append(up)

    duration_ms = max(30, int(round(1000.0 / max(0.5, float(fps)))))
    frames_pil[0].save(
        out_gif_path,
        save_all=True,
        append_images=frames_pil[1:],
        duration=duration_ms,
        loop=0,
        optimize=False,
    )


def snap_cell_to_anchor(cell: np.ndarray, target_foot_y: int, target_cx: int, max_snap: int = 6) -> np.ndarray:
    ys, xs = np.where(cell[:, :, 3] > 0)
    if len(ys) == 0:
        return cell
    dy = int(np.clip(target_foot_y - int(ys.max()), -max_snap, max_snap))
    dx = int(np.clip(target_cx - int(round(float(xs.mean()))), -max_snap, max_snap))
    if dx == 0 and dy == 0:
        return cell
    H, W, _ = cell.shape
    shifted = np.zeros_like(cell)
    y_src0, y_src1 = max(0, -dy), min(H, H - dy)
    x_src0, x_src1 = max(0, -dx), min(W, W - dx)
    shifted[y_src0 + dy : y_src1 + dy, x_src0 + dx : x_src1 + dx] = cell[y_src0:y_src1, x_src0:x_src1]
    return shifted


def generate_via_libtv(
    ref_img_path: str,
    node_name: str,
    prompt: str,
    ratio: str,
    resolution: str,
    thinking: str,
    group_name: str,
    raw_out_path: str,
    slot_y: int = 40,
    pose_ref_path: str = "",
    project_uuid: str = "",
    model: str = "General Image 3",
    transparent: bool = False,
) -> dict[str, Any]:
    pflag = ["-p", project_uuid] if project_uuid else []
    group_id = ensure_group(group_name, project_uuid=project_uuid) if group_name else ""
    gflag = ["-g", group_id] if group_id else []
    cache_path = os.path.join(".libtv", "sprite_to_mannequin_upload_cache.json")
    ref_node = upload_cached(f"ref-{node_name}", ref_img_path, group_id, cache_path, 40, slot_y, project_uuid=project_uuid)
    final_prompt = prompt.replace("{{REF_NODE}}", f"{{{{Node {ref_node}}}}}")

    cmd = [
        "libtv", "node", "--x", "520", "--y", str(slot_y),
        "create", node_name,
        *pflag, *gflag, "-t", "image",
        "--left", ref_node,
    ]
    pose_node = ""
    if pose_ref_path:
        pose_node = upload_cached(f"pose-{node_name}", pose_ref_path, group_id, cache_path, 40, slot_y + 260, project_uuid=project_uuid)
        final_prompt = final_prompt.replace("{{POSE_NODE}}", f"{{{{Node {pose_node}}}}}")
        cmd.extend(["--left", pose_node])
    cmd.extend([
        "--prompt", final_prompt,
        "-s", f"model={model}",
        "-s", "modeType=image2image",
        "-s", f"ratio={ratio}",
    ])
    if model == "Lib Image 2.6 Pro":
        cmd.extend([
            "-s", f"resolution={resolution}",
            "-s", "quality=high",
            "-s", "output_format=png",
            "-s", "background=transparent" if transparent else "background=opaque",
        ])
    elif model == "Seedream 5.5":
        cmd.extend([
            "-s", f"quality={resolution}",
            "-s", "background=opaque",
        ])
    else:
        cmd.extend([
            "-s", f"resolution={resolution}",
            "-s", f"thinking={thinking}",
            "-s", "outputType=png",
        ])
    created = parse_last_json(run_cli(cmd))
    nid = created.get("newNodeKey") or created.get("nodeKey")
    print(f"[libtv] CREATED {node_name} -> {nid} (model={model}, ratio={ratio}, res={resolution})", flush=True)

    run_cli(["libtv", "node", nid, *pflag, *gflag, "--run"])
    if transparent:
        with tempfile.TemporaryDirectory() as folder:
            run_cli(["libtv", "download", "-n", nid, *pflag, "--watermark", "false", "-o", folder])
            [download] = Path(folder).glob("*.png")
            shutil.move(str(download), raw_out_path)
        return {"nodeKey": nid, "refNodeKey": ref_node}
    node_info = parse_last_json(run_cli(["libtv", "node", nid, *pflag, *gflag]))
    url = find_img_url(node_info)
    if not url:
        raise RuntimeError(f"No output image URL returned on node {nid}")

    os.makedirs(os.path.dirname(os.path.abspath(raw_out_path)), exist_ok=True)
    urllib.request.urlretrieve(url, raw_out_path)
    im = Image.open(raw_out_path)
    print(f"[libtv] SAVED {raw_out_path} ({im.size[0]}x{im.size[1]})", flush=True)
    return {"nodeKey": nid, "refNodeKey": ref_node, "url": url, "size": list(im.size)}


# ---------------------------------------------------------------------------
# Subcommand 1: list
# ---------------------------------------------------------------------------

def check_turnaround(path: Path) -> None:
    with Image.open(path) as im:
        if im.format != "PNG" or im.mode != "RGBA" or im.width != im.height:
            raise ValueError(f"需要方形原生 RGBA PNG，原图保留在 {path}")
        alpha = np.asarray(im.getchannel("A"))
    # Check the interior of each slot so hair and props can cross grid boundaries.
    for i, row in enumerate(np.array_split(alpha, 3)):
        for j, cell in enumerate(np.array_split(row, 3, axis=1)):
            h, w = cell.shape
            core = cell[h//5:4*h//5, w//5:4*w//5]
            if (i, j) == (1, 1):
                valid = np.mean(core <= 2) > 0.99
            else:
                valid = np.mean(cell == 0) > 0.05 and np.mean(core >= 128) > 0.01
            if not valid:
                raise ValueError(f"第 {i+1} 行第 {j+1} 列透明度或布局异常，原图保留在 {path}")


def cmd_appearance(args: argparse.Namespace) -> None:
    guide = args.guide
    if args.skeleton:
        _, preset = load_preset(args.skeleton)
        guide = Path(resolve_skill_path(preset["bundled_cache"])) / "8view.webp"
    for source in (args.character, guide):
        with Image.open(source) as im:
            if source == guide and im.width != im.height:
                raise ValueError("骨架八向图必须为方形")
            im.verify()
    out = args.out_dir
    out.mkdir(parents=True, exist_ok=True)
    raw, result = out / "raw.png", out / "8view.png"
    if result.exists() or raw.exists():
        raise ValueError("输出目录已有成图或原图，请使用新目录")
    prompt = """图一 {{REF_NODE}} 是角色形象，图二 {{POSE_NODE}} 是目标骨架八向模板。
逐个替换图二的八个素体。严格沿用图二的头身比、肢体长度、姿势、朝向、落脚点、大小和画风。
从图一保留五官、发型、服装、配色、武器和配饰，随身体转动，左右佩戴关系不变。禁止复制素体色块。
隐形九宫格，上排左后45°、正背、右后45°，中排正左侧、完全留空、正右侧，下排左前45°、正面、右前45°。
恰好八个完整独立全身像，彼此分离，无裁切。直接输出原生透明 RGBA PNG，所有背景 Alpha=0，
人物主体不透明，保留边缘透明度。禁止白底、棋盘格、阴影、文字、格线及其他装饰。"""
    if args.skeleton == "64px_3h":
        prompt = """最高优先级：绘制严格三头身 Q 版低分辨率像素游戏精灵，像图二一样明显的大头、短身、短腿。
每个角色从发顶到下巴占全高 1/3，下巴到腰带占 1/3，腰带到脚底占 1/3。不可采用图一的写实身材或画风。
用清晰可见的方块像素、黑色像素轮廓和简洁分色，禁止写实插画和细密笔触。上排左右均须露出大部分后脑与背部，不露眼睛。下排正面与两个前斜面必须清楚画出两只深色像素眼睛和眉毛，中排侧面各一只眼睛，禁止空白脸。
""" + prompt
    (out / "prompt.txt").write_text(prompt.replace("{{REF_NODE}}", "").replace("{{POSE_NODE}}", ""), encoding="utf-8")
    print(f"图一 {args.character}\n图二 {guide}\n提示词 {out / 'prompt.txt'}")
    if args.dry_run:
        return
    generate_via_libtv(str(args.character), f"形象迁移-{time.time_ns()}", prompt,
                       "1:1", "2K", "", "", str(raw), pose_ref_path=str(guide),
                       project_uuid=args.project, model="Lib Image 2.6 Pro", transparent=True)
    check_turnaround(raw)
    raw.rename(result)
    print(result)


def cmd_skeletons(_args: argparse.Namespace) -> None:
    skels = list_available_skeletons()
    print(f"Available Skeletons / Presets ({len(skels)}):")
    for s in skels:
        print(
            f"  {s['id']:16s} | {s['cell']:7s} | {s['actions_ok']:2d}/{s['actions_total']:2d} actions | "
            f"{s['bundled_cache']:26s} | {s['label']}"
        )


def cmd_list(args: argparse.Namespace) -> None:
    skels = list_available_skeletons()
    if getattr(args, "all_skeletons", False):
        cmd_skeletons(args)
        return
    _, preset = load_preset(args.preset)
    actions = preset.get("actions", {})
    aliases = preset.get("aliases", {})
    groups = preset.get("groups", {})
    bundled_cache = preset.get("bundled_cache", f"resources/{args.preset}")
    strips_dir = os.path.join(resolve_skill_path(bundled_cache), "strips")

    # Group actions by strip subfolder for clean readability
    by_cat: dict[str, list[tuple[str, dict[str, Any], str]]] = {}
    for k, v in actions.items():
        rel = resolve_strip_rel(k, v)
        cat = rel.split("/", 1)[0] if "/" in rel else "misc"
        by_cat.setdefault(cat, []).append((k, v, rel))

    skel_ids = ", ".join(s["id"] for s in skels)
    print(f"Available Skeletons: [{skel_ids}]  (switch via --skeleton <id>)")
    print(f"Skeleton: {args.preset} ({preset.get('label', args.preset)}) | Storage: {bundled_cache}/strips | Actions ({len(actions)}):")
    for cat in sorted(by_cat.keys()):
        print(f"\n  [{cat}/]")
        for k, v, rel in by_cat[cat]:
            n_frames = len(v["frames"]) if v.get("frames") else int(v.get("frame_count", 0))
            strip_exists = os.path.exists(resolve_strip_path(strips_dir, k, v))
            mark = "OK" if strip_exists else "MISSING"
            print(f"    {k:16s} | {rel:26s} | {n_frames:2d}f | {v.get('fps', 8):2d}fps | [{mark}] | {v.get('label', k)}")
    if aliases:
        print("\nAliases:")
        for k, target in aliases.items():
            print(f"  {k:18s} -> {target}")
    if groups:
        print("\nGroups:")
        for g, members in groups.items():
            print(f"  {g:18s} -> {', '.join(members)}")


# ---------------------------------------------------------------------------
# Subcommand 2: pack (Offline, 0 libtv calls!)
# ---------------------------------------------------------------------------

def cmd_pack(args: argparse.Namespace) -> None:
    _, preset = load_preset(args.preset)
    grid = preset["grid"]
    cell_w, cell_h = int(grid["cell_width"]), int(grid["cell_height"])
    actions_catalog = preset["actions"]
    action_groups = preset.get("groups") or {}
    action_aliases = preset.get("aliases") or {}
    alias_labels = preset.get("alias_labels") or {}

    req_triples = expand_pack_requests(
        args.actions, getattr(args, "flip", ""), actions_catalog, action_groups, action_aliases
    )
    if not req_triples:
        raise ValueError("No actions selected.")

    # Unique (canonical, flip_x) strips placed on the sprite sheet
    # slot_key = "<canonical>:flip" when flip_x else "<canonical>"
    req_pairs: list[tuple[str, str]] = []
    unique_slots: list[tuple[str, str, bool]] = []
    seen_s: set[str] = set()
    for req_key, canonical, flip_x in req_triples:
        slot_key = f"{canonical}:flip" if flip_x else canonical
        req_pairs.append((req_key, slot_key))
        if slot_key not in seen_s:
            seen_s.add(slot_key)
            unique_slots.append((slot_key, canonical, flip_x))

    bundled_dir = resolve_skill_path(preset.get("bundled_cache", f"resources/{args.preset}"))
    bundled_strips_dir = os.path.join(bundled_dir, "strips")

    os.makedirs(args.out_dir, exist_ok=True)
    out_strips_dir = os.path.join(args.out_dir, "strips")
    os.makedirs(out_strips_dir, exist_ok=True)

    loaded_strips: dict[str, Image.Image] = {}
    strip_meta: dict[str, dict[str, Any]] = {}
    strip_colors: dict[str, dict[str, str]] = {}

    for s_idx, (slot_key, canonical, flip_x) in enumerate(unique_slots):
        ainfo = actions_catalog[canonical]
        src_strip = resolve_strip_path(bundled_strips_dir, canonical, ainfo)
        if not os.path.exists(src_strip):
            raise FileNotFoundError(
                f"Bundled strip not found for action '{canonical}': {src_strip}\n"
                f"Tip: use `new-action` + `commit-action` or `convert-sheet` to generate it."
            )
        im = Image.open(src_strip).convert("RGBA")
        if flip_x:
            im = flip_strip_cells_x(im, cell_w, cell_h)
        if args.color_code:
            cname, clabel, chex = ACTION_COLOR_PALETTE[s_idx % len(ACTION_COLOR_PALETTE)]
            im = tint_mannequin_strip(im, chex)
            strip_colors[slot_key] = {"name": cname, "label": clabel, "hex": chex}
        n_frames = max(1, im.size[0] // cell_w)
        loaded_strips[slot_key] = im

        rel_strip = resolve_strip_rel(canonical, ainfo)
        if flip_x:
            stem, ext = os.path.splitext(rel_strip)
            rel_strip = f"{stem}_flip{ext}"
        dst_strip = os.path.join(out_strips_dir, rel_strip.replace("/", os.sep))
        os.makedirs(os.path.dirname(dst_strip), exist_ok=True)
        if args.color_code or flip_x:
            im.save(dst_strip)
        elif os.path.abspath(src_strip) != os.path.abspath(dst_strip):
            shutil.copy2(src_strip, dst_strip)

        gif_rel = ""
        if args.gif:
            gif_dir = os.path.join(args.out_dir, "gifs")
            os.makedirs(gif_dir, exist_ok=True)
            gif_name = f"{canonical}_flip.gif" if flip_x else f"{canonical}.gif"
            gif_path = os.path.join(gif_dir, gif_name)
            gif_scale = 1 if cell_w >= 128 else 4
            save_strip_gif(im, cell_w, cell_h, fps=ainfo.get("fps", 8), out_gif_path=gif_path, scale=gif_scale)
            gif_rel = os.path.relpath(gif_path, args.out_dir).replace("\\", "/")

        strip_meta[slot_key] = {
            "canonical": canonical,
            "flip_x": flip_x,
            "fps": ainfo.get("fps", 8),
            "frame_count": n_frames,
            "strip_path": os.path.relpath(dst_strip, args.out_dir).replace("\\", "/"),
            "strip_size": list(im.size),
            **({"color_tag": strip_colors[slot_key]} if slot_key in strip_colors else {}),
            **({"gif_path": gif_rel} if gif_rel else {}),
        }
        color_note = f" [{strip_colors[slot_key]['label']} {strip_colors[slot_key]['hex']}]" if slot_key in strip_colors else ""
        flip_note = " [FLIP-X]" if flip_x else ""
        print(f"[pack] {canonical:16s}: {n_frames:2d} frames{flip_note}{color_note} -> {dst_strip}", flush=True)

    out_name = args.name or f"{preset.get('name', args.preset)}_mannequin"
    sheet_path = os.path.join(args.out_dir, f"{out_name}_sheet.png")
    rows_layout: list[dict[str, Any]] = []

    if args.sheet_layout in ("compact", "grid"):
        total_frames = sum(strip_meta[sk]["frame_count"] for sk, _, _ in unique_slots)
        if args.sheet_layout == "compact" and args.sheet_cols <= 0:
            g_cols = max(1, int(math.ceil(math.sqrt(total_frames))))
        else:
            g_cols = max(1, args.sheet_cols if args.sheet_cols > 0 else 6)
        all_cells: list[Image.Image] = []
        cursor = 0
        for slot_key, canonical, flip_x in unique_slots:
            im = loaded_strips[slot_key]
            n_frames = strip_meta[slot_key]["frame_count"]
            indices = []
            positions = []
            for i in range(n_frames):
                all_cells.append(im.crop((i * cell_w, 0, (i + 1) * cell_w, cell_h)))
                indices.append(cursor)
                positions.append({"row": cursor // g_cols, "col": cursor % g_cols, "index": cursor})
                cursor += 1
            strip_meta[slot_key]["sheet_frames"] = indices
            strip_meta[slot_key]["sheet_row"] = indices[0] // g_cols
            strip_meta[slot_key]["sheet_positions"] = positions
            row_entry: dict[str, Any] = {
                "slot_key": slot_key,
                "strip": canonical,
                "flip_x": flip_x,
                "label": actions_catalog[canonical].get("label", canonical) + ("（镜像）" if flip_x else ""),
                "frame_count": n_frames,
                "start_row": indices[0] // g_cols,
                "start_col": indices[0] % g_cols,
                "end_row": indices[-1] // g_cols,
                "end_col": indices[-1] % g_cols,
                "frames": indices,
                "frames_csv": ",".join(str(x) for x in indices),
            }
            if slot_key in strip_colors:
                row_entry["color_tag"] = strip_colors[slot_key]
            rows_layout.append(row_entry)
        g_rows = max(1, math.ceil(len(all_cells) / float(g_cols)))
        sheet_im = Image.new("RGBA", (g_cols * cell_w, g_rows * cell_h), (0, 0, 0, 0))
        for idx, cell in enumerate(all_cells):
            r, c = divmod(idx, g_cols)
            sheet_im.paste(cell, (c * cell_w, r * cell_h))
        sheet_meta = {
            "layout": args.sheet_layout,
            "cols": g_cols,
            "rows": g_rows,
            "cell_width": cell_w,
            "cell_height": cell_h,
            "width": sheet_im.size[0],
            "height": sheet_im.size[1],
            "used_cells": len(all_cells),
            "empty_cells": g_cols * g_rows - len(all_cells),
            "total_cells": g_cols * g_rows,
            "color_coded": bool(args.color_code),
            "indexing": "row-major, 0-based (col = index % cols, row = floor(index / cols))",
        }
    else:
        max_cols = max(strip_meta[sk]["frame_count"] for sk, _, _ in unique_slots)
        num_rows = len(unique_slots)
        sheet_im = Image.new("RGBA", (max_cols * cell_w, num_rows * cell_h), (0, 0, 0, 0))
        for r_idx, (slot_key, canonical, flip_x) in enumerate(unique_slots):
            im = loaded_strips[slot_key]
            n_frames = strip_meta[slot_key]["frame_count"]
            sheet_im.paste(im, (0, r_idx * cell_h))
            indices = [r_idx * max_cols + c for c in range(n_frames)]
            strip_meta[slot_key]["sheet_row"] = r_idx
            strip_meta[slot_key]["sheet_frames"] = indices
            row_entry = {
                "row": r_idx,
                "slot_key": slot_key,
                "strip": canonical,
                "flip_x": flip_x,
                "label": actions_catalog[canonical].get("label", canonical) + ("（镜像）" if flip_x else ""),
                "frame_count": n_frames,
                "frames": indices,
                "frames_csv": ",".join(str(x) for x in indices),
            }
            if slot_key in strip_colors:
                row_entry["color_tag"] = strip_colors[slot_key]
            rows_layout.append(row_entry)
        sheet_meta = {
            "layout": "rows",
            "cols": max_cols,
            "rows": num_rows,
            "cell_width": cell_w,
            "cell_height": cell_h,
            "width": sheet_im.size[0],
            "height": sheet_im.size[1],
            "total_cells": max_cols * num_rows,
            "color_coded": bool(args.color_code),
            "indexing": "row-major, 0-based (col = index % cols, row = floor(index / cols))",
        }

    # Build full action table preserving every requested action name/alias
    action_outputs: dict[str, dict[str, Any]] = {}
    for req_key, slot_key in req_pairs:
        sm = strip_meta[slot_key]
        canonical = sm["canonical"]
        flip_x = bool(sm.get("flip_x", False))
        frames = sm["sheet_frames"]
        base_req = req_key[:-5] if req_key.endswith("_flip") else req_key
        label = (alias_labels.get(base_req) or actions_catalog[canonical].get("label", base_req)) + ("（镜像）" if flip_x else "")
        action_outputs[req_key] = {
            "label": label,
            "fps": sm["fps"],
            "frame_count": sm["frame_count"],
            "flip_x": flip_x,
            "start_row": frames[0] // sheet_meta["cols"],
            "start_col": frames[0] % sheet_meta["cols"],
            "end_row": frames[-1] // sheet_meta["cols"],
            "end_col": frames[-1] % sheet_meta["cols"],
            "frames": frames,
            "frames_csv": ",".join(str(x) for x in frames),
            "source_strip": canonical,
            "strip_path": sm["strip_path"],
            "strip_size": sm["strip_size"],
            **({"color_tag": sm["color_tag"]} if "color_tag" in sm else {}),
            **({"gif_path": sm["gif_path"]} if "gif_path" in sm else {}),
        }

    sheet_im.save(sheet_path)
    is_hd = (preset.get("render_style") == "hd") or (cell_w >= 128)
    qa_scale = 1 if is_hd else 3
    qa_light = os.path.join(args.out_dir, f"{out_name}_qa_light.png")
    qa_dark = os.path.join(args.out_dir, f"{out_name}_qa_dark.png")
    save_qa_preview(sheet_im, qa_light, (240, 242, 246), scale=qa_scale)
    save_qa_preview(sheet_im, qa_dark, (24, 28, 43), scale=qa_scale)

    guided_path = ""
    guided_meta_path = ""
    if getattr(args, "red_border", True):
        sheet_meta["red_border"] = True
        eff_guide_scale = 1 if is_hd else getattr(args, "guide_scale", 4)
        guided_im, guided_meta = red_guide.render_red_bordered_sheet(
            sheet_rgba=sheet_im,
            cols=sheet_meta["cols"],
            rows=sheet_meta["rows"],
            cell_w=cell_w,
            cell_h=cell_h,
            scale=eff_guide_scale,
            draw_row_lines=getattr(args, "row_lines", True),
        )
        guided_path = os.path.join(args.out_dir, f"{out_name}_sheet_guided.png")
        guided_im.save(guided_path)
        guided_meta_path = os.path.join(args.out_dir, f"{out_name}_sheet_guided.meta.json")
        with open(guided_meta_path, "w", encoding="utf-8") as f:
            json.dump(guided_meta, f, ensure_ascii=False, indent=2)
            f.write("\n")

    json_spec_path = ""
    prompt_txt_path = ""
    if args.export_json:
        ai_prompt_guide = build_ai_prompt_guide(
            sheet_meta=sheet_meta,
            rows_layout=rows_layout,
            actions_catalog=actions_catalog,
            req_pairs=req_pairs,
            alias_labels=alias_labels,
        )
        spec = {
            "name": out_name,
            "skeleton": args.preset,
            "preset": args.preset,
            "image": os.path.basename(sheet_path),
            **({"guided_image": os.path.basename(guided_path)} if guided_path else {}),
            "sheet": sheet_meta,
            "ai_prompt_guide": ai_prompt_guide,
            "rows_layout": rows_layout,
            "actions": action_outputs,
        }
        json_spec_path = os.path.join(args.out_dir, f"{out_name}_sheet.json")
        with open(json_spec_path, "w", encoding="utf-8") as f:
            json.dump(spec, f, ensure_ascii=False, indent=2)
            f.write("\n")
        prompt_txt_path = os.path.join(args.out_dir, f"{out_name}_prompt.txt")
        with open(prompt_txt_path, "w", encoding="utf-8") as f:
            f.write(ai_prompt_guide + "\n")

    print(
        f"\n[done] Packed {len(action_outputs)} action(s) ({len(unique_slots)} unique strips) offline (0 libtv calls)\n"
        f"[done] Final sprite sheet : {sheet_path} ({sheet_im.size[0]}x{sheet_im.size[1]})\n"
        + (f"[done] Red-guided sheet   : {guided_path}\n" if guided_path else "")
        + (f"[done] JSON spec          : {json_spec_path}\n" if json_spec_path else "")
        + (f"[done] AI prompt guide    : {prompt_txt_path}\n" if prompt_txt_path else "")
        + f"[done] Action strips dir  : {out_strips_dir}\n"
        f"[done] QA previews        : {qa_light} | {qa_dark}",
        flush=True,
    )


# ---------------------------------------------------------------------------
# Subcommand 3: new-action (Calls libtv General Image 3 -> Strip + GIF for review)
# ---------------------------------------------------------------------------

def build_new_action_prompt(
    action_name: str,
    label: str,
    desc: str,
    n_frames: int,
    cols: int,
    rows: int,
    facing: str,
    style: str,
    has_pose_ref: bool = False,
    skeleton_style_desc: str = "",
    loop: bool = False,
    independent_rows: bool = False,
) -> str:
    style_text = skeleton_style_desc if (style == "semantic" and skeleton_style_desc) else STYLE_PROMPTS.get(style, STYLE_PROMPTS["semantic"])
    empty_cnt = cols * rows - n_frames
    empty_rule = (
        f"网格末尾最后 {empty_cnt} 个空白格必须保持 100% 完全透明留空（Alpha=0），严禁画多余人物。"
        if empty_cnt > 0
        else f"全部 {n_frames} 个格子均填满连续帧，严禁漏画、重叠或错位。"
    )
    facing_rule = {
        "front": "角色全程正面朝下（面向镜头）",
        "left": "角色全程朝左侧面或朝左斜45度，严禁任意一帧左右翻转",
        "right": "角色全程朝右侧面或朝右斜45度，严禁任意一帧左右翻转",
        "back": "角色全程背面朝上（仅见后脑勺与背部，严禁画脸和眼睛）",
        "auto": "严格按动作描述保持一致朝向，不随意翻转",
    }.get(facing, "保持一致朝向")
    pose_rule = (
        "严格参考 {{POSE_NODE}} 中角色的动作姿态、身体倾角、四肢位置与逐帧动态变化，"
        "但彻底丢弃 {{POSE_NODE}} 的色块配色、深色背景与地面投影，全部替换为 {{REF_NODE}} 的素体小人外观。\n"
        if has_pose_ref
        else ""
    )
    if style == "semantic":
        outline_rule = (
            "1px 亮红色 #E60000 闭合外描边 + 暗红色 #962323 内部线，整颗光滑圆头全为天蓝色 #66B8FF，严禁画亮黄色脸部和眼睛"
            if facing == "back"
            else "1px 纯黑色 #000000 闭合外描边 + 深灰 #414141 内部线，亮黄色 #FFE680 脸部带清晰纯黑像素双眼（严禁红边）"
        )
        body_rule = (
            f"- 严格沿用 {{{{REF_NODE}}}} 的骨架比例、人物身高、头部直径、四肢粗细与 6 色语义平涂色块"
            f"（天蓝头 #66B8FF、亮黄脸 #FFE680、薄荷绿上躯干与双臂 #70D888、粉红双手 #FF77CC、薰衣草紫骨盆双腿 #C288FF、钴蓝双脚 #3D62D6），"
            f"绝对不漏点、无毛发、无衣服、无盔甲、无武器、无多余光效或粒子。\n"
            f"- 侧身/斜向左右肢深浅区分（防交叉换脚混乱）：角色右腿/右脚/右臂/右手保持亮色（#C288FF / #3D62D6 / #70D888 / #FF77CC），"
            f"角色左腿/左脚/左臂/左手使用同色系深一档（#8F57CC / #223C8E / #489E5D / #C94698），全程左右肢颜色身份严格恒定不得互换。\n"
            f"- 描边规范：{outline_rule}。"
        )
    else:
        body_rule = (
            "- 人物身高、头部直径、四肢粗细、浅暖灰米色皮肤、浅灰无袖背心与平角短裤必须与 {{REF_NODE}} 完全一致，绝对不漏点、无毛发、无盔甲、无武器、无多余光效或粒子。\n"
            "- 硬边低分辨率像素画，清晰 1px 深炭黑色闭合外轮廓（#1C1C28）。"
        )

    loop_rule = (
        f"【首尾闭环循环要求（必须严格遵守）】\n"
        f"- 本动作是无缝循环动画：最后一格（帧 {n_frames}）必须与第 1 格（帧 1）的姿态、朝向、四肢位置、头部与脚底位置 100% 完全一致（两格可直接重叠），确保播放时首尾无缝衔接循环。\n"
        if loop
        else ""
    )
    sequence = f"{n_frames} 帧连续动作序列"
    order = f"共 {n_frames} 帧，按从左到右、从上到下顺序连续播放"
    if independent_rows:
        sequence = f"{rows} 组独立动作"
        order = f"每行 {cols} 帧，行内从左到右连续播放，各行互相独立"
    return (
        f"参考 {{{{REF_NODE}}}} 中的【{style_text}】像素画风、骨架头身比、身高与像素颗粒大小，"
        f"全新绘制一组 {cols}列×{rows}行 隐形等距网格的 {sequence}精灵表（动作名：{action_name} / {label}）。\n"
        f"{pose_rule}"
        f"{loop_rule}"
        f"【新动作内容（{order}）】\n"
        f"- {desc}\n"
        f"- 朝向约束：{facing_rule}。\n"
        "【与参考素体骨架 100% 统一】\n"
        f"{body_rule}\n"
        "- 每一帧人物居中对齐在各自隐形网格内，脚底基线高度前后帧严格一致（除非跳跃/倒地），四周保留充足纯白留白。\n"
        f"- {empty_rule}\n"
        "【硬边复古像素与透明背景】\n"
        "- 纯平填色无渐变、无抗锯齿模糊、无地面阴影。\n"
        "- 必须输出原生透明背景 RGBA PNG（背景 Alpha=0 完全透明），严禁纯白背景、棋盘格伪透明、网格线、边框、数字编号或文字。"
    )


def measure_loop_closure(first_cell: np.ndarray, last_cell: np.ndarray) -> dict[str, Any]:
    """Compare first and last 1x RGBA cells for seamless loop closure."""
    a0 = first_cell[:, :, 3] >= 128
    a1 = last_cell[:, :, 3] >= 128
    union = a0 | a1
    union_n = int(union.sum())
    if union_n == 0:
        return {"ok": True, "iou": 1.0, "color_match": 1.0, "diff_px": 0, "union_px": 0}
    inter_n = int((a0 & a1).sum())
    iou = inter_n / float(union_n)
    rgb_diff = np.abs(first_cell[:, :, :3].astype(np.int16) - last_cell[:, :, :3].astype(np.int16)).max(axis=2)
    same_px = (a0 & a1) & (rgb_diff <= 24)
    color_match = int(same_px.sum()) / float(union_n)
    diff_px = union_n - int(same_px.sum())
    return {
        "ok": iou >= 0.90 and color_match >= 0.85,
        "iou": round(iou, 4),
        "color_match": round(color_match, 4),
        "diff_px": diff_px,
        "union_px": union_n,
    }


def build_loop_anchor_plate(
    first_cell: np.ndarray,
    cols: int,
    rows: int,
    n_frames: int,
    cell_w: int,
    cell_h: int,
    out_path: str,
    is_hd: bool = False,
) -> str:
    """Place generated F1 into both slot 0 (F1) and slot n_frames-1 (F_last), leaving middle slots transparent."""
    up = 2 if is_hd else 4
    resample = Image.Resampling.LANCZOS if is_hd else Image.Resampling.NEAREST
    plate = Image.new("RGBA", (cols * cell_w * up, rows * cell_h * up), (0, 0, 0, 0))
    f1_im = Image.fromarray(first_cell, "RGBA").resize((cell_w * up, cell_h * up), resample)
    for slot in (0, n_frames - 1):
        r, c = divmod(slot, cols)
        plate.paste(f1_im, (c * cell_w * up, r * cell_h * up), f1_im)
    plate.save(out_path)
    return out_path


def _is_outline_pixel(rgb: np.ndarray) -> bool:
    """Return True if RGB pixel is black/dark-gray or bright-red/dark-red outline rather than a semantic fill."""
    r, g, b = int(rgb[0]), int(rgb[1]), int(rgb[2])
    if r < 68 and g < 68 and b < 68:
        return True
    if r > 130 and g < 70 and b < 70:
        return True
    return False


def render_semantic_contour_cell(cell_rgba: np.ndarray) -> np.ndarray:
    """Convert a solid semantic mannequin cell into a color-coded outer-contour + seam wireframe (no solid fills).

    Each boundary pixel inherits the nearest interior semantic body-region color
    (sky-blue head, yellow face, mint torso/arm, pink hand, lavender leg, cobalt foot)
    so AI models follow limb topology & pose without leaking cross-skeleton body proportions.
    """
    h, w, _ = cell_rgba.shape
    alpha = cell_rgba[:, :, 3] >= 128
    rgb = cell_rgba[:, :, :3].astype(np.int16)

    # Outer silhouette boundary (opaque pixel touching transparent background)
    pad = np.pad(alpha, 1, mode="constant", constant_values=False)
    outer = alpha & ~(pad[:-2, 1:-1] & pad[2:, 1:-1] & pad[1:-1, :-2] & pad[1:-1, 2:])

    # Internal limb/part boundary (color jump between adjacent opaque pixels)
    d_up = np.zeros_like(alpha)
    d_left = np.zeros_like(alpha)
    d_up[1:, :] = alpha[1:, :] & alpha[:-1, :] & (np.abs(rgb[1:, :] - rgb[:-1, :]).max(axis=2) > 45)
    d_left[:, 1:] = alpha[:, 1:] & alpha[:, :-1] & (np.abs(rgb[:, 1:] - rgb[:, :-1]).max(axis=2) > 45)
    edges = outer | d_up | d_left

    # Precompute non-outline semantic interior pixels to color each edge pixel by its body part
    fill_ys, fill_xs = [], []
    fill_rgbs = []
    for y in range(h):
        for x in range(w):
            if alpha[y, x] and not _is_outline_pixel(rgb[y, x]):
                fill_ys.append(y)
                fill_xs.append(x)
                fill_rgbs.append(cell_rgba[y, x, :3])

    out = np.zeros((h, w, 4), dtype=np.uint8)
    if not fill_ys:
        out[outer] = [74, 74, 74, 255]
        return out

    f_ys = np.array(fill_ys, dtype=np.int32)
    f_xs = np.array(fill_xs, dtype=np.int32)
    f_cols = np.array(fill_rgbs, dtype=np.uint8)

    e_ys, e_xs = np.where(edges)
    for y, x in zip(e_ys, e_xs):
        dists = (f_ys - y) ** 2 + (f_xs - x) ** 2
        idx = int(np.argmin(dists))
        if dists[idx] <= 25:  # within 5px
            out[y, x, :3] = f_cols[idx]
            out[y, x, 3] = 255 if outer[y, x] else 200
        else:
            out[y, x] = [90, 90, 90, 220]
    return out


def find_same_action_pose_ref(
    action_name: str,
    target_preset_id: str,
    target_preset: dict[str, Any],
    cols: int,
    rows: int,
    n_frames: int,
    out_dir: str,
) -> tuple[str, str]:
    """Search all other skeletons (bundled + local action library) for the same action to use as a pose template.

    Returns (pose_ref_plate_path, source_desc) or ("", "") if none found.
    """
    if not os.path.isdir(PRESETS_DIR):
        return "", ""
    target_cw = int(target_preset["grid"]["cell_width"])
    target_is_hd = target_preset.get("render_style") == "hd" or target_cw >= 128
    try:
        lib_index, _ = library.read_index("local")
    except Exception:
        lib_index = {}

    candidates: list[tuple[tuple[int, int, int], str, str, dict[str, Any], dict[str, Any]]] = []
    for fn in sorted(os.listdir(PRESETS_DIR)):
        if not fn.endswith(".json"):
            continue
        pid = fn[:-5]
        if pid == target_preset_id:
            continue
        try:
            with open(os.path.join(PRESETS_DIR, fn), "r", encoding="utf-8") as f:
                pdata = json.load(f)
            if "actions" not in pdata or "grid" not in pdata:
                continue
            pdata = library.merge(pdata, pid, lib_index)
        except Exception:
            continue
        actions = pdata.get("actions") or {}
        aliases = pdata.get("aliases") or {}
        matched_key = action_name if action_name in actions else aliases.get(action_name, "")
        if not matched_key or matched_key not in actions:
            continue
        ainfo = actions[matched_key]
        strips_dir = os.path.join(resolve_skill_path(pdata.get("bundled_cache", f"resources/{pid}")), "strips")
        strip_path = resolve_strip_path(strips_dir, matched_key, ainfo)
        if not os.path.exists(strip_path):
            continue
        src_cw = int(pdata["grid"]["cell_width"])
        src_is_hd = pdata.get("render_style") == "hd" or src_cw >= 128
        src_frames = int(ainfo.get("frame_count") or len(ainfo.get("frames") or []) or 1)
        # Prefer: same render style > exact/closer frame count > bundled/deterministic skeleton id
        score = (
            0 if src_is_hd == target_is_hd else 1,
            abs(src_frames - n_frames),
            0 if matched_key == action_name else 1,
        )
        candidates.append((score, pid, strip_path, pdata, ainfo))

    if not candidates:
        return "", ""

    candidates.sort(key=lambda x: (x[0], x[1]))
    _, src_pid, src_strip_path, src_pdata, _ = candidates[0]
    src_cw = int(src_pdata["grid"]["cell_width"])
    src_ch = int(src_pdata["grid"]["cell_height"])
    src_is_hd = src_pdata.get("render_style") == "hd" or src_cw >= 128
    src_im = Image.open(src_strip_path).convert("RGBA")
    src_n = max(1, src_im.size[0] // src_cw)

    # Render a clean COLOR-CODED OUTER CONTOUR wireframe plate matching cols x rows
    # (no solid fills -> prevents cross-skeleton body/bobblehead leakage while preserving part identity)
    up = 2 if src_is_hd else 4
    resample = Image.Resampling.LANCZOS if src_is_hd else Image.Resampling.NEAREST
    plate = Image.new("RGBA", (cols * src_cw * up, rows * src_ch * up), (0, 0, 0, 0))
    for slot in range(min(n_frames, cols * rows)):
        src_idx = int(round(slot * (src_n - 1) / max(1, n_frames - 1))) if n_frames > 1 and src_n > 1 else min(slot, src_n - 1)
        raw_cell = np.array(src_im.crop((src_idx * src_cw, 0, (src_idx + 1) * src_cw, src_ch)))
        contour_cell = render_semantic_contour_cell(raw_cell)
        cell = Image.fromarray(contour_cell, "RGBA").resize((src_cw * up, src_ch * up), resample)
        r, c = divmod(slot, cols)
        plate.paste(cell, (c * src_cw * up, r * src_ch * up), cell)

    pose_plate_path = os.path.join(out_dir, f"{action_name}_pose_ref_auto.png")
    plate.save(pose_plate_path)
    return pose_plate_path, f"{src_pid}:{src_strip_path} ({src_n}f -> {n_frames}f, semantic-contour)"


def action_variations(args: argparse.Namespace, count: int, *, per_row: bool = False) -> list[str]:
    # Shuffle without replacement so a short batch explores distinct motions.
    directions = [
        "短促蓄力，动作紧凑，迅速回到起势",
        "延长准备阶段，重心压低，爆发后缓慢收势",
        "以躯干扭转带动四肢，强调连贯的大弧线和惯性",
        "以重心前移带动动作，在关键姿势短暂停顿后回稳",
    ]
    if args.name == "throw":
        directions = [
            "过肩投掷，抬膝蓄力，跨步落地，肘先行，投掷手越过头顶释放",
            "侧身投掷，降低重心，转髋带动投掷手从身后沿肩高横弧甩出",
            "快速短投，小幅后拉，肘部折叠，前臂从耳侧向前弹出，迅速回收",
            "低手投掷，屈膝摆臂后拉，手从髋侧向前上方抛出，身体顺势伸展",
        ]
    result = []
    while len(result) < count:
        emphasis = random.choice(["突出重心转移", "突出动作末端的惯性", "突出预备姿势的剪影", "突出速度变化"])
        random.shuffle(directions)
        for motion in directions:
            if len(result) == count:
                break
            if per_row:
                result.append(f"{motion}，{emphasis}")
                continue
            result.append(f"{args.desc}\n- 候选 {len(result)+1:02d} 的动作设计：{motion}，{emphasis}。"
                          "以原动作要求为准，整张表只演绎这一种动作。固定镜头、朝向、头部直径、肢体粗细和单层描边，"
                          "变化来自姿态和节奏，不缩放人物，不绘制编号。")
    return result


def save_variant_comparison(args: argparse.Namespace, count: int) -> None:
    strips = []
    for i in range(1, count + 1):
        path = os.path.join(args.out_dir, f"v{i:02d}", args.name + ".png")
        with Image.open(path) as strip:
            strips.append(strip.convert("RGBA"))
    _, preset = load_preset(args.preset)
    w, h = (int(preset["grid"][key]) for key in ("cell_width", "cell_height"))
    scale = max(1, 256 // max(w, h))
    cols = min(4, count)
    frames = []
    for t in range(max(strip.width for strip in strips) // w):
        frame = Image.new("RGB", (cols*w*scale, math.ceil(count/cols)*h*scale), (30, 36, 52))
        for i, strip in enumerate(strips):
            x, y = i % cols * w * scale, i // cols * h * scale
            # A loop may have had its duplicate closing pose trimmed.
            left = (t*w) % strip.width
            tile = strip.crop((left, 0, left+w, h)).resize((w*scale, h*scale), Image.NEAREST)
            frame.paste(tile, (x, y), tile)
            badge = Image.new("RGB", (26, 14), (48, 59, 80))
            ImageDraw.Draw(badge).text((3, 1), f"V{i+1:02d}", fill="white")
            frame.paste(badge.resize((52, 28), Image.NEAREST), (x+8, y+8))
        frames.append(frame)
    path = os.path.join(args.out_dir, "compare.gif")
    frames[0].save(path, save_all=True, append_images=frames[1:], loop=0,
                   duration=round(1000 / max(1, args.fps)), disposal=1)
    print(f"[review] {path}")


def row_actions(args: argparse.Namespace) -> None:
    """Generate one sheet, then reuse the normal staging splitter for each row."""
    os.makedirs(args.out_dir, exist_ok=True)
    plan = os.path.join(args.out_dir, "rows.json")
    if args.repostprocess:
        with open(plan, encoding="utf-8") as f:
            data = json.load(f)
        descriptions = data["descriptions"]
        if len(descriptions) != args.rows or data["frames"] != args.frames:
            raise ValueError("--rows and --frames must match rows.json")
    else:
        descriptions = args.row_desc or [args.desc] * args.rows
        with open(plan, "w", encoding="utf-8") as f:
            json.dump(dict(frames=args.frames, descriptions=descriptions), f, ensure_ascii=False, indent=2)
    fixed = bool(getattr(args, "pose_ref", None)) or not args.row_desc
    row_rule = (
        "每行按同一参考动作从第一帧起逐列复刻，保持姿势、步幅、重心、朝向及手脚时序一致。"
        "禁止错帧、换腿、镜像或调整动作幅度，仅允许像素描边和明暗细节有差异。"
        if fixed else "各行按指定的分行动作描述绘制。"
    )
    options = vars(args).copy()
    options.update(
        frames=args.frames * args.rows, grid=f"{args.frames}x{args.rows}",
        no_auto_pose_ref=True, row_descriptions=descriptions,
        split=",".join(f"v{i+1:02d}:{args.frames}" for i in range(args.rows)),
        desc=(f"{args.desc}\n每行从左到右恰好 {args.frames} 帧。{row_rule}"
              "严禁跨行续画、换行折叠或增减列数。\n"
              + "\n".join(f"第 {i+1} 行：{desc}" for i, desc in enumerate(descriptions))),
    )
    cmd_new_action(argparse.Namespace(**options))
    if not args.dry_run:
        save_variant_comparison(args, args.rows)


def repeated_actions(args: argparse.Namespace) -> None:
    os.makedirs(args.out_dir, exist_ok=True)
    if args.rows > 1:
        for i in range(1, args.repeat + 1):
            options = vars(args).copy()
            options.update(repeat=1, variant=i, out_dir=os.path.join(args.out_dir, f"sheet{i:02d}"))
            row_actions(argparse.Namespace(**options))
        return
    plan = os.path.join(args.out_dir, "variations.json")
    if args.repostprocess:
        with open(plan, encoding="utf-8") as f:
            descriptions = json.load(f)
        if len(descriptions) != args.repeat:
            raise ValueError("--repeat must match variations.json")
    else:
        descriptions = action_variations(args, args.repeat)
        with open(plan, "w", encoding="utf-8") as f:
            json.dump(descriptions, f, ensure_ascii=False, indent=2)
    for index, desc in enumerate(descriptions, 1):
        options = vars(args).copy()
        options.update(desc=desc, repeat=1, variant=index, no_auto_pose_ref=True,
                       out_dir=os.path.join(args.out_dir, f"v{index:02d}"))
        print(f"[variant {index}/{args.repeat}] {options['out_dir']}", flush=True)
        cmd_new_action(argparse.Namespace(**options))
    if not args.dry_run and not args.split:
        save_variant_comparison(args, args.repeat)


def cmd_new_action(args: argparse.Namespace) -> None:
    _, preset = load_preset(args.preset)
    grid = preset["grid"]
    cell_w, cell_h = int(grid["cell_width"]), int(grid["cell_height"])
    bundled_dir = resolve_skill_path(preset.get("bundled_cache", f"resources/{args.preset}"))
    bundled_strips_dir = os.path.join(bundled_dir, "strips")

    # Build a crisp 4x style-reference plate from bundled mannequin strip(s) (supports comma-separated multi-row refs like 'walk-0,walk-180')
    aliases = preset.get("aliases") or {}
    ref_action_arg = args.ref_action or preset.get("default_ref_action") or next(iter((preset.get("actions") or {}).keys()), "idle_breath")
    ref_tokens = [t.strip() for t in ref_action_arg.split(",") if t.strip()]
    ref_strips_cells: list[list[np.ndarray]] = []
    ref_cells: list[np.ndarray] = []
    for tok in ref_tokens:
        r_act = aliases.get(tok, tok)
        r_ainfo = (preset.get("actions") or {}).get(r_act, {})
        r_path = resolve_strip_path(bundled_strips_dir, r_act, r_ainfo)
        if not os.path.exists(r_path):
            raise FileNotFoundError(f"Reference mannequin strip not found: {r_path}")
        r_im = Image.open(r_path).convert("RGBA")
        r_n = max(1, r_im.size[0] // cell_w)
        strip_cells = [np.array(r_im.crop((i * cell_w, 0, (i + 1) * cell_w, cell_h))) for i in range(r_n)]
        ref_strips_cells.append(strip_cells)
        ref_cells.extend(strip_cells)

    # Measure reference standing height & foot-Y baseline + extract exact mannequin palette
    ref_hs, ref_foots, ref_cxs = [], [], []
    for arr in ref_cells:
        ys, xs = np.where(arr[:, :, 3] > 0)
        if len(ys):
            ref_hs.append(int(ys.max() - ys.min() + 1))
            ref_foots.append(int(ys.max()))
            ref_cxs.append(int(round(float(xs.mean()))))
    target_foot_y = int(np.median(ref_foots)) if ref_foots else cell_h - 14
    target_cx = int(np.median(ref_cxs)) if ref_cxs else cell_w // 2
    ref_palette = extract_palette(ref_cells, n_colors=24)

    os.makedirs(args.out_dir, exist_ok=True)
    if args.grid:
        cols, rows = [int(x) for x in args.grid.lower().split("x", 1)]
        ratio_map = {(6, 4): "3:2", (6, 6): "1:1", (4, 3): "4:3", (3, 2): "3:2", (4, 4): "1:1", (3, 3): "1:1", (5, 4): "5:4"}
        ratio = ratio_map.get((cols, rows), "3:2")
    else:
        cols, rows, ratio = choose_chunk_grid(args.frames, max_per_chunk=36)

    # Render a clean 4x reference plate matching cols x rows (multi-row if comma-separated strips given)
    up = 4
    ref_plate = Image.new("RGB", (cols * cell_w * up, rows * cell_h * up), (255, 255, 255))
    if getattr(args, "row_descriptions", None):
        ratio = "auto"
        for r in range(rows):
            samples = ref_strips_cells[0 if not getattr(args, "row_desc", None) or getattr(args, "pose_ref", None) else r % len(ref_strips_cells)]
            for c in range(cols):
                tile = Image.fromarray(samples[c % len(samples)]).resize((cell_w * up, cell_h * up), Image.NEAREST)
                ref_plate.paste(tile, (c * cell_w * up, r * cell_h * up), tile)
    elif len(ref_strips_cells) > 1:
        for r_idx, strip_cells in enumerate(ref_strips_cells[:rows]):
            for c_idx, arr in enumerate(strip_cells[:cols]):
                c_im = Image.fromarray(arr, "RGBA").resize((cell_w * up, cell_h * up), Image.NEAREST)
                ref_plate.paste(c_im, (c_idx * cell_w * up, r_idx * cell_h * up), c_im)
    else:
        for slot in range(min(len(ref_cells), cols * rows)):
            r, c = divmod(slot, cols)
            c_im = Image.fromarray(ref_cells[slot], "RGBA").resize((cell_w * up, cell_h * up), Image.NEAREST)
            ref_plate.paste(c_im, (c * cell_w * up, r * cell_h * up), c_im)
    ref_plate_path = os.path.join(args.out_dir, f"{args.name}_ref_plate.png")
    ref_plate.save(ref_plate_path)

    label = args.label or args.name
    pose_ref_path = args.pose_ref
    auto_pose_src = ""
    if not pose_ref_path and not getattr(args, "no_auto_pose_ref", False):
        pose_ref_path, auto_pose_src = find_same_action_pose_ref(
            args.name, args.preset, preset, cols, rows, args.frames, args.out_dir
        )
        if auto_pose_src:
            print(f"[auto-pose-ref] Found same action template: {auto_pose_src} -> {pose_ref_path}", flush=True)
        else:
            print(f"[auto-pose-ref] No existing '{args.name}' found in other skeletons; using self ref plate + prompt.", flush=True)

    loop_enabled = bool(getattr(args, "loop", False))
    prompt = build_new_action_prompt(
        args.name, label, args.desc, args.frames, cols, rows, args.facing, args.style,
        has_pose_ref=bool(pose_ref_path),
        skeleton_style_desc=str(preset.get("style_desc") or ""),
        loop=loop_enabled,
        independent_rows=bool(getattr(args, "row_descriptions", None)),
    )

    if args.dry_run or ((getattr(args, "variant", 0) or getattr(args, "row_descriptions", None)) and not args.repostprocess):
        prompt_path = os.path.join(args.out_dir, f"{args.name}_prompt.txt")
        with open(prompt_path, "w", encoding="utf-8") as f:
            f.write(prompt + "\n")
    if args.dry_run:
        print(f"[dry-run] prompt: {prompt_path}")
        print(f"[dry-run] new-action '{args.name}' ({args.frames} frames -> {cols}x{rows} grid, ratio={ratio})")
        print(f"[dry-run] ref plate: {ref_plate_path}")
        if pose_ref_path:
            print(f"[dry-run] pose ref : {pose_ref_path}" + (f" (auto: {auto_pose_src})" if auto_pose_src else ""))
        print(prompt)
        return

    raw_path = os.path.join(args.out_dir, f"{args.name}_raw.png")
    libtv_info: dict[str, Any] = {}
    if not args.repostprocess:
        tag = hashlib.sha1(f"{args.name}:{args.desc}:{args.frames}:{args.facing}:{pose_ref_path}".encode("utf-8")).hexdigest()[:6]
        node_name = f"new_act_{args.name}_{cols}x{rows}_{tag}"
        libtv_info = generate_via_libtv(
            ref_img_path=ref_plate_path,
            slot_y=40 + 650 * (getattr(args, "variant", 1) - 1),
            node_name=node_name,
            prompt=prompt,
            ratio=ratio,
            resolution=args.resolution,
            thinking=args.thinking,
            group_name=args.group,
            raw_out_path=raw_path,
            pose_ref_path=pose_ref_path,
        )
    elif not os.path.exists(raw_path):
        raise FileNotFoundError(f"--repostprocess requested but missing {raw_path}")

    # Recover 1x RGBA cells (preserve native alpha if present; otherwise flood-fill + enclosed white-hole keying)
    raw_im = Image.open(raw_path).convert("RGBA")
    raw_rgba = np.array(raw_im)
    raw_arr = raw_rgba[:, :, :3]
    H, W, _ = raw_arr.shape
    alpha_ch = raw_rgba[:, :, 3]
    if int((alpha_ch < 200).sum()) > int(H * W * 0.05):
        fg_hi = alpha_ch >= 128
    else:
        not_white = ~((raw_arr[:, :, 0] >= args.white_thresh) & (raw_arr[:, :, 1] >= args.white_thresh) & (raw_arr[:, :, 2] >= args.white_thresh))
        fg_hi = flood_bg_mask(raw_arr, thresh=args.white_thresh) & not_white
    step_y = H / float(rows * cell_h)
    step_x = W / float(cols * cell_w)

    cells: dict[int, np.ndarray] = {}
    for slot in range(args.frames):
        r, c = divmod(slot, cols)
        c1x = sample_cell_1x(raw_arr, fg_hi, r, c, cell_w, cell_h, step_y, step_x)
        c1x = clean_cell_1x(c1x, min_blob=8)
        if args.max_snap > 0:
            c1x = snap_cell_to_anchor(c1x, target_foot_y, target_cx, max_snap=args.max_snap)
        cells[slot] = c1x

    if ref_palette is not None and not args.no_match_palette:
        cells = quantize_to_palette(cells, ref_palette)

    loop_report: dict[str, Any] = {}
    if loop_enabled and args.frames >= 2:
        loop_report = measure_loop_closure(cells[0], cells[args.frames - 1])
        print(
            f"[loop-check] Initial F1 vs F{args.frames}: ok={loop_report['ok']} "
            f"iou={loop_report['iou']} color_match={loop_report['color_match']} "
            f"diff_px={loop_report['diff_px']}/{loop_report['union_px']}",
            flush=True,
        )
        if not loop_report["ok"] and not args.repostprocess:
            is_hd = preset.get("render_style") == "hd" or cell_w >= 128
            anchor_path = os.path.join(args.out_dir, f"{args.name}_loop_anchor.png")
            build_loop_anchor_plate(cells[0], cols, rows, args.frames, cell_w, cell_h, anchor_path, is_hd=is_hd)
            infill_raw_path = os.path.join(args.out_dir, f"{args.name}_loop_infill_raw.png")
            infill_prompt = (
                f"严格保持 {{{{REF_NODE}}}} 中第 1 格（帧 1）和最后一格（帧 {args.frames}）的素体角色 100% 原样不变（位置、比例、颜色、描边完全锁死），"
                f"仅在中间的完全透明空白格位（帧 2 至帧 {args.frames - 1}）中按从左到右、从上到下的顺序补全连续平滑的动作过渡帧，"
                f"使整组 {cols}列×{rows}行 网格的 {args.frames} 帧动画从帧 1 自然过渡并精准无缝闭环衔接回帧 {args.frames}。\n"
                + ("参考 {{POSE_NODE}} 的动作节奏与朝向，但角色外观与比例严格以 {{REF_NODE}} 为准。\n" if pose_ref_path else "")
                + f"动作说明：{args.desc}\n"
                + "必须输出原生透明背景 RGBA PNG（背景 Alpha=0 完全透明），严禁纯白背景、棋盘格伪透明、网格线、边框、数字编号或文字。"
            )
            infill_prompt_path = os.path.join(args.out_dir, f"{args.name}_loop_infill_prompt.txt")
            with open(infill_prompt_path, "w", encoding="utf-8") as f:
                f.write(infill_prompt + "\n")
            print(f"[loop-infill] F1 != F{args.frames}; running infill with anchor {anchor_path}", flush=True)
            infill_tag = hashlib.sha1(f"infill:{args.name}:{time.time()}".encode("utf-8")).hexdigest()[:6]
            infill_libtv = generate_via_libtv(
                ref_img_path=anchor_path,
                node_name=f"loop_infill_{args.name}_{infill_tag}",
                prompt=infill_prompt,
                ratio=ratio,
                resolution=args.resolution,
                thinking=args.thinking,
                group_name=args.group,
                raw_out_path=infill_raw_path,
                pose_ref_path=pose_ref_path,
                slot_y=360,
            )
            inf_im = Image.open(infill_raw_path).convert("RGBA")
            inf_rgba = np.array(inf_im)
            inf_rgb = inf_rgba[:, :, :3]
            iH, iW, _ = inf_rgb.shape
            i_alpha = inf_rgba[:, :, 3]
            if int((i_alpha < 200).sum()) > int(iH * iW * 0.05):
                inf_fg = i_alpha >= 128
            else:
                i_nw = ~((inf_rgb[:, :, 0] >= args.white_thresh) & (inf_rgb[:, :, 1] >= args.white_thresh) & (inf_rgb[:, :, 2] >= args.white_thresh))
                inf_fg = flood_bg_mask(inf_rgb, thresh=args.white_thresh) & i_nw
            istep_y = iH / float(rows * cell_h)
            istep_x = iW / float(cols * cell_w)
            new_cells: dict[int, np.ndarray] = {}
            for slot in range(args.frames):
                r, c = divmod(slot, cols)
                c1x = sample_cell_1x(inf_rgb, inf_fg, r, c, cell_w, cell_h, istep_y, istep_x)
                c1x = clean_cell_1x(c1x, min_blob=8)
                if args.max_snap > 0:
                    c1x = snap_cell_to_anchor(c1x, target_foot_y, target_cx, max_snap=args.max_snap)
                new_cells[slot] = c1x
            if ref_palette is not None and not args.no_match_palette:
                new_cells = quantize_to_palette(new_cells, ref_palette)
            after_report = measure_loop_closure(new_cells[0], new_cells[args.frames - 1])
            print(
                f"[loop-check] After infill F1 vs F{args.frames}: ok={after_report['ok']} "
                f"iou={after_report['iou']} color_match={after_report['color_match']} "
                f"diff_px={after_report['diff_px']}/{after_report['union_px']}",
                flush=True,
            )
            loop_report = {"initial": loop_report, "infill_triggered": True, "after_infill": after_report, "infill_libtv": infill_libtv}
            cells = new_cells
        else:
            loop_report = {"initial": loop_report, "infill_triggered": False}

    # Assemble 1-row x N-col horizontal strip PNG (or split into multiple staged actions if --split is provided)
    if args.split:
        # Format: "name:frames:fps:label:category:angle,name2:frames:fps:label:category:angle"
        cursor = 0
        sub_outputs = []
        for spec_tok in [t.strip() for t in args.split.split(",") if t.strip()]:
            parts = spec_tok.split(":")
            sname = parts[0].strip()
            sframes = int(parts[1])
            sfps = int(parts[2]) if len(parts) > 2 and parts[2] else args.fps
            slabel = parts[3].strip() if len(parts) > 3 and parts[3] else sname
            scat = parts[4].strip() if len(parts) > 4 and parts[4] else ""
            sangle = parts[5].strip() if len(parts) > 5 and parts[5] else ""

            sub_dir = os.path.join(args.out_dir, sname)
            if getattr(args, "row_descriptions", None):
                sname, slabel = args.name, label
            os.makedirs(sub_dir, exist_ok=True)
            s_strip = Image.new("RGBA", (sframes * cell_w, cell_h), (0, 0, 0, 0))
            for i in range(sframes):
                s_strip.paste(Image.fromarray(cells[cursor + i], "RGBA"), (i * cell_w, 0))
            cursor += sframes

            s_strip_path = os.path.join(sub_dir, f"{sname}.png")
            s_strip.save(s_strip_path)
            s_gif_l = os.path.join(sub_dir, f"{sname}_preview.gif")
            s_gif_d = os.path.join(sub_dir, f"{sname}_preview_dark.gif")
            save_strip_gif(s_strip, cell_w, cell_h, fps=sfps, out_gif_path=s_gif_l, scale=4, bg_rgb=(240, 242, 246))
            save_strip_gif(s_strip, cell_w, cell_h, fps=sfps, out_gif_path=s_gif_d, scale=4, bg_rgb=(24, 28, 43))
            s_qa_l = os.path.join(sub_dir, f"{sname}_qa_light.png")
            s_qa_d = os.path.join(sub_dir, f"{sname}_qa_dark.png")
            save_qa_preview(s_strip, s_qa_l, (240, 242, 246), scale=4)
            save_qa_preview(s_strip, s_qa_d, (24, 28, 43), scale=4)

            s_meta = {
                "name": sname,
                "label": slabel,
                "skeleton": args.preset,
                "preset": args.preset,
                "frame_count": sframes,
                "fps": sfps,
                "facing": "back" if sangle in ("135", "180") else args.facing,
                "back": sangle in ("135", "180"),
                "category": scat,
                "angle": sangle,
                "cell_size": [cell_w, cell_h],
                "strip_file": os.path.basename(s_strip_path),
                "gif_light": os.path.basename(s_gif_l),
                "gif_dark": os.path.basename(s_gif_d),
                "qa_light": os.path.basename(s_qa_l),
                "qa_dark": os.path.basename(s_qa_d),
                "libtv": libtv_info,
            }
            if getattr(args, "row_descriptions", None):
                s_meta["desc"] = args.row_descriptions[len(sub_outputs)]
                s_meta["back"] = args.facing == "back"
            with open(os.path.join(sub_dir, "staging_action.json"), "w", encoding="utf-8") as f:
                json.dump(s_meta, f, ensure_ascii=False, indent=2)
            sub_outputs.append((sname, sub_dir, s_strip_path, s_gif_l, s_qa_l))
            print(f"[split] {sname:14s}: {sframes}f @ {sfps}fps -> {s_strip_path} | {s_gif_l}", flush=True)
        return

    export_frames = args.frames
    if loop_enabled and export_frames >= 3:
        final_closure = loop_report.get("after_infill") if loop_report.get("infill_triggered") else loop_report.get("initial")
        if final_closure and final_closure.get("ok"):
            export_frames = args.frames - 1
            loop_report["trimmed_last_frame"] = True
            loop_report["original_frame_count"] = args.frames
            loop_report["exported_frame_count"] = export_frames
            print(
                f"[loop-trim] Dropped duplicate F{args.frames}; exporting {export_frames}-frame seamless loop.",
                flush=True,
            )
        else:
            loop_report["trimmed_last_frame"] = False

    strip_im = Image.new("RGBA", (export_frames * cell_w, cell_h), (0, 0, 0, 0))
    for i in range(export_frames):
        strip_im.paste(Image.fromarray(cells[i], "RGBA"), (i * cell_w, 0))
    strip_path = os.path.join(args.out_dir, f"{args.name}.png")
    strip_im.save(strip_path)

    # Save animated preview GIFs (light + dark) and QA strip previews for user review
    gif_light = os.path.join(args.out_dir, f"{args.name}_preview.gif")
    gif_dark = os.path.join(args.out_dir, f"{args.name}_preview_dark.gif")
    save_strip_gif(strip_im, cell_w, cell_h, fps=args.fps, out_gif_path=gif_light, scale=4, bg_rgb=(240, 242, 246))
    save_strip_gif(strip_im, cell_w, cell_h, fps=args.fps, out_gif_path=gif_dark, scale=4, bg_rgb=(24, 28, 43))

    qa_light = os.path.join(args.out_dir, f"{args.name}_qa_light.png")
    qa_dark = os.path.join(args.out_dir, f"{args.name}_qa_dark.png")
    save_qa_preview(strip_im, qa_light, (240, 242, 246), scale=4)
    save_qa_preview(strip_im, qa_dark, (24, 28, 43), scale=4)

    staging_meta = {
        "name": args.name,
        "label": label,
        "skeleton": args.preset,
        "preset": args.preset,
        "frame_count": export_frames,
        "fps": args.fps,
        "facing": args.facing,
        "back": args.facing == "back",
        "desc": args.desc,
        "cell_size": [cell_w, cell_h],
        "strip_file": os.path.basename(strip_path),
        "gif_light": os.path.basename(gif_light),
        "gif_dark": os.path.basename(gif_dark),
        "qa_light": os.path.basename(qa_light),
        "qa_dark": os.path.basename(qa_dark),
        "loop": bool(loop_enabled),
        "libtv": libtv_info,
        **({"loop_info": loop_report} if loop_report else {}),
    }
    meta_path = os.path.join(args.out_dir, "staging_action.json")
    with open(meta_path, "w", encoding="utf-8") as f:
        json.dump(staging_meta, f, ensure_ascii=False, indent=2)

    print(
        f"\n[review] New action '{args.name}' generated in STAGING (preset NOT modified yet):\n"
        f"  Strip PNG : {strip_path} ({strip_im.size[0]}x{strip_im.size[1]})\n"
        f"  GIF Light : {gif_light} ({args.fps} fps)\n"
        f"  GIF Dark  : {gif_dark} ({args.fps} fps)\n"
        f"  QA Strip  : {qa_light} | {qa_dark}\n"
        f"\nIf satisfied, commit it into the preset library with:\n"
        f"  python .agents/skills/sprite-action-studio/scripts/sprite_to_mannequin.py commit-action --staging {args.out_dir}",
        flush=True,
    )


# ---------------------------------------------------------------------------
# Subcommand 4: commit-action (Promote approved staged action into resources & preset)
# ---------------------------------------------------------------------------

def cmd_commit_action(args: argparse.Namespace) -> None:
    meta_path = os.path.join(args.staging, "staging_action.json")
    if not os.path.exists(meta_path):
        raise FileNotFoundError(f"Staging metadata not found: {meta_path}")
    with open(meta_path, "r", encoding="utf-8") as f:
        meta = json.load(f)

    action_name = args.name or meta["name"]
    preset_name = args.preset or meta.get("skeleton") or meta.get("preset", "64px_3h")
    preset_path, preset = load_preset(preset_name)

    src_strip = os.path.join(args.staging, meta["strip_file"])
    if not os.path.exists(src_strip):
        raise FileNotFoundError(f"Staged strip PNG not found: {src_strip}")

    bundled_dir = resolve_skill_path(preset.get("bundled_cache", f"resources/{preset_name}"))
    dst_strips_dir = os.path.join(bundled_dir, "strips")
    category = args.category or meta.get("category") or (action_name.split("_", 1)[0] if action_name.split("_", 1)[0] in ("idle", "walk", "run", "attack", "hurt", "downed") else "emote")
    angle = args.angle or meta.get("angle")
    if not angle:
        facing = meta.get("facing", "left")
        angle = {"front": "0", "back": "180", "left": "90", "right": "90"}.get(facing, "0")
    base_stem = category if action_name in (f"{category}_{angle}", f"{category}-{angle}") else action_name
    rel_strip = f"{category}/{base_stem}-{angle}.png"
    dst_strip = library.destination(preset_name, action_name, rel_strip, dst_strips_dir)
    os.makedirs(os.path.dirname(dst_strip), exist_ok=True)
    shutil.copy2(src_strip, dst_strip)

    entry: dict[str, Any] = {
        "label": args.label or meta.get("label", action_name),
        "frame_count": int(meta["frame_count"]),
        "fps": int(args.fps or meta.get("fps", 8)),
        "strip": rel_strip,
        "custom": True,
    }
    if meta.get("back"):
        entry["back"] = True
    if meta.get("loop"):
        entry["loop"] = True
    preset["actions"][action_name] = entry

    if args.group:
        groups = preset.setdefault("groups", {})
        grp_list = groups.setdefault(args.group, [])
        if action_name not in grp_list:
            grp_list.append(action_name)

    library.save(preset_path, preset)

    print(
        f"[commit] Added '{action_name}' ({entry['frame_count']} frames, {entry['fps']} fps) to preset '{preset_name}'!\n"
        f"  Action strip  : {dst_strip}\n"
        f"  Updated preset: {preset_path}"
        + (f"\n  Added to group: {args.group}" if args.group else ""),
        flush=True,
    )


# ---------------------------------------------------------------------------
# Subcommand 5: unpack (Reverse-slice finished sprite sheet -> 1x strips + GIFs)
# ---------------------------------------------------------------------------

def discover_sheet_spec(image_path: str) -> str:
    """Auto-find *_sheet.json in the same directory as the input image."""
    d = os.path.dirname(os.path.abspath(image_path))
    cands = sorted(f for f in os.listdir(d) if f.endswith("_sheet.json"))
    if len(cands) == 1:
        return os.path.join(d, cands[0])
    if len(cands) > 1:
        # Prefer one matching directory name if multiple exist
        dname = os.path.basename(d)
        for c in cands:
            if dname in c:
                return os.path.join(d, c)
        return os.path.join(d, cands[0])
    raise FileNotFoundError(f"No *_sheet.json found in {d}; pass --spec explicitly.")


def cmd_unpack(args: argparse.Namespace) -> None:
    img_path = os.path.abspath(args.image)
    if not os.path.exists(img_path):
        raise FileNotFoundError(f"Input sprite sheet not found: {img_path}")

    spec_path = os.path.abspath(args.spec) if args.spec else discover_sheet_spec(img_path)
    with open(spec_path, "r", encoding="utf-8") as f:
        spec = json.load(f)

    sheet = spec["sheet"]
    cols = int(sheet["cols"])
    rows = int(sheet["rows"])
    cell_w = int(sheet["cell_width"])
    cell_h = int(sheet["cell_height"])
    actions_spec: dict[str, dict[str, Any]] = spec.get("actions") or {}
    if not actions_spec:
        raise ValueError(f"No 'actions' found in spec: {spec_path}")

    stem = os.path.splitext(os.path.basename(img_path))[0]
    out_dir = args.out_dir or os.path.join(os.path.dirname(img_path), f"{stem}_unpacked")
    strips_dir = os.path.join(out_dir, "strips")
    gifs_dir = os.path.join(out_dir, "gifs")
    os.makedirs(strips_dir, exist_ok=True)
    os.makedirs(gifs_dir, exist_ok=True)

    im_rgba = Image.open(img_path).convert("RGBA")
    W, H = im_rgba.size
    arr_rgba = np.array(im_rgba)
    has_native_alpha = bool((arr_rgba[:, :, 3] < 128).any())
    native_w, native_h = cols * cell_w, rows * cell_h

    print(
        f"[unpack] image={img_path} ({W}x{H}, native_alpha={has_native_alpha})\n"
        f"[unpack] spec ={spec_path} ({cols}x{rows}, cell={cell_w}x{cell_h}, actions={len(actions_spec)})",
        flush=True,
    )

    # Recover 1x RGBA cells for every slot in the grid
    cells_1x: dict[int, np.ndarray] = {}
    sheet_1x = np.zeros((native_h, native_w, 4), dtype=np.uint8)

    if W == native_w and H == native_h and has_native_alpha:
        for idx in range(cols * rows):
            r, c = divmod(idx, cols)
            cell = arr_rgba[r * cell_h : (r + 1) * cell_h, c * cell_w : (c + 1) * cell_w].copy()
            cells_1x[idx] = cell
            sheet_1x[r * cell_h : (r + 1) * cell_h, c * cell_w : (c + 1) * cell_w] = cell
    else:
        rgb_arr = arr_rgba[:, :, :3]
        fg_hi = (arr_rgba[:, :, 3] >= 128) if has_native_alpha else flood_bg_mask(rgb_arr, thresh=args.white_thresh)
        step_y = H / float(native_h)
        step_x = W / float(native_w)
        for idx in range(cols * rows):
            r, c = divmod(idx, cols)
            c1x = sample_cell_1x(rgb_arr, fg_hi, r, c, cell_w, cell_h, step_y, step_x)
            c1x = clean_cell_1x(c1x, min_blob=args.min_blob)
            cells_1x[idx] = c1x
            sheet_1x[r * cell_h : (r + 1) * cell_h, c * cell_w : (c + 1) * cell_w] = c1x

    sheet_1x_im = Image.fromarray(sheet_1x, "RGBA")
    sheet_1x_path = os.path.join(out_dir, f"{stem}_1x_sheet.png")
    sheet_1x_im.save(sheet_1x_path)

    qa_light = os.path.join(out_dir, f"{stem}_qa_light.png")
    qa_dark = os.path.join(out_dir, f"{stem}_qa_dark.png")
    save_qa_preview(sheet_1x_im, qa_light, (240, 242, 246), scale=3)
    save_qa_preview(sheet_1x_im, qa_dark, (24, 28, 43), scale=3)

    bg_rgb = (24, 28, 43) if args.gif_bg == "dark" else (240, 242, 246)
    exported: dict[str, dict[str, Any]] = {}

    for aname, ainfo in actions_spec.items():
        frames = [int(x) for x in ainfo["frames"]]
        fps = float(ainfo.get("fps", 8))
        strip_im = Image.new("RGBA", (len(frames) * cell_w, cell_h), (0, 0, 0, 0))
        for i, fidx in enumerate(frames):
            cell_arr = cells_1x.get(fidx, np.zeros((cell_h, cell_w, 4), dtype=np.uint8))
            strip_im.paste(Image.fromarray(cell_arr, "RGBA"), (i * cell_w, 0))
        strip_path = os.path.join(strips_dir, f"{aname}.png")
        strip_im.save(strip_path)

        gif_path = os.path.join(gifs_dir, f"{aname}.gif")
        save_strip_gif(strip_im, cell_w, cell_h, fps=fps, out_gif_path=gif_path, scale=args.gif_scale, bg_rgb=bg_rgb)
        exported[aname] = {
            "label": ainfo.get("label", aname),
            "frames": frames,
            "fps": fps,
            "strip": os.path.relpath(strip_path, out_dir).replace("\\", "/"),
            "gif": os.path.relpath(gif_path, out_dir).replace("\\", "/"),
        }
        print(f"[unpack] {aname:12s} ({ainfo.get('label', aname)}): {len(frames):2d}f @ {fps:g}fps -> strip + gif", flush=True)

    print(
        f"\n[done] Unpacked {len(exported)} actions into {out_dir}\n"
        f"[done] 1x Sheet   : {sheet_1x_path} ({native_w}x{native_h})\n"
        f"[done] Strips dir : {strips_dir}\n"
        f"[done] GIFs dir   : {gifs_dir}\n"
        f"[done] QA previews: {qa_light} | {qa_dark}",
        flush=True,
    )


# ---------------------------------------------------------------------------
# Subcommand 6: convert-sheet (Batch-convert a full source character sheet -> mannequin)
# ---------------------------------------------------------------------------

def compute_action_scale_factors(
    src_cells: dict[int, np.ndarray],
    actions_catalog: dict[str, dict[str, Any]],
    selected_action_names: list[str],
    tol: float = 0.06,
) -> dict[int, float]:
    """Scale down oversized actions using both height & sqrt(foreground area),
    and inherit standing scale factors across sibling actions (e.g. diag_ne_idle -> diag_ne_hurt/downed).
    """
    action_med_h: dict[str, float] = {}
    action_med_sqa: dict[str, float] = {}
    for aname in selected_action_names:
        frames = actions_catalog[aname].get("frames") or []
        hs, sqas = [], []
        for idx in frames:
            m = src_cells[idx][:, :, 3] > 0
            if m.any():
                ys = np.where(m)[0]
                hs.append(int(ys.max() - ys.min() + 1))
                sqas.append(math.sqrt(float(m.sum())))
        if hs:
            action_med_h[aname] = float(np.median(hs))
            action_med_sqa[aname] = float(np.median(sqas))

    if not action_med_h:
        return {}
    ref_key = next((k for k in ("walk_down", "idle_breath", "idle", "run_down") if k in action_med_h), None)
    ref_h = action_med_h[ref_key] if ref_key else float(np.median(list(action_med_h.values())))
    ref_sqa = action_med_sqa[ref_key] if ref_key else float(np.median(list(action_med_sqa.values())))

    # First pass: direct scale-down for oversized actions (either height or sqrt(area) > ref * (1 + tol))
    action_scale: dict[str, float] = {}
    for aname in action_med_h:
        r_h = ref_h / action_med_h[aname] if action_med_h[aname] > 0 else 1.0
        r_a = ref_sqa / action_med_sqa[aname] if action_med_sqa[aname] > 0 else 1.0
        ratio = min(r_h, r_a)
        if ratio < (1.0 - tol):
            action_scale[aname] = max(0.78, ratio)

    # Second pass: propagate standing scale to sibling hurt/downed actions sharing prefix (e.g. diag_se_*, diag_ne_*)
    for prefix in ("diag_se_", "diag_ne_"):
        siblings = [a for a in selected_action_names if a.startswith(prefix)]
        scaled = [action_scale[a] for a in siblings if a in action_scale]
        if scaled:
            grp_ratio = min(scaled)
            for a in siblings:
                if a not in action_scale or action_scale[a] > grp_ratio:
                    action_scale[a] = grp_ratio

    frame_scale: dict[int, float] = {}
    for aname, ratio in action_scale.items():
        print(
            f"[scale] normalizing oversized action '{aname}': h={action_med_h[aname]:.1f}px, "
            f"area={action_med_sqa[aname]**2:.0f}px -> scale={ratio:.3f}",
            flush=True,
        )
        for idx in actions_catalog[aname].get("frames", []):
            frame_scale[idx] = ratio
    return frame_scale


def render_scaled_cell_up(cell_rgba: np.ndarray, up: int, scale: float) -> Image.Image:
    ch, cw, _ = cell_rgba.shape
    cw_up, ch_up = cw * up, ch * up
    if abs(scale - 1.0) < 1e-3:
        return Image.fromarray(cell_rgba, "RGBA").resize((cw_up, ch_up), Image.NEAREST)
    ys, xs = np.where(cell_rgba[:, :, 3] > 0)
    if len(ys) == 0:
        return Image.new("RGBA", (cw_up, ch_up), (0, 0, 0, 0))
    x0, y0, x1, y1 = int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1
    foot_y_up = y1 * up
    cx_up = 0.5 * (x0 + x1) * up
    crop = Image.fromarray(cell_rgba[y0:y1, x0:x1], "RGBA")
    new_w = max(1, int(round((x1 - x0) * up * scale)))
    new_h = max(1, int(round((y1 - y0) * up * scale)))
    resized = crop.resize((new_w, new_h), Image.NEAREST)
    canvas = Image.new("RGBA", (cw_up, ch_up), (0, 0, 0, 0))
    canvas.paste(resized, (int(round(cx_up - new_w * 0.5)), int(round(foot_y_up - new_h))), resized)
    return canvas


def build_convert_prompt(cols: int, rows: int, non_empty_count: int, style: str) -> str:
    style_text = STYLE_PROMPTS.get(style, STYLE_PROMPTS["smooth"])
    empty_cnt = cols * rows - non_empty_count
    empty_rule = (
        f"网格末尾共有 {empty_cnt} 个纯白空白格，必须保持100%纯白留空，严禁凭空添加人物或杂物。"
        if empty_cnt > 0
        else "网格中所有格子均有人物，严禁漏画、合并或错位。"
    )
    return (
        f"将 {{{{REF_NODE}}}} 中的 {cols}列×{rows}行 复古像素角色精灵表，"
        f"严格逐格 1:1 重绘为【{style_text}】像素精灵表。\n"
        "【严格构图与网格锁死】\n"
        f"- 保持完全相同的 {cols}列×{rows}行 隐形等距网格布局、每个小人在格子内的精确中心位置、脚底基线高度、头身比与像素大小，绝不漂移或缩放。\n"
        f"- {empty_rule}\n"
        "- 逐帧100%保留原图中每个动作的姿态、朝向（正面/侧面/背面）、四肢角度、受击后仰、倒地姿势与攻击动态。\n"
        "【去装束转为素体小人（绝对安全不漏点）】\n"
        "- 彻底移除原角色的所有头发、盔甲、披风、腰带、靴子、手套、武器与五官表情。\n"
        "- 统一替换为光滑圆头、浅暖灰米色光滑素体、极简浅灰色无袖打底背心与平角短裤，完全中性化、绝对不漏点。\n"
        "- 所有帧都属于同一个素体小人：头部直径、肩宽、身高、四肢粗细与配色在全图严格统一。\n"
        "【硬边复古像素与纯净背景】\n"
        "- 1px 深炭黑色闭合描边（#1C1C28），无抗锯齿模糊、无地面阴影，纯白色背景（#FFFFFF），无网格线或文字。"
    )


def cmd_convert_sheet(args: argparse.Namespace) -> None:
    _, preset = load_preset(args.preset)
    grid = dict(preset["grid"])
    actions_catalog = dict(preset["actions"])
    action_groups = dict(preset.get("groups") or {})
    action_aliases = dict(preset.get("aliases") or {})

    src_path = args.src or resolve_skill_path(preset["default_src"])
    if not os.path.exists(src_path):
        raise FileNotFoundError(f"Source sprite sheet not found: {src_path}")

    src_im = Image.open(src_path).convert("RGBA")
    cell_w, cell_h = int(grid["cell_width"]), int(grid["cell_height"])
    src_cols, src_rows = src_im.size[0] // cell_w, src_im.size[1] // cell_h

    selected = expand_action_selection(args.actions, actions_catalog, action_groups, action_aliases)
    # Keep only actions that reference source frame indices
    indexed_actions = [a for a in selected if actions_catalog[a].get("frames")]
    src_cells: dict[int, np.ndarray] = {}
    for idx in range(src_cols * src_rows):
        r, c = divmod(idx, src_cols)
        src_cells[idx] = np.array(src_im.crop((c * cell_w, r * cell_h, (c + 1) * cell_w, (r + 1) * cell_h)))

    seen: set[int] = set()
    target_indices: list[int] = []
    for aname in indexed_actions:
        for idx in actions_catalog[aname]["frames"]:
            if idx not in seen:
                seen.add(idx)
                target_indices.append(idx)

    os.makedirs(args.out_dir, exist_ok=True)
    chunks_dir = os.path.join(args.out_dir, "chunks")
    strips_dir = os.path.join(args.out_dir, "strips")
    os.makedirs(chunks_dir, exist_ok=True)
    os.makedirs(strips_dir, exist_ok=True)

    frame_scale = {} if args.no_normalize_scale else compute_action_scale_factors(src_cells, actions_catalog, indexed_actions)
    max_chunk = max(1, min(36, args.max_per_chunk))
    chunks = [target_indices[i : i + max_chunk] for i in range(0, len(target_indices), max_chunk)]
    print(f"[convert-sheet] {len(target_indices)} frames -> {len(chunks)} chunk(s)", flush=True)

    recovered: dict[int, np.ndarray] = {}
    for ci, frame_list in enumerate(chunks):
        c_cols, c_rows, ratio = choose_chunk_grid(len(frame_list), max_chunk)
        up = 4
        canvas = Image.new("RGB", (c_cols * cell_w * up, c_rows * cell_h * up), (255, 255, 255))
        for slot, idx in enumerate(frame_list):
            sr, sc = divmod(slot, c_cols)
            c_im = render_scaled_cell_up(src_cells[idx], up=up, scale=frame_scale.get(idx, 1.0))
            canvas.paste(c_im, (sc * cell_w * up, sr * cell_h * up), c_im)
        chunk_in = os.path.join(chunks_dir, f"chunk_{ci:02d}_in.png")
        chunk_raw = os.path.join(chunks_dir, f"chunk_{ci:02d}_raw.png")
        canvas.save(chunk_in)
        prompt = build_convert_prompt(c_cols, c_rows, len(frame_list), args.style)
        if args.dry_run:
            with open(os.path.join(chunks_dir, f"chunk_{ci:02d}_prompt.txt"), "w", encoding="utf-8") as f:
                f.write(prompt + "\n")
            print(f"[dry-run] chunk {ci}: {chunk_in} ({c_cols}x{c_rows}, ratio={ratio})")
            continue
        if not args.repostprocess:
            tag = sha1_file(chunk_in)[:6]
            generate_via_libtv(
                ref_img_path=chunk_in,
                node_name=f"conv_{args.preset}_c{ci:02d}_{c_cols}x{c_rows}_{tag}",
                prompt=prompt,
                ratio=ratio,
                resolution=args.resolution,
                thinking=args.thinking,
                group_name=args.group,
                raw_out_path=chunk_raw,
                slot_y=40 + ci * 520,
            )
        elif not os.path.isfile(chunk_raw):
            raise FileNotFoundError(f"--repostprocess requested but missing {chunk_raw}")
        raw_arr = np.array(Image.open(chunk_raw).convert("RGB"))
        H, W, _ = raw_arr.shape
        fg_hi = flood_bg_mask(raw_arr, thresh=args.white_thresh)
        step_y, step_x = H / float(c_rows * cell_h), W / float(c_cols * cell_w)
        for slot, idx in enumerate(frame_list):
            sr, sc = divmod(slot, c_cols)
            c1x = sample_cell_1x(raw_arr, fg_hi, sr, sc, cell_w, cell_h, step_y, step_x)
            recovered[idx] = clean_cell_1x(c1x, min_blob=8)

    if args.dry_run:
        return

    pal = extract_palette(list(recovered.values()), n_colors=args.colors)
    if pal is not None and args.colors > 0:
        recovered = quantize_to_palette(recovered, pal)

    for aname in indexed_actions:
        frames = actions_catalog[aname]["frames"]
        strip = Image.new("RGBA", (len(frames) * cell_w, cell_h), (0, 0, 0, 0))
        for i, idx in enumerate(frames):
            strip.paste(Image.fromarray(recovered[idx], "RGBA"), (i * cell_w, 0))
        strip.save(os.path.join(strips_dir, f"{aname}.png"))

    print(f"[done] Converted {len(indexed_actions)} actions into {strips_dir}", flush=True)


# ---------------------------------------------------------------------------
# Subcommand 7: migrate-actions (6-row Anchor-Col0 + Top/Bot Lines + Red Boxes)
# ---------------------------------------------------------------------------

def build_migration_prompt(meta: dict[str, Any]) -> str:
    cols = meta["cols"]
    rows = meta["rows"]
    row_lines = []
    for rinfo in meta["row_items"]:
        r1 = rinfo["row"] + 1
        nf = rinfo["frame_count"]
        empty_right = cols - 1 - nf
        empty_str = f"；第 {nf + 2}–{cols} 列无红框保持纯白留空" if empty_right > 0 else ""
        if rinfo["is_back"]:
            face_str = "背面朝向（严格照第1列红边锚点小人：1px 亮红色 #E60000 外描边、暗红 #962323 内部线、整颗后脑勺天蓝色 #66B8FF，严禁画脸和眼睛）"
        else:
            face_str = "正面/斜侧面朝向（严格照第1列黑边锚点小人：1px 纯黑色 #000000 外描边、深灰 #414141 内部线、亮黄色 #FFE680 脸部点出清晰纯黑 #000000 像素眼睛位置以明确视线朝向）"
        row_lines.append(
            f"- 第{r1}行【{rinfo['label']} / {rinfo['action']}】：第1列为风格锚点小人（保持不变），"
            f"将第 2–{nf + 1} 列共 {nf} 个红框内的灰色素体姿态逐格 1:1 迁移为同款带眼睛区块化素体，{face_str}{empty_str}。"
        )
    rows_block = "\n".join(row_lines)
    return (
        f"参考 {{{{REF_NODE}}}} 中的 {cols}列×{rows}行 动作迁移引导表（风格迁移格位填充模式）：\n"
        "【核心任务：严锁第 1 列纤细体型与红框尺寸，彻底抛弃原灰色粗胖比例】\n"
        "- 每一行最左侧（第1列）是 100% 实体的目标样式【八方旅人 3 头身纤细区块化素体小人（小圆头 + 窄躯干 + 修长双腿，带清晰像素眼睛位置）】，严格保持每行第1列锚点小人完全不变。\n"
        "- 每行右侧极淡的半透明浅灰虚影**仅仅指示动作姿势、四肢朝向与重心起伏**，该旧虚影原本是大头短腿粗胖体型，**严禁按浅灰虚影的头大小、头宽或腿长来描边填色**！\n"
        "- 必须彻底重构为第1列小人的**小圆头 + 纤细躯干 + 修长双腿**比例：头部高度和直径严格等于第1列小人的小圆头（比浅灰虚影的头明显小一圈），躯干宽度与站立宽度严格贴合红色矩形框宽度（红框尺寸 = 第1列实际角色宽×高），双腿比浅灰虚影更修长纤细；\n"
        "- 严格忠实每个红框内浅灰虚影的逐帧动作姿势与帧数（绝不漏画帧、绝不自由编造无关动作）；大动态姿态中伸出的手臂或腿部可以自然超出红框，但**头直径、身宽、腿粗与像素颗粒大小始终与第1列锚点小人 100% 等大**！\n"
        "- 6 种平涂语义色块严格与本行第1列锚点小人 100% 统一：\n"
        "  天蓝色 #66B8FF = 纤细光滑圆头/后脑勺；亮黄色 #FFE680 = 脸部（仅正/侧面，含清晰纯黑 #000000 像素眼位）；"
        "粉红色 #FF77CC = 手掌与手腕；薄荷绿 #70D888 = 纤细上躯干与双臂；薰衣草紫 #C288FF = 窄骨盆与清晰分离的修长双腿；钴蓝色 #3D62D6 = 双脚。\n"
        "【红线与红框清除规则】\n"
        "- **输出成品图时，彻底去除所有红色水平参考线和红色矩形边框，并彻底清除所有半透明浅灰残影**，仅保留干净的 100% 纯白色背景（#FFFFFF）与每个格子内重绘好的实色区块化素体小人；未画红框的空白列保持 100% 纯白留空。\n"
        "- 注意区分：红色直线框和水平线必须彻底清除，但背面朝向行（红边锚点行）的人物自身紧贴轮廓的 1px 亮红色 #E60000 背面描边必须完整保留！\n"
        "【逐行动作清单】\n"
        f"{rows_block}\n"
        "【硬边复古像素画质】\n"
        "- 纯平填色无渐变、无真实皮肤或衣物纹理、无抗锯齿模糊、无地面阴影、无文字或数字。"
    )


def cmd_migrate_actions(args: argparse.Namespace) -> None:
    preset_path, preset = load_preset(args.preset)
    grid = preset["grid"]
    cell_w, cell_h = int(grid["cell_width"]), int(grid["cell_height"])
    bundled_dir = resolve_skill_path(preset.get("bundled_cache", f"resources/{args.preset}"))
    strips_dir = os.path.join(bundled_dir, "strips")

    # Optional cross-skeleton migration: read source poses from --source-skeleton, anchor & save to --skeleton
    src_preset_name = getattr(args, "source_preset", "") or args.preset
    if src_preset_name != args.preset:
        _, src_preset = load_preset(src_preset_name)
        src_actions_catalog = src_preset["actions"]
        src_action_aliases = src_preset.get("aliases") or {}
        src_strips_dir = os.path.join(resolve_skill_path(src_preset.get("bundled_cache", f"resources/{src_preset_name}")), "strips")
    else:
        src_actions_catalog = preset["actions"]
        src_action_aliases = preset.get("aliases") or {}
        src_strips_dir = strips_dir

    # Parse action specs: support 'action_name' or 'action_name:start:end'
    row_specs: list[dict[str, Any]] = []
    for raw_tok in [t.strip() for t in args.actions.split(",") if t.strip()]:
        parts = raw_tok.split(":")
        akey = src_action_aliases.get(parts[0].strip(), parts[0].strip())
        if akey not in src_actions_catalog:
            raise ValueError(f"Unknown action '{akey}' in --actions (source skeleton: {src_preset_name})")
        ainfo = src_actions_catalog[akey]
        spath = resolve_strip_path(src_strips_dir, akey, ainfo)
        if not os.path.exists(spath):
            raise FileNotFoundError(f"Strip not found for '{akey}': {spath}")
        fslice = [int(parts[1]), int(parts[2])] if len(parts) == 3 else None
        anchor_im, anchor_ref = red_guide.pick_anchor_for_action(strips_dir, akey, ainfo)
        is_back = bool(ainfo.get("back")) or any(t in str(ainfo.get("strip", "")) for t in ("-135", "-180"))
        row_specs.append({
            "action": akey,
            "label": ainfo.get("label", akey),
            "strip_rel": resolve_strip_rel(akey, ainfo),
            "strip_path": spath,
            "frame_slice": fslice,
            "is_back": is_back,
            "anchor_rgba": anchor_im,
            "anchor_ref": anchor_ref,
        })

    os.makedirs(args.out_dir, exist_ok=True)
    guided_png = os.path.join(args.out_dir, "migration_input_guided.png")
    meta = red_guide.build_row_migration_sheet(
        row_specs=row_specs,
        strips_dir=strips_dir,
        out_png_path=guided_png,
        cell_w=cell_w,
        cell_h=cell_h,
        scale=args.scale,
        min_cols=args.min_cols,
        ghost_opacity=args.ghost_opacity,
    )
    prompt = build_migration_prompt(meta)
    prompt_path = os.path.join(args.out_dir, "migration_prompt.txt")
    with open(prompt_path, "w", encoding="utf-8") as f:
        f.write(prompt + "\n")

    print(
        f"[migrate] Built {meta['cols']}x{meta['rows']} guided migration sheet (ratio={meta['ratio']}) -> {guided_png}\n"
        f"[migrate] Meta   : {meta['meta_path']}\n"
        f"[migrate] Prompt : {prompt_path}",
        flush=True,
    )
    if args.build_only:
        return

    raw_out = os.path.join(args.out_dir, "migration_output_raw.png")
    if not args.repostprocess:
        tag = sha1_file(guided_png)[:6]
        m_slug = args.model.lower().replace(" ", "_").replace(".", "")[:10]
        node_name = f"migrate_{m_slug}_{meta['cols']}x{meta['rows']}_{tag}"
        generate_via_libtv(
            ref_img_path=guided_png,
            node_name=node_name,
            prompt=prompt,
            ratio=args.ratio or meta["ratio"],
            resolution=args.resolution,
            thinking=args.thinking,
            group_name=args.group,
            raw_out_path=raw_out,
            project_uuid=args.project,
            model=args.model,
        )
    elif not os.path.exists(raw_out):
        raise FileNotFoundError(f"--repostprocess requested but missing {raw_out}")

    if args.calibrated or args.model == "Lib Image 2.6 Pro":
        summary = red_guide.extract_row_migration_sheet_calibrated(
            raw_png_path=raw_out,
            meta_json_path=meta["meta_path"],
            out_dir=args.out_dir,
            white_thresh=args.white_thresh,
        )
    else:
        summary = red_guide.extract_row_migration_sheet(
            raw_png_path=raw_out,
            meta_json_path=meta["meta_path"],
            out_dir=args.out_dir,
            white_thresh=args.white_thresh,
        )

    # Group rows by action so multi-row slices (e.g. attack:0:8 + attack:8:16) stitch cleanly into one strip!
    by_action: dict[str, list[tuple[int, dict[str, Any]]]] = {}
    for idx, rinfo in enumerate(summary["rows"]):
        fslice = meta["row_items"][idx]["frame_slice"]
        by_action.setdefault(rinfo["action"], []).append((int(fslice[0]), rinfo))

    stitched_out: dict[str, tuple[str, str]] = {}
    for act, entries in by_action.items():
        entries.sort(key=lambda kv: kv[0])
        rel = entries[0][1]["strip_rel"]
        if len(entries) == 1:
            final_p = os.path.join(args.out_dir, "strips", rel.replace("/", os.sep))
            os.makedirs(os.path.dirname(final_p), exist_ok=True)
            shutil.copy2(entries[0][1]["strip_out"], final_p)
            stitched_out[act] = (rel, final_p)
        else:
            parts_im = [Image.open(e[1]["strip_out"]).convert("RGBA") for e in entries]
            total_w = sum(im.size[0] for im in parts_im)
            comb = Image.new("RGBA", (total_w, cell_h), (0, 0, 0, 0))
            xc = 0
            for im in parts_im:
                comb.paste(im, (xc, 0))
                xc += im.size[0]
            stitched_path = os.path.join(args.out_dir, "strips", rel.replace("/", os.sep))
            os.makedirs(os.path.dirname(stitched_path), exist_ok=True)
            comb.save(stitched_path)
            stitched_out[act] = (rel, stitched_path)

    if args.gif:
        gif_dir = os.path.join(args.out_dir, "gifs")
        os.makedirs(gif_dir, exist_ok=True)
        for act, (_, spath) in stitched_out.items():
            st_im = Image.open(spath).convert("RGBA")
            fps = src_actions_catalog.get(act, {}).get("fps", 8)
            save_strip_gif(st_im, cell_w, cell_h, fps=fps, out_gif_path=os.path.join(gif_dir, f"{act}.gif"))

    if args.apply:
        preset_dirty = False
        for act, (rel, spath) in stitched_out.items():
            if rel:
                dst = library.destination(args.preset, act, rel, strips_dir)
                os.makedirs(os.path.dirname(dst), exist_ok=True)
                shutil.copy2(spath, dst)
                print(f"[apply] Saved {dst}", flush=True)
                if act not in preset["actions"] and act in src_actions_catalog:
                    st_im = Image.open(spath)
                    sinfo = src_actions_catalog[act]
                    entry = {
                        "label": sinfo.get("label", act),
                        "frame_count": max(1, st_im.size[0] // cell_w),
                        "fps": int(sinfo.get("fps", 8)),
                        "strip": rel,
                    }
                    if sinfo.get("back"):
                        entry["back"] = True
                    preset["actions"][act] = entry
                    preset_dirty = True
        if preset_dirty:
            library.save(preset_path, preset)
            print(f"[apply] Registered migrated action(s) in {preset_path}", flush=True)

    print(
        f"\n[done] Extracted {len(summary['rows'])} migrated action strips -> {os.path.join(args.out_dir, 'strips')}\n"
        f"[done] Full 1x RGBA : {summary['full_1x_rgba']}\n"
        f"[done] QA Previews  : {summary['qa_light']} | {summary['qa_dark']}",
        flush=True,
    )


# ---------------------------------------------------------------------------
# Main Argument Parser
# ---------------------------------------------------------------------------

def main() -> None:
    ap = argparse.ArgumentParser(description="Mannequin Sprite Library & New-Action Generator CLI.")
    sub = ap.add_subparsers(dest="command", required=True)

    p_search = sub.add_parser("search", help="按动作名、标签、分类或别名搜索")
    p_search.add_argument("query")
    p_search.add_argument("--skeleton", "--preset")
    p_search.add_argument("--source", choices=["local", "github"], default="local")

    # skeletons
    sub.add_parser("skeletons", help="List all available mannequin skeletons / presets (offline)")

    # list
    p_list = sub.add_parser("list", help="List bundled mannequin actions, groups, and aliases for a skeleton (offline)")
    p_list.add_argument("--skeleton", "--preset", dest="preset", default="64px_3h", metavar="SKELETON", help="Skeleton/preset ID (default: 64px_3h)")
    p_list.add_argument("--all-skeletons", action="store_true", help="List all available skeletons instead of a single skeleton's actions")

    # pack (offline!)
    p_pack = sub.add_parser("pack", help="Export selected actions as 1xN strips and assemble a complete sprite sheet (offline, 0 libtv calls)")
    p_pack.add_argument("--skeleton", "--preset", dest="preset", default="64px_3h", metavar="SKELETON", help="Skeleton/preset ID (default: 64px_3h)")
    p_pack.add_argument("--actions", default="all", help="Comma-separated action/group names or 'all' (supports inline ':flip' suffix, e.g. idle_breath,idle_breath:flip)")
    p_pack.add_argument("--flip", default="", help="Comma-separated action/group names (or 'all') to horizontally mirror per-frame while keeping frame order 0..N-1")
    p_pack.add_argument("--sheet-layout", default="compact", choices=["compact", "rows", "grid"], help="Combined sheet layout: compact (default, tightest near-square), rows (1 row per action), grid (fixed --sheet-cols)")
    p_pack.add_argument("--sheet-cols", type=int, default=0, help="Override column count for compact/grid layout (0 = auto near-square for compact, 6 for grid)")
    p_pack.add_argument("--color-code", action="store_true", default=False, help="Tint each action with a distinct color and record color_tag in JSON (default: off)")
    p_pack.add_argument("--gif", action="store_true", help="Also render looping animated preview GIF per selected action")
    p_pack.add_argument("--no-export-json", dest="export_json", action="store_false", default=True, help="Disable exporting <name>_sheet.json metadata file (enabled by default)")
    p_pack.add_argument("--no-red-border", dest="red_border", action="store_false", default=True, help="Disable generating <name>_sheet_guided.png with code-drawn red bounding boxes (enabled by default)")
    p_pack.add_argument("--no-row-lines", dest="row_lines", action="store_false", default=True, help="Disable row top/bottom horizontal red guide lines on *_sheet_guided.png")
    p_pack.add_argument("--guide-scale", type=int, default=4, help="Nearest-neighbor upscale factor for *_sheet_guided.png (default: 4)")
    p_pack.add_argument("--name", default="", help="Output file stem")
    p_pack.add_argument("--out-dir", required=True, help="Output directory")

    # new-action (calls libtv General Image 3 -> staging strip + GIF!)
    p_new = sub.add_parser("new-action", help="Generate a NEW mannequin action via libtv General Image 3 -> strip PNG + preview GIF for review")
    p_new.add_argument("--skeleton", "--preset", dest="preset", default="64px_3h", metavar="SKELETON", help="Skeleton/preset ID (default: 64px_3h)")
    p_new.add_argument("--name", required=True, help="New action key (snake_case, e.g. cast_spell)")
    p_new.add_argument("--label", default="", help="Chinese/display label (e.g. 施法咏唱)")
    p_new.add_argument("--rows", type=int, default=1, help="Independent actions per image, one row per take; --frames is per row")
    p_new.add_argument("--row-desc", action="append", help="Optional motion per row; specify once for each row")
    p_new.add_argument("--repeat", type=int, default=1, help="Generate N varied takes in v01, v02, ... (default: 1)")
    p_new.add_argument("--frames", type=int, default=6, help="Number of frames for the new action (default: 6)")
    p_new.add_argument("--fps", type=int, default=8, help="Preview GIF & playback FPS (default: 8)")
    p_new.add_argument("--desc", required=True, help="Detailed frame-by-frame motion description")
    p_new.add_argument("--facing", default="left", choices=["front", "left", "right", "back", "auto"], help="Character facing direction (default: left)")
    p_new.add_argument("--ref-action", default="", help="Bundled action strip used as mannequin style reference (default: skeleton's default_ref_action)")
    p_new.add_argument("--pose-ref", default="", help="Optional motion/pose reference image path (passed alongside mannequin style ref; auto-discovered from other skeletons if omitted)")
    p_new.add_argument("--no-auto-pose-ref", action="store_true", help="Disable automatic lookup of same-name action templates from other skeletons")
    p_new.add_argument("--loop", action="store_true", help="Require first and last frames to match for seamless looping; auto-retries via F1/F_last anchor infill if inconsistent")
    p_new.add_argument("--grid", default="", help="Optional explicit grid CxR (e.g. 6x4 for 6-frame row-aligned cycles)")
    p_new.add_argument("--split", default="", help="Auto-split generated frames into multiple staged actions: 'name:frames:fps:label:cat:angle,...'")
    p_new.add_argument("--style", default="semantic", choices=list(STYLE_PROMPTS.keys()), help="Mannequin style (default: semantic)")
    p_new.add_argument("--resolution", default="2K", choices=["1K", "2K", "4K"], help="General Image 3 resolution (default: 2K)")
    p_new.add_argument("--thinking", default="HIGH", choices=["MINIMAL", "MEDIUM", "HIGH"], help="General Image 3 thinking level (default: HIGH)")
    p_new.add_argument("--group", default="精灵图转素体小人-General3", help="LibTV canvas group name")
    p_new.add_argument("--white-thresh", type=int, default=232, help="Background flood-fill threshold")
    p_new.add_argument("--max-snap", type=int, default=4, help="Foot-Y / center-X anchor snap clamp in px (0 disables)")
    p_new.add_argument("--no-match-palette", action="store_true", help="Do not quantize new action to bundled mannequin palette")
    p_new.add_argument("--repostprocess", action="store_true", help="Re-run 1x recovery & GIF export from existing <name>_raw.png")
    p_new.add_argument("--dry-run", action="store_true", help="Build ref plate & print prompt without calling libtv")
    p_new.add_argument("--out-dir", required=True, help="Staging output directory for user review")

    # commit-action
    p_commit = sub.add_parser("commit-action", help="Promote an approved staged action into resources/<skeleton>/strips/ & preset JSON")
    p_commit.add_argument("--staging", required=True, help="Staging directory produced by new-action")
    p_commit.add_argument("--skeleton", "--preset", dest="preset", default="", metavar="SKELETON", help="Override target skeleton/preset ID")
    p_commit.add_argument("--name", default="", help="Override action key name")
    p_commit.add_argument("--label", default="", help="Override display label")
    p_commit.add_argument("--fps", type=int, default=0, help="Override FPS")
    p_commit.add_argument("--category", default="", help="Strip subfolder category (e.g. idle, walk, run, attack, hurt, downed, combat, emote)")
    p_commit.add_argument("--angle", default="", help="Direction angle tag (0=front, 45=front-diag, 90=side, 135=back-diag, 180=back)")
    p_commit.add_argument("--group", default="", help="Optional preset group to add this action to (e.g. combat)")

    # unpack (reverse-slice finished sheet -> 1x strips + preview GIFs)
    p_unpack = sub.add_parser("unpack", help="Reverse-slice a finished character sprite sheet using *_sheet.json into 1x RGBA strips + preview GIFs")
    p_unpack.add_argument("image", help="Path to finished character sprite sheet PNG (1x or high-res AI output)")
    p_unpack.add_argument("--spec", default="", help="Path to *_sheet.json (auto-discovered in image folder if omitted)")
    p_unpack.add_argument("--out-dir", default="", help="Output directory (default: <image_dir>/<image_stem>_unpacked)")
    p_unpack.add_argument("--gif-scale", type=int, default=4, help="Nearest-neighbor GIF preview scale (default: 4)")
    p_unpack.add_argument("--gif-bg", default="light", choices=["light", "dark"], help="GIF preview background (default: light)")
    p_unpack.add_argument("--white-thresh", type=int, default=232, help="Background flood-fill threshold when image has no native alpha")
    p_unpack.add_argument("--min-blob", type=int, default=6, help="Minimum connected pixel count to keep during 1x cleanup (default: 6)")

    # convert-sheet (admin/batch)
    p_conv = sub.add_parser("convert-sheet", help="Batch-convert a character sprite sheet to mannequin strips via libtv General Image 3")
    p_conv.add_argument("--skeleton", "--preset", dest="preset", default="64px_3h", metavar="SKELETON", help="Skeleton/preset ID")
    p_conv.add_argument("--src", default="", help="Source character sprite sheet path")
    p_conv.add_argument("--actions", default="all", help="Actions/groups to convert")
    p_conv.add_argument("--max-per-chunk", type=int, default=36, help="Max cells per chunk (default: 36)")
    p_conv.add_argument("--style", default="semantic", choices=list(STYLE_PROMPTS.keys()))
    p_conv.add_argument("--resolution", default="2K", choices=["1K", "2K", "4K"])
    p_conv.add_argument("--thinking", default="HIGH", choices=["MINIMAL", "MEDIUM", "HIGH"])
    p_conv.add_argument("--group", default="精灵图转素体小人-General3")
    p_conv.add_argument("--white-thresh", type=int, default=232)
    p_conv.add_argument("--colors", type=int, default=24)
    p_conv.add_argument("--no-normalize-scale", action="store_true")
    p_conv.add_argument("--dry-run", action="store_true", help="Export reference PNGs and prompts without generating")
    p_conv.add_argument("--repostprocess", action="store_true", help="Recover existing chunks/chunk_NN_raw.png files offline")
    p_conv.add_argument("--out-dir", required=True)

    # migrate-actions (6-row Anchor-Col0 + Horizontal Lines + Red-Boxed Action Grid)
    p_mig = sub.add_parser("migrate-actions", help="Migrate up to 6+ rows of legacy or cross-skeleton actions into a target skeleton via row-anchored red-boxed sheet")
    p_mig.add_argument("--skeleton", "--preset", dest="preset", default="64px_3h", metavar="SKELETON", help="Target skeleton/preset ID (default: 64px_3h)")
    p_mig.add_argument("--source-skeleton", "--source-preset", dest="source_preset", default="", metavar="SRC_SKELETON", help="Optional source skeleton to read pose strips from (defaults to --skeleton)")
    p_mig.add_argument("--actions", required=True, help="Comma-separated action names (supports 'name:start:end' slices), e.g. 6 rows: diag_se_idle,diag_se_run,diag_se_hurt,diag_se_downed,diag_ne_idle,diag_ne_run")
    p_mig.add_argument("--scale", type=int, default=4, help="Nearest-neighbor upscale factor for guided input sheet (default: 4)")
    p_mig.add_argument("--ghost-opacity", type=float, default=0.22, help="Opacity (0.0..1.0) of proportion-normalized right-side pose ghost sprites (default: 0.22)")
    p_mig.add_argument("--min-cols", type=int, default=0, help="Minimum total columns including anchor col (e.g. 9 for 9x6 = 3:2)")
    p_mig.add_argument("--model", default="Lib Image 2.6 Pro", help="LibTV image model (default: Lib Image 2.6 Pro; also supports General Image 3)")
    p_mig.add_argument("--calibrated", action="store_true", default=False, help="Force Column-0 optical-ruler calibrated extraction (auto-enabled for Lib Image 2.6 Pro)")
    p_mig.add_argument("--ratio", default="", help="Override LibTV aspect ratio (default: auto from cols/rows)")
    p_mig.add_argument("--resolution", default="2K", choices=["1K", "2K", "4K"], help="General Image 3 resolution (default: 2K)")
    p_mig.add_argument("--thinking", default="HIGH", choices=["MINIMAL", "MEDIUM", "HIGH"], help="General Image 3 thinking level (default: HIGH)")
    p_mig.add_argument("--project", default="", help="Optional LibTV canvas project UUID (omit to use cwd .libtv/project.json)")
    p_mig.add_argument("--group", default="", help="Optional LibTV group name")
    p_mig.add_argument("--white-thresh", type=int, default=232, help="Background flood-fill threshold")
    p_mig.add_argument("--build-only", action="store_true", help="Only build migration_input_guided.png & prompt without calling libtv")
    p_mig.add_argument("--repostprocess", action="store_true", help="Re-extract 1x strips from existing migration_output_raw.png")
    p_mig.add_argument("--gif", action="store_true", help="Also export 4x looping GIF preview per migrated strip")
    p_mig.add_argument("--apply", action="store_true", help="Copy extracted 1x transparent strips back into resources/<skeleton>/strips/")
    p_mig.add_argument("--out-dir", required=True, help="Output directory")

    # init-skeleton (one-shot custom skeleton onboarding: 3view / aseprite / single, pixel or hd)
    p_init = sub.add_parser("init-skeleton", help="One-shot custom skeleton onboarding: 3-view anchor + base actions + QA gate + preset/preview install")
    p_init.add_argument("--skeleton", "--preset", dest="skeleton", required=True, metavar="SKELETON", help="New skeleton ID (e.g. 64px_tall_m or 256px_hd_doll)")
    p_init.add_argument("--src", required=True, help="Source reference image (3-view / single sprite / HD illustration) OR directory of layered .aseprite files")
    p_init.add_argument("--label", default="", help="Chinese/display label for the skeleton")
    p_init.add_argument("--render-style", default="pixel", choices=["pixel", "hd"], help="Rendering style: pixel (64x64 quantized pixel art, default) or hd (non-pixel smooth 2D lineart, default 256x256)")
    p_init.add_argument("--cell-size", type=int, default=0, help="Override cell width/height in px (0 = 64 for pixel, 256 for hd)")
    p_init.add_argument("--mode", default="auto", choices=["auto", "3view", "aseprite", "single"], help="Input pipeline mode (default: auto)")
    p_init.add_argument("--target-height", type=int, default=0, help="Override standing height in px (0 = auto-detect for pixel / ~80%% of cell-size for hd)")
    p_init.add_argument("--style-desc", default="", help="Optional custom style description written into preset JSON for future new-action prompts")
    p_init.add_argument("--skip-combat", action="store_true", help="Skip generating attack_left/hurt/downed combat actions (useful for offline aseprite conversion)")
    p_init.add_argument("--max-workers", type=int, default=4, help="Parallel LibTV generation workers (default: 4)")
    p_init.add_argument("--project", default="", help="Optional LibTV project UUID")
    p_init.add_argument("--group", default="", help="Optional LibTV canvas group name (default: 素体骨架-<skeleton>)")
    p_init.add_argument("--dry-run", action="store_true", help="Detect mode, build anchor plates & print plan without calling LibTV")
    p_init.add_argument("--repostprocess", action="store_true", help="Re-extract calibrated 1x strips from existing *_raw.png files without calling LibTV")
    p_init.add_argument("--no-install", action="store_true", help="Stage outputs in --out-dir only without installing into presets/ & resources/")
    p_init.add_argument("--force-install", action="store_true", help="Install into presets/ & resources/ even if QA gate reports failures")
    p_init.add_argument("--out-dir", default="", help="Working/staging directory (default: gen/mannequin/init_<skeleton>)")

    appearance = sub.add_parser("transfer-appearance", aliases=["形象迁移"], help="角色图 + 骨架八向图直出透明八向 PNG")
    appearance.add_argument("--character", required=True, type=Path)
    target = appearance.add_mutually_exclusive_group(required=True)
    target.add_argument("--skeleton", help="内置骨架 ID")
    target.add_argument("--guide", type=Path, help="自定义骨架八向图")
    appearance.add_argument("--out-dir", required=True, type=Path)
    appearance.add_argument("--project", default="", help="LibTV 画布 UUID")
    appearance.add_argument("--dry-run", action="store_true", help="离线检查双图并导出提示词")

    args = ap.parse_args()
    if args.command in {"形象迁移", "transfer-appearance"}:
        try:
            cmd_appearance(args)
        except (OSError, ValueError, RuntimeError) as exc:
            ap.error(str(exc))
        return
    if args.command in {"new-action", "convert-sheet", "migrate-actions", "init-skeleton"}:
        prepare = "build_only" if args.command == "migrate-actions" else "dry_run"
        if not args.repostprocess and not getattr(args, prepare) and not shutil.which("libtv"):
            flag = prepare.replace("_", "-")
            ap.error(f"未找到 libtv。加 --{flag} 准备材料，提供其他生图方式或回传原图后用 --repostprocess 处理。")
    if args.command == "search":
        try:
            library.search(args.query, args.source, args.skeleton)
        except (ValueError, OSError, KeyError) as exc:
            ap.error(str(exc))
        return
    if args.command == "skeletons":
        cmd_skeletons(args)
    elif args.command == "init-skeleton":
        init_skeleton.run_init_skeleton(args)
    elif args.command == "list":
        cmd_list(args)
    elif args.command == "pack":
        cmd_pack(args)
    elif args.command == "new-action":
        if args.repeat < 1:
            ap.error("--repeat must be positive")
        if args.rows < 1 or args.frames < 1:
            ap.error("--rows and --frames must be positive")
        if args.row_desc and (args.rows == 1 or len(args.row_desc) != args.rows):
            ap.error("supply exactly one --row-desc per row with --rows > 1")
        if args.rows > 1 and (args.grid or args.split or args.loop):
            ap.error("--rows sets its own grid and split; --loop infill requires single-action mode")
        if args.repeat > 1:
            repeated_actions(args)
        elif args.rows > 1:
            row_actions(args)
        else:
            cmd_new_action(args)
    elif args.command == "commit-action":
        cmd_commit_action(args)
    elif args.command == "unpack":
        cmd_unpack(args)
    elif args.command == "convert-sheet":
        cmd_convert_sheet(args)
    elif args.command == "migrate-actions":
        cmd_migrate_actions(args)


if __name__ == "__main__":
    main()
