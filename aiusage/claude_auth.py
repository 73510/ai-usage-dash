"""Read Claude Code credentials from the store used on this platform.

Claude Code stores credentials in ``.credentials.json`` on most platforms, but
uses the login Keychain on macOS.  The Keychain service name is scoped by the
Claude config directory so separate ``CLAUDE_CONFIG_DIR`` profiles stay isolated.

Only the in-memory JSON payload is returned.  Credentials read from Keychain are
never copied to disk or included in errors.
"""
from __future__ import annotations

import getpass
import hashlib
import json
import os
import re
import subprocess
import sys
import unicodedata
from pathlib import Path

DEFAULT_CONFIG_DIR = Path.home() / ".claude"
KEYCHAIN_SERVICE = "Claude Code-credentials"
KEYCHAIN_TIMEOUT = 5
SAFE_KEYCHAIN_ACCOUNT = re.compile(r"^[A-Za-z0-9._-]+$")


def _normalized_config_dir(config_dir: Path) -> Path:
    """Match the absolute config path Claude Code hashes for secure storage."""
    return Path(os.path.abspath(os.path.expanduser(str(config_dir))))


def keychain_service(config_dir: Path) -> str:
    """Return Claude Code's Keychain service name for a config directory."""
    directory = _normalized_config_dir(config_dir)
    if directory == _normalized_config_dir(DEFAULT_CONFIG_DIR):
        return KEYCHAIN_SERVICE
    normalized = unicodedata.normalize("NFC", str(directory))
    digest = hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:8]
    return f"{KEYCHAIN_SERVICE}-{digest}"


def _keychain_account() -> str:
    try:
        account = os.environ.get("USER") or getpass.getuser()
    except Exception:
        account = "claude-code-user"
    if not SAFE_KEYCHAIN_ACCOUNT.fullmatch(account or ""):
        return "claude-code-user"
    return account


def _read_macos_keychain(config_dir: Path) -> tuple[dict | None, str | None]:
    service = keychain_service(config_dir)
    try:
        completed = subprocess.run(
            [
                "security",
                "find-generic-password",
                "-a",
                _keychain_account(),
                "-w",
                "-s",
                service,
            ],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=KEYCHAIN_TIMEOUT,
        )
    except FileNotFoundError:
        return None, "macOS `security` command not found"
    except subprocess.TimeoutExpired:
        return None, "macOS Keychain read timed out"
    except Exception as exc:
        return None, f"macOS Keychain read failed: {type(exc).__name__}"

    if completed.returncode != 0:
        # Do not echo stderr: credential tools should never leak unexpected output.
        return None, f"macOS Keychain item not found: {service}"
    try:
        payload = json.loads(completed.stdout)
    except (TypeError, json.JSONDecodeError):
        return None, f"macOS Keychain item is not valid JSON: {service}"
    if not isinstance(payload, dict):
        return None, f"macOS Keychain item has an unexpected format: {service}"
    return payload, None


def _read_credentials_file(config_dir: Path) -> tuple[dict | None, str | None]:
    path = config_dir / ".credentials.json"
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None, f"{path} not found"
    except Exception as exc:
        return None, f"cannot read {path}: {exc}"
    if not isinstance(payload, dict):
        return None, f"credentials in {path} have an unexpected format"
    return payload, None


def read_credentials(config_dir: Path) -> tuple[dict | None, str | None, str | None]:
    """Return ``(payload, store, error)`` without exposing credential contents."""
    config_dir = _normalized_config_dir(config_dir)

    if sys.platform == "darwin":
        payload, keychain_error = _read_macos_keychain(config_dir)
        if payload is not None:
            return payload, "macOS Keychain", None

        # Older Claude Code versions used the file on macOS.  Keep that path as a
        # fallback so an upgrade of this dashboard does not break old profiles.
        payload, file_error = _read_credentials_file(config_dir)
        if payload is not None:
            return payload, ".credentials.json", None
        return None, None, f"not logged in: {keychain_error}; {file_error}"

    payload, error = _read_credentials_file(config_dir)
    if payload is not None:
        return payload, ".credentials.json", None
    return None, None, f"not logged in: {error}"
