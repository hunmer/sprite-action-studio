#!/usr/bin/env python3
"""Universal Sprite-Sheet Motion Transfer (End-to-End via LibTV + General image V2.1).

Takes ANY reference pose sprite sheet (--pose-sheet + --cell) or folder of animation strips
(--pose-dir) + a target character reference image (--ref), and generates a pixel-exact 1x RGBA
sprite sheet (plus sliced strips when input is a strip folder).

Pipeline:
  1. pack_and_segment.py : merge frames into a LibTV-friendly grid & build 1px-outlined semantic template.
  2. LibTV upload + run  : upload template (SHA1-cached) & character ref, run General image V2.1 (2K).
  3. postprocess_grid.py : recover crisp 1x RGBA pixel art, QA metrics, previews, and sliced strips.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.request

SKILL_DIR = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
TPL_PATH = os.path.join(SKILL_DIR, "templates", "prompt_generic.txt")
PACK_SCRIPT = os.path.join(SKILL_DIR, "scripts", "pack_and_segment.py")
POST_SCRIPT = os.path.join(SKILL_DIR, "scripts", "postprocess_grid.py")


def sha1_file(path: str) -> str:
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def parse_last_json(text: str) -> dict:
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


def run_libtv(cmd, cwd: str) -> dict:
    proc = subprocess.run(cmd, cwd=cwd, text=True, capture_output=True)
    if proc.returncode != 0:
        raise RuntimeError(
            f"Command failed (rc={proc.returncode}): {' '.join(cmd)}\n"
            f"STDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
        )
    return parse_last_json(proc.stdout)


def ensure_group(group_name: str, cwd: str):
    if not group_name:
        return
    proc = subprocess.run(["libtv", "group", group_name], cwd=cwd, text=True, capture_output=True)
    if proc.returncode != 0:
        run_libtv(["libtv", "group", "create", group_name], cwd=cwd)


def upload_cached(label: str, path: str, group: str, x: int, y: int, cache_path: str, cwd: str, use_cache: bool) -> str:
    cache = {}
    if use_cache and os.path.exists(cache_path):
        try:
            with open(cache_path, "r", encoding="utf-8") as f:
                cache = json.load(f)
        except Exception:
            cache = {}

    file_hash = sha1_file(path)
    cache_key = f"{group or 'root'}::{file_hash}"
    if use_cache and cache_key in cache:
        node_key = cache[cache_key]
        chk = subprocess.run(
            ["libtv", "node", node_key] + (["-g", group] if group else []),
            cwd=cwd, text=True, capture_output=True,
        )
        if chk.returncode == 0:
            return node_key

    cmd = ["libtv", "upload", label, "-f", os.path.abspath(path), "--x", str(x), "--y", str(y)]
    if group:
        cmd.extend(["-g", group])
    data = run_libtv(cmd, cwd=cwd)
    node_key = data["nodeKey"]

    if use_cache:
        os.makedirs(os.path.dirname(cache_path), exist_ok=True)
        cache[cache_key] = node_key
        with open(cache_path, "w", encoding="utf-8") as f:
            json.dump(cache, f, ensure_ascii=False, indent=2)
    return node_key


def build_auto_action_lines(manifest: dict) -> str:
    """Auto-generate concise per-row (row, col) action descriptions from manifest.json."""
    rows = manifest["grid"]["rows"]
    cols = manifest["grid"]["cols"]
    by_row = {r: [] for r in range(rows)}
    for cm in manifest["cells"]:
        by_row[cm["row"]].append(cm)

    lines = []
    for r in range(rows):
        row_cells = by_row[r]
        if not row_cells:
            continue
        # Group consecutive frames of the same animation in this row
        spans = []
        for cm in row_cells:
            tag = cm["anim"] + ("(背面红边)" if cm.get("isBack") else "")
            if spans and spans[-1]["tag"] == tag and spans[-1]["c_end"] + 1 == cm["col"]:
                spans[-1]["c_end"] = cm["col"]
                spans[-1]["f_end"] = cm["frame"] + 1
            else:
                spans.append({
                    "tag": tag,
                    "c_start": cm["col"],
                    "c_end": cm["col"],
                    "f_start": cm["frame"] + 1,
                    "f_end": cm["frame"] + 1,
                })
        parts = []
        for sp in spans:
            if sp["c_start"] == sp["c_end"]:
                coord = f"({r + 1},{sp['c_start'] + 1})"
                fr = f"第{sp['f_start']}帧"
            else:
                coord = f"({r + 1},{sp['c_start'] + 1})-({r + 1},{sp['c_end'] + 1})"
                fr = f"第{sp['f_start']}-{sp['f_end']}帧"
            parts.append(f"{coord} {sp['tag']}动作{fr}")
        lines.append(f"第{r + 1}行：" + "；".join(parts) + "。")
    empty_cnt = rows * cols - manifest["frameCount"]
    if empty_cnt > 0:
        lines.append(f"注意：网格末尾共{empty_cnt}个空白格保持纯白留空，严禁绘制多余人物。")
    return "\n".join(lines)


def render_generic_prompt(
    manifest: dict,
    tmpl_node: str,
    char_node: str,
    char_desc: str,
    head_rule: str,
    weapon_desc: str,
    accessory_rule: str,
    action_lines: str,
) -> str:
    with open(TPL_PATH, "r", encoding="utf-8") as f:
        text = f.read()

    if manifest.get("hasBackFrames"):
        outline_rule = "黑色外描边=正面或侧面朝向；亮红色外描边=背面朝向（仅见后脑勺、头发/头饰与背部服饰，严禁画脸和眼睛）；"
    else:
        outline_rule = "黑色外描边=全部帧均为正面或侧面朝向的1像素深色外轮廓；"

    if manifest.get("hasWeapon") or weapon_desc:
        wdesc = weapon_desc.strip() if weapon_desc else "参考角色的随身武器/法杖"
        weapon_rule = f"\n- 青绿色块（#2EC4B6）=手持的{wdesc}（全帧统一保持同一件武器，随动作举起、挥击或倒地横卧身旁，严禁残留青绿色模板色块）；"
    else:
        weapon_rule = ""

    hrule = head_rule.strip() if head_rule else "严格按参考角色的发型、发色与头饰绘制，贴合模板头部比例"
    acc = accessory_rule.strip() if accessory_rule else "服装配饰与细节在所有动作帧之间保持严格一致，不得随机左右互换或增删。"

    return (
        text.replace("{{COLS}}", str(manifest["grid"]["cols"]))
            .replace("{{ROWS}}", str(manifest["grid"]["rows"]))
            .replace("{{FRAME_COUNT}}", str(manifest["frameCount"]))
            .replace("{{TMPL_NODE}}", f"{{{{Node {tmpl_node}}}}}")
            .replace("{{CHAR_NODE}}", f"{{{{Node {char_node}}}}}")
            .replace("{{CHAR_DESC}}", char_desc.strip())
            .replace("{{OUTLINE_RULE}}", outline_rule)
            .replace("{{HEAD_RULE}}", hrule)
            .replace("{{WEAPON_RULE}}", weapon_rule)
            .replace("{{ACCESSORY_RULE}}", acc)
            .replace("{{ACTION_LINES}}", action_lines.strip())
    )


def main():
    ap = argparse.ArgumentParser(description="Universal sprite-sheet motion transfer via LibTV + General image V2.1.")
    src_g = ap.add_mutually_exclusive_group(required=True)
    src_g.add_argument("--pose-dir", help="Folder of reference pose animation strips (e.g. Idle.png, Run.png)")
    src_g.add_argument("--pose-sheet", help="Reference pose grid sprite sheet PNG")
    ap.add_argument("--cell", default=None, help="Cell size W or WxH (required for --pose-sheet; auto for --pose-dir)")
    ap.add_argument("--order", default=None, help="Comma-separated strip order when using --pose-dir")
    ap.add_argument("--grid", default=None, help="Override packed grid CxR (e.g. 8x6, 6x6)")
    ap.add_argument("--ratio", default=None, help="Override LibTV aspect ratio (e.g. 4:3, 1:1)")
    ap.add_argument("--has-weapon", action="store_true", help="Annotate weapon/staff protrusions in teal (#2EC4B6)")
    ap.add_argument("--weapon-desc", default="", help="Description of target character's weapon/staff")
    ap.add_argument("--head-rule", default="", help="Rule for adapting head/hat/hair (e.g. keep hat or replace hat with short hair)")
    ap.add_argument("--back-anims", default="", help="Comma-separated back-facing animation names (red outline)")
    ap.add_argument("--back-cells", default="", help="Comma-separated 1-based r:c back-facing cells")
    ap.add_argument("--actions-file", default="", help="Optional UTF-8 text file with custom per-row/cell action descriptions")
    ap.add_argument("--ref", required=True, help="Target character reference image path")
    ap.add_argument("--name", required=True, help="Character short name / output prefix")
    ap.add_argument("--desc", required=True, help="Detailed appearance description of the target character")
    ap.add_argument("--accessory-rule", default="", help="Left/right rule for asymmetric accessories")
    ap.add_argument("--out-dir", required=True, help="Output directory")
    ap.add_argument("--model", default="General image V2.1", help="LibTV image model (default: General image V2.1)")
    ap.add_argument("--quality", default="2K", help="Resolution quality (default: 2K)")
    ap.add_argument("--group", default="精灵图动作迁移", help="LibTV canvas group name")
    ap.add_argument("--cwd", default=os.getcwd(), help="Working directory containing .libtv/project.json")
    ap.add_argument("--scale", type=int, default=4, help="Template upscale factor (default: 4)")
    ap.add_argument("--no-cache", action="store_true", help="Disable template upload cache")
    ap.add_argument("--max-snap", type=int, default=2, help="Per-cell foot-Y snap limit in px (0 disables; default: 2)")
    ap.add_argument("--colors", type=int, default=40, help="Unified pixel palette size (0 disables; default: 40)")
    ap.add_argument("--no-perfect-pixel", action="store_true", help="Disable phase alignment, defringe, and quantization")
    ap.add_argument("--dry-run", action="store_true", help="Build template and print prompt without calling LibTV")
    args = ap.parse_args()
    if not args.dry_run and not shutil.which("libtv"):
        ap.error("未找到 libtv。加 --dry-run 准备材料，使用其他方式生图后用 postprocess_grid.py 处理。")

    os.makedirs(args.out_dir, exist_ok=True)
    tmpl_dir = os.path.join(args.out_dir, "template")

    # Phase 1: Pack & segment reference pose sprite sheet
    pack_cmd = [sys.executable, PACK_SCRIPT, "--out-dir", tmpl_dir, "--scale", str(args.scale)]
    if args.pose_dir:
        pack_cmd.extend(["--src-dir", args.pose_dir])
    else:
        pack_cmd.extend(["--src-sheet", args.pose_sheet])
    if args.cell:
        pack_cmd.extend(["--cell", args.cell])
    if args.order:
        pack_cmd.extend(["--order", args.order])
    if args.grid:
        pack_cmd.extend(["--grid", args.grid])
    if args.ratio:
        pack_cmd.extend(["--ratio", args.ratio])
    if args.has_weapon:
        pack_cmd.append("--has-weapon")
    if args.back_anims:
        pack_cmd.extend(["--back-anims", args.back_anims])
    if args.back_cells:
        pack_cmd.extend(["--back-cells", args.back_cells])

    pack_proc = subprocess.run(pack_cmd, text=True, capture_output=True)
    if pack_proc.returncode != 0:
        raise RuntimeError(f"pack_and_segment failed:\n{pack_proc.stdout}\n{pack_proc.stderr}")
    pack_info = json.loads(pack_proc.stdout)

    with open(pack_info["manifest"], "r", encoding="utf-8") as f:
        manifest = json.load(f)

    if args.actions_file:
        with open(args.actions_file, "r", encoding="utf-8") as f:
            action_lines = f.read()
    else:
        action_lines = build_auto_action_lines(manifest)

    if args.dry_run:
        print("=== PACK INFO ===")
        print(json.dumps(pack_info, ensure_ascii=False, indent=2))
        print("\n=== RENDERED PROMPT ===")
        print(render_generic_prompt(
            manifest, "<TMPL_NODE>", "<CHAR_REF>",
            args.desc, args.head_rule, args.weapon_desc, args.accessory_rule, action_lines,
        ))
        return

    # Phase 2: Upload to LibTV & run General image V2.1
    ts = time.strftime("%m%d_%H%M%S")
    ensure_group(args.group, args.cwd)
    cache_path = os.path.join(args.cwd, ".libtv", "sprite_transfer_cache.json")

    tmpl_node = upload_cached(
        f"pose_tmpl_{pack_info['grid']}_{ts}", pack_info["tmplScaled"],
        args.group, 60, 60, cache_path, args.cwd, use_cache=(not args.no_cache),
    )
    char_node = upload_cached(
        f"ref_{args.name}_{ts}", args.ref,
        args.group, 60, 420, cache_path, args.cwd, use_cache=False,
    )

    prompt = render_generic_prompt(
        manifest, tmpl_node, char_node,
        args.desc, args.head_rule, args.weapon_desc, args.accessory_rule, action_lines,
    )
    ratio = manifest["grid"]["ratio"]

    create_cmd = [
        "libtv", "node", "--x", "480", "--y", "60",
        "create", f"{args.name}_transfer_{ts}", "-t", "image",
        "-s", f"model={args.model}",
        "-s", "modeType=image2image",
        "-s", f"ratio={ratio}",
        "--left", tmpl_node,
        "--left", char_node,
        "--prompt", prompt,
    ]
    if args.model == "Lib Image 2.6 Pro":
        create_cmd.extend(["-s", f"resolution={args.quality}", "-s", "quality=high"])
    else:
        create_cmd.extend(["-s", f"quality={args.quality}"])
    if args.group:
        create_cmd.extend(["-g", args.group])

    gen_node = run_libtv(create_cmd, cwd=args.cwd)["newNodeKey"]
    run_cmd = ["libtv", "node", gen_node, "--run"] + (["-g", args.group] if args.group else [])
    run_data = run_libtv(run_cmd, cwd=args.cwd)
    urls = run_data.get("data", {}).get("url") or []
    if not urls:
        raise RuntimeError(f"No output URL returned for {gen_node}: {json.dumps(run_data, ensure_ascii=False)[:600]}")

    url = urls[0]
    ext = ".jpg" if url.lower().endswith((".jpg", ".jpeg")) else ".png"
    raw_path = os.path.join(args.out_dir, f"{args.name}_raw{ext}")
    urllib.request.urlretrieve(url, raw_path)

    # Phase 3: Post-process to 1x RGBA + sliced strips
    post_cmd = [
        sys.executable, POST_SCRIPT,
        "--raw", raw_path,
        "--manifest", pack_info["manifest"],
        "--gt-mask", pack_info["gtMask"],
        "--out-dir", args.out_dir,
        "--prefix", args.name,
        "--max-snap", str(args.max_snap),
        "--colors", str(args.colors),
    ]
    if args.no_perfect_pixel:
        post_cmd.append("--no-perfect-pixel")

    post_proc = subprocess.run(post_cmd, text=True, capture_output=True)
    if post_proc.returncode != 0:
        raise RuntimeError(f"postprocess_grid failed:\n{post_proc.stdout}\n{post_proc.stderr}")

    print(json.dumps({
        "ok": True,
        "template": pack_info,
        "tmplNode": tmpl_node,
        "charNode": char_node,
        "genNode": gen_node,
        "url": url,
        "rawPath": os.path.abspath(raw_path),
        "postprocess": json.loads(post_proc.stdout),
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
