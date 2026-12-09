"""Local HTTP startup checks; no account collection or external requests."""
import errno
import importlib.util
import io
from pathlib import Path
import socket
import subprocess
import sys
import threading
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("dashboard_serve", ROOT / "serve.py")
serve = importlib.util.module_from_spec(spec)
spec.loader.exec_module(serve)


class StartupTests(unittest.TestCase):
    def start_dashboard(self, port):
        process = subprocess.Popen(
            [sys.executable, "-u", str(ROOT / "serve.py"), "--no-open", "--port", str(port)],
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
        )
        self.addCleanup(self.stop_dashboard, process)
        timer = threading.Timer(10, process.kill)
        timer.start()
        lines = []
        try:
            for line in process.stdout:
                lines.append(line)
                if line.startswith("dashboard: "):
                    return line.strip().split("dashboard: ", 1)[1], "".join(lines)
            self.fail("Startup failed: " + "".join(lines))
        finally:
            timer.cancel()

    @staticmethod
    def stop_dashboard(process):
        if process.poll() is None:
            process.terminate()
        process.communicate(timeout=5)

    def check_page(self, url):
        with urlopen(url, timeout=5) as response:
            self.assertEqual(response.status, 200)
            self.assertEqual(response.read(), (ROOT / "web/index.html").read_bytes())

    def test_default_port_available(self):
        url, output = self.start_dashboard(8787)
        self.assertIn(":8787/", url)
        self.assertIn(str(ROOT / "serve.py"), output)
        self.assertIn("PID: ", output)
        self.check_page(url)

    def test_default_port_occupied(self):
        with socket.socket() as occupied:
            occupied.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            occupied.bind(("127.0.0.1", 8787))
            occupied.listen()
            url, output = self.start_dashboard(8787)
            self.assertNotIn(":8787/", url)
            self.assertIn("choosing a free port automatically", output)
            self.check_page(url)

    def test_zero_and_missing_file(self):
        url, _ = self.start_dashboard(0)
        self.check_page(url)
        with self.assertRaises(HTTPError) as error:
            urlopen(url.replace("/web/index.html", "/missing-startup-test.ico"), timeout=5)
        self.assertEqual(error.exception.code, 404)
        error.exception.close()
        self.check_page(url)

    def test_browser_uses_actual_fallback_port(self):
        server = serve.Server(("127.0.0.1", 0), serve.Handler)
        expected = f"http://127.0.0.1:{server.server_address[1]}/web/index.html"
        with patch.object(sys, "argv", ["serve.py"]), \
             patch.object(serve, "Server", side_effect=[OSError(errno.EADDRINUSE, "busy"), server]), \
             patch.object(server, "serve_forever"), \
             patch.object(serve.threading, "Timer") as timer, \
             patch.object(serve.webbrowser, "open") as browser, \
             patch("sys.stdout", new_callable=io.StringIO), \
             patch("sys.stderr", new_callable=io.StringIO):
            self.assertEqual(serve.main(), 0)
            timer.call_args.args[1]()
            browser.assert_called_once_with(expected)

    def test_other_bind_errors_are_not_hidden(self):
        with patch.object(sys, "argv", ["serve.py", "--no-open"]), \
             patch.object(serve, "Server", side_effect=OSError(errno.EACCES, "denied")):
            with self.assertRaises(OSError) as error:
                serve.main()
            self.assertEqual(error.exception.errno, errno.EACCES)


if __name__ == "__main__":
    unittest.main()
