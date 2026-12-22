"""The only online collection path: durable 30-minute slots and last good values."""
import copy
import hashlib
import json
import os
from pathlib import Path
import time

from . import storage
from .util import blank_totals, parse_ts

INTERVAL = 1800
# The refresh button may query ahead of the slot, but not more often than this per source.
MANUAL_INTERVAL = 180
ONLINE = {'claude_oauth', 'codex_appserver', 'anthropic_admin', 'openai_admin'}
# A collector may report when its stored access token expires. The gateway routes with a
# copy of that token and cannot renew it, so a renewal is attempted shortly before expiry
# and, should the CLI decline that early attempt, once more just after it.
RENEW_LEAD = 240
RENEW_GRACE = 5


def now(): return time.time()


def renew_at(record):
    """The next renewal point of this source's token, or 0. An attempt consumes every point
    it passed, so each expiry costs at most two extra queries and a lapsed login never loops."""
    expires = record.get('token_expires_at') or 0
    attempted = record.get('attempted_at', 0)
    return next((point for point in (expires - RENEW_LEAD, expires + RENEW_GRACE)
                 if expires and attempted < point), 0)


def manual_at(record):
    """When a refresh the user asked for may query this source again. A rate-limited source
    keeps its full slot, so pressing the button never prolongs an HTTP 429."""
    if any('429' in str(error) for error in record.get('errors', [])): return record.get('next_at', 0)
    last = max(record.get('attempted_at', 0), record.get('observed_at', 0))
    return last + MANUAL_INTERVAL if last else 0


def _legacy_key(source):
    identity = dict(source)
    for key in ('claude_config_dir', 'codex_home', 'api_key_file'):
        if identity.get(key): identity[key] = str(Path(identity[key]).expanduser().absolute())
    identity.pop('probe_command', None)
    return hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()


def source_key(source):
    kind=source['type']
    if kind in ('claude_oauth','codex_appserver'):
        field,default=('claude_config_dir','~/.claude') if kind=='claude_oauth' else ('codex_home','~/.codex')
        path=os.path.normcase(os.path.abspath(os.path.expandvars(os.path.expanduser(source.get(field) or default))))
        identity={'type':kind,'profile':path}
    else:
        from .config import resolve_secret
        secret,_=resolve_secret(source)
        identity={'type':kind,'credential':secret or source.get('api_key_env') or source.get('api_key_file') or ''}
    return hashlib.sha256(json.dumps(identity,sort_keys=True).encode()).hexdigest()


def _seed(root, account, source):
    snapshot = storage.read(root / 'data/usage.json')
    entry = next((a for a in snapshot.get('accounts', []) if a['id'] == account['id']), {})
    quota = [q for q in entry.get('quota', []) if q.get('source') == source['type']]
    observed = max((parse_ts(q.get('observed_at')).timestamp() for q in quota if parse_ts(q.get('observed_at'))), default=0)
    if not observed: return {}
    result = empty(source['type'])
    result.update(ok=True, quota=quota, credits=entry.get('credits'), identity=entry.get('identity', {}))
    return {'next_at': observed + INTERVAL, 'observed_at': observed, 'success': result}


def empty(kind):
    return {'source': kind, 'ok': False, 'errors': [], 'totals': blank_totals(),
            'daily': {}, 'by_model': {}, 'by_project': {}, 'quota': [], 'credits': None, 'identity': {}, 'meta': {}}


def collect(root, account, source, function, manual=False):
    if source['type'] not in ONLINE:
        return function()
    root = Path(root)
    with storage.lock(root / '.usage.lock'):
        path = root / 'collection-state.json'
        state = storage.read(path)
        sources=state.setdefault('sources',{})
        key=source_key(source)
        if key not in sources and _legacy_key(source) in sources:
            sources[key]=sources.pop(_legacy_key(source))
        record = sources.setdefault(key, _seed(root, account, source))
        instant = now()
        renewal = renew_at(record)
        due = instant >= max(record.get('next_at', 0), state.get('not_before', 0)) or bool(renewal and instant >= renewal)
        due = due or (manual and instant >= manual_at(record))
        if due:
            record.update(next_at=instant + INTERVAL, attempted_at=instant)
            storage.write(path, state)  # Reserve before I/O, including failed attempts.
            try: result = function()
            except Exception as exc:
                result = empty(source['type']); result['errors'] = [type(exc).__name__]
            record['errors'] = result.get('errors', [])
            if result.get('meta', {}).get('token_expires_at'):
                record['token_expires_at'] = result['meta']['token_expires_at']
            if result.get('ok'):
                record.update(success=result, observed_at=instant)
            storage.write(path, state)
        result = copy.deepcopy(record.get('success') or empty(source['type']))
        result['errors'] = list(record.get('errors', result.get('errors', [])))
        result.setdefault('meta', {}).update(cached=not due, next_refresh_at=max(record.get('next_at', 0), state.get('not_before', 0)))
        authenticated_at = storage.read(root / 'auth-events.json').get(account['id'], account.get('authenticated_at', 0))
        if authenticated_at > record.get('observed_at', 0):
            # A profile may now belong to a different login. Keep the reservation,
            # but never apply the previous login's quota/identity to this one.
            result = empty(source['type'])
            result['meta'].update(cached=True,next_refresh_at=max(record.get('next_at',0),state.get('not_before',0)))
            if authenticated_at <= record.get('attempted_at',0): result['errors']=record.get('errors',[])
        return result


def status(root):
    from . import config
    state = storage.read(Path(root) / 'collection-state.json')
    keys = {source_key(s) for a in config.load(Path(root))['accounts'] for s in a.get('sources', []) if s.get('type') in ONLINE}
    entries = [record for key,record in state.get('sources', {}).items() if key in keys]
    pending = [max(record.get('next_at',0),state.get('not_before',0)) for key,record in state.get('sources',{}).items() if key in keys]
    if keys - set(state.get('sources',{})): pending.append(state.get('not_before',0))
    renewals = [point for point in map(renew_at, entries) if point]
    return {'interval_seconds': INTERVAL,
            'last_refresh_at': max((r.get('observed_at', 0) for r in entries), default=0),
            'next_refresh_at': min(pending,default=0),
            'next_renewal_at': min(renewals, default=0),
            'next_manual_at': 0 if keys - set(state.get('sources',{})) else min(map(manual_at, entries), default=0)}


def refresh(root, manual=False):
    from . import config, report
    root = Path(root)
    with storage.lock(root / '.report.lock'):
        payload = report.build(root, manual=manual)
        payload['collection'] = status(root)
        report.write(root, payload, keep_history=config.load(root)['settings'].get('keep_history', True))
        return payload
