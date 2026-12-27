"""Process grouping and force-quit limits; only processes started here are ended."""
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import unittest
from unittest.mock import patch
import urllib.error
import urllib.request

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import serve
from aiusage import processes


class PathTests(unittest.TestCase):
    def test_helpers_belong_to_their_app_but_interpreters_do_not(self):
        self.assertEqual(processes.application('/Applications/Google Chrome.app/Contents/Frameworks/X.app/Contents/MacOS/X'),
                         '/Applications/Google Chrome.app')
        self.assertIsNone(processes.application('/opt/homebrew/Cellar/python/Python.app/Contents/MacOS/Python'))
        self.assertIsNone(processes.application('/usr/bin/ssh'))

    @unittest.skipIf(os.name == 'nt', 'POSIX paths')
    def test_system_and_own_processes_are_protected(self):
        me = os.getuid()
        check = lambda pid, path, user=me: processes.protected(pid, path, user, {77})
        self.assertEqual(check(77, '/opt/tool'), '이 앱')
        self.assertEqual(check(9, '/Applications/AI Usage Dash.app/Contents/Frameworks/router/bin/cli-proxy-api'), '이 앱')
        for case in ((1, '/sbin/launchd', me), (9, '/System/Library/CoreServices/loginwindow.app/Contents/MacOS/loginwindow', me),
                     (9, '/opt/tool', me + 1), (9, '', me)):
            self.assertEqual(check(*case), '시스템', case)
        for path in ('/Applications/X.app/Contents/MacOS/X', '/System/Applications/Music.app/Contents/MacOS/Music', '/opt/tool'):
            self.assertIsNone(check(9, path), path)

    def test_ps_times(self):
        self.assertAlmostEqual(processes.seconds('4266:47.39'), 256007.39)
        self.assertEqual(processes.seconds('1-02:03:04'), 93784)


@unittest.skipIf(processes.psutil is None, 'psutil not installed')
class LiveTests(unittest.TestCase):
    def setUp(self):
        self.child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])
        self.addCleanup(self.child.wait)
        self.addCleanup(self.child.kill)
        self.target = {'pid': self.child.pid, 'created': processes.psutil.Process(self.child.pid).create_time()}

    def unlocked(self):
        # The child of this test counts as "this app" otherwise.
        return patch.object(processes, 'own_processes', return_value={os.getpid()})

    def test_ends_only_the_process_that_was_shown(self):
        with self.unlocked():
            stale = processes.kill([{**self.target, 'created': self.target['created'] - 100}])
            self.assertEqual(stale['ended'], 0)
            self.assertIsNone(self.child.poll())
            self.assertEqual(processes.kill([self.target]), {'ended': 1, 'left': 0, 'message': '강제 종료했습니다.'})

    def test_refuses_own_processes_and_bad_input(self):
        for targets in ([self.target], None, [], [{'pid': '1', 'created': 0}], [{'pid': True, 'created': 0}]):
            with self.assertRaises(ValueError): processes.kill(targets)
        self.assertIsNone(self.child.poll())

    def test_api_needs_the_app_header(self):
        server = serve.Server(('127.0.0.1', 0))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close); self.addCleanup(server.shutdown)
        base = f'http://127.0.0.1:{server.server_address[1]}'
        def post(headers):
            return urllib.request.urlopen(urllib.request.Request(base + '/api/processes/kill',
                json.dumps({'targets': [self.target]}).encode(), headers), timeout=10)
        with self.unlocked():
            with self.assertRaises(urllib.error.HTTPError) as refused: post({})
            self.assertEqual(refused.exception.code, 403)
            refused.exception.close()
            self.assertIsNone(self.child.poll())
            with post({'X-AIUsage-Request': '1'}) as response: self.assertEqual(json.load(response)['ended'], 1)
        with urllib.request.urlopen(base + '/api/processes', timeout=10) as response: data = json.load(response)
        for key in ('memory', 'cpu'):
            values = [row[key] for row in data[key]]
            self.assertTrue(values and values == sorted(values, reverse=True))


if __name__ == '__main__':
    unittest.main()
