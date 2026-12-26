"""Router dashboard policy: parking of access-only credentials. Temporary dirs only, never real accounts."""
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'router_engine'))
import edu_router as router  # noqa: E402
import dashboard_policy as policy  # noqa: E402


class AccessOnlyParkingTests(unittest.TestCase):
    def test_dashboard_paused_access_token_is_parked_until_resumed(self):
        # CLIProxyAPI 8.0.49 spins on a disabled access-only credential even before it expires.
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'auth').mkdir()
            paused, manual = 'edu-dashboard-paused.json', 'edu-dashboard-manual.json'
            router.write_json(root / 'policy.json', {'dashboard': str(root), 'source': str(root), 'accounts': {
                'claude-p': {'name': paused, 'imported': True, 'original_priority': None},
                'claude-m': {'name': manual, 'imported': True, 'original_priority': None}}})
            future = '2999-01-01T00:00:00Z'
            router.write_json(root / 'auth' / paused, {
                'type': 'claude', 'access_token': 'live-p', 'expired': future, 'email': 'p@example.com',
                'organization_uuid': 'org-p', 'edu_access_only': True, 'disabled': False,
                'claude_device_ids': ['device-p']})
            # Switched off by the user in the gateway panel: it must stay there to be switched back on.
            router.write_json(root / 'auth' / manual, {
                'type': 'claude', 'access_token': 'live-m', 'expired': future, 'email': 'm@example.com',
                'organization_uuid': 'org-m', 'edu_access_only': True, 'disabled': True})
            accounts = [{'id': 'claude-p', 'kind': 'subscription', 'provider': 'anthropic', 'routing_enabled': False},
                        {'id': 'claude-m', 'kind': 'subscription', 'provider': 'anthropic'}]

            class Config:
                @staticmethod
                def load(_): return {'accounts': accounts}

            tokens = {'claude-p': {'type': 'claude', 'access_token': 'fresh-p', 'expired': future,
                                   'email': 'p@example.com', 'organization_uuid': 'org-p'},
                      'claude-m': {'type': 'claude', 'access_token': 'fresh-m', 'expired': future,
                                   'email': 'm@example.com', 'organization_uuid': 'org-m'}}

            def gateway_api(path, method='GET', body=None, **_):
                # The gateway persists management PATCHes to the credential file.
                if method == 'PATCH' and path in ('/credentials/fields', '/credentials/status'):
                    target = root / 'auth' / body['name']
                    if target.exists():
                        router.write_json(target, {**router.read_json(target),
                                                   **{k: v for k, v in body.items() if k != 'name'}})
                return {}

            reading = {'ok': True, 'quota': [{'window': '5h', 'used_percent': 20, 'resets_at': time.time() + 600}]}
            with patch.object(router, 'DATA', root), patch.object(policy, 'load_modules', return_value={'config': Config}), \
                 patch.object(policy, 'collect_account', return_value=reading), \
                 patch.object(policy, 'profile_tokens', side_effect=lambda account, _: tokens[account['id']]), \
                 patch.object(router, 'api', side_effect=gateway_api):
                policy.sync(router)
                self.assertFalse((root / 'auth' / paused).exists())
                parked = router.read_json(root / 'parked-auth' / paused)
                self.assertTrue(parked['disabled'])
                self.assertEqual(parked['claude_device_ids'], ['device-p'])
                self.assertTrue((root / 'auth' / manual).exists())

                status = policy.sync(router)  # still paused: not handed back to the gateway
                self.assertFalse((root / 'auth' / paused).exists())
                self.assertTrue((root / 'parked-auth' / paused).exists())
                self.assertTrue(next(r for r in status['accounts'] if r['id'] == 'claude-p')['disabled'])

                accounts[0]['routing_enabled'] = True
                resumed = policy.sync(router)
            record = router.read_json(root / 'auth' / paused)
            self.assertFalse(record['disabled'])
            self.assertFalse(record['edu_dashboard_paused'])
            self.assertEqual(record['access_token'], 'fresh-p')
            self.assertEqual(record['claude_device_ids'], ['device-p'])
            self.assertFalse((root / 'parked-auth' / paused).exists())
            self.assertFalse(next(r for r in resumed['accounts'] if r['id'] == 'claude-p')['disabled'])
            self.assertTrue(router.read_json(root / 'auth' / manual)['disabled'])

    def test_parkable_access_only(self):
        now = 1000
        live = {'edu_access_only': True, 'expired': 2000}
        self.assertFalse(policy.parkable_access_only(live, now))
        self.assertTrue(policy.parkable_access_only({**live, 'expired': 500}, now))
        self.assertTrue(policy.parkable_access_only({**live, 'disabled': True, 'edu_policy_blocked': True}, now))
        self.assertFalse(policy.parkable_access_only({**live, 'disabled': True}, now))  # manual pause
        self.assertFalse(policy.parkable_access_only({**live, 'expired': 500, 'refresh_token': 'r'}, now))
        self.assertFalse(policy.parkable_access_only({'expired': 500}, now))  # gateway-owned login


if __name__ == '__main__':
    unittest.main()
