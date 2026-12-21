"""Live Claude subscription quota, read with the CLI's own stored OAuth token.

Claude Code powers its `/usage` view from `GET https://api.anthropic.com/api/oauth/usage`,
authenticated with the access token in <config_dir>/.credentials.json. This collector
makes the same read-only request, per account profile.

Response shape (verified against a live Max account, 2026-09-09):
  five_hour / seven_day / seven_day_opus / ... -> {utilization, resets_at, locked_reason}
  limits[] -> [{kind, group, percent, severity, resets_at, scope:{model:{display_name}}, is_active}]
  extra_usage -> {is_enabled, monthly_limit, used_credits, utilization, ...}
  spend -> {used:{amount_minor,currency,exponent}, limit, percent, enabled, balance, ...}

`limits[]` is the richer view -- it is the only place the per-model weekly window
(e.g. "Fable" at 73%) appears -- so it is preferred, with the flat keys as fallback.

This endpoint is not part of Anthropic's published API and may change without notice.
It is read-only and touches only the account whose token is on this machine.
"""
from __future__ import annotations

import os
from pathlib import Path

from ..claude_auth import read_credentials, refresh_credentials
from ..util import blank_totals, expand, http_get_json, iso, now_utc, parse_ts

USAGE_URL = "https://api.anthropic.com/api/oauth/usage"
DEFAULT_CONFIG_DIR = "~/.claude"
EXPIRED_TOKEN = "OAuth token expired"
# The gateway routes with a copy of the access token and cannot renew it, so a token this
# close to expiry is renewed through the CLI before it lapses rather than after.
RENEW_AHEAD_SECONDS = 300

# Flat keys, in the order a user cares about, mapped to a short window label.
FLAT_WINDOWS = {
    "five_hour": "5h",
    "seven_day": "7d",
    "seven_day_opus": "7d · Opus",
    "seven_day_sonnet": "7d · Sonnet",
    "seven_day_oauth_apps": "7d · apps",
    "seven_day_cowork": "7d · cowork",
}

GROUP_LABELS = {"session": "5h", "weekly": "7d"}


def _signed_out(config_dir: Path) -> str:
    directory = Path(os.path.abspath(config_dir))
    if directory == Path(os.path.abspath(Path.home() / ".claude")):
        command = "`claude auth login`"
    else:
        command = f"`claude auth login` with CLAUDE_CONFIG_DIR={directory}"
    return ("signed out: the stored login expired or was revoked and its tokens were cleared "
            f"-- sign in again with {command}")


def _token(config_dir: Path) -> tuple[str | None, dict, str | None, str | None]:
    raw, store, error = read_credentials(config_dir)
    if error:
        return None, {}, None, error
    oauth = raw.get("claudeAiOauth") or {}
    token = oauth.get("accessToken")
    if not token:
        # A failed refresh leaves the subscription fields behind with the tokens blanked,
        # which is a lapsed login -- not an API-key profile.
        if oauth.get("subscriptionType") or "refreshToken" in oauth:
            return None, oauth, store, _signed_out(config_dir)
        return None, oauth, store, "credentials have no OAuth access token (API-key login?)"

    expires = parse_ts((oauth.get("expiresAt") or 0) / 1000 or None)
    if expires and expires <= now_utc():
        return (
            None,
            oauth,
            store,
            EXPIRED_TOKEN,
        )
    return token, oauth, store, None


def _expires_at(oauth: dict) -> float | None:
    expires = parse_ts((oauth.get("expiresAt") or 0) / 1000 or None)
    return expires.timestamp() if expires else None


def _entry(window: str, percent, resets_at, *, severity=None, active=False, note=None) -> dict:
    reset_ts = parse_ts(resets_at)
    return {
        "kind": "live_window",
        "source": "claude_oauth",
        "window": window,
        "used_percent": float(percent),
        "resets_at": reset_ts.timestamp() if reset_ts else None,
        "observed_at": iso(now_utc()),
        "status": severity or "ok",
        "is_binding": bool(active),
        "note": note,
    }


def collect(account: dict, root: Path, since_days: int) -> dict:
    config_dir = expand(account.get("claude_config_dir") or DEFAULT_CONFIG_DIR)
    result = {
        "source": "claude_oauth",
        "ok": False,
        "errors": [],
        "totals": blank_totals(),
        "daily": {},
        "by_model": {},
        "by_project": {},
        "quota": [],
        "credits": None,
        "identity": {},
        "meta": {"endpoint": USAGE_URL, "config_dir": str(config_dir)},
    }

    token, oauth, store, error = _token(config_dir)
    refreshed = False
    expires = _expires_at(oauth)
    expiring = bool(token and expires and expires <= now_utc().timestamp() + RENEW_AHEAD_SECONDS)
    if error == EXPIRED_TOKEN or expiring:
        refreshed = True
        refresh_error = refresh_credentials(config_dir)
        # If the CLI declined an early renewal, the still-valid token is used as is.
        token, oauth, store, error = _token(config_dir)
        if error and refresh_error:
            error = refresh_error
    if _expires_at(oauth):
        # Lets the collection schedule renew this token around its expiry.
        result["meta"]["token_expires_at"] = _expires_at(oauth)
    if store:
        result["meta"]["credential_store"] = store
    if oauth.get("subscriptionType"):
        result["identity"]["subscription_type"] = oauth["subscriptionType"]
    if oauth.get("rateLimitTier"):
        result["identity"]["rate_limit_tier"] = oauth["rateLimitTier"]
    if error:
        result["errors"].append(error)
        return result

    data, http_error = http_get_json(
        USAGE_URL,
        {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "User-Agent": "ai-usage-dashboard",
        },
        timeout=20,
    )
    if http_error and "401" in http_error and not refreshed:
        refresh_error = refresh_credentials(config_dir)
        token, _oauth, _store, token_error = _token(config_dir)
        if _expires_at(_oauth):
            result["meta"]["token_expires_at"] = _expires_at(_oauth)
        if token_error:
            http_error = refresh_error or token_error
        else:
            data, http_error = http_get_json(
                USAGE_URL,
                {"Authorization": f"Bearer {token}",
                 "Content-Type": "application/json",
                 "User-Agent": "ai-usage-dashboard"},
                timeout=20,
            )
    if http_error:
        if "401" in http_error:
            http_error += " -- automatic refresh did not restore access; sign in again with this profile"
        result["errors"].append(http_error)
        return result

    seen_groups: set[str] = set()
    for item in data.get("limits") or []:
        percent = item.get("percent")
        if percent is None:
            continue
        group = item.get("group") or item.get("kind") or ""
        label = GROUP_LABELS.get(group, group or "?")
        model = ((item.get("scope") or {}).get("model") or {}).get("display_name")
        if model:
            label = f"{label} · {model}"
        seen_groups.add(item.get("kind") or "")
        result["quota"].append(
            _entry(
                label,
                percent,
                item.get("resets_at"),
                severity=item.get("severity"),
                active=item.get("is_active"),
            )
        )

    # Flat keys cover windows that `limits[]` did not report (plan-dependent).
    covered = {entry["window"].split(" · ")[0] for entry in result["quota"]}
    for key, label in FLAT_WINDOWS.items():
        block = data.get(key)
        if not isinstance(block, dict) or block.get("utilization") is None:
            continue
        if label.split(" · ")[0] in covered and " · " not in label:
            continue
        result["quota"].append(
            _entry(
                label,
                block["utilization"],
                block.get("resets_at"),
                note=block.get("locked_reason"),
            )
        )

    extra = data.get("extra_usage") or {}
    spend = data.get("spend") or {}
    used = spend.get("used") or {}
    if extra.get("is_enabled") or spend.get("enabled"):
        amount = used.get("amount_minor")
        exponent = used.get("exponent", 2) or 0
        result["credits"] = {
            "balance": spend.get("balance"),
            "used": (amount / (10**exponent)) if isinstance(amount, (int, float)) else None,
            "currency": used.get("currency"),
            "limit_percent": spend.get("percent"),
            "has_credits": bool(extra.get("is_enabled")),
            "unlimited": False,
            "observed_at": iso(now_utc()),
        }

    result["identity"]["extra_usage_enabled"] = bool(extra.get("is_enabled"))
    if extra.get("disabled_reason"):
        result["identity"]["extra_usage_disabled_reason"] = extra["disabled_reason"]

    result["ok"] = True
    result["meta"]["windows"] = len(result["quota"])
    return result
