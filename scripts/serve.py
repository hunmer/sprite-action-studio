"""Local preview. Only expose the page, catalog and PNG assets."""
import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlsplit

from action_library import ROOT, catalog, library


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        url = urlsplit(self.path)
        path = unquote(url.path)
        if path in ("/", "/preview.html"):
            return self.reply("text/html", (ROOT / "preview.html").read_bytes())
        if path == "/api/actions":
            source = parse_qs(url.query).get("source", ["local"])[0]
            try:
                data = catalog(source, self.server.skeleton)
            except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
                return self.reply("application/json", json.dumps({"error": str(exc)}).encode(), 502)
            return self.reply("application/json", json.dumps(data).encode())
        for prefix, root in (("/resources/", ROOT / "resources"), ("/library/", library())):
            if path.startswith(prefix) and path.endswith(".png"):
                file = (root / path[len(prefix):]).resolve()
                if file.is_relative_to(root.resolve()) and file.is_file():
                    return self.reply("image/png", file.read_bytes())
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
        print(f"http://127.0.0.1:{server.server_port}/preview.html", flush=True)
        server.serve_forever()
