"""Account management for the desktop UI; credential contents never reach the UI."""
from __future__ import annotations

import collections
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import uuid
from pathlib import Path
from urllib.parse import urlsplit

from . import config, storage
from .collectors.codex_appserver import find_binary
from .process import cli_command


def save(root: Path, value: dict) -> None:
    root.mkdir(parents=True, exist_ok=True)
    target = config.config_path(root)
    storage.write(target, value)


def profile(account: dict) -> tuple[str | None, Path | None]:
    for source in account.get('sources', []):
        for tool, key in [('claude', 'claude_config_dir'), ('codex', 'codex_home')]:
            if source.get(key):
                # Claude hashes the configured path for its Keychain service; keep symlinks.
                return tool, Path(os.path.abspath(os.path.expanduser(source[key])))
    for source in account.get('sources', []):
        for tool in ('claude', 'codex'):
            if source.get('type') in (f'{tool}_local', 'claude_oauth' if tool == 'claude' else 'codex_appserver'):
                return tool, Path.home() / f'.{tool}'
    return None, None


def login_required(account: dict) -> bool:
    # Also recognize snapshots written before collectors supplied auth_required.
    return any(s.get('meta', {}).get('auth_required') for s in account.get('sources', [])) or any(
        re.search(r'signed out|not logged in|sign in again|please (?:log|sign) in|\b401\b|'
                  r'authentication required|token_expired|token has expired|refresh token', error, re.I)
        for error in account.get('errors', []))


def public(account: dict) -> dict:
    tool, directory = profile(account)
    return {key: account.get(key) for key in ('id', 'label', 'provider', 'kind')} | {
        'tool': tool, 'directory': str(directory) if directory else None,
        'routing_enabled': account.get('routing_enabled', True),
    }


def login_command(tool: str) -> list[str]:
    if tool == 'codex':
        binary, error = find_binary()
        if error:
            raise ValueError('Codex CLI를 찾을 수 없습니다. Codex를 설치한 후 다시 시도하세요.')
        # Browser login with a copyable link; device-code login needs a separate
        # per-account ChatGPT setting and otherwise fails silently in the browser.
        command = [str(binary), 'login']
    else:
        binary = shutil.which('claude')
        if not binary:
            raise ValueError('Claude Code를 찾을 수 없습니다. 설치 후 다시 시도하세요.')
        command = [binary, 'auth', 'login']
    return cli_command(command)


def authenticated(tool: str, directory: Path) -> bool:
    try:
        if tool == 'claude':
            from .claude_auth import read_credentials
            raw, _, _ = read_credentials(directory)
            return bool((raw or {}).get('claudeAiOauth', {}).get('accessToken'))
        raw = json.loads((directory / 'auth.json').read_text(encoding='utf-8'))
        return bool((raw.get('tokens') or {}).get('access_token'))
    except (OSError, ValueError, AttributeError):
        return False


# Files a login CLI may delete or rewrite before the new sign-in finishes.
CREDENTIAL_FILES = {'codex': ('auth.json',), 'claude': ('.credentials.json',)}
FAILURE_HINT = re.compile(r'error|fail|denied|not enabled|timed out|already in use|unable|cannot|invalid', re.I)


def failure_reason(lines) -> str | None:
    """Last CLI error line, with URLs and anything token-shaped removed."""
    for line in reversed(list(lines)):
        plain = re.sub(r'\x1b\[[0-?]*[ -/]*[@-~]', '', line).strip()
        if not FAILURE_HINT.search(plain):
            continue
        plain = re.sub(r'https?://\S+', '<링크>', plain)
        plain = re.sub(r'[A-Za-z0-9_\-.+/=]{24,}', '…', plain)
        return plain[:160] or None
    return None


def snapshot_credentials(tool: str, directory: Path) -> dict[Path, bytes]:
    saved = {}
    for name in CREDENTIAL_FILES.get(tool, ()):
        path = directory / name
        try:
            if path.is_file() and not path.is_symlink():
                saved[path] = path.read_bytes()
        except OSError:
            pass
    return saved


def restore_credentials(saved: dict[Path, bytes]) -> None:
    """Put back credentials a failed re-login removed or replaced."""
    for path, data in saved.items():
        try:
            if path.is_file() and path.read_bytes() == data:
                continue
            temp = path.with_name(path.name + '.restore')
            temp.write_bytes(data)
            if os.name != 'nt':
                temp.chmod(0o600)
            os.replace(temp, path)
        except OSError:
            pass


def manual_browser(env: dict) -> tempfile.TemporaryDirectory:
    """Intercept this login child's browser opener without changing OS preferences."""
    helper = tempfile.TemporaryDirectory(prefix='aiusage-browser-')
    folder = Path(helper.name)
    names = ('browser.cmd',) if os.name == 'nt' else ('browser', 'open', 'xdg-open', 'sensible-browser')
    for name in names:
        path = folder / name
        path.write_text('@exit /b 0\n' if os.name == 'nt' else '#!/bin/sh\nexit 0\n', encoding='utf-8')
        path.chmod(0o700)
    env['BROWSER'] = str(folder / names[0])
    # Catch CLI versions that invoke a platform opener directly.
    env['PATH'] = str(folder) + os.pathsep + env.get('PATH', '')
    return helper


class AccountManager:
    def __init__(self, root: Path, lock: threading.Lock):
        self.root = root
        self.lock = lock
        self.job_lock = threading.RLock()
        self.job = None
        self.process = None
        self.cancelled = threading.Event()
        self.pending_dirs = set()

    def listing(self) -> dict:
        with self.lock:
            current = config.load(self.root)['accounts']
            ids = {a['id'] for a in current}
            paths = {profile(a) for a in current if profile(a)[1]}
            available = [a for a in config.autodetect(self.root)['accounts']
                         if a['id'] not in ids and (not profile(a)[1] or profile(a) not in paths)]
            return {'accounts': [public(a) for a in current],
                    'available': [public(a) for a in available]}

    def import_account(self, account_id: str) -> dict:
        with self.lock:
            conf = config.load(self.root)
            candidate = next((a for a in config.autodetect(self.root)['accounts']
                              if a['id'] == account_id), None)
            if not candidate:
                raise ValueError('가져올 계정을 찾지 못했습니다.')
            if any(a['id'] == account_id or (profile(candidate)[1] and
                   profile(a) == profile(candidate)) for a in conf['accounts']):
                raise ValueError('이미 등록된 계정입니다.')
            conf['accounts'].append(candidate)
            save(self.root, conf)
        return {'ok': True}

    def remove(self, account_id: str) -> dict:
        with self.lock:
            conf = config.load(self.root)
            remaining = [a for a in conf['accounts'] if a['id'] != account_id]
            if len(remaining) == len(conf['accounts']):
                raise ValueError('계정을 찾지 못했습니다.')
            conf['accounts'] = remaining
            save(self.root, conf)
        return {'ok': True}

    def rename(self, account_id: str, label: str) -> dict:
        label = str(label).strip()
        if not 1 <= len(label) <= 80:
            raise ValueError('표시 이름은 1~80자로 입력하세요.')
        with self.lock:
            conf = config.load(self.root)
            account = next((a for a in conf['accounts'] if a['id'] == account_id), None)
            if not account:
                raise ValueError('계정을 찾지 못했습니다.')
            account['label'] = label
            save(self.root, conf)
        return {'ok': True}

    def set_routing(self, account_id, enabled):
        if not isinstance(enabled, bool): raise ValueError('활성화 여부를 확인하세요.')
        with self.lock:
            conf = config.load(self.root)
            account = next((a for a in conf['accounts'] if a['id'] == account_id), None)
            if not account: raise ValueError('계정을 찾지 못했습니다.')
            account['routing_enabled'] = enabled
            save(self.root, conf)
        return {'ok': True}

    def start_login(self, tool: str, name: str, label: str = '') -> dict:
        if tool not in ('claude', 'codex'):
            raise ValueError('Claude 또는 Codex를 선택하세요.')
        if not isinstance(name, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,39}', name):
            raise ValueError('프로필 이름은 영문·숫자·-·_로 1~40자 입력하세요.')
        if name.lower() == 'main':
            raise ValueError('main은 기본 계정입니다. 다른 이름을 사용하세요.')
        label = str(label).strip() or f'{tool.title()} ({name})'
        if len(label) > 80:
            raise ValueError('표시 이름은 80자 이내로 입력하세요.')
        command = login_command(tool)
        directory = Path.home() / f'.{tool}-{name}'
        account_id = f'{tool}-{name}'
        with self.job_lock:
            self._check_idle()
            with self.lock:
                if any(a['id'].lower() == account_id.lower() or profile(a)[1] == directory.absolute()
                       for a in config.load(self.root)['accounts']):
                    raise ValueError('이미 등록된 이름입니다. 새 이름을 사용하세요.')
                if directory.exists() and (directory not in self.pending_dirs or authenticated(tool, directory)):
                    raise ValueError('이미 존재하는 프로필입니다. 기존 계정 가져오기를 이용하거나 다른 이름을 사용하세요.')
                directory.mkdir(exist_ok=True)
                self.pending_dirs.add(directory)
            return self._launch(command, tool, directory, account_id, label, reauth=False)

    def relogin(self, account_id: str) -> dict:
        with self.job_lock:
            self._check_idle()
            with self.lock:
                account = next((a for a in config.load(self.root)['accounts'] if a['id'] == account_id), None)
                if not account:
                    raise ValueError('계정을 찾지 못했습니다.')
                tool, directory = profile(account)
                if not tool or account.get('kind') != 'subscription':
                    raise ValueError('브라우저 로그인을 지원하는 CLI 계정이 아닙니다.')
                if not directory.is_dir():
                    raise ValueError('기존 프로필 폴더를 찾지 못했습니다. 계정 경로를 확인하세요.')
            return self._launch(login_command(tool), tool, directory, account_id,
                                account.get('label') or account_id, reauth=True)

    def _check_idle(self):
        if self.job and self.job['status'] in ('waiting', 'saving'):
            raise ValueError('진행 중인 로그인을 완료하거나 취소하세요.')

    def _launch(self, command, tool, directory, account_id, label, *, reauth):
        env = dict(os.environ)
        if tool == 'claude' and directory == Path(os.path.abspath(Path.home() / '.claude')):
            env.pop('CLAUDE_CONFIG_DIR', None)
        else:
            env['CLAUDE_CONFIG_DIR' if tool == 'claude' else 'CODEX_HOME'] = str(directory)
        for key in ('ANTHROPIC_API_KEY', 'ANTHROPIC_AUTH_TOKEN', 'ANTHROPIC_BASE_URL',
                    'CLAUDE_CODE_OAUTH_TOKEN', 'CLAUDE_CODE_USE_BEDROCK',
                    'CLAUDE_CODE_USE_VERTEX', 'CLAUDE_CODE_USE_FOUNDRY',
                    'OPENAI_API_KEY', 'CODEX_API_KEY'):
            env.pop(key, None)
        browser_helper = manual_browser(env)
        saved = snapshot_credentials(tool, directory) if reauth else {}
        try:
            self.process = subprocess.Popen(command, env=env, cwd=str(directory),
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, encoding='utf-8', errors='replace',
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
        except OSError:
            browser_helper.cleanup()
            if not reauth:
                try:
                    directory.rmdir()
                except OSError:
                    pass
            raise ValueError('로그인 프로그램을 실행하지 못했습니다. CLI 설치를 확인하세요.')
        self.cancelled.clear()
        self.job = {'id': uuid.uuid4().hex, 'status': 'waiting', 'tool': tool,
                    'account_id': account_id, 'reauth': reauth,
                    'message': f'{label}: 로그인 링크를 준비하고 있습니다…', 'url': None, 'device_code': None}
        proc = self.process
        device = '--device-auth' in command
        threading.Thread(target=self._finish, args=(proc, tool, directory, account_id, label, reauth, browser_helper,
                                                    saved, device), daemon=True).start()
        return dict(self.job)

    def _finish(self, proc, tool, directory, account_id, label, reauth, browser_helper, saved=None, device=False):
        recent = collections.deque(maxlen=8)
        succeeded = False

        def read_output():
            for line in proc.stdout:
                recent.append(line)
                if device:
                    plain = re.sub(r'\x1b\[[0-?]*[ -/]*[@-~]', '', line)
                    code = re.search(r'\b[A-Z0-9]{4}-[A-Z0-9]{4,5}\b', plain)
                    if code:
                        with self.job_lock:
                            if self.process is proc and self.job['status'] == 'waiting':
                                self.job['device_code'] = code.group()
                # Keep only an HTTPS authorization URL, never raw CLI output/tokens.
                for candidate in re.findall(r'https://[^\s\x00-\x20\x7f<>]+', line):
                    try:
                        parsed = urlsplit(candidate)
                    except ValueError:
                        continue
                    if parsed.hostname in ('claude.ai', 'claude.com', 'platform.claude.com', 'console.anthropic.com',
                                           'auth.openai.com', 'chatgpt.com') and (
                            'auth' in parsed.path or (tool == 'codex' and parsed.path == '/codex/device')):
                        with self.job_lock:
                            if self.process is proc and self.job['status'] == 'waiting':
                                self.job['url'] = candidate
                                self.job['message'] = f'{label}: 링크를 복사해 원하는 계정의 브라우저 창에 붙여넣으세요.'
        reader = threading.Thread(target=read_output, daemon=True)
        reader.start()
        try:
            proc.wait(timeout=300)
            reader.join(timeout=2)
            with self.job_lock:
                if self.cancelled.is_set():
                    self.job.update(status='cancelled', message='로그인을 취소했습니다.', url=None)
                elif proc.returncode == 0 and authenticated(tool, directory):
                    succeeded = True  # new credentials exist; never roll them back
                    self.job['status'] = 'saving'
                    key = 'claude_config_dir' if tool == 'claude' else 'codex_home'
                    types = ['claude_local', 'claude_oauth'] if tool == 'claude' else ['codex_local', 'codex_appserver']
                    with self.lock:
                        conf = config.load(self.root)
                        if reauth:
                            if not any(a['id'] == account_id and profile(a) == (tool, directory)
                                       for a in conf['accounts']):
                                raise ValueError('로그인 중 계정 설정이 변경되었습니다.')
                        else:
                            if any(a['id'] == account_id for a in conf['accounts']):
                                raise ValueError('이미 등록된 계정입니다.')
                            conf['accounts'].append({'id': account_id, 'label': label,
                                'provider': 'anthropic' if tool == 'claude' else 'openai',
                                'kind': 'subscription',
                                'sources': [{'type': t, key: str(directory)} for t in types]})
                            save(self.root, conf)
                        events = storage.read(self.root / 'auth-events.json')
                        events[account_id] = time.time()
                        storage.write(self.root / 'auth-events.json', events)
                    self.job.update(status='done', message='다시 로그인했습니다.' if reauth else '계정을 추가했습니다.', url=None)
                else:
                    reason = failure_reason(recent)
                    message = '로그인이 완료되지 않았습니다.' + (f' ({reason})' if reason else '') + ' 다시 시도하세요.'
                    if reauth and saved:
                        message += ' 기존 로그인 정보는 그대로 두었습니다.'
                    self.job.update(status='failed', message=message, url=None)
        except subprocess.TimeoutExpired:
            self._stop(proc)
            with self.job_lock:
                self.job.update(status='failed', message='로그인 대기 시간(5분)이 지났습니다.', url=None)
        except Exception:
            with self.job_lock:
                self.job.update(status='failed', message='로그인 결과를 저장하지 못했습니다. 계정 설정을 확인하고 다시 시도하세요.', url=None)
        finally:
            if saved and not succeeded:
                restore_credentials(saved)
            browser_helper.cleanup()
            with self.job_lock:
                if self.process is proc:
                    self.job['device_code'] = None
            if proc.stdin:
                try:
                    proc.stdin.close()
                except OSError:
                    pass
            if proc.stdout:
                proc.stdout.close()
            # Remove only a directory that is still empty; preserve any CLI-created data.
            if not reauth:
                try:
                    directory.rmdir()
                except OSError:
                    pass

    def submit_code(self, job_id: str, code: str) -> dict:
        if not isinstance(code, str) or not code.strip() or len(code) > 4096 or re.search(r'[\s\x00-\x1f\x7f]', code.strip()):
            raise ValueError('브라우저에 표시된 인증 코드를 한 줄로 붙여넣으세요.')
        with self.job_lock:
            if not self.job or self.job['id'] != job_id or self.job['status'] != 'waiting' or self.job['tool'] != 'claude':
                raise ValueError('진행 중인 Claude 로그인에서 다시 시도하세요.')
            try:
                self.process.stdin.write(code.strip() + '\n')
                self.process.stdin.flush()
            except (OSError, ValueError):
                raise ValueError('로그인이 종료되었습니다. 다시 로그인을 시작하세요.') from None
        return {'ok': True}

    @staticmethod
    def _stop(proc):
        if proc.poll() is None:
            if os.name == 'nt':
                subprocess.run(['taskkill', '/PID', str(proc.pid), '/T', '/F'],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                               creationflags=subprocess.CREATE_NO_WINDOW, timeout=10)
            else:
                proc.terminate()

    def cancel(self) -> dict:
        with self.job_lock:
            if self.job and self.job['status'] == 'waiting':
                self.cancelled.set()
                self._stop(self.process)
        return {'ok': True}

    def status(self) -> dict:
        with self.job_lock:
            return dict(self.job) if self.job else {'status': 'idle'}
