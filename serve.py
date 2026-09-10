#!/usr/bin/env python3
"""Serve the dashboard locally and let its refresh button re-run collection.

  python serve.py            http://127.0.0.1:8787 , opens a browser
  python serve.py --port N   pick a different port
  python serve.py --no-open  do not launch a browser

Binds to loopback only -- the payload contains account emails and usage figures.
"""
from __future__ import annotations

import argparse
import http.server
import json
import socketserver
import sys
import threading
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from aiusage import config, report  # noqa: E402

_refresh_lock = threading.Lock()


class Handler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT), **kwargs)

    def _json(self, status: int, body: dict) -> None:
        raw = json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):  # noqa: N802
        if self.path in ("/", "/index.html"):
            self.send_response(302)
            self.send_header("Location", "/web/index.html")
            self.end_headers()
            return
        super().do_GET()

    def do_POST(self):  # noqa: N802
        if self.path != "/api/refresh":
            self._json(404, {"error": "not found"})
            return
        # One collection at a time: two concurrent runs would interleave writes
        # into data/usage.json and the history file.
        if not _refresh_lock.acquire(blocking=False):
            self._json(409, {"error": "collection already running"})
            return
        try:
            payload = report.build(ROOT)
            settings = config.load(ROOT)["settings"]
            report.write(ROOT, payload, keep_history=settings.get("keep_history", True))
            self._json(200, {
                "ok": True,
                "generated_at": payload["generated_at"],
                "accounts": len(payload["accounts"]),
            })
        except Exception as exc:
            self._json(500, {"error": f"{type(exc).__name__}: {exc}"})
        finally:
            _refresh_lock.release()

    def end_headers(self):
        # usage.json is rewritten in place; a cached copy would show stale numbers.
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def log_message(self, fmt, *args):
        if "/api/" in (args[0] if args else ""):
            super().log_message(fmt, *args)


class Server(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8787)
    parser.add_argument("--no-open", action="store_true")
    args = parser.parse_args()

    if not (ROOT / "data" / "usage.json").exists():
        print("data/usage.json missing -- collecting once first...")
        payload = report.build(ROOT)
        report.write(ROOT, payload)

    url = f"http://127.0.0.1:{args.port}/web/index.html"
    with Server(("127.0.0.1", args.port), Handler) as server:
        print(f"dashboard: {url}\nCtrl+C to stop")
        if not args.no_open:
            threading.Timer(0.4, lambda: webbrowser.open(url)).start()
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print("\nstopped")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
