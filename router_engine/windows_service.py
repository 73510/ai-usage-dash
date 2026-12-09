"""Per-user Windows login startup and a console-free child-process supervisor."""
import os
from pathlib import Path
import subprocess
import sys
import time

import router_platform as platform


def startup_file():
    override = os.environ.get('EDU_ROUTER_STARTUP_DIR')
    root = Path(override) if override else platform.roaming_dir() / 'Microsoft/Windows/Start Menu/Programs/Startup'
    return root / 'EduRouter.lnk'


def pythonw():
    candidate = Path(sys.executable).with_name('pythonw.exe')
    return str(candidate) if candidate.is_file() else sys.executable


def running(router):
    try:
        with platform.file_lock(router.DATA / 'service.lock', blocking=False):
            return False
    except BlockingIOError:
        return True


def start(router):
    startup = startup_file()
    command = [pythonw(), '-X', 'utf8', str(router.ROOT / 'edu_router.py'), 'background']
    platform.create_shortcut(startup, command, router.DATA)
    startup.with_suffix('.vbs').unlink(missing_ok=True)
    if not running(router):
        (router.DATA / 'stop.request').unlink(missing_ok=True)
        log_path = router.DATA / 'logs/supervisor.log'
        with log_path.open('ab') as output:
            subprocess.Popen(command, cwd=router.DATA, env=platform.runtime_env(router.ROOT),
                             stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.STDOUT,
                             **platform.hidden_process())


def stop(router, *, remove_startup=True):
    if remove_startup:
        startup_file().unlink(missing_ok=True)
        startup_file().with_suffix('.vbs').unlink(missing_ok=True)
    if not running(router):
        return
    router.atomic_write(router.DATA / 'stop.request', 'stop\n')
    for _ in range(120):
        if not running(router):
            return
        time.sleep(.1)
    raise RuntimeError('Background processes have not stopped; see logs/supervisor.log')


def terminate(child):
    if child.poll() is not None:
        return
    if platform.WINDOWS:
        # This PID belongs to our live Popen child; stop its CLI descendants too.
        subprocess.run(['taskkill', '/PID', str(child.pid), '/T', '/F'], capture_output=True,
                       **platform.hidden_process())
    else:
        child.terminate()
    try:
        child.wait(timeout=5)
    except subprocess.TimeoutExpired:
        child.kill(); child.wait(timeout=5)


def supervise(router, *, commands=None):
    try:
        with platform.file_lock(router.DATA / 'service.lock', blocking=False):
            _supervise(router, commands)
    except BlockingIOError:
        return


def _supervise(router, commands=None):
    stop_path = router.DATA / 'stop.request'
    children = {}
    logs = {}
    last_start = {}
    supplied = commands is not None
    base = commands or {
        'gateway': [str(platform.proxy_binary(router.ROOT)), '-local-model', '-config', str(router.DATA / 'config.yaml')],
        'policy': [sys.executable, str(router.ROOT / 'edu_router.py'), 'policy-run'],
    }
    try:
        while not stop_path.exists():
            for name, command in base.items():
                if not supplied and name == 'policy' and not (router.DATA / 'policy.json').exists():
                    continue
                child = children.get(name)
                if child is not None and child.poll() is None:
                    continue
                if time.monotonic() - last_start.get(name, -1000) < 5:
                    continue
                if name not in logs:
                    logs[name] = (router.DATA / 'logs' / (name + '.log')).open('ab')
                last_start[name] = time.monotonic()
                try:
                    children[name] = subprocess.Popen(command, cwd=router.DATA, env=platform.runtime_env(router.ROOT),
                        stdin=subprocess.DEVNULL, stdout=logs[name], stderr=subprocess.STDOUT,
                        **platform.hidden_process())
                except OSError as exc:
                    # A temporarily unavailable executable must not kill login startup.
                    logs[name].write(('Child launch failed: ' + type(exc).__name__ + '\n').encode())
                    logs[name].flush()
            time.sleep(.25)
    finally:
        for child in children.values():
            terminate(child)
        for handle in logs.values():
            handle.close()
        stop_path.unlink(missing_ok=True)
