"""Optional standalone snapshot. The live preview uses serve.py."""
import argparse
import base64
import json
from pathlib import Path
from urllib.parse import unquote

from action_library import ROOT, catalog, library

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--skeleton", "--preset")
    parser.add_argument("--out", type=Path, default=ROOT / "preview_offline.html")
    args = parser.parse_args()
    preview = ROOT / "preview"
    template = preview / "preview.html"
    stylesheet = preview / "preview.css"
    script = preview / "preview.js"
    if args.out.resolve() in (template, stylesheet, script):
        parser.error("导出路径不能覆盖预览源文件")
    data = catalog("local", args.skeleton)
    for sk in data:
        for row in sk["actions"]:
            root = library() if row["dataUrl"].startswith("/library/") else ROOT
            row["dataUrl"] = "data:image/png;base64," + base64.b64encode((root / row["strip"]).read_bytes()).decode()
            for key in ("mountUrl", "foregroundUrl"):
                if key in row:
                    file = library() / unquote(row[key].removeprefix("/library/"))
                    row[key] = "data:image/png;base64," + base64.b64encode(file.read_bytes()).decode()
    html = template.read_text(encoding="utf-8")
    css = stylesheet.read_text(encoding="utf-8")
    js = script.read_text(encoding="utf-8")
    if any(sk["id"] == "64px_3h" for sk in data):
        for path in (ROOT / "resources/64px_3h/mounts").glob("*.png"):
            url = "data:image/png;base64," + base64.b64encode(path.read_bytes()).decode()
            js = js.replace("/" + path.relative_to(ROOT).as_posix(), url)
    start = js.index("const response = await fetch")
    end = js.index("query.oninput", start)
    payload = json.dumps(data).replace("<", r"\u003c")
    js = js[:start] + "source.hidden=true;const SKELETONS=" + payload + ";\n" + js[end:]
    html = html.replace('<link rel="stylesheet" href="/preview/preview.css">', f"<style>\n{css}</style>")
    html = html.replace('<script src="/preview/preview.js"></script>', f"<script>\n{js}</script>")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(html, encoding="utf-8")
    print(args.out)
