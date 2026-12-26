"""Per-chat grouping and sensor selection; no real chats are read."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from aiusage import chats, temperature


class ChatTests(unittest.TestCase):
    def test_only_cursor_chats_with_everything_below_them(self):
        table = {1: (0, 'launchd'), 10: (1, 'Cursor'), 11: (10, 'Cursor Helper (Plugin)'),
                 20: (11, 'claude'), 21: (20, 'zsh'), 22: (21, 'node'), 23: (22, 'claude'),
                 30: (11, 'claude'), 40: (1, 'claude'), 50: (11, 'node')}
        groups = chats.group(table)
        self.assertEqual({chat: sorted(pids) for chat, pids in groups.items()}, {20: [20, 21, 22, 23], 30: [30]})

    def test_session_file_of_an_earlier_process_is_ignored(self):
        with tempfile.TemporaryDirectory() as home:
            folder = Path(home) / '.claude-work/sessions'
            folder.mkdir(parents=True)
            (folder / '7.json').write_text(json.dumps({'startedAt': 1_000_000_000, 'name': '제목'}), encoding='utf-8')
            with patch.object(chats.Path, 'home', return_value=Path(home)):
                self.assertEqual(chats.session(7, 1_000_001)['name'], '제목')
                self.assertEqual(chats.session(7, 1_009_000), {})
                self.assertEqual(chats.session(8, 1_000_001), {})

    @unittest.skipIf(chats.psutil is None, 'psutil not installed')
    def test_footprint_reads_this_process(self):
        before = chats.footprint(chats.psutil.Process())
        block = os.urandom(32 * 1024 ** 2)  # incompressible and touched
        grown = chats.footprint(chats.psutil.Process()) - before
        self.assertTrue(24 * 1024 ** 2 < grown < 80 * 1024 ** 2, grown)
        del block

    @unittest.skipIf(chats.psutil is None or os.name == 'nt', 'needs psutil on POSIX')
    def test_finished_commands_keep_counting(self):
        me = chats.psutil.Process()
        before = chats.cpu_seconds(me)
        burn = 'import time\nwhile time.process_time() < .5: pass'
        subprocess.run(['/bin/sh', '-c', f'"{sys.executable}" -c "{burn}"; true'], check=True)
        after = chats.cpu_seconds(me)
        self.assertTrue(.45 < after[1] - before[1] < 1.5, (before, after))
        self.assertLess(after[0] - before[0], .3)

    @unittest.skipIf(chats.psutil is None or os.name == 'nt', 'needs psutil on POSIX')
    def test_detached_process_is_found_by_its_session(self):
        # The shell exits at once, leaving the interpreter to launchd/init.
        command = f'"{sys.executable}" -c "import time; time.sleep(20)" >/dev/null 2>&1 & echo $!'
        pid = int(subprocess.run(['/bin/sh', '-c', command], env={**os.environ, 'CLAUDE_CODE_SESSION_ID': 'test-session'},
                                 capture_output=True, text=True, check=True).stdout)
        try:
            process = chats.psutil.Process(pid)
            for _ in range(50):
                if process.ppid() == 1 and process.environ().get('CLAUDE_CODE_SESSION_ID'): break
                chats.time.sleep(.05)
            with patch.object(chats.psutil.Process, 'exe', return_value='/usr/bin/tool'):
                self.assertEqual(chats.detached({pid: (1, 'python')}), {'test-session': [pid]})
            with patch.object(chats.psutil.Process, 'exe', return_value='/Applications/X.app/Contents/MacOS/X'):
                self.assertEqual(chats.detached({pid: (1, 'python')}), {})
        finally:
            chats.psutil.Process(pid).kill()


class TemperatureTests(unittest.TestCase):
    def test_hottest_connected_sensor_per_group(self):
        self.assertEqual(temperature.summarize([('PMU tdie1', 41.26), ('PMU2 tdie3', 39), ('PMU tdev1', -22), ('PMU tdie9', -22),
                                                ('PMU tcal', 51.8), ('NAND CH0 temp', 39), ('gas gauge battery', 31)]),
                         {'chip': 41.3, 'ssd': 39, 'battery': 31})
        self.assertEqual(temperature.summarize([]), {})


if __name__ == '__main__':
    unittest.main()
