"""Routed Claude editors keep the claude.ai login that voice dictation needs. Temporary files only."""
import json
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'router_engine')]
import edu_router as router  # noqa: E402
from aiusage import claude_auth  # noqa: E402

KEY = 'local-key'
URL = {'name': 'ANTHROPIC_BASE_URL', 'value': 'http://127.0.0.1:1234'}
TOKEN = {'name': 'ANTHROPIC_AUTH_TOKEN', 'value': KEY}
HEADER = {'name': 'ANTHROPIC_CUSTOM_HEADERS', 'value': 'X-Api-Key: ' + KEY}
OWN = {'name': 'MY_SETTING', 'value': '1'}


class VoiceRoutingTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(); self.addCleanup(temp.cleanup)
        self.root = Path(temp.name); self.settings = self.root / 'settings.json'
        router.write_json(self.root / 'state.json', {'port': 1234, 'activations': {}})
        router.write_json(self.root / 'secrets.json', {'client_key': KEY, 'management_key': 'm'})
        for patcher in (patch.object(router, 'DATA', self.root), patch.object(router, 'ready_for', return_value=True),
                        patch.object(router.platform, 'editor_settings', return_value=self.settings)):
            patcher.start(); self.addCleanup(patcher.stop)

    def write(self, env):
        self.settings.write_text('{\n  // my note\n  "claudeCode.environmentVariables": ' + json.dumps(env) + '\n}\n')

    def env(self):
        return router.editor_env(self.settings)[1]

    def test_login_decides_how_the_key_travels(self):
        for signed_in, credential in ((True, HEADER), (False, TOKEN)):
            self.write([OWN])
            router.activate('claude-cursor', signed_in)
            self.assertEqual(self.env(), [OWN, URL, credential])
            router.restore('claude-cursor')
            self.assertEqual(self.env(), [OWN])

    def test_existing_connection_follows_sign_in_and_sign_out(self):
        self.write([OWN])
        router.activate('claude-cursor')
        self.assertTrue(router.sync_claude_login('claude-cursor', True))
        self.assertEqual(self.env(), [OWN, URL, HEADER])
        self.assertFalse(router.sync_claude_login('claude-cursor', True))
        self.assertTrue(router.sync_claude_login('claude-cursor', False))
        self.assertEqual(self.env(), [OWN, URL, TOKEN])
        self.assertIn('// my note', self.settings.read_text())
        router.restore('claude-cursor')
        self.assertEqual(self.env(), [OWN])

    def test_own_headers_and_edited_settings_are_kept(self):
        own_header = {'name': 'ANTHROPIC_CUSTOM_HEADERS', 'value': 'X-Mine: 1'}
        self.write([own_header])
        router.activate('claude-cursor', True)
        self.assertEqual(self.env(), [own_header, URL, TOKEN])
        self.assertFalse(router.sync_claude_login('claude-cursor', True))
        self.write([{**TOKEN, 'value': 'someone-else'}])
        self.assertFalse(router.sync_claude_login('claude-cursor', True))
        self.assertEqual(self.env(), [{**TOKEN, 'value': 'someone-else'}])

    def test_interrupted_switch_recovers_or_restores(self):
        self.write([OWN])
        router.activate('claude-cursor')
        real = router.atomic_write

        def fail_on_editor(path, text):
            if Path(path) == self.settings: raise OSError('locked')
            real(path, text)
        with patch.object(router, 'atomic_write', fail_on_editor), self.assertRaises(OSError):
            router.sync_claude_login('claude-cursor', True)
        self.assertEqual(self.env(), [OWN, URL, TOKEN])
        self.assertTrue(router.sync_claude_login('claude-cursor', True))
        self.assertEqual(self.env(), [OWN, URL, HEADER])
        router.restore('claude-cursor')
        self.assertEqual(self.env(), [OWN])

    def test_signed_in_reads_ended_and_expired_logins(self):
        now = time.time() * 1000
        cases = [({'claudeAiOauth': {'refreshToken': 'r', 'refreshTokenExpiresAt': now + 60000}}, None, True),
                 ({'claudeAiOauth': {'refreshToken': 'r'}}, None, True),
                 ({'claudeAiOauth': {'refreshToken': 'r', 'refreshTokenExpiresAt': now - 1}}, None, False),
                 ({'claudeAiOauth': {'accessToken': '', 'refreshToken': '', 'loginEnded': 'x'}}, None, False),
                 ({'mcpOAuth': {}}, None, False), (None, 'not logged in', False),
                 (None, 'not logged in: macOS Keychain read timed out', None)]
        for payload, error, expected in cases:
            with patch.object(claude_auth, 'read_credentials', return_value=(payload, None, error)):
                self.assertIs(claude_auth.signed_in(self.root), expected)


if __name__ == '__main__':
    unittest.main()
