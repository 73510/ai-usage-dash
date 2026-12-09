"""Account configuration: load accounts.json, resolve secrets, autodetect profiles."""
from __future__ import annotations

import json
import os
from pathlib import Path

from .util import expand

CONFIG_NAME = "accounts.json"

DEFAULT_SETTINGS = {
    "since_days": 30,
    "keep_history": True,
    # Windows that a subscription plan enforces, used to age-out stale quota readings.
    "quota_stale_after_minutes": 180,
}


def config_path(root: Path) -> Path:
    return root / CONFIG_NAME


def load(root: Path) -> dict:
    path = config_path(root)
    if not path.is_file():
        return {"settings": dict(DEFAULT_SETTINGS), "accounts": []}
    raw = json.loads(path.read_text(encoding="utf-8"))
    settings = dict(DEFAULT_SETTINGS)
    settings.update(raw.get("settings") or {})
    return {"settings": settings, "accounts": raw.get("accounts") or []}


def resolve_secret(source: dict) -> tuple[str | None, str | None]:
    """Return (key, error). Env var first, then a key file, then an inline key."""
    env_name = source.get("api_key_env")
    if env_name:
        value = os.environ.get(env_name)
        if value:
            return value.strip(), None
        return None, f"environment variable {env_name} is not set"

    key_file = expand(source.get("api_key_file"))
    if key_file:
        try:
            return key_file.read_text(encoding="utf-8").strip(), None
        except OSError as exc:
            return None, f"cannot read {key_file}: {exc}"

    inline = source.get("api_key")
    if inline:
        return inline.strip(), None
    return None, "no api_key_env, api_key_file, or api_key configured"


def autodetect(root: Path) -> dict:
    """Build a starter config from whatever CLI profiles exist on this machine.

    Extra accounts live in sibling directories -- ~/.claude-work, ~/.codex-alt and so
    on -- because that is how CLAUDE_CONFIG_DIR / CODEX_HOME isolate logins.
    """
    home = Path.home()
    accounts = []

    def is_claude_profile(path: Path) -> bool:
        # A freshly logged-in profile has credentials but no transcripts yet, so the
        # credential file -- not the log directory -- is what makes it an account.
        # On macOS the credential lives in the Keychain, so the state file stands in.
        return path.is_dir() and (
            (path / ".credentials.json").is_file() or (path / "projects").is_dir()
            or (path / ".claude.json").is_file()
        )

    def is_codex_profile(path: Path) -> bool:
        return path.is_dir() and (
            (path / "auth.json").is_file() or (path / "sessions").is_dir()
        )

    claude_dirs = []
    if is_claude_profile(home / ".claude"):
        claude_dirs.append(home / ".claude")
    claude_dirs += sorted(
        path for path in home.glob(".claude-*") if is_claude_profile(path)
    )
    for index, directory in enumerate(claude_dirs):
        suffix = directory.name.replace(".claude", "").lstrip("-") or "main"
        accounts.append(
            {
                "id": f"claude-{suffix}",
                "label": f"Claude Code ({suffix})",
                "provider": "anthropic",
                "kind": "subscription",
                "sources": [
                    # Token history from the transcripts, live quota from the API.
                    {"type": "claude_local", "claude_config_dir": str(directory)},
                    {"type": "claude_oauth", "claude_config_dir": str(directory)},
                ],
            }
        )

    codex_dirs = []
    if is_codex_profile(home / ".codex"):
        codex_dirs.append(home / ".codex")
    codex_dirs += sorted(
        path for path in home.glob(".codex-*") if is_codex_profile(path)
    )
    for directory in codex_dirs:
        suffix = directory.name.replace(".codex", "").lstrip("-") or "main"
        accounts.append(
            {
                "id": f"codex-{suffix}",
                "label": f"Codex ({suffix})",
                "provider": "openai",
                "kind": "subscription",
                "sources": [
                    # Token history from the rollouts, live quota from the app-server.
                    {"type": "codex_local", "codex_home": str(directory)},
                    {"type": "codex_appserver", "codex_home": str(directory)},
                ],
            }
        )

    if os.environ.get("ANTHROPIC_ADMIN_KEY"):
        accounts.append(
            {
                "id": "anthropic-api",
                "label": "Anthropic API (org)",
                "provider": "anthropic",
                "kind": "api",
                "sources": [
                    {"type": "anthropic_admin", "api_key_env": "ANTHROPIC_ADMIN_KEY"}
                ],
            }
        )
    if os.environ.get("OPENAI_ADMIN_KEY"):
        accounts.append(
            {
                "id": "openai-api",
                "label": "OpenAI API (org)",
                "provider": "openai",
                "kind": "api",
                "sources": [
                    {"type": "openai_admin", "api_key_env": "OPENAI_ADMIN_KEY"}
                ],
            }
        )

    return {"settings": dict(DEFAULT_SETTINGS), "accounts": accounts}
