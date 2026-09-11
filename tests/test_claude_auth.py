from __future__ import annotations

import hashlib
import json
import subprocess
import tempfile
import unicodedata
import unittest
from pathlib import Path
from unittest import mock

from aiusage import claude_auth


class KeychainServiceTests(unittest.TestCase):
    def test_default_profile_uses_unsuffixed_service(self):
        self.assertEqual(
            claude_auth.keychain_service(Path.home() / ".claude"),
            "Claude Code-credentials",
        )

    def test_custom_profile_uses_config_path_hash(self):
        profile = Path.home() / ".claude-work"
        normalized = unicodedata.normalize("NFC", str(profile.absolute()))
        digest = hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:8]
        self.assertEqual(
            claude_auth.keychain_service(profile),
            f"Claude Code-credentials-{digest}",
        )


class CredentialReadTests(unittest.TestCase):
    @mock.patch.object(claude_auth.sys, "platform", "darwin")
    @mock.patch.object(claude_auth.subprocess, "run")
    def test_macos_reads_keychain_json(self, run):
        payload = {"claudeAiOauth": {"accessToken": "secret"}}
        run.return_value = subprocess.CompletedProcess(
            args=[], returncode=0, stdout=json.dumps(payload), stderr=""
        )

        actual, store, error = claude_auth.read_credentials(Path.home() / ".claude")

        self.assertEqual(actual, payload)
        self.assertEqual(store, "macOS Keychain")
        self.assertIsNone(error)
        command = run.call_args.args[0]
        self.assertEqual(command[0:2], ["security", "find-generic-password"])
        self.assertIn("Claude Code-credentials", command)

    @mock.patch.object(claude_auth.sys, "platform", "darwin")
    @mock.patch.object(claude_auth.subprocess, "run")
    def test_macos_falls_back_to_legacy_file(self, run):
        run.return_value = subprocess.CompletedProcess(
            args=[], returncode=44, stdout="", stderr="not found"
        )
        with tempfile.TemporaryDirectory() as temporary:
            profile = Path(temporary)
            payload = {"claudeAiOauth": {"accessToken": "legacy"}}
            (profile / ".credentials.json").write_text(
                json.dumps(payload), encoding="utf-8"
            )

            actual, store, error = claude_auth.read_credentials(profile)

        self.assertEqual(actual, payload)
        self.assertEqual(store, ".credentials.json")
        self.assertIsNone(error)

    @mock.patch.object(claude_auth.sys, "platform", "linux")
    def test_non_macos_reads_credentials_file(self):
        with tempfile.TemporaryDirectory() as temporary:
            profile = Path(temporary)
            payload = {"claudeAiOauth": {"accessToken": "file"}}
            (profile / ".credentials.json").write_text(
                json.dumps(payload), encoding="utf-8"
            )

            actual, store, error = claude_auth.read_credentials(profile)

        self.assertEqual(actual, payload)
        self.assertEqual(store, ".credentials.json")
        self.assertIsNone(error)

    @mock.patch.object(claude_auth.sys, "platform", "darwin")
    @mock.patch.object(claude_auth.subprocess, "run")
    def test_keychain_errors_do_not_include_security_stderr(self, run):
        run.return_value = subprocess.CompletedProcess(
            args=[], returncode=1, stdout="", stderr="sensitive unexpected output"
        )
        with tempfile.TemporaryDirectory() as temporary:
            _payload, _store, error = claude_auth.read_credentials(Path(temporary))

        self.assertNotIn("sensitive unexpected output", error)


if __name__ == "__main__":
    unittest.main()
