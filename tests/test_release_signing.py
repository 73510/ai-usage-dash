"""Release gates refuse missing credentials and rejected signatures/tickets."""
import importlib.util
import json
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('release_signing',ROOT/'tools/release_signing.py')
signing=importlib.util.module_from_spec(spec);spec.loader.exec_module(signing)


class SigningTests(unittest.TestCase):
    def test_unsigned_builds_are_explicit_previews(self):
        self.assertEqual(signing.preflight('windows',False),'preview')
        self.assertEqual(signing.preflight('macos',False),'preview')

    def test_trusted_release_cannot_silently_fall_back_to_unsigned(self):
        with patch.dict(os.environ,{},clear=True),patch.object(signing.sys,'platform','win32'):
            with self.assertRaises(RuntimeError):signing.preflight('windows',True)
        with patch.dict(os.environ,{'AIUD_MACOS_SIGNING_IDENTITY':'-'},clear=True):
            with self.assertRaises(RuntimeError):signing.preflight('macos',True)
        with patch.dict(os.environ,{'AIUD_MACOS_SIGNING_IDENTITY':'Developer ID Application: test'},clear=True):
            with self.assertRaises(RuntimeError):signing.preflight('macos',True)

    def test_untrusted_windows_signature_is_rejected_after_sign_tool_success(self):
        thumbprint='A'*40
        with patch.dict(os.environ,{'AIUD_WINDOWS_CERT_SHA1':thumbprint}),patch.object(signing.sys,'platform','win32'), \
             patch.object(signing.shutil,'which',return_value='signtool.exe'), \
             patch.object(signing,'_run',side_effect=['',json.dumps({'status':'NotTrusted','thumbprint':thumbprint})]):
            with self.assertRaises(RuntimeError):signing.sign_windows(Path('package.exe'))

    def test_notarization_must_be_accepted(self):
        with patch.dict(os.environ,{'AIUD_NOTARY_KEYCHAIN_PROFILE':'test-profile'}), \
             patch.object(signing,'_run',return_value='{"status":"Invalid"}'):
            with self.assertRaises(RuntimeError):signing._notarize(Path('package.dmg'))


if __name__=='__main__':unittest.main()
