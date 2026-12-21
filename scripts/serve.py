"""Local preview. Expose the page, catalog, PNG assets and library install."""
import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlsplit

from action_library import ROOT, catalog, library
from install_library import snapshot as install_snapshot, start as install_start


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        url = urlsplit(self.path)
        path = unquote(url.path)
        if path in ("/", "/preview.html", "/preview/", "/preview/preview.html"):
            return self.reply("text/html", (ROOT / "preview/preview.html").read_bytes())
        if path == "/preview/preview.css":
            return self.reply("text/css", (ROOT / "preview/preview.css").read_bytes())
        if path in ("/preview/preview.js", "/preview/weapons.js", "/preview/effects.js", "/preview/sounds.js"):
            return self.reply("text/javascript", (ROOT / path[1:]).read_bytes())
        if path.startswith("/resources/sounds/") and path.endswith(".wav"):
            root = (ROOT / "resources/sounds").resolve()
            file = (ROOT / path[1:]).resolve()
            if file.parent == root and file.is_file():
                return self.reply("audio/wav", file.read_bytes())
        if path == "/api/actions":
            source = parse_qs(url.query).get("source", ["local"])[0]
            try:
                data = catalog(source, self.server.skeleton)
            except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
                return self.reply("application/json", json.dumps({"error": str(exc)}).encode(), 502)
            return self.reply("application/json", json.dumps(data).encode())
        if path == "/api/install/status":
            try:
                data = install_snapshot()
            except OSError as exc:
                return self.reply("application/json", json.dumps({"error": str(exc)}).encode(), 500)
            return self.reply("application/json", json.dumps(data).encode())
        for prefix, root in (("/resources/", ROOT / "resources"), ("/library/", library())):
            if path.startswith(prefix) and path.endswith(".png"):
                file = (root / path[len(prefix):]).resolve()
                if root.resolve() in file.parents and file.is_file():
                    return self.reply("image/png", file.read_bytes())
        self.send_error(404)

    def do_POST(self):
        path = unquote(urlsplit(self.path).path)
        length = int(self.headers.get("Content-Length") or 0)
        if length:
            self.rfile.read(length)
        if path == "/api/install":
            if not install_start():
                return self.reply("application/json", json.dumps({"error": "安装正在进行中，请等待完成"}).encode(), 409)
            return self.reply("application/json", json.dumps({"ok": True}).encode())
        self.send_error(404)

    def reply(self, mime, body, code=200):
        self.send_response(code)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--skeleton", "--preset")
    args = parser.parse_args()
    with ThreadingHTTPServer(("127.0.0.1", args.port), Handler) as server:
        server.skeleton = args.skeleton
        print(f"http://127.0.0.1:{server.server_port}/preview/preview.html", flush=True)
        server.serve_forever()
