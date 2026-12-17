#!/usr/bin/env python3
"""End-to-end generator for 72-frame (384x832, 6x13, 64x64/cell) Octopath-style pixel sprite sheets.

Workflow:
  1. Uploads (or reuses cached) reusable 6x6 semantic color-block templates (Sheet A & Sheet B).
  2. Uploads the target character 3-view reference image to LibTV.
  3. Runs General image V2.1 (1:1, 2K, image2image) for Sheet A and Sheet B in parallel with per-cell action prompts.
  4. Downloads raw 2K outputs and runs postprocess_sheet.py to recover crisp 1x pixel-exact 384x832 RGBA.
"""

import argparse
import concurrent.futures
import contextlib
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.request

try:
    import fcntl
except ImportError:
    fcntl = None


@contextlib.contextmanager
def canvas_write_lock(cwd: str):
    """Serialize canvas-mutating libtv commands (group/upload/node create) across concurrent runs."""
    if fcntl is None:
        yield
        return
    lock_dir = os.path.join(cwd, ".libtv")
    os.makedirs(lock_dir, exist_ok=True)
    lock_path = os.path.join(lock_dir, "canvas_write.lock")
    with open(lock_path, "w") as lf:
        fcntl.flock(lf.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lf.fileno(), fcntl.LOCK_UN)


SKILL_DIR = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
RES_DIR = os.path.join(SKILL_DIR, "resources")
TPL_DIR = os.path.join(SKILL_DIR, "templates")
POST_SCRIPT = os.path.join(SKILL_DIR, "scripts", "postprocess_sheet.py")


def sha1_file(path: str) -> str:
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def parse_last_json(text: str) -> dict:
    """Parse the last JSON object from libtv stdout (which may emit multiple JSON blocks)."""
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
        raise RuntimeError(f"Failed to parse JSON from libtv output:\n{text[:800]}")
    return objs[-1]


def run_libtv(cmd: list[str], cwd: str) -> dict:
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
    cache_key = f"{group or 'root'}::{label}::{file_hash}"
    if use_cache and cache_key in cache:
        node_key = cache[cache_key]
        # Verify node still exists on canvas
        chk = subprocess.run(["libtv", "node", node_key] + (["-g", group] if group else []),
                             cwd=cwd, text=True, capture_output=True)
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


def render_prompt(tpl_file: str, tmpl_node: str, char_node: str, char_desc: str, accessory_rule: str) -> str:
    with open(tpl_file, "r", encoding="utf-8") as f:
        text = f.read()
    acc = accessory_rule.strip() if accessory_rule else "服装配饰与细节在正面、侧面、背面及各帧之间保持严格一致，不得随机左右互换或增删。"
    return (
        text.replace("{{TMPL_NODE}}", f"{{{{Node {tmpl_node}}}}}")
            .replace("{{CHAR_NODE}}", f"{{{{Node {char_node}}}}}")
            .replace("{{CHAR_DESC}}", char_desc.strip())
            .replace("{{ACCESSORY_RULE}}", acc)
    )


def create_node_only(node_name: str, tmpl_node: str, char_node: str, prompt: str,
                     model: str, quality: str, group: str, x: int, y: int, cwd: str) -> str:
    """Create the generation node sequentially so concurrent canvas writes never clobber each other."""
    cmd = ["libtv", "node", "--x", str(x), "--y", str(y), "create", node_name, "-t", "image",
           "-s", f"model={model}", "-s", "modeType=image2image", "-s", "ratio=1:1",
           "--left", tmpl_node, "--left", char_node, "--prompt", prompt]
    if model == "General Image 3":
        cmd.extend(["-s", f"resolution={quality}", "-s", "thinking=HIGH", "-s", "outputType=png"])
    elif model == "Lib Image 2.6 Pro":
        cmd.extend(["-s", f"resolution={quality}", "-s", "quality=high"])
    else:
        cmd.extend(["-s", f"quality={quality}"])
    if group:
        cmd.extend(["-g", group])
    data = run_libtv(cmd, cwd=cwd)
    return data["newNodeKey"]


def run_existing_node(sheet_tag: str, node_key: str, group: str, out_path: str, cwd: str) -> dict:
    cmd = ["libtv", "node", node_key, "--run"]
    if group:
        cmd.extend(["-g", group])
    data = run_libtv(cmd, cwd=cwd)
    urls = data.get("data", {}).get("url") or []
    if not urls:
        raise RuntimeError(f"No output URL returned for {node_key}: {json.dumps(data, ensure_ascii=False)[:500]}")
    url = urls[0]
    ext = ".jpg" if url.lower().endswith(".jpg") or url.lower().endswith(".jpeg") else ".png"
    final_path = out_path + ext
    urllib.request.urlretrieve(url, final_path)
    return {"sheet": sheet_tag, "nodeKey": node_key, "url": url, "rawPath": final_path}


def main():
    ap = argparse.ArgumentParser(description="Generate a 72-frame (384x832) Octopath sprite sheet via libtv.")
    ap.add_argument("--ref", required=True, help="Path to character reference image (3-view chibi pixel art recommended)")
    ap.add_argument("--name", required=True, help="Character short name / prefix (e.g. B8_var_9)")
    ap.add_argument("--desc", required=True, help="Detailed appearance description of the character")
    ap.add_argument("--accessory-rule", default="", help="Optional left/right rule for asymmetric accessories (e.g. side sash, shoulder pauldron)")
    ap.add_argument("--out-dir", required=True, help="Output directory for raw 2K images and final 1x RGBA sprites")
    ap.add_argument("--sheet", choices=["all", "A", "B"], default="all", help="Which 6x6 sheet(s) to generate (default: all)")
    ap.add_argument("--model", default="General Image 3", help="LibTV image model (default: General Image 3)")
    ap.add_argument("--quality", default="2K", help="Resolution quality (default: 2K)")
    ap.add_argument("--group", default="八方旅人72帧精灵图生成", help="LibTV canvas group name (empty for canvas root)")
    ap.add_argument("--cwd", default=os.getcwd(), help="Working directory containing .libtv/project.json")
    ap.add_argument("--tmpl-a", default=os.path.join(RES_DIR, "tmpl_seg_sheetA_4x_guided.png"), help="Sheet A red-guided semantic template path")
    ap.add_argument("--tmpl-b", default=os.path.join(RES_DIR, "tmpl_seg_sheetB_4x_guided.png"), help="Sheet B red-guided semantic template path")
    ap.add_argument("--no-cache", action="store_true", help="Disable template upload nodeKey cache")
    ap.add_argument("--sequential", action="store_true", help="Run Sheet A and Sheet B sequentially instead of in parallel")
    ap.add_argument("--max-snap", type=int, default=2, help="Per-cell foot-anchor snap limit in px (default: 2)")
    ap.add_argument("--colors", type=int, default=40, help="Unified pixel-art palette size (0 disables quantization, default: 40)")
    ap.add_argument("--no-perfect-pixel", action="store_true", help="Disable phase alignment, defringe, and palette quantization")
    ap.add_argument("--dry-run", action="store_true", help="Print rendered prompts without calling libtv")
    args = ap.parse_args()
    if not args.dry_run and not shutil.which("libtv"):
        ap.error("未找到 libtv。加 --dry-run 准备材料，使用其他方式生图后用 postprocess_sheet.py 处理。")

    os.makedirs(args.out_dir, exist_ok=True)
    ts = time.strftime("%m%d_%H%M%S")

    if args.dry_run:
        if args.sheet in ("all", "A"):
            print("=== SHEET A PROMPT ===")
            print(render_prompt(os.path.join(TPL_DIR, "prompt_sheetA.txt"), "<TMPL_A>", "<CHAR_REF>", args.desc, args.accessory_rule))
        if args.sheet in ("all", "B"):
            print("\n=== SHEET B PROMPT ===")
            print(render_prompt(os.path.join(TPL_DIR, "prompt_sheetB.txt"), "<TMPL_B>", "<CHAR_REF>", args.desc, args.accessory_rule))
        return

    # Phase 1: Group, uploads, and node creation serialized under canvas_write_lock
    with canvas_write_lock(args.cwd):
        ensure_group(args.group, args.cwd)
        cache_path = os.path.join(args.cwd, ".libtv", "octopath_sprite_72_cache.json")
        use_cache = not args.no_cache

        char_node = upload_cached(f"ref_{args.name}_{ts}", args.ref, args.group, 60, 60, cache_path, args.cwd, use_cache=False)
        jobs = []
        if args.sheet in ("all", "A"):
            tmpl_a_node = upload_cached("octopath72_tmpl_seg_sheetA", args.tmpl_a, args.group, 60, 420, cache_path, args.cwd, use_cache)
            prompt_a = render_prompt(os.path.join(TPL_DIR, "prompt_sheetA.txt"), tmpl_a_node, char_node, args.desc, args.accessory_rule)
            jobs.append(("A", f"{args.name}_sheetA_{ts}", tmpl_a_node, prompt_a, 480, 60, os.path.join(args.out_dir, f"{args.name}_sheetA_raw")))
        if args.sheet in ("all", "B"):
            tmpl_b_node = upload_cached("octopath72_tmpl_seg_sheetB", args.tmpl_b, args.group, 60, 780, cache_path, args.cwd, use_cache)
            prompt_b = render_prompt(os.path.join(TPL_DIR, "prompt_sheetB.txt"), tmpl_b_node, char_node, args.desc, args.accessory_rule)
            jobs.append(("B", f"{args.name}_sheetB_{ts}", tmpl_b_node, prompt_b, 480, 480, os.path.join(args.out_dir, f"{args.name}_sheetB_raw")))

        created_jobs = []
        for (tag, nname, tnode, prm, x, y, outp) in jobs:
            nkey = create_node_only(nname, tnode, char_node, prm, args.model, args.quality, args.group, x, y, args.cwd)
            created_jobs.append((tag, nkey, outp))

    # Phase 2: Trigger generation in parallel (or sequentially if --sequential)
    gen_results = {}
    if args.sequential or len(created_jobs) == 1:
        for (tag, nkey, outp) in created_jobs:
            res = run_existing_node(tag, nkey, args.group, outp, args.cwd)
            gen_results[res["sheet"]] = res
    else:
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as ex:
            futs = {
                ex.submit(run_existing_node, tag, nkey, args.group, outp, args.cwd): tag
                for (tag, nkey, outp) in created_jobs
            }
            for fut in concurrent.futures.as_completed(futs):
                res = fut.result()
                gen_results[res["sheet"]] = res

    post_cmd = [sys.executable, POST_SCRIPT, "--out-dir", args.out_dir, "--prefix", args.name,
                "--max-snap", str(args.max_snap), "--colors", str(args.colors)]
    if args.no_perfect_pixel:
        post_cmd.append("--no-perfect-pixel")
    if "A" in gen_results:
        post_cmd.extend(["--sheet-a", gen_results["A"]["rawPath"]])
    if "B" in gen_results:
        post_cmd.extend(["--sheet-b", gen_results["B"]["rawPath"]])

    post_proc = subprocess.run(post_cmd, text=True, capture_output=True)
    if post_proc.returncode != 0:
        raise RuntimeError(f"Postprocess failed:\n{post_proc.stdout}\n{post_proc.stderr}")

    final = {
        "ok": True,
        "charNode": char_node,
        "generated": gen_results,
        "postprocess": json.loads(post_proc.stdout),
    }
    print(json.dumps(final, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
