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


if __name__ == '__main__':
    unittest.main()
