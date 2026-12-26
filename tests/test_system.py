"""System panel figures; reads only this computer's own counters."""
from collections import namedtuple
import json
from pathlib import Path
import sys
import threading
import unittest
from unittest.mock import patch
from urllib.request import urlopen

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import serve
from aiusage import system

VM_STAT = '''Mach Virtual Memory Statistics: (page size of 16384 bytes)
Pages free:                                4480.
Pages wired down:                           200.
Pages purgeable:                             50.
"Translation faults":               11554522407.
Anonymous pages:                            450.
Pages occupied by compressor:               300.
'''


class SystemTests(unittest.TestCase):
    def test_memory_counts_app_wired_and_compressed(self):
        self.assertEqual(system.parse_vm_stat(VM_STAT), 900 * 16384)

    def test_cpu_percent_is_the_busy_share_of_the_interval(self):
        times = namedtuple('times', 'user nice system idle')
        self.assertEqual(system.busy_percent(times(100, 0, 100, 800), times(120, 0, 110, 870)), 30)
        self.assertEqual(system.busy_percent(times(1, 0, 1, 1), times(1, 0, 1, 1)), 0)

    def test_missing_psutil_is_reported(self):
        with patch.object(system, 'psutil', None):
            self.assertEqual(system.status(), {'available': False})

    @unittest.skipIf(system.psutil is None, 'psutil not installed')
    def test_repeated_counters_are_not_reported_as_idle(self):
        times = namedtuple('times', 'user nice system idle')
        old, new = times(100, 0, 100, 800), times(120, 0, 110, 870)
        with patch.object(system, '_baseline', None), patch.object(system, '_cached', None), \
             patch.object(system.time, 'sleep'), \
             patch.object(system.psutil, 'cpu_times', side_effect=[old, old, old, new]):
            self.assertEqual(system.status()['cpu']['percent'], 30)

    @unittest.skipIf(system.psutil is None, 'psutil not installed')
    def test_endpoint(self):
        server = serve.Server(('127.0.0.1', 0))
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        with urlopen(f'http://127.0.0.1:{server.server_address[1]}/api/system', timeout=5) as response:
            data = json.load(response)
        self.assertTrue(data['available'])
        for part in ('cpu', 'memory'):
            self.assertTrue(0 <= data[part]['percent'] <= 100)
        self.assertLessEqual(data['memory']['used'], data['memory']['total'])


if __name__ == '__main__':
    unittest.main()
