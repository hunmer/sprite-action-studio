"""Optional standalone snapshot. The live preview uses serve.py."""
import argparse
import base64
import json
from pathlib import Path

from action_library import ROOT, catalog, library

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--skeleton", "--preset")
    parser.add_argument("--out", type=Path, default=ROOT / "preview_offline.html")
    args = parser.parse_args()
    template = ROOT / "preview.html"
    if args.out.resolve() == template:
        parser.error("preview.html 是服务页面，请另选导出路径")
    data = catalog("local", args.skeleton)
    for sk in data:
        for row in sk["actions"]:
            root = library() if row["dataUrl"].startswith("/library/") else ROOT
            row["dataUrl"] = "data:image/png;base64," + base64.b64encode((root / row["strip"]).read_bytes()).decode()
    html = template.read_text()
    start = html.index("const response = await fetch")
    end = html.index("query.oninput", start)
    payload = json.dumps(data).replace("<", r"\u003c")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(html[:start] + "source.hidden=true;const SKELETONS=" + payload + ";\n" + html[end:])
    print(args.out)
