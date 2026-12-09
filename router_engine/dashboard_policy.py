"""Reuse dashboard CLI logins; prefer the usable account whose quota resets first.

The native CLIs remain the only refresh-token owners for imported profiles. Only
access tokens are mirrored into the gateway; existing independent OAuth grants
are reused rather than duplicated. No credentials appear in policy status.
"""
import base64
import concurrent.futures
import datetime as dt
import hashlib
import importlib
import json
import os
from pathlib import Path
import plistlib
import subprocess
import sys
import time
import router_platform as platform

LABEL = 'local.edu-router.dashboard-policy'
DEFAULT_APP = platform.dashboard_dir()
DEFAULT_SOURCE = platform.dashboard_source(Path(__file__).resolve().parent)
DEFAULT_MODEL_EXCLUSIONS = {'education': ['gpt-6-astra*'], 'edu': ['gpt-6-astra*']}
USAGE_INTERVAL_SECONDS = 1800


def timestamp(value):
    try:
        if isinstance(value, (int, float)):
            return float(value) / (1000 if value > 1e11 else 1)
        return dt.datetime.fromisoformat(value.replace('Z', '+00:00')).timestamp()
    except (ValueError, TypeError, AttributeError, OverflowError):
        return None


def iso(value):
    return dt.datetime.fromtimestamp(value, dt.timezone.utc).isoformat().replace('+00:00', 'Z')


def claims(token):
    try:
        part = token.split('.')[1]
        return json.loads(base64.urlsafe_b64decode(part + '=' * (-len(part) % 4)))
    except (ValueError, IndexError, TypeError):
        return {}


def identity(record):
    if record.get('type') == 'codex':
        c = claims(record.get('id_token') or record.get('access_token') or '')
        auth = c.get('https://api.openai.com/auth', {})
        email = record.get('email') or c.get('email')
        workspace = record.get('account_id') or auth.get('chatgpt_account_id')
        # Workspace ID alone is shared by different members of an Edu workspace.
        return ('codex', workspace, email.lower()) if workspace and email else None
    email = record.get('email')
    org = record.get('organization_uuid')
    return ('claude', org, email.lower()) if org and email else None


def account_plan(record):
    info = claims(record.get('id_token') or record.get('access_token') or '')
    return str(record.get('plan_type') or info.get('https://api.openai.com/auth', {}).get('chatgpt_plan_type') or '').lower()


def model_exclusions(current, tokens, settings):
    """Own only newly added restrictions; preserve user-supplied exclusions."""
    plan = account_plan(current) or account_plan(tokens or {})
    rules = settings.get('model_exclusions_by_plan', DEFAULT_MODEL_EXCLUSIONS)
    owned = current.get('edu_policy_excluded_models', [])
    base = [model for model in current.get('excluded_models') or [] if model not in owned]
    added = [model for model in rules.get(plan, []) if model not in base]
    return plan, list(dict.fromkeys(base + added)), list(dict.fromkeys(added))


def quota_order(quota, now):
    """Only common quota windows govern the whole account, not unrelated models."""
    common = [q for q in quota if ' · ' not in q.get('window', '')
              and q.get('used_percent') is not None]
    future = [q for q in common if (timestamp(q.get('resets_at')) or 0) > now]
    reset = min((timestamp(q['resets_at']) for q in future), default=None)
    exhausted = any(float(q['used_percent']) >= 100 and
                    (timestamp(q.get('resets_at')) is None or timestamp(q['resets_at']) > now)
                    for q in common)
    # Passed reset readings are not treated as newly available quota without a fresh query.
    stale_reset = any(q.get('resets_at') is not None and
                      (timestamp(q['resets_at']) or 0) <= now for q in common)
    state = 'exhausted' if exhausted else ('ready' if common and not stale_reset else 'unknown')
    return state, reset


def load_modules(source):
    source = str(source)
    if source not in sys.path:
        sys.path.insert(0, source)
    return {name: importlib.import_module('aiusage.' + name) for name in
            ('config', 'claude_auth', 'collectors.claude_oauth', 'collectors.codex_appserver')}


def profile_tokens(account, modules):
    for source in account.get('sources', []):
        if source.get('type') == 'claude_oauth':
            directory = Path(source.get('claude_config_dir', '~/.claude')).expanduser().absolute()
            raw, _, error = modules['claude_auth'].read_credentials(directory)
            oauth = (raw or {}).get('claudeAiOauth', {})
            expiry = timestamp(oauth.get('expiresAt'))
            if error or not oauth.get('accessToken') or (expiry and expiry <= time.time()):
                return None
            state = Path.home() / '.claude.json' if directory == Path.home() / '.claude' else directory / '.claude.json'
            try:
                info = json.loads(state.read_text(encoding='utf-8')).get('oauthAccount', {})
            except (OSError, ValueError):
                info = {}
            return {'type': 'claude', 'access_token': oauth['accessToken'],
                    'expired': iso(expiry) if expiry else '', 'email': info.get('emailAddress', ''),
                    'account_uuid': info.get('accountUuid', ''),
                    'organization_uuid': info.get('organizationUuid', '')}
        if source.get('type') == 'codex_appserver':
            path = Path(source.get('codex_home', '~/.codex')).expanduser() / 'auth.json'
            try:
                raw = json.loads(path.read_text(encoding='utf-8')); tokens = raw.get('tokens', {})
            except (OSError, ValueError):
                return None
            access = tokens.get('access_token')
            expiry = timestamp(claims(access or '').get('exp'))
            if not access or (expiry and expiry <= time.time()):
                return None
            info = claims(tokens.get('id_token') or access)
            return {'type': 'codex', 'access_token': access, 'id_token': tokens.get('id_token', ''),
                    'account_id': tokens.get('account_id', ''), 'email': info.get('email', ''),
                    'plan_type': info.get('https://api.openai.com/auth', {}).get('chatgpt_plan_type', ''),
                    'expired': iso(expiry) if expiry else ''}
    return None


def collect_account(account, root, modules):
    kind = 'claude_oauth' if account.get('provider') == 'anthropic' else 'codex_appserver'
    source = next((s for s in account.get('sources', []) if s.get('type') == kind), None)
    if source is None:
        return {'ok': False, 'quota': []}
    try:
        result = modules['collectors.' + kind].collect(source, root, 1)
        return {'ok': result.get('ok', False), 'quota': result.get('quota', []),
                'rate_limited': any('429' in str(error) for error in result.get('errors', []))}
    except Exception:
        # Upstream exception bodies may contain credentials; never persist them.
        return {'ok': False, 'quota': []}


def _sync(router):
    settings = router.read_json(router.DATA / 'policy.json')
    settings.setdefault('model_exclusions_by_plan', DEFAULT_MODEL_EXCLUSIONS)
    modules = load_modules(settings['source'])
    root = Path(settings['dashboard'])
    if settings.get('autodetect_accounts'):
        router.write_json(root / 'accounts.json', modules['config'].autodetect(root))
    accounts = [a for a in modules['config'].load(root)['accounts']
                if a.get('kind') == 'subscription' and a.get('provider') in ('anthropic', 'openai')]
    previous_path = router.DATA / 'policy-status.json'
    previous = router.read_json(previous_path) if previous_path.exists() else {}
    old_rows = {a['id']: a for a in previous.get('accounts', [])}
    now = time.time()
    interval = max(USAGE_INTERVAL_SECONDS, settings.get('interval', USAGE_INTERVAL_SECONDS))
    settings['interval'] = interval
    cache_path = router.DATA / 'usage-cache.json'
    cache = router.read_json(cache_path) if cache_path.exists() else {}
    auth_events = router.read_json(root / 'auth-events.json') if (root / 'auth-events.json').exists() else {}
    history_path = root / 'data/history/quota.jsonl'
    if not cache_path.exists() and history_path.exists():
        windows = {}
        with history_path.open('rb') as history:
            history.seek(max(0, history_path.stat().st_size - 512000))
            for line in history.read().splitlines():
                try:
                    row = json.loads(line)
                except (ValueError, UnicodeDecodeError):
                    continue
                if row.get('source') in ('claude_oauth', 'codex_appserver') and row.get('account'):
                    windows.setdefault(row['account'], {})[row.get('window')] = row
        for account_id, entries in windows.items():
            quota = list(entries.values())
            cache[account_id] = {'quota': quota, 'observed_at': max(timestamp(q.get('observed_at')) or 0 for q in quota)}
    # Reuse the dashboard's existing successful snapshot without making another request.
    snapshot_path = root / 'data/usage.json'
    if snapshot_path.exists():
        for row in router.read_json(snapshot_path).get('accounts', []):
            quota = [q for q in row.get('quota', []) if q.get('source') in ('claude_oauth', 'codex_appserver')]
            observed = max((timestamp(q.get('observed_at')) or 0 for q in quota), default=0)
            if quota and observed >= auth_events.get(row['id'],0) and observed > cache.get(row['id'], {}).get('observed_at', 0):
                cache[row['id']] = {'quota': quota, 'observed_at': observed}
    for account_id, authenticated_at in auth_events.items():
        if cache.get(account_id, {}).get('observed_at', 0) < authenticated_at:
            cache.pop(account_id,None)
    settings.setdefault('usage_next_refresh_at', now + interval if settings.get('cache_only') else 0)
    due = not settings.get('cache_only') and now >= settings.get('usage_next_refresh_at', 0)
    if due:
        # Reserve the next slot before querying, so restarts/manual sync cannot cause a burst.
        settings['usage_next_refresh_at'] = now + interval
        router.write_json(router.DATA / 'policy.json', settings)
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            readings = list(pool.map(lambda a: collect_account(a, root, modules), accounts))
    else:
        readings = [None] * len(accounts)
    rows = []
    tokens_by_id = {}
    for account, result in zip(accounts, readings):
        old = old_rows.get(account['id'], {})
        if account['id'] not in cache and old.get('observed_at', 0) >= auth_events.get(account['id'],0) and old.get('observed_at',0) and old.get('quota'):
            cache[account['id']] = {'quota': old['quota'], 'observed_at': old['observed_at']}
        if result and result['ok']:
            cache[account['id']] = {'quota': result['quota'], 'observed_at': now}
        saved = cache.get(account['id'], {})
        quota = saved.get('quota', [])
        observed = saved.get('observed_at', 0)
        cached = result is None or not result['ok']
        state, reset = quota_order(quota, now)
        if observed and now - observed > interval * 2 and state == 'ready':
            state = 'unknown'
        tokens = profile_tokens(account, modules)
        if not tokens:
            state = 'auth_required'
        tokens_by_id[account['id']] = tokens
        rows.append({'id': account['id'], 'label': account.get('label', account['id']),
                     'routing_enabled': account.get('routing_enabled', True),
                     'provider': 'claude' if account['provider'] == 'anthropic' else 'codex',
                     'state': state, 'next_reset': iso(reset) if reset else None,
                     'quota': quota, 'observed_at': observed,
                     'usage_ok': bool(observed), 'cached': cached,
                     'rate_limited': result.get('rate_limited', False) if result else old.get('rate_limited', False)})
    order = {'ready': 0, 'unknown': 1, 'exhausted': 2, 'auth_required': 3}
    rows.sort(key=lambda r: (r['provider'], order[r['state']], timestamp(r['next_reset']) or float('inf'), r['id']))
    registry = settings.setdefault('accounts', {})
    auth_dir = router.DATA / 'auth'
    auth_dir.mkdir(mode=0o700, exist_ok=True)
    files = {p.name: router.read_json(p) for p in auth_dir.glob('*.json') if not p.is_symlink()}
    seen = set()
    replaced = set()
    for index, row in enumerate(rows):
        account_id = row['id']; tokens = tokens_by_id[account_id]
        record = registry.get(account_id)
        name = record['name'] if record else None
        replacement_identity = None
        if name in files and tokens and identity(tokens) and identity(files[name]) and identity(tokens) != identity(files[name]):
            replaced.add(name)
            replacement_identity = identity(tokens)
            name = None; record = None
        if (name is None or name not in files) and tokens and identity(tokens):
            existing = next((n for n, d in files.items() if identity(d) == identity(tokens)), None)
            if existing:
                name = existing
                if record and record['name'] != name:
                    record = None
        if name is None:
            key = account_id + (json.dumps(replacement_identity) if replacement_identity else '')
            name = 'edu-dashboard-' + hashlib.sha256(key.encode()).hexdigest()[:16] + '.json'
        if name in seen:
            row['duplicate_of'] = name
            continue
        seen.add(name)
        current = files.get(name, {})
        if not record:
            record = {'name': name, 'imported': not bool(current),
                      'original_priority': current.get('priority')}
            registry[account_id] = record
        row['credential'] = name
        if not current and not tokens:
            continue
        priority = 10000 - index if row['state'] == 'ready' else -10000 * order[row['state']] - index
        manually_disabled = bool(current.get('disabled')) and not any(current.get(key) for key in
                            ('edu_policy_blocked', 'edu_dashboard_paused', 'edu_dashboard_removed'))
        blocked = row['state'] in ('exhausted', 'auth_required')
        disabled = manually_disabled or blocked or not row['routing_enabled']
        row['disabled'] = disabled
        row['priority'] = priority
        fields = {'priority': priority, 'edu_dashboard_id': account_id,
                  'edu_dashboard_removed': False, 'edu_dashboard_paused': not row['routing_enabled'],
                  'edu_policy_blocked': blocked and not manually_disabled}
        if row['provider'] == 'codex':
            plan, excluded, owned = model_exclusions(current, tokens, settings)
            fields.update({'excluded_models': excluded, 'edu_policy_excluded_models': owned})
            row.update({'plan_type': plan, 'excluded_models': excluded})
        if record['imported'] and tokens:
            fields.update(tokens)
        changes = {k: v for k, v in fields.items() if current.get(k) != v}
        if not current:
            if tokens:
                files[name] = {**fields, 'disabled': disabled, 'edu_access_only': True}
                router.write_json(auth_dir / name, files[name])
        else:
            if changes:
                router.api('/credentials/fields', 'PATCH', {'name': name, **changes})
            if current.get('disabled', False) != disabled:
                router.api('/credentials/status', 'PATCH', {'name': name, 'disabled': disabled})
    # Removing a dashboard entry must also remove it from the routing pool.
    active_ids = {account['id'] for account in accounts}
    for account_id, record in registry.items():
        name = record['name']
        if account_id not in active_ids and name not in seen and name in files:
            if not files[name].get('edu_dashboard_removed'):
                router.api('/credentials/fields', 'PATCH', {'name': name, 'edu_dashboard_removed': True})
            if not files[name].get('disabled'):
                router.api('/credentials/status', 'PATCH', {'name': name, 'disabled': True})
    for name in replaced - seen:
        router.api('/credentials/fields','PATCH',{'name':name,'edu_dashboard_removed':True})
        router.api('/credentials/status','PATCH',{'name':name,'disabled':True})
    router.write_json(router.DATA / 'policy.json', settings)
    router.write_json(cache_path, cache)
    payload = {'updated_at': iso(time.time()), 'strategy': 'earliest-reset',
               'interval_seconds': interval, 'next_usage_refresh_at': iso(settings['usage_next_refresh_at']),
               'remote_usage_refreshed': due, 'accounts': rows}
    router.write_json(previous_path, payload)
    return payload


def sync(router):
    with platform.file_lock(router.DATA / 'policy.lock'):
        return _sync(router)


def configure(router, dashboard=None, source=None):
    path = router.DATA / 'policy.json'
    settings = router.read_json(path) if path.exists() else {}
    default_app = DEFAULT_APP if (DEFAULT_APP / 'accounts.json').exists() else router.DATA / 'dashboard'
    settings.update({'dashboard': str(dashboard or settings.get('dashboard', default_app)),
                     'source': str(source or settings.get('source', DEFAULT_SOURCE)), 'interval': USAGE_INTERVAL_SECONDS})
    if not (Path(settings['dashboard']) / 'accounts.json').is_file():
        modules = load_modules(settings['source'])
        router.write_json(Path(settings['dashboard']) / 'accounts.json',
                          modules['config'].autodetect(Path(settings['dashboard'])))
        settings['autodetect_accounts'] = True
    snapshot = Path(settings['dashboard']) / 'data/usage.json'
    if 'usage_next_refresh_at' not in settings and snapshot.exists():
        settings['usage_next_refresh_at'] = time.time() + USAGE_INTERVAL_SECONDS
    router.write_json(path, settings)
    sync(router)
    cfg_path = router.DATA / 'config.yaml'
    cfg = router.read_json(cfg_path)
    if 'original_affinity' not in settings:
        settings = router.read_json(path)
        settings['original_affinity'] = cfg.get('routing', {}).get('session-affinity', False)
        router.write_json(path, settings)
        router.backup(cfg_path, 'reset-policy')
    cfg.setdefault('routing', {})['strategy'] = 'fill-first'
    cfg['routing']['session-affinity'] = False
    router.write_json(cfg_path, cfg)
    if platform.WINDOWS:
        router.start()
        print('Windows background supervisor will run the policy at login (30-minute usage interval).')
        return
    home = Path.home()
    plist = home / 'Library/LaunchAgents' / (LABEL + '.plist')
    log_path = router.DATA / 'logs/dashboard-policy.log'
    log_path.touch(mode=0o600, exist_ok=True)
    log_path.chmod(0o600)
    router.atomic_write(plist, plistlib.dumps({
        'Label': LABEL,
        'ProgramArguments': [sys.executable, str(router.ROOT / 'edu_router.py'), 'policy-run'],
        'WorkingDirectory': str(router.DATA), 'RunAtLoad': True, 'KeepAlive': True,
        'ThrottleInterval': 10,
        'StandardOutPath': str(log_path), 'StandardErrorPath': str(log_path),
        'EnvironmentVariables': {'HOME': str(home), 'PATH':
            f'/opt/homebrew/bin:/usr/local/bin:{home}/.local/bin:/usr/bin:/bin:/usr/sbin:/sbin'},
    }).decode())
    domain = f'gui/{os.getuid()}'
    if subprocess.run(['launchctl', 'print', domain + '/' + LABEL], capture_output=True).returncode:
        subprocess.run(['launchctl', 'bootstrap', domain, str(plist)], check=True, capture_output=True)
    print('Dashboard policy enabled: remote usage refresh every 30 minutes; cached local sync every 60 seconds.')


def run(router):
    os.umask(0o077)
    while True:
        try:
            import extension_ui
            extension_ui.ensure_installed(router)
        except Exception as exc:
            print('Extension UI update deferred: ' + type(exc).__name__, flush=True)
        try:
            payload = sync(router)
            print(json.dumps({'updated_at': payload['updated_at'], 'accounts': len(payload['accounts'])}), flush=True)
        except Exception as exc:
            print('Policy sync failed: ' + type(exc).__name__, flush=True)
        time.sleep(60)


def status(router):
    path = router.DATA / 'policy-status.json'
    if not path.exists():
        print('Dashboard policy is not configured.')
        return
    value = router.read_json(path)
    for row in value['accounts']:
        row.pop('quota', None)
    print(json.dumps(value, ensure_ascii=False, indent=2))
