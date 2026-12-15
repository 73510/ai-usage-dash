"""Account mutations and local HTTP boundaries, using temporary profiles only."""
import io
import json
import os
import subprocess
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import serve
from aiusage import config, report
from aiusage.accounts import AccountManager, manual_browser, save


class AccountTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name) / 'home'
        self.home.mkdir()
        self.root = Path(self.temp.name) / 'data'
        self.home_patch = patch('pathlib.Path.home', return_value=self.home)
        self.home_patch.start()
        self.addCleanup(self.home_patch.stop)
        self.profile = self.home / '.codex-test'
        self.profile.mkdir()
        (self.profile / 'auth.json').write_text('{"tokens":{"access_token":"secret"}}')
        conf = config.autodetect(self.root)
        conf['settings']['custom'] = 'preserve'
        conf['accounts'][0]['sources'][0]['custom'] = 'preserve'
        save(self.root, conf)
        self.manager = AccountManager(self.root, threading.Lock())

    def test_remove_preserves_credentials_and_can_be_imported(self):
        self.manager.remove('codex-test')
        self.assertEqual(config.load(self.root)['accounts'], [])
        self.assertTrue((self.profile / 'auth.json').is_file())
        self.assertEqual(self.manager.listing()['available'][0]['id'], 'codex-test')
        self.manager.import_account('codex-test')
        self.assertEqual(len(config.load(self.root)['accounts']), 1)
        with self.assertRaises(ValueError):
            self.manager.import_account('codex-test')

    def test_keychain_only_claude_profile_is_detected(self):
        # macOS keeps the token in the Keychain; only the state file is on disk.
        profile = self.home / '.claude-work'
        profile.mkdir()
        (profile / '.claude.json').write_text('{}')
        ids = [a['id'] for a in self.manager.listing()['available']]
        self.assertIn('claude-work', ids)

    def test_rename_preserves_config_and_never_exposes_secrets(self):
        self.manager.rename('codex-test', '개인 계정')
        value = config.load(self.root)
        self.assertEqual(value['accounts'][0]['label'], '개인 계정')
        self.assertEqual(value['settings']['custom'], 'preserve')
        self.assertEqual(value['accounts'][0]['sources'][0]['custom'], 'preserve')
        self.assertNotIn('secret', json.dumps(self.manager.listing()))

    @patch('aiusage.accounts.login_command', return_value=['fake-cli', 'login'])
    def test_login_rejects_traversal_main_existing_and_duplicate(self, command):
        for name in ('../escape', 'x&cmd', '', 'main', 'MAIN', 'test', 'a'*41):
            with self.subTest(name=name), self.assertRaises(ValueError):
                self.manager.start_login('codex', name)

    @patch('aiusage.accounts.login_command', return_value=['fake-cli', 'login'])
    @patch('aiusage.accounts.subprocess.Popen')
    def test_login_only_registers_after_verified_success(self, popen, command):
        proc = Mock()
        proc.stdout = io.StringIO('secret-token-output\n')
        proc.returncode = 0
        def finish(timeout):
            (self.home / '.codex-new' / 'auth.json').write_text('{"tokens":{"access_token":"new-secret"}}')
        proc.wait.side_effect = finish
        popen.return_value = proc
        self.manager.start_login('codex', 'new', '새 계정')
        for _ in range(100):
            if self.manager.status()['status'] == 'done':
                break
            time.sleep(.01)
        self.assertEqual(self.manager.status()['status'], 'done')
        self.assertEqual(len(config.load(self.root)['accounts']), 2)
        self.assertNotIn('secret', json.dumps(self.manager.status()))
        self.assertEqual(popen.call_args.kwargs['env']['CODEX_HOME'], str(self.home / '.codex-new'))

    @patch('aiusage.accounts.login_command', return_value=['fake-cli', 'login'])
    @patch('aiusage.accounts.subprocess.Popen')
    def test_failed_login_does_not_register(self, popen, command):
        proc = Mock(returncode=1, stdout=io.StringIO('failure'))
        popen.return_value = proc
        self.manager.start_login('codex', 'failed')
        for _ in range(100):
            if self.manager.status()['status'] == 'failed':
                break
            time.sleep(.01)
        self.assertEqual(self.manager.status()['status'], 'failed')
        self.assertEqual(len(config.load(self.root)['accounts']), 1)

    @patch('aiusage.accounts.login_command', return_value=['fake-cli', 'login'])
    @patch('aiusage.accounts.subprocess.Popen')
    def test_relogin_preserves_existing_account_and_uses_its_directory(self, popen, command):
        before = config.config_path(self.root).read_bytes()
        proc = Mock(returncode=0, stdout=io.StringIO('private CLI output\n'))
        popen.return_value = proc
        job = self.manager.relogin('codex-test')
        for _ in range(100):
            if self.manager.status()['status'] == 'done':
                break
            time.sleep(.01)
        self.assertTrue(job['reauth'])
        self.assertEqual(self.manager.status()['status'], 'done')
        self.assertEqual(config.config_path(self.root).read_bytes(), before)
        self.assertEqual(popen.call_args.kwargs['env']['CODEX_HOME'], str(self.profile))
        self.assertEqual(popen.call_args.kwargs['cwd'], str(self.profile))
        self.assertNotIn('private', json.dumps(self.manager.status()))

    @patch('aiusage.accounts.login_command', return_value=['fake-cli', 'login'])
    @patch('aiusage.accounts.subprocess.Popen')
    def test_failed_relogin_restores_credentials_and_explains_reason(self, popen, command):
        original = (self.profile / 'auth.json').read_bytes()
        proc = Mock(returncode=1, stdout=io.StringIO(
            'Open https://auth.openai.com/oauth/authorize?state=private-state-value\n'
            '\x1b[31mError logging in: device code request failed with status 403 '
            'eyJhbGciOiJSUzI1NiJ9privateTokenValue\x1b[0m\n'))
        def wipe(timeout):
            (self.profile / 'auth.json').unlink()  # the CLI logs out before signing in
        proc.wait.side_effect = wipe
        popen.return_value = proc
        self.manager.relogin('codex-test')
        for _ in range(100):
            if self.manager.status()['status'] == 'failed':
                break
            time.sleep(.01)
        status = self.manager.status()
        self.assertEqual(status['status'], 'failed')
        self.assertIn('status 403', status['message'])
        self.assertIn('기존 로그인 정보', status['message'])
        self.assertNotIn('private', json.dumps(status))
        for _ in range(100):
            if (self.profile / 'auth.json').exists():
                break
            time.sleep(.01)
        self.assertEqual((self.profile / 'auth.json').read_bytes(), original)

    @patch('aiusage.accounts.login_command', return_value=['fake-cli', 'login'])
    @patch('aiusage.accounts.subprocess.Popen')
    def test_successful_relogin_keeps_new_credentials(self, popen, command):
        proc = Mock(returncode=0, stdout=io.StringIO(''))
        def renew(timeout):
            (self.profile / 'auth.json').write_text('{"tokens":{"access_token":"fresh"}}')
        proc.wait.side_effect = renew
        popen.return_value = proc
        self.manager.relogin('codex-test')
        for _ in range(100):
            if self.manager.status()['status'] == 'done':
                break
            time.sleep(.01)
        self.assertEqual(self.manager.status()['status'], 'done')
        time.sleep(.05)
        self.assertIn('fresh', (self.profile / 'auth.json').read_text())

    def test_codex_login_uses_browser_flow(self):
        with patch('aiusage.accounts.find_binary', return_value=(Path('/bin/codex'), None)):
            from aiusage.accounts import login_command
            self.assertNotIn('--device-auth', login_command('codex'))

    def test_expired_codex_token_requires_login(self):
        from aiusage.accounts import login_required
        for error in ['app-server error: codex account authentication required to read rate limits',
                      'app-server error: ... "code": "token_expired" ...']:
            with self.subTest(error=error):
                self.assertTrue(login_required({'errors': [error], 'sources': []}))

    @patch('aiusage.accounts.login_command', return_value=['fake-cli', 'login'])
    @patch('aiusage.accounts.subprocess.Popen')
    @patch('aiusage.accounts.authenticated', return_value=True)
    def test_default_claude_relogin_unsets_config_dir_and_provider_overrides(self, auth, popen, command):
        directory = self.home / '.claude'
        directory.mkdir()
        conf = config.load(self.root)
        conf['accounts'].append({'id': 'claude-main', 'label': 'Main', 'kind': 'subscription',
                                 'sources': [{'type': 'claude_oauth'}]})
        save(self.root, conf)
        proc = Mock(returncode=0, stdout=io.StringIO(''))
        popen.return_value = proc
        with patch.dict(os.environ, {'CLAUDE_CONFIG_DIR': '/wrong-profile',
                                    'ANTHROPIC_API_KEY': 'private', 'CLAUDE_CODE_USE_BEDROCK': '1'}):
            self.manager.relogin('claude-main')
        env = popen.call_args.kwargs['env']
        for key in ('CLAUDE_CONFIG_DIR', 'ANTHROPIC_API_KEY', 'CLAUDE_CODE_USE_BEDROCK'):
            self.assertNotIn(key, env)
        for _ in range(100):
            if self.manager.status()['status'] == 'done':
                break
            time.sleep(.01)
        self.assertEqual(self.manager.status()['status'], 'done')
        self.assertTrue(directory.is_dir())

    def test_relogin_rejects_unknown_account_and_api_account(self):
        with self.assertRaises(ValueError):
            self.manager.relogin('../escape')
        conf = config.load(self.root)
        conf['accounts'][0]['kind'] = 'api'
        save(self.root, conf)
        with self.assertRaises(ValueError):
            self.manager.relogin('codex-test')

    def test_code_submission_checks_active_job_and_does_not_store_code(self):
        self.manager.job = {'id': 'active', 'tool': 'claude', 'status': 'waiting'}
        self.manager.process = Mock()
        for job_id, code in [('stale', 'private-code'), ('active', 'a\nb'), ('active', ''), ('active', 'a'*4097)]:
            with self.subTest(code_length=len(code)), self.assertRaises(ValueError):
                self.manager.submit_code(job_id, code)
        self.manager.submit_code('active', ' private-code#state ')
        self.manager.process.stdin.write.assert_called_once_with('private-code#state\n')
        self.assertNotIn('private-code', json.dumps(self.manager.status()))
        self.manager.job['status'] = 'cancelled'
        with self.assertRaises(ValueError):
            self.manager.submit_code('active', 'private-code')

    def test_login_browser_is_suppressed_without_changing_parent_environment(self):
        before = dict(os.environ)
        env = dict(before)
        with manual_browser(env) as helper:
            self.assertTrue(Path(env['BROWSER']).is_file())
            commands = [[env['BROWSER'], 'https://claude.ai/oauth/authorize']]
            if os.name != 'nt':
                commands += [['open', 'https://claude.ai/oauth/authorize'],
                             ['xdg-open', 'https://claude.ai/oauth/authorize']]
            for command in commands:
                if os.name == 'nt': command=[os.environ.get('COMSPEC','cmd.exe'),'/d','/c',subprocess.list2cmdline(command)]
                result = subprocess.run(command, env=env, capture_output=True, timeout=3)
                self.assertEqual(result.returncode, 0)
                self.assertEqual(result.stdout, b'')
            self.assertEqual(dict(os.environ), before)
        self.assertFalse(Path(helper).exists())

    def test_cached_signed_out_snapshot_exposes_relogin_action(self):
        with patch.object(report.codex_appserver, 'collect', side_effect=report.codex_local.collect):
            payload = report.build(self.root)
        payload['accounts'][0]['errors'] = ['signed out: sign in again']
        report.write(self.root, payload, keep_history=False)
        base = self.start_server()
        with urlopen(base+'/data/usage.json', timeout=3) as response:
            self.assertTrue(json.load(response)['accounts'][0]['login_required'])
        payload['accounts'][0]['errors'] = ['network request timed out']
        report.write(self.root, payload, keep_history=False)
        with urlopen(base+'/data/usage.json', timeout=3) as response:
            self.assertFalse(json.load(response)['accounts'][0]['login_required'])

    def start_server(self):
        server = serve.Server(('127.0.0.1', 0), root=self.root)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return f'http://127.0.0.1:{server.server_address[1]}'

    def test_http_denies_credentials_directories_cross_origin_and_bad_host(self):
        base = self.start_server()
        requests = [Request(base + p) for p in ['/accounts.json', '/.git/config', '/data/', '/web/../accounts.json', '/web/%2e%2e/accounts.json']]
        requests += [Request(base + '/api/accounts', headers={'Host':'evil.example'}),
                     Request(base + '/api/accounts/remove', data=b'{"id":"codex-test"}',
                             headers={'Origin':'https://evil.example', 'X-AIUsage-Request':'1'}),
                     Request(base + '/api/accounts/remove', data=b'{"id":"codex-test"}')]
        for req in requests:
            with self.subTest(path=req.full_url), self.assertRaises(HTTPError) as error:
                urlopen(req, timeout=3)
            self.assertIn(error.exception.code, (403,404))
            error.exception.close()
        self.assertEqual(len(config.load(self.root)['accounts']),1)

    def test_http_remove_updates_cached_counts_without_recollection(self):
        with patch.object(report.codex_appserver, 'collect', side_effect=report.codex_local.collect):
            payload = report.build(self.root)
        report.write(self.root, payload, keep_history=False)
        base = self.start_server()
        req = Request(base+'/api/accounts/remove', data=b'{"id":"codex-test"}',
                      headers={'X-AIUsage-Request':'1', 'Content-Type':'application/json'})
        with urlopen(req, timeout=3) as response:
            self.assertTrue(json.load(response)['ok'])
        with urlopen(base+'/data/usage.json', timeout=3) as response:
            payload = json.load(response)
            self.assertEqual(payload['accounts'],[])
            self.assertEqual(payload['total_tokens'],0)
            self.assertEqual(payload['daily'],{})
        self.assertTrue((self.profile/'auth.json').exists())


if __name__ == '__main__':
    unittest.main()
