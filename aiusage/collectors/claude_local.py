"""Read Claude Code's own transcripts. Works offline, needs no credentials.

Claude Code appends one JSONL record per assistant message under
<config_dir>/projects/<slug>/<session>.jsonl, each carrying a `usage` block.
That gives exact token counts. It does NOT carry a running quota percentage --
`quotaLimits` only appears on records where the API actually refused the request.
"""
from __future__ import annotations

from collections import defaultdict
from pathlib import Path

from .. import pricing
from ..claude_auth import read_credentials
from ..log_cache import LogCache
from ..util import (
    add_totals,
    blank_totals,
    expand,
    iso,
    local_date,
    now_utc,
    parse_ts,
)

DEFAULT_CONFIG_DIR = "~/.claude"
SYNTHETIC_MODELS = {"<synthetic>", "", None}


NEEDLES = (b'"usage"', b'"quotaLimits"')
USAGE_FIELDS = ("input_tokens", "output_tokens", "cache_read_input_tokens",
                "cache_creation_input_tokens", "cache_creation")


def _slim(record: dict) -> dict | None:
    """Keep only what `collect` reads; prompts and replies never reach the cache."""
    kept = {}
    if isinstance(record.get("quotaLimits"), dict):
        kept["quotaLimits"] = {key: record["quotaLimits"].get(key)
                               for key in ("rateLimitType", "status", "resetsAt")}
    message = record.get("message")
    if isinstance(message, dict) and isinstance(message.get("usage"), dict):
        kept["message"] = {"id": message.get("id"), "model": message.get("model"),
                           "usage": {key: message["usage"][key] for key in USAGE_FIELDS
                                     if key in message["usage"]}}
        kept["requestId"] = record.get("requestId")
    if not kept:
        return None
    kept["timestamp"] = record.get("timestamp")
    return kept


def _identity(config_dir: Path) -> dict:
    """Return non-secret plan/tier labels from Claude's credential store."""
    info = {}
    raw, _store, error = read_credentials(config_dir)
    if error:
        return info
    oauth = raw.get("claudeAiOauth") or {}
    if oauth.get("subscriptionType"):
        info["subscription_type"] = oauth["subscriptionType"]
    if oauth.get("rateLimitTier"):
        info["rate_limit_tier"] = oauth["rateLimitTier"]
    expires = parse_ts((oauth.get("expiresAt") or 0) / 1000 or None)
    if expires:
        info["token_expires_at"] = iso(expires)
    return info


def collect(account: dict, root: Path, since_days: int) -> dict:
    config_dir = expand(account.get("claude_config_dir") or DEFAULT_CONFIG_DIR)
    result = {
        "source": "claude_local",
        "ok": False,
        "errors": [],
        "totals": blank_totals(),
        "daily": defaultdict(blank_totals),
        "by_model": defaultdict(blank_totals),
        "by_project": defaultdict(blank_totals),
        "quota": [],
        "identity": {},
        "meta": {"config_dir": str(config_dir), "files": 0, "records": 0},
    }

    if not config_dir.is_dir():
        result["errors"].append(f"profile directory not found: {config_dir}")
        return result

    result["identity"] = _identity(config_dir)

    projects = config_dir / "projects"
    if not projects.is_dir():
        # A logged-in profile that has not been used yet. Zero usage, not a failure.
        result["ok"] = True
        result["meta"]["last_activity"] = None
        result["meta"]["note"] = "no transcripts yet"
        for bucket in ("daily", "by_model", "by_project"):
            result[bucket] = {}
        return result
    cutoff = now_utc() - __import__("datetime").timedelta(days=since_days)

    seen: set[str] = set()
    latest_quota = None
    latest_quota_ts = None
    last_activity = None

    logs = LogCache(root, projects, NEEDLES, _slim)
    for path in projects.rglob("*.jsonl"):
        result["meta"]["files"] += 1
        project = path.parent.name
        for record in logs.records(path):
            ts = parse_ts(record.get("timestamp"))

            # Quota rejections are rare and worth keeping regardless of the window.
            quota = record.get("quotaLimits")
            if isinstance(quota, dict) and ts and (latest_quota_ts is None or ts > latest_quota_ts):
                latest_quota, latest_quota_ts = quota, ts

            message = record.get("message")
            if not isinstance(message, dict):
                continue
            usage = message.get("usage")
            if not isinstance(usage, dict):
                continue
            model = message.get("model")
            if model in SYNTHETIC_MODELS:
                continue
            if ts is None or ts < cutoff:
                continue

            # One assistant message can be written to several transcripts (resume,
            # sidechains, compaction rewrites). Key on the API's own ids.
            key = f"{message.get('id')}::{record.get('requestId')}"
            if key in seen:
                continue
            seen.add(key)
            result["meta"]["records"] += 1
            if last_activity is None or ts > last_activity:
                last_activity = ts

            # `cache_creation_input_tokens` is the sum of the two TTL tiers, so use the
            # breakdown when it carries anything and fall back to the flat field only
            # when it does not -- adding both would double-count every cached prefix.
            creation = usage.get("cache_creation") or {}
            write_5m = creation.get("ephemeral_5m_input_tokens") or 0
            write_1h = creation.get("ephemeral_1h_input_tokens") or 0
            if not (write_5m or write_1h):
                write_5m = usage.get("cache_creation_input_tokens") or 0
            counts = {
                "input_tokens": usage.get("input_tokens") or 0,
                "output_tokens": usage.get("output_tokens") or 0,
                "cache_read_tokens": usage.get("cache_read_input_tokens") or 0,
                "cache_write_tokens": write_5m,
                "cache_write_1h_tokens": write_1h,
                "reasoning_tokens": 0,
                "requests": 1,
            }
            dollars, known = pricing.cost_usd(root, "anthropic", model, counts)
            counts["cost_usd"] = dollars
            counts["cost_complete"] = known

            add_totals(result["totals"], counts)
            add_totals(result["daily"][local_date(ts)], counts)
            add_totals(result["by_model"][model], counts)
            add_totals(result["by_project"][project], counts)

    logs.prune()

    if latest_quota:
        result["quota"].append(
            {
                "kind": "rejection_event",
                "window": latest_quota.get("rateLimitType"),
                "status": latest_quota.get("status"),
                "resets_at": (parse_ts(latest_quota.get("resetsAt")) or now_utc()).timestamp(),
                "observed_at": iso(latest_quota_ts),
                "used_percent": 100.0 if latest_quota.get("status") == "rejected" else None,
                "note": "Claude Code only records this when a request was actually refused.",
            }
        )

    result["ok"] = True
    result["meta"]["last_activity"] = iso(last_activity) if last_activity else None
    for bucket in ("daily", "by_model", "by_project"):
        result[bucket] = dict(result[bucket])
    return result
