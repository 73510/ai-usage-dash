"""Windowed desktop entry point. Bundled with Python; no terminal is required."""
from __future__ import annotations

import argparse
import ctypes
import hashlib
import json
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import threading
import time

import serve
from aiusage import config
from aiusage.accounts import save

TITLE = 'AI Usage Dash'
ASSETS = Path(__file__).resolve().parent


def default_root() -> Path:
    if os.name == 'nt':
        base = Path(os.environ.get('LOCALAPPDATA', str(Path.home())))
    elif sys.platform == 'darwin':
        base = Path.home() / 'Library' / 'Application Support'
    else:
        base = Path(os.environ.get('XDG_DATA_HOME') or Path.home() / '.local' / 'share')
    return base / 'AIUsageDash'


def merge_login_path():
    """Finder starts apps with only /usr/bin:/bin:/usr/sbin:/sbin. Borrow the user's
    shell PATH so the Claude/Codex CLIs (and node for npm installs) resolve as in Terminal."""
    if sys.platform != 'darwin' or not getattr(sys, 'frozen', False):
        return
    found = []
    try:
        result = subprocess.run([os.environ.get('SHELL') or '/bin/zsh', '-ilc',
                                 'printf "__AIUD__%s__AIUD__" "$PATH"'],
                                stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=10)
        match = re.search(r'__AIUD__(.*?)__AIUD__', result.stdout)
        if match:
            found = match.group(1).split(':')
    except (OSError, subprocess.SubprocessError):
        pass
    home = Path.home()
    found += [str(home / '.local' / 'bin'), '/opt/homebrew/bin', '/usr/local/bin',
              str(home / '.npm-global' / 'bin'), str(home / '.bun' / 'bin')]
    current = os.environ.get('PATH', '').split(':')
    os.environ['PATH'] = ':'.join(dict.fromkeys(p for p in found + current if p))


def alert(message: str):
    if os.name == 'nt':
        ctypes.windll.user32.MessageBoxW(None, message, TITLE, 0x10)
    elif sys.platform == 'darwin':
        try:
            subprocess.run(['osascript', '-e', 'on run argv', '-e',
                            'display alert (item 1 of argv) message (item 2 of argv) as critical',
                            '-e', 'end run', TITLE, message], timeout=300)
        except (OSError, subprocess.SubprocessError):
            pass


def prepare(root: Path):
    root.mkdir(parents=True, exist_ok=True)
    if os.name != 'nt': root.chmod(0o700)
    if not config.config_path(root).exists():
        save(root, config.autodetect(root))
    if not (root / 'pricing.json').exists():
        shutil.copy2(ASSETS / 'pricing.json', root / 'pricing.json')


def single_instance(root: Path):
    if os.name != 'nt':
        return True, None
    kernel = ctypes.windll.kernel32
    kernel.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p]
    kernel.CreateMutexW.restype = ctypes.c_void_p
    name = 'Local\\AIUsageDash-' + hashlib.sha256(str(root).lower().encode()).hexdigest()[:20]
    handle = kernel.CreateMutexW(None, False, name)
    if not handle:
        raise ctypes.WinError()
    if kernel.GetLastError() == 183:
        user = ctypes.windll.user32
        user.FindWindowW.argtypes = [ctypes.c_wchar_p, ctypes.c_wchar_p]
        user.FindWindowW.restype = ctypes.c_void_p
        user.ShowWindow.argtypes = [ctypes.c_void_p, ctypes.c_int]
        user.SetForegroundWindow.argtypes = [ctypes.c_void_p]
        window = user.FindWindowW(None, TITLE)
        if window:
            user.ShowWindow(window, 9)
            user.SetForegroundWindow(window)
        return False, handle
    return True, handle


def mac_window_lock(root: Path):
    """macOS keeps one dashboard window. Returns the held lock file, or None after handing
    focus to the window that already holds it (the menu-bar agent reads it via tray.window_pid)."""
    import fcntl
    from aiusage import storage
    handle = (root / '.dashboard-window.lock').open('a+b')
    try:
        fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        handle.close()
        from aiusage import tray
        pid = tray.window_pid(root)
        if pid:
            try: tray.bring_to_front(pid)
            except Exception: pass
        return None
    # Not window.json: tools/verify_suite.py writes its --smoke-test result there.
    storage.write(root / 'dashboard-window.json', {'pid': os.getpid()})
    return handle


def release_window_lock(root: Path, handle):
    (root / 'dashboard-window.json').unlink(missing_ok=True)
    handle.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--data-dir', type=Path)
    parser.add_argument('--smoke-test', type=Path, help=argparse.SUPPRESS)
    parser.add_argument('--no-refresh', action='store_true', help=argparse.SUPPRESS)
    parser.add_argument('--agent', action='store_true', help=argparse.SUPPRESS)
    parser.add_argument('--stop-agent', action='store_true', help=argparse.SUPPRESS)
    parser.add_argument('--uninstall-router', action='store_true', help=argparse.SUPPRESS)
    parser.add_argument('--browser', action='store_true', help=argparse.SUPPRESS)
    parser.add_argument('--setup', action='store_true', help=argparse.SUPPRESS)
    parser.add_argument('--child-watch', action='store_true', help=argparse.SUPPRESS)
    parser.add_argument('--collect', action='store_true', help=argparse.SUPPRESS)
    parser.add_argument('--manual', action='store_true', help=argparse.SUPPRESS)
    parser.add_argument('--supervisor', action='store_true', help=argparse.SUPPRESS)
    parser.add_argument('--rollback-migration', action='store_true', help=argparse.SUPPRESS)
    parser.add_argument('--tray-smoke', type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.child_watch:
        from aiusage.children import watch
        return watch()
    root = (args.data_dir or default_root()).resolve()
    root.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger('desktop')
    logger.setLevel(logging.INFO)
    handler = RotatingFileHandler(root / 'desktop.log', maxBytes=200_000, backupCount=2, encoding='utf-8')
    logger.addHandler(handler)
    server = None
    mutex = None
    window_lock = None
    has_engine = any((directory / 'extension_ui').is_dir() for directory in
                     (ASSETS / 'router', ASSETS / 'router_engine', ASSETS.parent / 'ai_router'))
    standalone = args.no_refresh or not has_engine
    try:
        import suite
        if args.rollback_migration:
            from aiusage.router_bridge import Router
            if suite.active(root): raise RuntimeError('Stop the current engine before restoring legacy services.')
            Router(root,ASSETS).rollback_migration()
            return 0
        if args.stop_agent or args.uninstall_router:
            suite.stop(root, restore=args.uninstall_router)
            return 0
        merge_login_path()
        prepare(root)
        embedded_node = ASSETS / 'runtime/node'
        if embedded_node.is_dir(): os.environ['PATH'] = str(embedded_node) + os.pathsep + os.environ.get('PATH', '')
        if args.agent:
            return suite.run(root, ASSETS, no_refresh=args.no_refresh)
        if args.supervisor:
            return suite.supervise(root,no_refresh=args.no_refresh)
        if args.collect:
            from aiusage import usage
            usage.refresh(root, manual=args.manual)
            return 0
        if args.tray_smoke:
            from aiusage import tray,storage
            import types
            timer=threading.Timer(2,lambda:storage.write(root/'agent.stop',{}))
            try:
                if os.name=='nt': tray.windows(root,ASSETS,on_ready=timer.start)
                else: tray.mac(root,types.SimpleNamespace(restore=lambda *_:None),on_ready=timer.start)
                storage.write(args.tray_smoke,{'created':True,'closed':True})
            finally:timer.cancel()
            return 0
        primary, mutex = single_instance(root)
        if not primary:
            return 0
        if sys.platform == 'darwin' and not (args.setup or args.browser):
            window_lock = mac_window_lock(root)
            if window_lock is None:
                return 0
        if not standalone:
            url = suite.ensure(root, ASSETS)
            if args.setup: return 0
            if args.browser:
                suite.open_browser(root, url)
                return 0
        import webview
        if os.name == 'nt':
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID('AIUsageDash.Desktop')
        if standalone:
            server = serve.Server(('127.0.0.1', 0), root=root, assets=ASSETS)
            threading.Thread(target=server.serve_forever, daemon=True).start()
            url = f'http://127.0.0.1:{server.server_address[1]}/web/index.html'
        if not args.no_refresh:
            url += '?desktop=1'
        window = webview.create_window(TITLE, url, width=1180, height=850,
            min_size=(640, 520), background_color='#0e0f13', text_select=True)

        def smoke():
            try:
                for _ in range(60):
                    if window.evaluate_js("document.querySelectorAll('#tiles .tile').length") == 4:
                        break
                    time.sleep(.5)
                window.evaluate_js("document.getElementById('manage-accounts').click()")
                time.sleep(1)
                result = window.evaluate_js("({title:document.title, tiles:document.querySelectorAll('#tiles .tile').length, dialog:document.getElementById('account-dialog').open, rows:document.querySelectorAll('#registered-list .account-row').length})")
                args.smoke_test.write_text(json.dumps(result), encoding='utf-8')
            except Exception:
                logger.exception('Smoke test failed')
            finally:
                window.destroy()

        logger.info('App started')
        webview.start(smoke if args.smoke_test else None, gui='edgechromium' if os.name == 'nt' else None,
                      private_mode=True)
        return 0
    except Exception as exc:
        logger.exception('App failed')
        background=any((args.agent,args.supervisor,args.collect,args.stop_agent,args.uninstall_router,
                        args.setup,args.rollback_migration,args.tray_smoke))
        if not background: alert(f'앱을 열지 못했습니다: {type(exc).__name__}\n상세 기록: {root / "desktop.log"}')
        return 1
    finally:
        if server:
            server.accounts.cancel()
            server.shutdown()
            server.server_close()
        # Collectors may still be waiting on the network when the window closes.
        # Terminate only descendants of this app, including CLI wrapper children.
        if server:
            import psutil
            names = ('codex.exe', 'claude.exe', 'node.exe', 'cmd.exe') if os.name == 'nt' else ('codex', 'claude', 'node')
            for child in reversed(psutil.Process().children(recursive=True)):
                try:
                    if child.name().lower() in names: child.kill()
                except (psutil.NoSuchProcess, psutil.AccessDenied): pass
        if window_lock:
            release_window_lock(root, window_lock)
        if mutex:
            ctypes.windll.kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
            ctypes.windll.kernel32.CloseHandle(mutex)


if __name__ == '__main__':
    raise SystemExit(main())
