"""Dashboard owns accounts and usage; the gateway only routes from its cache."""
import importlib
import base64
import os
from pathlib import Path
import subprocess
import socket
import sys
import threading
import time

from . import claude_auth, storage, usage

EDITORS = {'.cursor': 'Cursor', '.vscode': 'VS Code'}
PROVIDERS = {'claude': 'Claude Code', 'codex': 'Codex'}


def badge_warning(exc):
    """Name the extensions whose badge was skipped; the reason stays in router/ui-patches.json."""
    skipped = getattr(exc, 'skipped', None)
    if not skipped:
        return '이 확장 버전의 계정 배지 적용이 보류되었습니다. 라우팅은 유지됩니다.'
    names = ', '.join(EDITORS.get(row['host'], row['host']) + ' ' + PROVIDERS.get(row['provider'], row['provider'])
                      for row in skipped)
    return f'{names} 확장의 계정 배지 적용이 보류되었습니다. 라우팅은 유지됩니다.'


class Router:
    def __init__(self, root, assets):
        self.root = Path(root); self.assets = Path(assets)
        candidates = [self.assets / 'router', self.assets.parent / 'ai_router', self.assets / 'router_engine']
        self.source = next((p for p in candidates if (p / 'extension_ui').is_dir()), candidates[0])
        sys.path.insert(0, str(self.source))
        self.router = importlib.import_module('edu_router')
        self.policy = importlib.import_module('dashboard_policy')
        self.router.ROOT = self.source
        legacy = self.router.platform.data_dir()
        self.is_default = self.root.resolve() == self.router.platform.dashboard_dir().resolve()
        if not self.is_default: legacy = self.root / 'router'
        self.router.DATA = legacy if (legacy / 'state.json').exists() else self.root / 'router'
        self.guard = threading.RLock()
        self.child = None
        self.log = None
        self.error = None
        self.badge_warning = None
        self.voice = {}
        self.retired = []
        self.migration_committed = False
        self.original_policy = None
        self.original_config = None

    def prepare(self):
        import initial_setup
        self.router.platform.private_dir(self.root)
        initial_setup.initialize(self.router)
        path = self.router.DATA / 'policy.json'
        self.original_policy = path.read_bytes() if path.exists() else None
        self.original_config = (self.router.DATA / 'config.yaml').read_bytes()
        settings = storage.read(path)
        # Carry the existing remote-query reservation across migration/restarts.
        with storage.lock(self.root / '.usage.lock'):
            state = storage.read(self.root / 'collection-state.json')
            state['not_before'] = max(state.get('not_before', 0), settings.get('usage_next_refresh_at', 0))
            storage.write(self.root / 'collection-state.json', state)
        settings.update(dashboard=str(self.root), source=str(self.assets), cache_only=True,
                        autodetect_accounts=False, interval=1800)
        self.router.write_json(path, settings)

    def retire_legacy_services(self):
        """Only known legacy service labels; preserve accounts and editor routes."""
        if not self.is_default: return
        self.router.platform.private_dir(self.root)
        self.save_migration()
        if sys.platform == 'darwin':
            for label in ('local.edu-router.dashboard-policy', 'local.edu-router.cliproxyapi'):
                plist = Path.home() / 'Library/LaunchAgents' / (label + '.plist')
                if plist.exists():
                    subprocess.run(['launchctl', 'bootout', f'gui/{os.getuid()}/{label}'], capture_output=True)
                    # Keep recovery copies; don't leave duplicate login jobs.
                    target = self.root / 'legacy-services' / plist.name
                    target.parent.mkdir(exist_ok=True)
                    target.write_bytes(plist.read_bytes()); plist.unlink()
                    self.retired.append((plist, target))
        elif os.name == 'nt':
            import windows_service
            startup = windows_service.startup_file()
            if startup.exists():
                target = self.root / 'legacy-services' / startup.name
                target.parent.mkdir(exist_ok=True); target.write_bytes(startup.read_bytes())
                self.retired.append((startup, target))
            windows_service.stop(self.router)
        self.save_migration()

    def save_migration(self):
        if not self.is_default: return
        services=[]
        if self.retired:
            services=[{'path':str(original),'content':base64.b64encode(backup.read_bytes()).decode('ascii')}
                      for original,backup in self.retired]
        elif sys.platform=='darwin':
            for label in ('local.edu-router.dashboard-policy','local.edu-router.cliproxyapi'):
                path=Path.home() / 'Library/LaunchAgents' / (label+'.plist')
                if path.exists(): services.append({'path':str(path),'content':base64.b64encode(path.read_bytes()).decode('ascii')})
        elif os.name=='nt':
            import windows_service
            for path in (windows_service.startup_file(),windows_service.startup_file().with_suffix('.vbs')):
                if path.exists(): services.append({'path':str(path),'content':base64.b64encode(path.read_bytes()).decode('ascii')})
        if not services: return
        files=[]
        for name in ('policy.json','config.yaml'):
            path=self.router.DATA / name
            files.append({'path':str(path),'content':path.read_text(encoding='utf-8',newline='') if path.exists() else None})
        storage.write(self.root / 'legacy-services/migration.json',{'services':services,'files':files})

    def rollback_migration(self):
        journal=storage.read(self.root / 'legacy-services/migration.json')
        for item in journal.get('files',[]):
            if item['content'] is None: Path(item['path']).unlink(missing_ok=True)
            else: self.router.atomic_write(item['path'],item['content'])
        for item in journal.get('services',[]):
            original=Path(item['path']); original.parent.mkdir(parents=True,exist_ok=True)
            original.write_bytes(base64.b64decode(item['content']))
            if sys.platform=='darwin':
                original.chmod(0o600)
                subprocess.run(['launchctl','bootstrap',f'gui/{os.getuid()}',str(original)],capture_output=True)
            elif os.name=='nt': os.startfile(original)

    def start(self):
        with self.guard:
            if self.child is not None and self.child.poll() is None: return
            if self.child is not None: self.child.close()
            port=self.router.state()['port']
            for _ in range(20):
                try:
                    with socket.create_connection(('127.0.0.1',port),timeout=.2): pass
                except OSError: break
                time.sleep(.1)
            else: raise RuntimeError('라우터 포트를 다른 프로세스가 사용 중입니다. 기존 엔진 상태를 확인하세요.')
            if self.log is None: self.log = (self.router.DATA / 'logs/suite-gateway.log').open('ab')
            from .children import OwnedProcess
            self.child = OwnedProcess([str(self.router.platform.proxy_binary(self.source)), '-local-model',
                '-config', str(self.router.DATA / 'config.yaml')], cwd=self.router.DATA,
                output=self.log, env=self.router.platform.runtime_env(self.source))
            for _ in range(60):
                try: self.router.api('/credentials',timeout=.5); self.error = None; return
                except (RuntimeError,OSError):
                    if self.child.poll() is not None: break
                    time.sleep(.1)
            raise RuntimeError('라우터를 시작하지 못했습니다. 진단 로그를 확인하세요.')

    def sync(self):
        with self.guard:
            self.start()
            path = self.router.DATA / 'policy.json'
            with self.router.platform.file_lock(self.router.DATA / 'policy.lock'):
                settings = self.router.read_json(path)
                settings['usage_next_refresh_at'] = usage.status(self.root)['next_refresh_at'] or time.time() + 1800
                self.router.write_json(path, settings)
            config = self.router.read_json(self.router.DATA / 'config.yaml')
            if config.get('routing', {}).get('session-affinity'):
                config.setdefault('routing', {})['session-affinity'] = False
                self.router.write_json(self.router.DATA / 'config.yaml', config)
            result = self.policy.sync(self.router)
            self.error = None
            return result

    def claude_signed_in(self, client):
        directory = self.router.claude_config_dir(client)
        return claude_auth.signed_in(Path(directory) if directory else claude_auth.DEFAULT_CONFIG_DIR)

    def sync_claude_logins(self):
        """Keep voice dictation available while routed, and chats working after a sign-out."""
        with self.guard:
            voice = {}
            for client in list(self.router.state().get('activations', {})):
                if client == 'codex': continue
                signed_in = self.claude_signed_in(client)
                if signed_in is None:
                    if client in self.voice: voice[client] = self.voice[client]
                    continue
                self.router.sync_claude_login(client, signed_in)
                voice[client] = signed_in
            self.voice = voice

    def connect(self, client):
        if client not in ('codex', 'claude-cursor', 'claude-vscode'):
            raise ValueError('연결할 확장을 선택하세요.')
        with self.guard:
            self.sync()
            provider = 'codex' if client == 'codex' else 'claude'
            for _ in range(30):
                if self.router.ready_for(provider): break
                time.sleep(.1)
            if client == 'codex':
                self.router.activate(client)
            else:
                self.router.activate(client, bool(self.claude_signed_in(client)))
                self.sync_claude_logins()
            try:
                import extension_ui
                extension_ui.install(self.router)
                self.badge_warning = None
            except Exception as exc:
                self.badge_warning = badge_warning(exc)
            return self.status()

    def restore(self, client='all'):
        with self.guard:
            if client not in ('all', 'codex', 'claude-cursor', 'claude-vscode'):
                raise ValueError('확장을 확인하세요.')
            self.router.restore(client)
            if not self.router.state().get('activations'):
                import extension_ui
                if (self.router.DATA / 'ui-patches.json').exists(): extension_ui.restore(self.router)
            return self.status()

    def resume_account(self, account_id):
        with self.guard:
            record = self.router.read_json(self.router.DATA / 'policy.json').get('accounts', {}).get(account_id)
            parked = self.router.DATA / self.policy.PARKED_AUTH_DIR / record['name'] if record else None
            if record and (self.router.DATA / 'auth' / record['name']).exists():
                self.router.api('/credentials/status','PATCH',{'name':record['name'],'disabled':False})
            elif parked and parked.is_file():
                # A parked credential is not in the gateway (it would 404); lift the pause
                # on the copy that the sync below restores.
                self.router.write_json(parked, {**self.router.read_json(parked), 'disabled': False})
            self.sync()

    def set_role(self, account_id, role):
        """Priority = drained first, protected = kept for last (None = normal); applies to all chats."""
        if not isinstance(account_id, str):
            raise ValueError('계정을 확인하세요.')
        with self.guard:
            self.policy.set_role(self.router, account_id, role)
            self.sync()
            return self.status()

    def set_limits(self, account_id, limits):
        """Usage caps (5h/7d %) that keep a priority/protected account within bounds."""
        if not isinstance(account_id, str):
            raise ValueError('계정을 확인하세요.')
        with self.guard:
            self.policy.set_limits(self.router, account_id, limits)
            self.sync()
            return self.status()

    def status(self):
        with self.guard:
            payload = storage.read(self.router.DATA / 'policy-status.json')
            clients = list(self.router.state().get('activations', {}))
            rows = [{key: row.get(key) for key in ('id', 'label', 'provider', 'state', 'disabled', 'priority', 'next_reset', 'excluded_models', 'role', 'limits', 'usage', 'held_window')}
                    for row in payload.get('accounts', []) if not row.get('duplicate_of')]
            from extension_ui import active_extensions
            installed = list(active_extensions(Path.home()))
            available = []
            if any(provider == 'codex' for _, _, provider in installed): available.append('codex')
            for host, name in (('.cursor', 'claude-cursor'), ('.vscode', 'claude-vscode')):
                if any(h == host and p == 'claude' for h, _, p in installed): available.append(name)
            return {'running': self.child is not None and self.child.poll() is None, 'clients': clients,
                    'available_clients': available, 'accounts': rows, 'error': self.error,
                    'voice': {client: self.voice[client] for client in clients if client in self.voice},
                    'badge_warning': self.badge_warning, 'strategy': payload.get('strategy', 'most-weekly-remaining'),
                    'collection': usage.status(self.root)}

    def close(self):
        with self.guard:
            if self.child is not None:
                self.child.close(); self.child = None
            if self.log: self.log.close(); self.log = None
            if not self.migration_committed:
                if self.original_config is not None:
                    self.router.atomic_write(self.router.DATA / 'config.yaml',self.original_config.decode('utf-8'))
                    path = self.router.DATA / 'policy.json'
                    if self.original_policy is None: path.unlink(missing_ok=True)
                    else: self.router.atomic_write(path,self.original_policy.decode('utf-8'))
                if self.retired: self.rollback_migration()
