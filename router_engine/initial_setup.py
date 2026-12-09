"""Create a new local installation without overwriting existing configuration."""
import secrets
import shutil
import socket
from pathlib import Path
import time

import router_platform as platform


def _copy_panel(router):
    source=router.ROOT / 'static/management.html'
    target=router.DATA / 'static/management.html'
    if source.exists() and not target.exists():
        target.parent.mkdir(exist_ok=True)
        shutil.copyfile(source,target)


def initialize(router):
    platform.private_dir(router.DATA)
    for name in ('auth', 'backups', 'logs'):
        (router.DATA / name).mkdir(mode=0o700, exist_ok=True)
    required = [router.DATA / name for name in ('state.json', 'secrets.json', 'config.yaml')]
    pending = router.DATA / 'initialization.json'
    if all(path.exists() for path in required):
        pending.unlink(missing_ok=True)
        _copy_panel(router)
        print('Existing configuration preserved.')
        return
    if pending.exists():
        journal=router.read_json(pending)
        if set(journal) != {'state.json','secrets.json','config.yaml'}: raise RuntimeError('Invalid initialization journal.')
        for name,value in journal.items():
            if name not in ('state.json','secrets.json','config.yaml'): raise RuntimeError('Invalid initialization journal.')
            path=router.DATA / name
            if path.exists() and router.read_json(path) != value:
                raise RuntimeError('Initialization files changed; existing files were preserved.')
        for name in ('secrets.json','config.yaml','state.json'):
            path=router.DATA / name
            if not path.exists(): router.write_json(path,journal[name])
        pending.unlink()
        _copy_panel(router)
        print('Interrupted initialization recovered with the original keys.')
        return
    if any(path.exists() for path in required):
        raise RuntimeError('Partial existing configuration found; no files were overwritten.')
    with socket.socket() as sock:
        try:
            sock.bind(('127.0.0.1', 18327))
        except OSError:
            sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    management = secrets.token_urlsafe(32)
    client = secrets.token_urlsafe(32)
    config = {
        'config-version': 8,
        'server': {'host': '127.0.0.1', 'port': port, 'max-request-body-bytes': 268435456,
                   'discovery': {'enabled': False}},
        'management': {'allow-remote': False, 'secret-key': management,
                       'disable-control-panel': False, 'disable-auto-update-panel': True},
        'access': {'api-keys': [client]},
        'oauth': {'auth-dir': str(router.DATA / 'auth')},
        'routing': {'strategy': 'fill-first', 'session-affinity': False,
                    'retry': {'request-retry': 1, 'max-retry-credentials': 0, 'max-retry-interval': 30},
                    'cooldown': {'disable-cooling': False, 'save-cooldown-status': True}},
        'requests': {'streaming': {'keepalive-seconds': 15, 'bootstrap-retries': 1}},
        'observability': {'logs': {'debug': False, 'request-log': False}},
    }
    journal={'secrets.json':{'management_key':management,'client_key':client},
             'state.json':{'port':port,'activations':{}},'config.yaml':config}
    router.write_json(pending,journal)
    for name in ('secrets.json','config.yaml','state.json'): router.write_json(router.DATA / name,journal[name])
    pending.unlink()
    _copy_panel(router)
    print('Local router configuration initialized.')


def install(router):
    initialize(router)
    if not platform.proxy_binary(router.ROOT).is_file():
        raise RuntimeError('Gateway executable missing; use a complete installation bundle.')
    router.start()
    import dashboard_policy
    dashboard_policy.configure(router)
    import extension_ui
    installed = list(extension_ui.active_extensions(Path.home()))
    providers = {provider for _, _, provider in installed}
    # New credential files are picked up asynchronously by the gateway watcher.
    expected = {row['provider'] for row in router.read_json(router.DATA / 'policy-status.json').get('accounts', [])
                if row.get('credential') and not row.get('disabled')}
    for _ in range(30):
        if all(router.ready_for(provider) for provider in expected & providers):
            break
        time.sleep(.1)
    if 'codex' in providers and router.ready_for('codex'):
        router.activate('codex')
    if 'claude' in providers and router.ready_for('claude'):
        for host, name in (('.cursor', 'claude-cursor'), ('.vscode', 'claude-vscode')):
            if any(editor == host and provider == 'claude' for editor, _, provider in installed):
                router.activate(name)
    if installed:
        extension_ui.install(router)
    print('Installed. Native logins stay on this computer; use AI Usage Dash or your CLI to add accounts.')
    print('After adding accounts or IDE extensions, run edu-router.cmd install again to connect them.')
