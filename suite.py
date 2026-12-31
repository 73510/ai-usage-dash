"""Single per-user background agent; desktop windows attach without owning it."""
import json
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import plistlib
import signal
import subprocess
import sys
import threading
import time
import urllib.request
import uuid

from aiusage import storage, usage
from aiusage.version import VERSION

LABEL = 'com.snuformula.aiusagedash.agent'
# Seconds a window waits for the agent before giving up. Each health probe can
# itself take up to 3 s, so this is a deadline, not a probe count.
AGENT_START_TIMEOUT = 60
BADGE_PENDING = '계정 배지 업데이트가 보류되었습니다.'


def command(*args):
    if getattr(sys, 'frozen', False): return [sys.executable, *map(str, args)]
    executable = Path(sys.executable)
    if os.name == 'nt':
        name = 'python.exe' if args and args[0] in ('--child-watch','--collect','--agent') else 'pythonw.exe'
        if executable.with_name(name).exists(): executable = executable.with_name(name)
    return [str(executable), '-X', 'utf8', str(Path(__file__).with_name('desktop.py')), *map(str, args)]


def hidden():
    return {'creationflags': subprocess.CREATE_NO_WINDOW} if os.name == 'nt' else {'start_new_session': True}


def request(root, path='/api/health', body=None, timeout=None):
    info = storage.read(Path(root) / 'agent.json')
    port = int(info.get('port', 0))
    if not 0 < port < 65536: raise RuntimeError('Background agent unavailable')
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(f'http://127.0.0.1:{port}' + path, data,
        {'Content-Type': 'application/json', 'X-AIUsage-Request': '1'})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    if path != '/api/health':
        health=urllib.request.Request(f'http://127.0.0.1:{port}/api/health')
        with opener.open(health,timeout=3) as response: actual=json.load(response)
        if actual.get('instance') != info.get('instance'): raise RuntimeError('Unexpected agent instance')
    with opener.open(req, timeout=timeout or (3 if body is None else 30)) as response: result = json.load(response)
    if path == '/api/health' and result.get('instance') != info.get('instance'):
        raise RuntimeError('Unexpected agent instance')
    return result


def startup_path():
    if os.name == 'nt':
        return Path(os.environ['APPDATA']) / 'Microsoft/Windows/Start Menu/Programs/Startup/AIUsageDash.lnk'
    return Path.home() / 'Library/LaunchAgents' / (LABEL + '.plist')


def register(root):
    args = command('--supervisor' if os.name == 'nt' else '--agent', '--data-dir', Path(root).resolve())
    target = startup_path(); target.parent.mkdir(parents=True, exist_ok=True)
    if os.name == 'nt':
        # All paths are JSON on stdin; Unicode, spaces and shell metacharacters are data.
        script = ("$ErrorActionPreference='Stop'; $d=[Console]::In.ReadToEnd()|ConvertFrom-Json; "
            "$s=New-Object -ComObject WScript.Shell; $l=$s.CreateShortcut($d.path); "
            "$l.TargetPath=$d.target; $l.Arguments=$d.args; $l.WorkingDirectory=$d.cwd; $l.WindowStyle=7; $l.Save()")
        subprocess.run(['powershell.exe', '-NoProfile', '-NonInteractive', '-Command', script], check=True,
            input=json.dumps({'path': str(target), 'target': args[0], 'args': subprocess.list2cmdline(args[1:]), 'cwd': str(root)}),
            text=True, encoding='utf-8', **hidden())
    elif sys.platform == 'darwin':
        logs = Path(root) / 'agent.log'
        payload = plistlib.dumps({'Label': LABEL, 'ProgramArguments': args, 'RunAtLoad': True, 'KeepAlive': True,
            'ThrottleInterval': 10, 'WorkingDirectory': str(root), 'StandardOutPath': str(logs),
            'StandardErrorPath': str(logs), 'EnvironmentVariables': {'HOME': str(Path.home()),
                'PATH': os.environ.get('PATH', '/usr/bin:/bin:/usr/sbin:/sbin')}})
        target.write_bytes(payload); target.chmod(0o600)


def ensure(root, assets, autostart=True):
    with storage.lock(Path(root) / '.launch.lock'):
        return _ensure(root,assets,autostart)


def _ensure(root, assets, autostart=True):
    root = Path(root)
    if not active(root):
        for name in ('agent.stop','agent.disable','supervisor.stop'):
            (root / name).unlink(missing_ok=True)
    managed = autostart and sys.platform == 'darwin'
    if autostart: register(root)
    if managed:
        domain = f'gui/{os.getuid()}'
        loaded = subprocess.run(['launchctl', 'print', domain + '/' + LABEL], capture_output=True).returncode == 0
        if not loaded:
            subprocess.run(['launchctl', 'bootstrap', domain, str(startup_path())], check=True, capture_output=True)
    try:
        request(root)
    except (OSError, ValueError, RuntimeError):
        if managed:
            # Right after login launchd holds RunAtLoad jobs back (the domain is in
            # on-demand-only mode; 35 s was observed) while loginwindow has already
            # reopened this window, so ask for the agent now. Without -k, kickstart
            # leaves an agent that is already running alone.
            kick = subprocess.run(['launchctl', 'kickstart', domain + '/' + LABEL], capture_output=True, text=True)
            logging.getLogger('desktop').info('Engine not answering; launchctl kickstart rc=%s %s',
                kick.returncode, kick.stderr.strip())
        else:
            with (root / 'agent-bootstrap.log').open('ab') as output:
                subprocess.Popen(command('--supervisor' if os.name=='nt' else '--agent', '--data-dir', root), cwd=root, stdin=subprocess.DEVNULL,
                    stdout=output, stderr=subprocess.STDOUT, **hidden())
        deadline = time.monotonic() + AGENT_START_TIMEOUT
        while True:
            try: request(root); break
            except (OSError, ValueError, RuntimeError):
                if time.monotonic() >= deadline: raise RuntimeError('백그라운드 엔진 시작 실패. agent.log를 확인하세요.')
                time.sleep(.1)
    return 'http://127.0.0.1:' + str(storage.read(root / 'agent.json')['port']) + '/web/index.html'


def stop(root, restore=False):
    root = Path(root)
    if restore:
        # Refuse to kill routing if user configuration cannot be restored.
        try: request(root, '/api/router/restore', {'client': 'all'})
        except (OSError, RuntimeError):
            if active(root): raise RuntimeError('Engine is busy; no settings were changed. Try again after the current operation.')
            from aiusage.router_bridge import Router
            bridge = Router(root, Path(__file__).parent)
            if (bridge.router.DATA / 'state.json').exists(): bridge.restore('all')
    startup_path().unlink(missing_ok=True)
    storage.write(root / 'supervisor.stop', {'stop': True})
    storage.write(root / 'agent.stop', {'stop': True})
    if sys.platform == 'darwin':
        subprocess.run(['launchctl', 'bootout', f'gui/{os.getuid()}/{LABEL}'], capture_output=True)
    for _ in range(400):
        try:
            with storage.lock(root / '.agent.lock', blocking=False):
                with storage.lock(root / '.supervisor.lock', blocking=False):
                    (root / 'agent.stop').unlink(missing_ok=True)
                    (root / 'supervisor.stop').unlink(missing_ok=True)
                    return
        except BlockingIOError: time.sleep(.1)
    raise RuntimeError('Agent has not stopped; see agent.log')


def active(root):
    try:
        with storage.lock(Path(root) / '.agent.lock',blocking=False): return False
    except BlockingIOError: return True


def supervise(root,no_refresh=False):
    """Windows login supervisor restarts a crashed agent and owns its process tree."""
    from aiusage.children import OwnedProcess
    root=Path(root)
    try:
        with storage.lock(root / '.supervisor.lock',blocking=False):
            with (root / 'supervisor.log').open('ab') as output:
                while not any((root / name).exists() for name in ('supervisor.stop','agent.disable')):
                    args=['--agent','--data-dir',root]+(['--no-refresh'] if no_refresh else [])
                    child=OwnedProcess(command(*args),cwd=root,output=output)
                    try:
                        while child.poll() is None and not (root / 'supervisor.stop').exists(): time.sleep(.2)
                    finally: child.close()
                    for _ in range(25):
                        if any((root / name).exists() for name in ('supervisor.stop','agent.disable')): return 0
                        time.sleep(.2)
    except BlockingIOError: return 0
    return 0


def run(root, assets, no_refresh=False):
    import serve
    from aiusage.router_bridge import Router
    root = Path(root); root.mkdir(parents=True, exist_ok=True)
    try:
        with storage.lock(root / '.agent.lock', blocking=False):
            logger = logging.getLogger('agent'); logger.setLevel(logging.INFO)
            logger.addHandler(RotatingFileHandler(root / 'agent.log', maxBytes=1_000_000, backupCount=2, encoding='utf-8'))
            server = serve.Server(('127.0.0.1', 0), root=root, assets=assets)
            server.instance = uuid.uuid4().hex
            bridge = Router(root, assets)
            server.controller = bridge
            serving = False
            stop_event = threading.Event()
            worker = None
            guardian = None
            try:
                bridge.retire_legacy_services()
                bridge.prepare()
                bridge.start()
                bridge.sync()
                bridge.migration_committed = True
                (root / 'agent.stop').unlink(missing_ok=True)
                storage.write(root / 'agent.json', {'port': server.server_address[1], 'pid': os.getpid(),
                    'instance': server.instance, 'version': VERSION})
                threading.Thread(target=server.serve_forever, daemon=True).start()
                serving = True
                def work():
                    from aiusage.children import OwnedProcess
                    collector=None; next_local=0; retry_at=0
                    with (root / 'collector.log').open('ab') as output:
                        try:
                            while not stop_event.is_set():
                                try:
                                    instant=time.time()
                                    if collector and collector.poll() is not None:
                                        collector.close(); collector=None; next_local=0; retry_at=instant+60
                                    status=usage.status(root)
                                    due=status['next_refresh_at']
                                    if status['next_renewal_at']: due=min(due,status['next_renewal_at'])
                                    requested=(root / 'refresh.request').exists()
                                    # A request is consumed once, so it cannot loop and need not wait for retry_at.
                                    if not no_refresh and collector is None and (requested or instant>=retry_at and (
                                            not (root / 'data/usage.json').exists() or instant>=due)):
                                        (root / 'refresh.request').unlink(missing_ok=True)
                                        collector=OwnedProcess(command('--collect','--data-dir',root,*(['--manual'] if requested else [])),cwd=root,output=output)
                                    if instant>=next_local:
                                        bridge.sync(); next_local=instant+60
                                        try: bridge.sync_claude_logins()
                                        except Exception as exc: logger.warning('Claude login sync deferred: %s',type(exc).__name__)
                                        import extension_ui
                                        try: extension_ui.ensure_installed(bridge.router)
                                        except Exception: bridge.badge_warning=BADGE_PENDING
                                        else:
                                            if bridge.badge_warning==BADGE_PENDING: bridge.badge_warning=None
                                except Exception as exc:
                                    bridge.error='엔진 동기화 실패: '+type(exc).__name__
                                    logger.error('%s',bridge.error); retry_at=time.time()+60; next_local=retry_at
                                stop_event.wait(.25)
                        finally:
                            if collector: collector.close()
                worker = threading.Thread(target=work, daemon=True); worker.start()
                def supervise_gateway():
                    while not stop_event.wait(5):
                        try: bridge.start()
                        except Exception as exc: bridge.error = '라우터 재시작 대기: ' + type(exc).__name__
                guardian = threading.Thread(target=supervise_gateway, daemon=True); guardian.start()
                if sys.platform != 'win32':
                    signal.signal(signal.SIGTERM, lambda *_: storage.write(root / 'agent.stop', {'stop': True}))
                from aiusage import tray
                tray.run(root, assets, bridge, logger)
                stop_event.set()
                # Never stop the gateway while a policy sync holds its lock.
                worker.join(timeout=20)
            finally:
                stop_event.set()
                if worker: worker.join(timeout=20)
                if guardian: guardian.join(timeout=8)
                server.accounts.cancel()
                if hasattr(server, 'instance') and (root / 'agent.json').exists():
                    (root / 'agent.json').unlink(missing_ok=True)
                if serving: server.shutdown()
                server.server_close()
                bridge.close()
                (root / 'agent.stop').unlink(missing_ok=True)
                if (root / 'agent.disable').exists():
                    startup_path().unlink(missing_ok=True)
                    if sys.platform == 'darwin':
                        subprocess.run(['launchctl','bootout',f'gui/{os.getuid()}/{LABEL}'],capture_output=True)
    except BlockingIOError:
        return 0
    return 0


def quit_agent(root, bridge, restore=True):
    if restore: bridge.restore('all')
    storage.write(root / 'agent.disable', {'disable': True})
    storage.write(root / 'supervisor.stop', {'stop': True})
    storage.write(root / 'agent.stop', {'stop': True})


def open_browser(root, url):
    if os.name != 'nt':
        import webbrowser
        webbrowser.open(url); return
    locations = [Path(os.environ.get(key, 'C:/Program Files')) / 'Microsoft/Edge/Application/msedge.exe'
                 for key in ('PROGRAMFILES(X86)', 'PROGRAMFILES', 'LOCALAPPDATA')]
    edge = next((path for path in locations if path.is_file()), None)
    if edge is None: raise RuntimeError('Microsoft Edge를 설치한 뒤 앱을 다시 여세요.')
    subprocess.Popen([str(edge), '--app=' + url, '--user-data-dir=' + str(Path(root) / 'browser'),
        '--no-first-run', '--disable-sync'], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL, **hidden())
