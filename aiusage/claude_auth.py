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
import shutil
import subprocess
import sys
import tempfile
import time
import unicodedata
from pathlib import Path
from .process import cli_command

DEFAULT_CONFIG_DIR = Path.home() / ".claude"
KEYCHAIN_SERVICE = "Claude Code-credentials"
KEYCHAIN_TIMEOUT = 5
SAFE_KEYCHAIN_ACCOUNT = re.compile(r"^[A-Za-z0-9._-]+$")


def refresh_credentials(config_dir: Path) -> str | None:
    """Let the CLI rotate and persist OAuth credentials in its own store."""
    directory = _normalized_config_dir(config_dir)
    env = dict(os.environ)
    if directory == _normalized_config_dir(DEFAULT_CONFIG_DIR):
        env.pop("CLAUDE_CONFIG_DIR", None)
    else:
        env["CLAUDE_CONFIG_DIR"] = str(directory)
    # Force the stored subscription login rather than an inherited API key/token.
    for key in (
        "ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_BASE_URL",
        "CLAUDE_CODE_OAUTH_TOKEN", "CLAUDE_CODE_USE_BEDROCK",
        "CLAUDE_CODE_USE_VERTEX", "CLAUDE_CODE_USE_FOUNDRY",
    ):
        env.pop(key, None)
    try:
        # No project context, hooks, tools, MCP servers, or saved conversation.
        with tempfile.TemporaryDirectory(prefix="aiusage-refresh-") as cwd:
            completed = subprocess.run(
                cli_command([shutil.which('claude') or 'claude', "-p", "Reply only OK.", "--tools", "",
                 "--setting-sources", "", "--strict-mcp-config",
                 "--settings", '{"disableAllHooks":true}',
                 "--no-session-persistence", "--max-turns", "1"]),
                cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                timeout=45,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0,
            )
    except FileNotFoundError:
        return "automatic OAuth refresh failed: `claude` not found on PATH"
    except subprocess.TimeoutExpired:
        return "automatic OAuth refresh timed out after 45 seconds"
    except (OSError, ValueError) as exc:
        return f"automatic OAuth refresh failed: {type(exc).__name__}"
    if completed.returncode:
        return (f"automatic OAuth refresh failed (CLI exit {completed.returncode}); "
                "sign in again with this profile if its login has been revoked")
    return None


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


def signed_in(config_dir: Path) -> bool | None:
    """Whether Claude Code can use this profile's claude.ai login; None when the store did not answer."""
    payload, _, error = read_credentials(config_dir)
    if payload is None:
        return None if "timed out" in (error or "") else False
    oauth = payload.get("claudeAiOauth")
    # Claude Code blanks the tokens, but keeps the entry, when a login ends.
    if not isinstance(oauth, dict) or not oauth.get("refreshToken"):
        return False
    expires = oauth.get("refreshTokenExpiresAt")
    return not isinstance(expires, (int, float)) or expires > time.time() * 1000
