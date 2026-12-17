"""Per-OS app data location and the macOS Finder PATH fix, without opening a window."""
import os
from pathlib import Path, PurePosixPath
import subprocess
import unittest
from unittest.mock import patch

import desktop


class DataRootTests(unittest.TestCase):
    # pathlib picks WindowsPath from os.name, which cannot be instantiated elsewhere.
    @unittest.skipUnless(os.name == 'nt', 'Windows path semantics')
    def test_windows_uses_local_app_data(self):
        with patch.object(desktop.os, 'name', 'nt'), \
             patch.dict(os.environ, {'LOCALAPPDATA': r'C:\Users\u\AppData\Local'}):
            self.assertEqual(desktop.default_root(), Path(r'C:\Users\u\AppData\Local') / 'AIUsageDash')

    @unittest.skipIf(os.name == 'nt', 'macOS path semantics')
    def test_macos_uses_application_support(self):
        with patch.object(desktop.os, 'name', 'posix'), patch.object(desktop.sys, 'platform', 'darwin'), \
             patch('pathlib.Path.home', return_value=PurePosixPath('/Users/u')):
            self.assertEqual(str(desktop.default_root()), '/Users/u/Library/Application Support/AIUsageDash')


@unittest.skipIf(os.name == 'nt', 'macOS Finder PATH')
class LoginPathTests(unittest.TestCase):
    def run_merge(self, stdout='', error=None, frozen=True):
        result = subprocess.CompletedProcess([], 0, stdout=stdout, stderr='')
        with patch.object(desktop.sys, 'platform', 'darwin'), \
             patch.object(desktop.sys, 'frozen', frozen, create=True), \
             patch('pathlib.Path.home', return_value=PurePosixPath('/Users/u')), \
             patch.dict(os.environ, {'PATH': '/usr/bin:/bin', 'SHELL': '/bin/zsh'}), \
             patch.object(desktop.subprocess, 'run', return_value=result, side_effect=error) as run:
            desktop.merge_login_path()
            return os.environ['PATH'].split(':'), run

    def test_shell_path_comes_first_despite_rc_noise(self):
        paths, run = self.run_merge('Welcome!\n__AIUD__/Users/u/.nvm/bin:/usr/bin__AIUD__')
        self.assertEqual(paths[0], '/Users/u/.nvm/bin')
        self.assertEqual(paths.count('/usr/bin'), 1)
        self.assertIn('/opt/homebrew/bin', paths)
        self.assertEqual(run.call_args.args[0][:2], ['/bin/zsh', '-ilc'])

    def test_shell_failure_still_adds_common_install_dirs(self):
        paths, _ = self.run_merge(error=subprocess.TimeoutExpired('zsh', 10))
        self.assertIn('/Users/u/.local/bin', paths)
        self.assertIn('/usr/bin', paths)

    def test_source_runs_leave_path_alone(self):
        paths, run = self.run_merge(frozen=False)
        self.assertEqual(paths, ['/usr/bin', '/bin'])
        run.assert_not_called()


@unittest.skipIf(os.name == 'nt', 'macOS window lock (flock)')
class MacWindowLockTests(unittest.TestCase):
    """One dashboard window: the agent and later launches find it through .dashboard-window.lock."""
    def setUp(self):
        import tempfile
        from aiusage import tray
        self.tray = tray
        self.dir = tempfile.TemporaryDirectory()
        self.root = Path(self.dir.name)

    def tearDown(self):
        self.dir.cleanup()

    def test_no_window_means_none(self):
        self.assertIsNone(self.tray.window_pid(self.root))

    def test_first_window_holds_lock_and_publishes_pid(self):
        handle = desktop.mac_window_lock(self.root)
        try:
            self.assertIsNotNone(handle)
            self.assertEqual(self.tray.window_pid(self.root), os.getpid())
        finally:
            handle.close()
        self.assertIsNone(self.tray.window_pid(self.root))

    def test_second_launch_focuses_first_and_exits(self):
        handle = desktop.mac_window_lock(self.root)
        try:
            with patch.object(self.tray, 'bring_to_front') as front:
                self.assertIsNone(desktop.mac_window_lock(self.root))
            front.assert_called_once_with(os.getpid())
        finally:
            handle.close()

    def test_lock_held_before_pid_is_written(self):
        import fcntl
        with (self.root / '.dashboard-window.lock').open('a+b') as handle:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.assertEqual(self.tray.window_pid(self.root), 0)
            with patch.object(self.tray, 'bring_to_front') as front:
                self.assertIsNone(desktop.mac_window_lock(self.root))
            front.assert_not_called()

    def test_lock_leaves_smoke_result_file_alone(self):
        # tools/verify_suite.py passes <data>/window.json to --smoke-test in the same data dir.
        smoke = self.root / 'window.json'
        smoke.write_text('{"tiles": 4}', encoding='utf-8')
        handle = desktop.mac_window_lock(self.root)
        self.assertEqual(self.tray.window_pid(self.root), os.getpid())
        desktop.release_window_lock(self.root, handle)
        self.assertEqual(smoke.read_text(encoding='utf-8'), '{"tiles": 4}')
        self.assertIsNone(self.tray.window_pid(self.root))
        self.assertFalse((self.root / 'dashboard-window.json').exists())


if __name__ == '__main__':
    unittest.main()
