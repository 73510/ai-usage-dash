from __future__ import annotations

import os
import subprocess
import time
import unittest
from pathlib import Path
from unittest import mock

from aiusage import claude_auth
from aiusage.collectors import claude_oauth


class RefreshCommandTests(unittest.TestCase):
    @mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": "/wrong", "ANTHROPIC_API_KEY": "secret"})
    @mock.patch.object(claude_auth.subprocess, "run")
    def test_default_profile_and_noninteractive_execution(self, run):
        run.return_value.returncode = 0
        self.assertIsNone(claude_auth.refresh_credentials(Path.home() / ".claude"))
        kwargs = run.call_args.kwargs
        self.assertNotIn("CLAUDE_CONFIG_DIR", kwargs["env"])
        self.assertNotIn("ANTHROPIC_API_KEY", kwargs["env"])
        self.assertEqual(kwargs["stdin"], subprocess.DEVNULL)
        self.assertEqual(kwargs["stdout"], subprocess.DEVNULL)
        self.assertEqual(kwargs["timeout"], 45)
        self.assertFalse(Path(kwargs["cwd"]).exists())

    @mock.patch.object(claude_auth.subprocess, "run")
    def test_custom_profile_is_preserved(self, run):
        run.return_value.returncode = 0
        profile = Path.home() / ".claude-work"
        claude_auth.refresh_credentials(profile)
        self.assertEqual(run.call_args.kwargs["env"]["CLAUDE_CONFIG_DIR"], str(profile))

    @mock.patch.object(claude_auth.subprocess, "run")
    def test_failures_are_bounded_and_do_not_expose_output(self, run):
        for failure, expected in [
            (FileNotFoundError(), "not found"),
            (subprocess.TimeoutExpired("claude", 45, output="secret"), "timed out"),
        ]:
            run.side_effect = failure
            error = claude_auth.refresh_credentials(Path.home() / ".claude")
            self.assertIn(expected, error)
            self.assertNotIn("secret", error)
        run.side_effect = None
        run.return_value = subprocess.CompletedProcess([], 1, "secret", "secret")
        self.assertNotIn("secret", claude_auth.refresh_credentials(Path.home() / ".claude"))


class CollectorRefreshTests(unittest.TestCase):
    def setUp(self):
        self.read = mock.patch.object(claude_oauth, "read_credentials").start()
        self.refresh = mock.patch.object(claude_oauth, "refresh_credentials", return_value=None).start()
        self.http = mock.patch.object(claude_oauth, "http_get_json", return_value=({"five_hour": {"utilization": 1}}, None)).start()
        self.addCleanup(mock.patch.stopall)

    def credential(self, token="fresh", expires=4102444800000):
        return {"claudeAiOauth": {"accessToken": token, "expiresAt": expires}}, "test", None

    def collect(self):
        return claude_oauth.collect({}, Path.cwd(), 30)

    def test_valid_token_does_not_launch_cli(self):
        self.read.return_value = self.credential()
        result = self.collect()
        self.assertTrue(result["ok"])
        self.refresh.assert_not_called()
        self.assertEqual(result["meta"]["token_expires_at"], 4102444800)

    def soon(self, seconds):
        return int((time.time() + seconds) * 1000)

    def test_token_near_expiry_is_renewed_before_it_lapses(self):
        self.read.side_effect = [self.credential("old", self.soon(120)), self.credential()]
        result = self.collect()
        self.assertTrue(result["ok"])
        self.refresh.assert_called_once()
        self.assertEqual(self.http.call_args.args[1]["Authorization"], "Bearer fresh")
        self.assertEqual(result["meta"]["token_expires_at"], 4102444800)

    def test_declined_early_renewal_keeps_using_the_valid_token(self):
        expires = self.soon(120)
        self.read.return_value = self.credential("old", expires)
        self.refresh.return_value = "automatic OAuth refresh failed (CLI exit 1)"
        result = self.collect()
        self.assertTrue(result["ok"])
        self.refresh.assert_called_once()
        self.assertEqual(self.http.call_args.args[1]["Authorization"], "Bearer old")
        self.assertEqual(result["meta"]["token_expires_at"], expires / 1000)

    def test_token_outside_the_renewal_window_is_left_alone(self):
        self.read.return_value = self.credential("old", self.soon(claude_oauth.RENEW_AHEAD_SECONDS + 60))
        self.assertTrue(self.collect()["ok"])
        self.refresh.assert_not_called()

    def test_expired_token_refreshes_and_uses_new_token(self):
        self.read.side_effect = [self.credential("old", 1000), self.credential()]
        result = self.collect()
        self.assertTrue(result["ok"])
        self.refresh.assert_called_once()
        self.assertEqual(self.http.call_args.args[1]["Authorization"], "Bearer fresh")

    def test_refresh_failure_stops_without_query(self):
        self.read.return_value = self.credential("old", 1000)
        self.refresh.return_value = "automatic OAuth refresh timed out"
        result = self.collect()
        self.assertFalse(result["ok"])
        self.assertIn("timed out", result["errors"][0])
        self.refresh.assert_called_once()
        self.http.assert_not_called()

    def test_unauthorized_retries_once_with_reread_token(self):
        self.read.side_effect = [self.credential("old"), self.credential()]
        self.http.side_effect = [(None, "HTTP 401"), ({"five_hour": {"utilization": 1}}, None)]
        self.assertTrue(self.collect()["ok"])
        self.refresh.assert_called_once()
        self.assertEqual(self.http.call_args.args[1]["Authorization"], "Bearer fresh")

    def test_repeated_unauthorized_is_bounded(self):
        self.read.return_value = self.credential()
        self.http.return_value = None, "HTTP 401"
        self.assertFalse(self.collect()["ok"])
        self.refresh.assert_called_once()
        self.assertEqual(self.http.call_count, 2)

    def test_expiry_then_unauthorized_does_not_refresh_twice(self):
        self.read.side_effect = [self.credential("old", 1000), self.credential()]
        self.http.return_value = None, "HTTP 401"
        self.assertFalse(self.collect()["ok"])
        self.refresh.assert_called_once()
        self.assertEqual(self.http.call_count, 1)

    def test_cleared_tokens_report_signed_out_profile(self):
        blanked = {"accessToken": "", "refreshToken": "", "expiresAt": 0, "subscriptionType": "max"}
        self.read.return_value = {"claudeAiOauth": blanked}, "test", None
        profile = Path.home() / ".claude-work"
        result = claude_oauth.collect({"claude_config_dir": str(profile)}, Path.cwd(), 30)
        self.assertFalse(result["ok"])
        self.assertIn("signed out", result["errors"][0])
        self.assertIn(f"CLAUDE_CONFIG_DIR={profile}", result["errors"][0])
        self.assertNotIn("API-key", result["errors"][0])
        self.assertEqual(result["identity"]["subscription_type"], "max")
        self.refresh.assert_not_called()
        self.http.assert_not_called()

    def test_default_profile_signed_out_needs_no_config_dir(self):
        self.read.return_value = {"claudeAiOauth": {"accessToken": "", "subscriptionType": "team"}}, "test", None
        error = self.collect()["errors"][0]
        self.assertIn("`claude auth login`", error)
        self.assertNotIn("CLAUDE_CONFIG_DIR", error)

    def test_missing_oauth_block_still_suggests_api_key_login(self):
        self.read.return_value = {}, "test", None
        self.assertIn("API-key", self.collect()["errors"][0])

    def test_other_http_errors_do_not_launch_cli(self):
        self.read.return_value = self.credential()
        self.http.return_value = None, "HTTP 429"
        self.assertFalse(self.collect()["ok"])
        self.refresh.assert_not_called()


if __name__ == "__main__":
    unittest.main()
