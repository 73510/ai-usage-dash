"""OS paths, private storage, native helpers, and interprocess locks."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import webbrowser

WINDOWS = sys.platform == 'win32'


def local_dir():
    return Path(os.environ.get('LOCALAPPDATA', Path.home() / 'AppData/Local'))


def roaming_dir():
    if WINDOWS:
        return Path(os.environ.get('APPDATA', Path.home() / 'AppData/Roaming'))
    return Path.home() / 'Library/Application Support'


def data_dir():
    override = os.environ.get('EDU_ROUTER_DATA_DIR')
    return Path(override).expanduser() if override else (local_dir() / 'EduRouter' if WINDOWS else Path.home() / '.config/edu-router')


def dashboard_dir():
    return local_dir() / 'AIUsageDash' if WINDOWS else roaming_dir() / 'AIUsageDash'


def editor_settings(editor):
    return roaming_dir() / editor / 'User/settings.json'


def dashboard_source(root):
    override = os.environ.get('EDU_ROUTER_DASHBOARD_SOURCE')
    candidates = [Path(override)] if override else [root / 'lib', root.parent / 'ai-usage-dash']
    for candidate in candidates:
        if (candidate / 'aiusage/config.py').is_file():
            return candidate
    return candidates[0]


def proxy_binary(root):
    return root / 'bin' / ('cli-proxy-api.exe' if WINDOWS else 'cli-proxy-api')


def node_binary(root):
    for base in (root, root.parent):
        embedded = base / 'runtime/node' / ('node.exe' if WINDOWS else 'node')
        if embedded.is_file(): return str(embedded)
    found = shutil.which('node')
    if not found:
        raise RuntimeError('Node.js not found. Use the Windows bundle or install Node.js.')
    return found


def hidden_process():
    return {'creationflags': subprocess.CREATE_NO_WINDOW} if WINDOWS else {}


def runtime_env(root):
    env = dict(os.environ)
    # The gateway (Go) otherwise lets its heap double before collecting and keeps the pages:
    # 36 requests of 2 MB peaked at 200 MB. 80 MiB halves that at the same CPU time and
    # latency; 64 MiB and below doubled the CPU time. Soft limit, so large requests still pass.
    env.setdefault('GOMEMLIMIT', '80MiB')
    if WINDOWS:
        extra = [str(root / 'runtime/node'), str(root.parent / 'runtime/node'), str(Path.home() / '.local/bin'), str(roaming_dir() / 'npm')]
        env['PATH'] = os.pathsep.join(extra + [env.get('PATH', '')])
        env['PYTHONUTF8'] = '1'
    return env


def open_url(url):
    if WINDOWS:
        if not webbrowser.open(url):
            raise RuntimeError('Could not open the default browser.')
    else:
        subprocess.run(['open', url], check=True)


def copy_clipboard(text):
    if WINDOWS:
        subprocess.run(['powershell.exe', '-NoProfile', '-NonInteractive', '-Command',
                        '[Console]::In.ReadToEnd() | Set-Clipboard'], input=text, text=True,
                       encoding='utf-8', check=True, **hidden_process())
    else:
        subprocess.run(['pbcopy'], input=text.encode(), check=True)


def private_dir(directory):
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    if WINDOWS:
        # Files created by Python and the gateway inherit this user's private ACL.
        # SIDs avoid localized/Unicode account-name decoding in native tools.
        user = powershell('[System.Security.Principal.WindowsIdentity]::GetCurrent().User.Value').strip()
        if not user.startswith('S-1-') or not all(c.isdigit() or c in 'S-' for c in user):
            raise RuntimeError('Could not resolve the current Windows user SID.')
        subprocess.run(['icacls', str(directory), '/inheritance:r', '/grant:r',
                        '*' + user + ':(OI)(CI)F', '*S-1-5-18:(OI)(CI)F'],
                       capture_output=True, check=True, **hidden_process())
    else:
        directory.chmod(0o700)


def powershell(script, payload=None):
    prefix = "$ErrorActionPreference = 'Stop'; [Console]::OutputEncoding = [Text.UTF8Encoding]::new($false); "
    if payload is not None:
        prefix += '$data = [Console]::In.ReadToEnd() | ConvertFrom-Json; '
    result = subprocess.run(['powershell.exe', '-NoProfile', '-NonInteractive', '-Command', prefix + script],
                            input=json.dumps(payload, ensure_ascii=True) if payload is not None else None,
                            capture_output=True, text=True, encoding='utf-8', check=True, **hidden_process())
    return result.stdout


def create_shortcut(path, command, working_directory):
    # Paths/arguments are data on stdin, never interpolated into PowerShell code.
    path.parent.mkdir(parents=True, exist_ok=True)
    powershell("$shell = New-Object -ComObject WScript.Shell; "
               "$link = $shell.CreateShortcut($data.path); $link.TargetPath = $data.target; "
               "$link.Arguments = $data.arguments; $link.WorkingDirectory = $data.cwd; "
               "$link.WindowStyle = 7; $link.Description = 'Edu Router'; $link.Save()",
               {'path': str(path), 'target': str(command[0]),
                'arguments': subprocess.list2cmdline([str(item) for item in command[1:]]),
                'cwd': str(working_directory)})


@contextmanager
def file_lock(path, *, blocking=True):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('a+b') as handle:
        if WINDOWS:
            import msvcrt
            handle.seek(0, 2)
            if handle.tell() == 0:
                handle.write(b'0'); handle.flush()
            while True:
                try:
                    handle.seek(0)
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError as exc:
                    if not blocking:
                        raise BlockingIOError('Another router process holds the lock') from exc
                    time.sleep(.1)
            try:
                yield handle
            finally:
                handle.seek(0); msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX | (0 if blocking else fcntl.LOCK_NB))
            try:
                yield handle
            finally:
                fcntl.flock(handle, fcntl.LOCK_UN)
