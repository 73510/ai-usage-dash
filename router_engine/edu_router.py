#!/usr/bin/env python3
"""Local CLIProxyAPI lifecycle, owner-driven enrollment, and reversible IDE setup."""
import argparse
import hashlib
import json
import os
import plistlib
import re
import subprocess
import sys
import tempfile
import time
import tomllib
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
import editor_jsonc
import router_platform as platform

ROOT = Path(__file__).resolve().parent
DATA = platform.data_dir()
LABEL = 'local.edu-router.cliproxyapi'
PLIST = Path.home() / 'Library/LaunchAgents' / (LABEL + '.plist')
BEGIN = '# BEGIN edu-router managed provider'
END = '# END edu-router managed provider'
CLIENT_ENV_NAMES = {'ANTHROPIC_BASE_URL', 'ANTHROPIC_AUTH_TOKEN', 'ANTHROPIC_API_KEY'}


def atomic_write(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.is_symlink():
        raise RuntimeError(f'Refusing to replace symlink: {path}')
    fd, tmp = tempfile.mkstemp(prefix='.' + path.name, dir=path.parent)
    try:
        if not platform.WINDOWS:
            os.fchmod(fd, 0o600)
        with os.fdopen(fd, 'w', encoding='utf-8', newline='') as out:
            out.write(text)
            out.flush()
            os.fsync(out.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def read_json(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def write_json(path, value):
    atomic_write(path, json.dumps(value, indent=2, ensure_ascii=False) + '\n')


def state():
    return read_json(DATA / 'state.json')


def base_url():
    return f'http://127.0.0.1:{state()["port"]}'


def api(path, method='GET', body=None, management=True, timeout=15):
    key = read_json(DATA / 'secrets.json')['management_key' if management else 'client_key']
    prefix = '/v8/management' if management else ''
    headers = {'Authorization': 'Bearer ' + key}
    payload = None
    if body is not None:
        payload = json.dumps(body).encode()
        headers['Content-Type'] = 'application/json'
    req = urllib.request.Request(base_url() + prefix + path, payload, headers, method=method)
    # Always connect to this machine directly, even if the shell uses a proxy.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=timeout) as res:
            return json.loads(res.read())
    except urllib.error.HTTPError as exc:
        # Upstream errors can echo credentials or request data; never print raw bodies.
        raise RuntimeError(f'{method} {path.split("?")[0]} returned HTTP {exc.code}') from None
    except urllib.error.URLError:
        raise RuntimeError('Router is unavailable. Run: edu-router start') from None


def credentials():
    return api('/credentials').get('files', [])


def ready_for(provider):
    return [x for x in credentials() if x.get('provider', x.get('type')) == provider
            and not x.get('disabled') and x.get('status') != 'error']


def start():
    if platform.WINDOWS:
        import windows_service
        windows_service.start(sys.modules[__name__])
        running = True
    else:
        domain = f'gui/{os.getuid()}'
        running = subprocess.run(['launchctl', 'print', domain + '/' + LABEL], capture_output=True).returncode == 0
    if not running:
        PLIST.parent.mkdir(parents=True, exist_ok=True)
        cfg = {
            'Label': LABEL,
            'ProgramArguments': [sys.executable, str(ROOT / 'edu_router.py'), 'serve'],
            'WorkingDirectory': str(DATA),
            'RunAtLoad': True,
            'KeepAlive': True,
            'ThrottleInterval': 10,
            'StandardOutPath': str(DATA / 'logs/launchd.log'),
            'StandardErrorPath': str(DATA / 'logs/launchd-error.log'),
            'EnvironmentVariables': {'PATH': '/usr/bin:/bin:/usr/sbin:/sbin', 'HOME': str(Path.home())},
        }
        for name in ['launchd.log', 'launchd-error.log']:
            p = DATA / 'logs' / name
            p.touch(mode=0o600, exist_ok=True)
            p.chmod(0o600)
        atomic_write(PLIST, plistlib.dumps(cfg).decode())
        subprocess.run(['launchctl', 'bootstrap', domain, str(PLIST)], check=True, capture_output=True)
    for _ in range(40):
        try:
            api('/credentials', timeout=1)
            print('Router running:', base_url())
            return
        except RuntimeError:
            time.sleep(.25)
    raise RuntimeError('Router did not start. Check private logs in ' + str(DATA / 'logs'))


def stop():
    if state().get('activations'):
        raise RuntimeError('Restore active IDE routes before stopping: edu-router restore all')
    if platform.WINDOWS:
        import windows_service
        windows_service.stop(sys.modules[__name__])
        print('Router stopped; Windows login startup removed.')
        return
    subprocess.run(['launchctl', 'bootout', f'gui/{os.getuid()}/local.edu-router.dashboard-policy'], capture_output=True)
    (PLIST.parent / 'local.edu-router.dashboard-policy.plist').unlink(missing_ok=True)
    subprocess.run(['launchctl', 'bootout', f'gui/{os.getuid()}/{LABEL}'], capture_output=True)
    PLIST.unlink(missing_ok=True)
    print('Router stopped; login startup removed.')


def serve():
    os.umask(0o077)
    os.chdir(DATA)
    binary = platform.proxy_binary(ROOT)
    if platform.WINDOWS:
        raise SystemExit(subprocess.call([str(binary), '-local-model', '-config', str(DATA / 'config.yaml')],
                                        env=platform.runtime_env(ROOT), **platform.hidden_process()))
    os.execv(str(binary), ['cli-proxy-api', '-config', str(DATA / 'config.yaml')])


def status():
    files = credentials()
    counts = {}
    for x in files:
        provider = x.get('provider', x.get('type', 'unknown'))
        counts[provider] = counts.get(provider, 0) + 1
    policy = DATA / 'policy-status.json'
    print(json.dumps({'endpoint': base_url(), 'accounts': counts,
                      'active_clients': list(state().get('activations', {})),
                      'routing': 'most-weekly-remaining + quota failover' if policy.exists() else
                                 'fill-first + session affinity + quota failover'}, ensure_ascii=False, indent=2))


def accounts():
    for x in credentials():
        print(json.dumps({k: x.get(k) for k in ['name', 'provider', 'status', 'disabled', 'unavailable']}, ensure_ascii=False))


def login(provider):
    result = api('/oauth/auth-url?' + urllib.parse.urlencode({'provider': provider, 'is_webui': 'true'}))
    url = result.get('url', '')
    parsed = urllib.parse.urlsplit(url)
    permitted = {'codex': {'auth.openai.com'}, 'claude': {'claude.ai', 'platform.claude.com', 'console.anthropic.com'}}
    if parsed.scheme != 'https' or parsed.hostname not in permitted[provider]:
        raise RuntimeError('Unexpected OAuth origin; login was not opened.')
    write_json(DATA / 'pending-login.json', {'provider': provider, 'state': result['state'], 'started_at': time.time()})
    platform.open_url(url)
    print(f'{provider}: browser sign-in opened. Choose the intended account/workspace.')
    print('Check completion with: edu-router login-status')


def login_status():
    pending = DATA / 'pending-login.json'
    if not pending.exists():
        print('No pending login.')
        return
    result = api('/oauth/status?' + urllib.parse.urlencode({'state': read_json(pending)['state']}))
    print('Login:', result.get('status', 'unknown'))
    if result.get('status') in {'ok', 'error'}:
        pending.unlink()
        # Restrict permissions even if a future upstream release changes its defaults.
        for p in (DATA / 'auth').glob('*'):
            if p.is_file() and not p.is_symlink():
                p.chmod(0o600)


def ui():
    key = read_json(DATA / 'secrets.json')['management_key']
    platform.copy_clipboard(key)
    platform.open_url(base_url() + '/management.html')
    print('Management page opened. Management key copied locally: paste into the login form.')


def backup(path, kind):
    dest = DATA / 'backups' / f'{time.time_ns()}-{kind}.txt'
    atomic_write(dest, path.read_text(encoding='utf-8', newline='') if path.exists() else '')
    return str(dest)


def set_root_provider(text, value):
    """Edit only a simple root model_provider, then validate semantic preservation."""
    boundary = re.search(r'^\s*\[', text, re.M)
    end = boundary.start() if boundary else len(text)
    root, tail = text[:end], text[end:]
    match = re.search(r'^model_provider\s*=.*(?:\n|$)', root, re.M)
    replacement = '' if value is None else 'model_provider = ' + json.dumps(value) + '\n'
    if match:
        root = root[:match.start()] + replacement + root[match.end():]
    elif replacement:
        root = replacement + root
    return root + tail


def codex_content(original, key):
    before = tomllib.loads(original)
    if 'edu-router' in before.get('model_providers', {}):
        raise RuntimeError('Provider edu-router already exists; restore or inspect it first.')
    changed = set_root_provider(original, 'edu-router').rstrip() + '\n\n' + BEGIN + '\n'
    changed += ('[model_providers.edu-router]\n'
                'name = "Edu account router"\n'
                f'base_url = "{base_url()}/v1"\n'
                'wire_api = "responses"\n'
                'requires_openai_auth = true\n'
                'supports_websockets = false\n'
                'http_headers = { "X-Api-Key" = ' + json.dumps(key) + ' }\n'
                + END + '\n')
    after = tomllib.loads(changed)
    expected = dict(before)
    expected['model_provider'] = 'edu-router'
    expected['model_providers'] = dict(before.get('model_providers', {}))
    expected['model_providers']['edu-router'] = after['model_providers']['edu-router']
    if after != expected:
        raise RuntimeError('Codex edit would change unrelated settings.')
    return changed


def claude_route_env(signed_in):
    """Editor variables that route Claude Code.

    ANTHROPIC_AUTH_TOKEN hides the stored claude.ai login, and Claude Code turns voice dictation off
    without one. A signed-in profile therefore keeps its login, and the router key travels in its own
    header. Without a login only the token keeps chats working.
    """
    key = read_json(DATA / 'secrets.json')['client_key']
    credential = ({'name': 'ANTHROPIC_CUSTOM_HEADERS', 'value': 'X-Api-Key: ' + key} if signed_in
                  else {'name': 'ANTHROPIC_AUTH_TOKEN', 'value': key})
    return [{'name': 'ANTHROPIC_BASE_URL', 'value': base_url()}, credential]


def editor_env(path):
    path = Path(path)
    text = path.read_text(encoding='utf-8', newline='') if path.exists() else '{}'
    env = editor_jsonc.loads(text).get('claudeCode.environmentVariables') or []
    if not isinstance(env, list) or any(not isinstance(x, dict) for x in env):
        raise RuntimeError('Claude environment settings must be an array of objects.')
    return text, env


def claude_config_dir(kind):
    """The profile this editor's Claude Code signs in with."""
    _, env = editor_env(platform.editor_settings('Cursor' if kind == 'claude-cursor' else 'Code'))
    return next((x['value'] for x in env if x.get('name') == 'CLAUDE_CONFIG_DIR' and x.get('value')), None)


def managed_env(record, env):
    """The variables this router put in env, or None when they were edited since.

    An interrupted switch leaves either the previous or the new set in the editor file.
    """
    return next((rows for rows in (record['added_env'], record.get('previous_env'))
                 if rows and all(row in env for row in rows)), None)


def sync_claude_login(kind, signed_in):
    """Follow a sign-in or sign-out of an already routed editor. True when its settings changed."""
    st = state()
    record = st.get('activations', {}).get(kind)
    if not record or record.get('pending'):
        return False
    text, env = editor_env(record['path'])
    current = managed_env(record, env)
    if current is None:
        return False
    others = [x for x in env if x not in current]
    own_headers = any(x.get('name') == 'ANTHROPIC_CUSTOM_HEADERS' for x in others)
    wanted = claude_route_env(signed_in and not own_headers)
    if current == wanted:
        return False
    # Record both sets first: a crash before or after the editor write stays restorable.
    record.update(previous_env=current, added_env=wanted)
    write_json(DATA / 'state.json', st)
    atomic_write(record['path'], editor_jsonc.set_property(
        text, 'claudeCode.environmentVariables', others + wanted))
    del record['previous_env']
    write_json(DATA / 'state.json', st)
    return True


def activate(kind, signed_in=False):
    provider = 'codex' if kind == 'codex' else 'claude'
    if not ready_for(provider):
        raise RuntimeError(f'No enabled {provider} account. First run: edu-router login {provider}')
    st = state()
    active = st.setdefault('activations', {})
    if kind in active:
        record=active[kind]
        if record.get('pending'):
            path=Path(record['path'])
            present=path.read_text(encoding='utf-8',newline='') if path.exists() else ''
            digest=hashlib.sha256(present.encode('utf-8')).hexdigest()
            if digest==record['original_sha256']:
                del active[kind];write_json(DATA / 'state.json',st)
                return activate(kind, signed_in)
            if digest!=record['updated_sha256']:
                raise RuntimeError('Editor settings changed during a pending activation; existing files were preserved.')
            record.pop('pending',None);write_json(DATA / 'state.json',st)
        print(kind, 'is already routed.')
        return
    key = read_json(DATA / 'secrets.json')['client_key']
    if kind == 'codex':
        path = Path.home() / '.codex/config.toml'
        original = path.read_text(encoding='utf-8', newline='') if path.exists() else ''
        original_provider = tomllib.loads(original).get('model_provider')
        updated = codex_content(original, key)
        record = {'path': str(path), 'backup': backup(path, kind), 'original_provider': original_provider,
                  'managed_provider': tomllib.loads(updated)['model_providers']['edu-router']}
    else:
        editor = 'Cursor' if kind == 'claude-cursor' else 'Code'
        path = platform.editor_settings(editor)
        original = path.read_text(encoding='utf-8', newline='') if path.exists() else '{}'
        cfg = editor_jsonc.loads(original)
        old_env = cfg.get('claudeCode.environmentVariables')
        env = old_env or []
        if not isinstance(env, list) or any(not isinstance(x, dict) for x in env):
            raise RuntimeError('Claude environment settings must be an array of objects.')
        if any(x.get('name') in CLIENT_ENV_NAMES for x in env):
            raise RuntimeError('Existing Claude routing credentials detected; original settings were not changed.')
        own_headers = any(x.get('name') == 'ANTHROPIC_CUSTOM_HEADERS' for x in env)
        additions = claude_route_env(signed_in and not own_headers)
        updated = editor_jsonc.set_property(original, 'claudeCode.environmentVariables', env + additions)
        record = {'path': str(path), 'backup': backup(path, kind), 'original_env': old_env, 'added_env': additions}
    # Record recovery information before modifying the editor configuration.
    active[kind] = record
    record.update(pending=True,original_sha256=hashlib.sha256(original.encode('utf-8')).hexdigest(),
                  updated_sha256=hashlib.sha256(updated.encode('utf-8')).hexdigest())
    write_json(DATA / 'state.json', st)
    try: atomic_write(path, updated)
    except OSError:
        # A locked editor file must not leave a false "already connected" state.
        present=path.read_text(encoding='utf-8',newline='') if path.exists() else ''
        if hashlib.sha256(present.encode('utf-8')).hexdigest()==record['original_sha256']:
            del active[kind];write_json(DATA / 'state.json',st)
        raise
    record.pop('pending',None)
    write_json(DATA / 'state.json',st)
    print(f'{kind} configured. Restart its extension process / reload the editor between tasks.')


def restore(kind):
    st = state()
    active = st.get('activations', {})
    kinds = list(active) if kind == 'all' else [kind]
    for k in kinds:
        record = active.get(k)
        if not record:
            continue
        path = Path(record['path'])
        text = path.read_text(encoding='utf-8', newline='')
        if k == 'codex':
            current = tomllib.loads(text)
            if current.get('model_provider') != 'edu-router':
                raise RuntimeError('Codex provider changed since activation; leaving newer settings untouched.')
            expected = record.get('managed_provider')
            if expected is None:
                # Older installations did not persist the managed table separately.
                before = Path(record['backup']).read_text(encoding='utf-8',newline='')
                expected = tomllib.loads(codex_content(before,read_json(DATA / 'secrets.json')['client_key']))['model_providers']['edu-router']
            if current.get('model_providers',{}).get('edu-router') != expected:
                raise RuntimeError('Codex routing settings changed since activation; leaving newer settings untouched.')
            pattern = re.escape(BEGIN) + r'\r?\n.*?' + re.escape(END) + r'\r?\n?'
            text, count = re.subn(pattern, '', text, flags=re.S)
            if count != 1:
                raise RuntimeError('Managed Codex block changed; use the saved backup to inspect.')
            text = set_root_provider(text, record.get('original_provider'))
            tomllib.loads(text)
        else:
            cfg = editor_jsonc.loads(text)
            env = cfg.get('claudeCode.environmentVariables', [])
            managed = managed_env(record, env)
            if managed is None:
                raise RuntimeError('Claude settings changed since activation; leaving newer settings untouched.')
            env = [x for x in env if x not in managed]
            if not env and record['original_env'] is None:
                text = editor_jsonc.set_property(text, 'claudeCode.environmentVariables', remove=True)
            else:
                text = editor_jsonc.set_property(text, 'claudeCode.environmentVariables', env)
        atomic_write(path, text)
        del active[k]
        write_json(DATA / 'state.json', st)
        print('Restored:', k)


def check(provider):
    if not ready_for(provider):
        raise RuntimeError('No enrolled account for ' + provider)
    models = api('/v1/models', management=False).get('data', [])
    ids = [m['id'] for m in models if m.get('id')]
    candidates = [m for m in ids if ('gpt' in m if provider == 'codex' else 'claude' in m)]
    if not candidates:
        raise RuntimeError('No matching model in proxy catalog.')
    preferred = ('luna', 'mini') if provider == 'codex' else ('haiku',)
    model = next((m for term in preferred for m in candidates if term in m), candidates[0])
    if provider == 'codex':
        payload = {'model': model, 'input': 'Reply with exactly ROUTER_OK.', 'stream': False}
        response = api('/v1/responses', 'POST', payload, management=False, timeout=120)
        output = ''.join(c.get('text', '') for item in response.get('output', []) for c in item.get('content', []))
    else:
        payload = {'model': model, 'max_tokens': 32, 'messages': [{'role': 'user', 'content': 'Reply with exactly ROUTER_OK.'}]}
        response = api('/v1/messages', 'POST', payload, management=False, timeout=120)
        output = ''.join(c.get('text', '') for c in response.get('content', []))
    if 'ROUTER_OK' not in output:
        raise RuntimeError('Request returned without the expected test response.')
    print('Live inference passed:', provider, model)


def main():
    os.umask(0o077)
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest='cmd', required=True)
    for cmd in ['start', 'stop', 'serve', 'status', 'accounts', 'login-status', 'ui',
                'policy-start', 'policy-sync', 'policy-status', 'policy-run', 'ui-install', 'ui-restore',
                'setup', 'install', 'uninstall', 'background', 'background-stop']:
        sub.add_parser(cmd)
    for cmd in ['login', 'check']:
        sub.add_parser(cmd).add_argument('provider', choices=['codex', 'claude'])
    sub.add_parser('activate').add_argument('client', choices=['codex', 'claude-cursor', 'claude-vscode'])
    sub.add_parser('restore').add_argument('client', choices=['all', 'codex', 'claude-cursor', 'claude-vscode'])
    for cmd in ['pause', 'resume', 'remove']:
        sub.add_parser(cmd).add_argument('name', help='Exact credential name from accounts')
    args = p.parse_args()
    if args.cmd in ['start', 'stop', 'serve', 'status', 'accounts', 'ui']:
        globals()[args.cmd]()
    elif args.cmd == 'login-status':
        login_status()
    elif args.cmd in ('setup', 'install', 'uninstall'):
        import initial_setup
        module = sys.modules[__name__]
        if args.cmd == 'setup':
            initial_setup.initialize(module)
        elif args.cmd == 'install':
            initial_setup.install(module)
        else:
            if (DATA / 'ui-patches.json').exists():
                import extension_ui
                extension_ui.restore(module)
            restore('all')
            stop()
            if platform.WINDOWS:
                menu = platform.roaming_dir() / 'Microsoft/Windows/Start Menu/Programs/Edu Router'
                (menu / 'Edu Router Status.lnk').unlink(missing_ok=True)
                if menu.is_dir() and not any(menu.iterdir()):
                    menu.rmdir()
            print('Settings and credentials were preserved.')
    elif args.cmd in ('background', 'background-stop'):
        import windows_service
        if not platform.WINDOWS:
            raise RuntimeError('The background supervisor is for Windows.')
        module = sys.modules[__name__]
        if args.cmd == 'background':
            windows_service.supervise(module)
        else:
            windows_service.stop(module, remove_startup=False)
    elif args.cmd in ('ui-install', 'ui-restore'):
        import extension_ui
        module = sys.modules[__name__]
        if args.cmd == 'ui-install':
            extension_ui.install(module)
        else:
            extension_ui.restore(module)
    elif args.cmd.startswith('policy-'):
        import dashboard_policy
        module = sys.modules[__name__]
        if args.cmd == 'policy-start':
            dashboard_policy.configure(module)
        elif args.cmd == 'policy-sync':
            dashboard_policy.sync(module)
            dashboard_policy.status(module)
        elif args.cmd == 'policy-status':
            dashboard_policy.status(module)
        else:
            dashboard_policy.run(module)
    elif args.cmd in ['login', 'check']:
        globals()[args.cmd](args.provider)
    elif args.cmd in ['activate', 'restore']:
        globals()[args.cmd](args.client)
    elif args.cmd in ['pause', 'resume']:
        api('/credentials/status', 'PATCH', {'name': args.name, 'disabled': args.cmd == 'pause'})
        if (DATA / 'policy.json').exists():
            managed = read_json(DATA / 'policy.json').get('accounts', {})
            if any(x['name'] == args.name for x in managed.values()):
                api('/credentials/fields', 'PATCH', {'name': args.name, 'edu_policy_blocked': False})
        print('Account', 'paused' if args.cmd == 'pause' else 'enabled')
    elif args.cmd == 'remove':
        api('/credentials?' + urllib.parse.urlencode({'name': args.name}), 'DELETE')
        print('Local credential removed. Provider-side session revocation is separate.')


if __name__ == '__main__':
    try:
        main()
    except (RuntimeError, OSError, ValueError, subprocess.CalledProcessError) as exc:
        print('Error:', str(exc), file=sys.stderr)
        sys.exit(1)
