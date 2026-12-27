#!/usr/bin/env python3
"""Serve the dashboard locally and let its refresh button re-run collection.

  python serve.py            http://127.0.0.1:8787 , opens a browser
  python serve.py --port N   pick a different port
  python serve.py --no-open  do not launch a browser

Binds to loopback only -- the payload contains account emails and usage figures.
"""
from __future__ import annotations

import argparse
import errno
import http.server
import json
import os
import socketserver
import sys
import threading
import webbrowser
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from aiusage import config, processes, report, storage, system, update, usage  # noqa: E402
from aiusage.accounts import AccountManager, login_required, profile  # noqa: E402
from aiusage.version import VERSION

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
        if self.command != 'HEAD':
            self.wfile.write(raw)

    def _local(self):
        expected = f'127.0.0.1:{self.server.server_address[1]}'
        if self.headers.get('Host') != expected:
            self._json(403, {'error': 'Invalid host'})
            return False
        return True

    def _static(self, head=False):
        path = urlsplit(self.path).path
        assets = {'/web/index.html', '/web/accounts.js', '/web/accounts.css', '/web/icon.ico', '/web/router.js', '/web/system.js', '/web/update.js'}
        if path in assets:
            target = self.server.assets / path.lstrip('/')
        elif path == '/data/usage.json':
            try:
                payload = json.loads((self.server.root / 'data/usage.json').read_text(encoding='utf-8'))
            except FileNotFoundError:
                payload = {'generated_at': None, 'window_days': 30, 'accounts': [], 'warnings': []}
            current = {a['id']: a for a in config.load(self.server.root)['accounts']}
            payload['accounts'] = [a for a in payload['accounts'] if a['id'] in current]
            for account in payload['accounts']:
                account['label'] = current[account['id']].get('label', account['label'])
                account['login_required'] = (account.get('kind') == 'subscription' and
                    bool(profile(current[account['id']])[0]) and login_required(account))
            report.summarize(payload)
            self._json(200, payload)
            return
        else:
            self.send_error(404)
            return
        if not target.is_file():
            self.send_error(404)
            return
        raw = target.read_bytes()
        self.send_response(200)
        self.send_header('Content-Type', self.guess_type(str(target)))
        self.send_header('Content-Length', str(len(raw)))
        self.end_headers()
        if not head:
            self.wfile.write(raw)

    def do_GET(self):  # noqa: N802
        if not self._local():
            return
        path = urlsplit(self.path).path
        if path == '/api/health':
            self._json(200, {'instance': getattr(self.server, 'instance', None), 'version': VERSION})
            return
        if path == '/api/router':
            controller = getattr(self.server, 'controller', None)
            self._json(200, controller.status() if controller else {'standalone': True, 'collection': usage.status(self.server.root)})
            return
        if path == '/api/update':
            self._json(200, update.status())
            return
        if path == '/api/processes':
            self._json(200, processes.status())
            return
        if path == '/api/system':
            self._json(200, system.status())
            return
        if path == '/api/accounts':
            self._json(200, self.server.accounts.listing())
            return
        if path == '/api/login':
            self._json(200, self.server.accounts.status())
            return
        if self.path in ("/", "/index.html"):
            self.send_response(302)
            self.send_header("Location", "/web/index.html")
            self.end_headers()
            return
        self._static()

    def do_HEAD(self):  # noqa: N802
        if self._local():
            self._static(head=True)

    def do_POST(self):  # noqa: N802
        if not self._local():
            return
        origin = self.headers.get('Origin')
        expected = f'http://127.0.0.1:{self.server.server_address[1]}'
        if (origin and origin != expected) or self.headers.get('X-AIUsage-Request') != '1':
            self._json(403, {'error': '이 앱에서 요청을 다시 시도하세요.'})
            return
        if self.path != '/api/refresh':
            try:
                size = int(self.headers.get('Content-Length', '0'))
                # A browser can have hundreds of processes to name.
                if not 0 < size <= (32768 if self.path == '/api/processes/kill' else 8192):
                    raise ValueError('요청 크기가 올바르지 않습니다.')
                body = json.loads(self.rfile.read(size))
                if not isinstance(body, dict):
                    raise ValueError('요청 형식이 올바르지 않습니다.')
                manager = self.server.accounts
                controller = getattr(self.server, 'controller', None)
                if self.path in ('/api/agent/quit','/api/agent/update-stop') and controller:
                    import suite
                    suite.quit_agent(self.server.root, controller, restore=self.path != '/api/agent/update-stop')
                    result = {'ok': True}
                elif self.path == '/api/processes/kill':
                    result = processes.kill(body.get('targets'))
                elif self.path == '/api/router/connect' and controller:
                    result = controller.connect(body.get('client'))
                elif self.path == '/api/router/restore' and controller:
                    result = controller.restore(body.get('client', 'all'))
                elif self.path == '/api/router/role' and controller:
                    result = controller.set_role(body.get('id'), body.get('role'))
                elif self.path == '/api/router/limits' and controller:
                    result = controller.set_limits(body.get('id'), body.get('limits'))
                elif self.path == '/api/accounts/routing':
                    result = manager.set_routing(body.get('id'), body.get('enabled'))
                    if controller and body.get('enabled'): controller.resume_account(body.get('id'))
                elif self.path == '/api/accounts/import':
                    result = manager.import_account(body.get('id'))
                elif self.path == '/api/accounts/remove':
                    result = manager.remove(body.get('id'))
                elif self.path == '/api/accounts/rename':
                    result = manager.rename(body.get('id'), body.get('label', ''))
                elif self.path == '/api/login/start':
                    result = manager.start_login(body.get('tool'), body.get('name'), body.get('label', ''))
                elif self.path == '/api/login/retry':
                    result = manager.relogin(body.get('id'))
                elif self.path == '/api/login/code':
                    result = manager.submit_code(body.get('id'), body.get('code'))
                elif self.path == '/api/login/cancel':
                    result = manager.cancel()
                else:
                    self._json(404, {'error': 'not found'})
                    return
                if controller and self.path.startswith('/api/accounts/'):
                    controller.sync()
                self._json(200, result)
            except (ValueError, TypeError) as exc:
                self._json(400, {'error': str(exc)})
            except RuntimeError as exc:
                self._json(409, {'error': str(exc)})
            except Exception:
                self._json(500, {'error': '계정 설정을 저장하지 못했습니다.'})
            return
        # One collection at a time: two concurrent runs would interleave writes
        # into data/usage.json and the history file.
        if not _refresh_lock.acquire(blocking=False):
            self._json(409, {"error": "collection already running"})
            return
        try:
            controller = getattr(self.server, 'controller', None)
            if controller:
                # All online work belongs to the cancellable agent-owned collector.
                storage.write(self.server.root / 'refresh.request', {'requested': True})
                payload=storage.read(self.server.root / 'data/usage.json', {'accounts':[], 'generated_at':None})
                payload['collection']=usage.status(self.server.root)
            else: payload = usage.refresh(self.server.root, manual=True)
            self._json(200, {
                "ok": True,
                "pending": bool(controller),  # The agent collects after this reply.
                "generated_at": payload["generated_at"],
                "accounts": len(payload["accounts"]),
                "collection": payload.get('collection', {}),
            })
        except Exception as exc:
            self._json(500, {"error": f"{type(exc).__name__}: {exc}"})
        finally:
            _refresh_lock.release()

    def end_headers(self):
        # usage.json is rewritten in place; a cached copy would show stale numbers.
        self.send_header("Cache-Control", "no-store")
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('X-Frame-Options', 'DENY')
        super().end_headers()

    def log_message(self, fmt, *args):
        request = str(args[0]) if args else ""
        # The system panel polls every 2 seconds; logging it would only grow agent.log.
        if sys.stderr and "/api/" in request and "GET /api/system" not in request and "GET /api/processes" not in request:
            super().log_message(fmt, *args)


class Server(socketserver.ThreadingTCPServer):
    # Windows SO_REUSEADDR permits two listeners on one port; POSIX does not.
    allow_reuse_address = os.name != 'nt'
    daemon_threads = True

    def __init__(self, address, handler=Handler, root=None, assets=None):
        self.root = root or ROOT
        self.assets = assets or ROOT
        self.accounts = AccountManager(self.root, threading.Lock())
        super().__init__(address, handler)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8787,
                        help="port to listen on (default: 8787; 0 chooses a free port)")
    parser.add_argument("--no-open", action="store_true")
    args = parser.parse_args()

    if not 0 <= args.port <= 65535:
        parser.error("--port must be between 0 and 65535")

    try:
        server = Server(("127.0.0.1", args.port), Handler)
    except OSError as exc:
        if exc.errno != errno.EADDRINUSE:
            raise
        print(
            f"Port {args.port} is already in use; choosing a free port automatically.",
            file=sys.stderr,
        )
        server = Server(("127.0.0.1", 0), Handler)

    with server:
        if not (ROOT / "data" / "usage.json").exists():
            print("data/usage.json missing -- collecting once first...")
            payload = report.build(ROOT)
            report.write(ROOT, payload)

        url = f"http://127.0.0.1:{server.server_address[1]}/web/index.html"
        print(f"source: {ROOT / 'serve.py'}\nPID: {os.getpid()}\n"
              f"dashboard: {url}\nCtrl+C to stop", flush=True)
        if not args.no_open:
            threading.Timer(0.4, lambda: webbrowser.open(url)).start()
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            print("\nstopped")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
