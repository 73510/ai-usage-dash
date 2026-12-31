"""Read Codex's rollout logs. Works offline, needs no credentials.

Codex writes one JSONL rollout per thread under <codex_home>/sessions/YYYY/MM/DD/.
Two record types matter:
  * token_usage_record -- exact per-response token counts (`usage`), keyed by response_id.
  * event_msg/token_count -- carries the server's `rate_limits` block, which is the
    real quota picture: used_percent, window_minutes, resets_at, plan_type, credits.
The cumulative fields (thread_token_usage, total_token_usage) are deliberately ignored;
summing those would multiply every turn by the number of turns before it.
"""
from __future__ import annotations

import datetime as dt
import json
from collections import defaultdict
from pathlib import Path

from .. import pricing
from ..log_cache import LogCache
from ..util import (
    add_totals,
    blank_totals,
    expand,
    iso,
    jwt_claims,
    local_date,
    now_utc,
    parse_ts,
)

DEFAULT_CODEX_HOME = "~/.codex"


NEEDLES = (b"session_meta", b"turn_context", b"token_count", b"token_usage_record")
PAYLOAD_FIELDS = {"session_meta": ("cwd",), "turn_context": ("model",),
                  "event_msg": ("type", "rate_limits"), "token_usage_record": ("usage", "response_id")}


def _slim(record: dict) -> dict | None:
    """Keep only what `collect` reads; prompts and replies never reach the cache."""
    kind, payload = record.get("type"), record.get("payload")
    if not isinstance(kind, str) or kind not in PAYLOAD_FIELDS or not isinstance(payload, dict):
        return None
    if kind == "event_msg" and payload.get("type") != "token_count":
        return None
    return {"timestamp": record.get("timestamp"), "type": kind,
            "payload": {key: payload[key] for key in PAYLOAD_FIELDS[kind] if key in payload}}


def _identity(codex_home: Path) -> dict:
    """Label the account from the id_token's public claims. Tokens themselves stay put."""
    info = {}
    try:
        raw = json.loads((codex_home / "auth.json").read_text(encoding="utf-8"))
    except Exception:
        return info
    info["auth_mode"] = raw.get("auth_mode")
    if raw.get("OPENAI_API_KEY"):
        info["has_api_key"] = True
    tokens = raw.get("tokens") or {}
    info["account_id"] = tokens.get("account_id")
    claims = jwt_claims(tokens.get("id_token") or "")
    if claims.get("email"):
        info["email"] = claims["email"]
    auth = claims.get("https://api.openai.com/auth") or {}
    for key in ("chatgpt_plan_type", "chatgpt_account_id", "organization_id"):
        if auth.get(key):
            info[key] = auth[key]
    refreshed = parse_ts(raw.get("last_refresh"))
    if refreshed:
        info["last_refresh"] = iso(refreshed)
    return info


def _window_label(minutes) -> str:
    if not minutes:
        return "unknown"
    minutes = int(minutes)
    if minutes % (60 * 24) == 0:
        days = minutes // (60 * 24)
        return f"{days}d"
    if minutes % 60 == 0:
        return f"{minutes // 60}h"
    return f"{minutes}m"


def _quota_entries(rate_limits: dict, observed_at: dt.datetime) -> list[dict]:
    entries = []
    for slot in ("primary", "secondary"):
        window = rate_limits.get(slot)
        if not isinstance(window, dict):
            continue
        entries.append(
            {
                "kind": "live_window",
                "slot": slot,
                "window": _window_label(window.get("window_minutes")),
                "window_minutes": window.get("window_minutes"),
                "used_percent": window.get("used_percent"),
                "resets_at": window.get("resets_at"),
                "observed_at": iso(observed_at),
                "status": rate_limits.get("rate_limit_reached_type") or "ok",
            }
        )
    return entries


def collect(account: dict, root: Path, since_days: int) -> dict:
    codex_home = expand(account.get("codex_home") or DEFAULT_CODEX_HOME)
    result = {
        "source": "codex_local",
        "ok": False,
        "errors": [],
        "totals": blank_totals(),
        "daily": defaultdict(blank_totals),
        "by_model": defaultdict(blank_totals),
        "by_project": defaultdict(blank_totals),
        "quota": [],
        "credits": None,
        "identity": {},
        "meta": {"codex_home": str(codex_home), "files": 0, "records": 0},
    }

    if not codex_home.is_dir():
        result["errors"].append(f"profile directory not found: {codex_home}")
        return result

    result["identity"] = _identity(codex_home)

    sessions = codex_home / "sessions"
    if not sessions.is_dir():
        # A logged-in profile that has not been used yet. Zero usage, not a failure.
        result["ok"] = True
        result["meta"]["last_activity"] = None
        result["meta"]["note"] = "no rollouts yet"
        for bucket in ("daily", "by_model", "by_project"):
            result[bucket] = {}
        return result
    cutoff = now_utc() - dt.timedelta(days=since_days)

    seen: set[str] = set()
    newest_limits = None
    newest_limits_ts = None
    last_activity = None

    logs = LogCache(root, sessions, NEEDLES, _slim)
    for path in sorted(sessions.rglob("*.jsonl")):
        result["meta"]["files"] += 1
        model = account.get("default_model") or "unknown"
        project = "unknown"
        for record in logs.records(path):
            ts = parse_ts(record.get("timestamp"))
            kind = record.get("type")
            payload = record.get("payload") if isinstance(record.get("payload"), dict) else {}

            if kind == "session_meta":
                cwd = payload.get("cwd")
                if cwd:
                    project = Path(cwd).name
                continue

            if kind == "turn_context":
                # Model can change mid-rollout; later usage records inherit the latest one.
                if payload.get("model"):
                    model = payload["model"]
                continue

            if kind == "event_msg" and payload.get("type") == "token_count":
                limits = payload.get("rate_limits")
                if isinstance(limits, dict) and ts and (
                    newest_limits_ts is None or ts > newest_limits_ts
                ):
                    newest_limits, newest_limits_ts = limits, ts
                continue

            if kind != "token_usage_record":
                continue

            usage = payload.get("usage")
            if not isinstance(usage, dict):
                continue
            if ts is None or ts < cutoff:
                continue

            key = payload.get("response_id") or f"{path.name}:{result['meta']['records']}"
            if key in seen:
                continue
            seen.add(key)
            result["meta"]["records"] += 1
            if last_activity is None or ts > last_activity:
                last_activity = ts

            cached = usage.get("cached_input_tokens") or 0
            counts = {
                # `input_tokens` from Codex is the full input including the cached part.
                "input_tokens": max((usage.get("input_tokens") or 0) - cached, 0),
                "output_tokens": usage.get("output_tokens") or 0,
                "cache_read_tokens": cached,
                "cache_write_tokens": usage.get("cache_write_input_tokens") or 0,
                "cache_write_1h_tokens": 0,
                "reasoning_tokens": usage.get("reasoning_output_tokens") or 0,
                "requests": 1,
            }
            dollars, known = pricing.cost_usd(root, "openai", model, counts)
            counts["cost_usd"] = dollars
            counts["cost_complete"] = known

            add_totals(result["totals"], counts)
            add_totals(result["daily"][local_date(ts)], counts)
            add_totals(result["by_model"][model], counts)
            add_totals(result["by_project"][project], counts)

    logs.prune()

    if newest_limits:
        result["quota"] = _quota_entries(newest_limits, newest_limits_ts)
        credits = newest_limits.get("credits")
        if isinstance(credits, dict):
            result["credits"] = {
                "balance": credits.get("balance"),
                "has_credits": credits.get("has_credits"),
                "unlimited": credits.get("unlimited"),
                "observed_at": iso(newest_limits_ts),
            }
        if newest_limits.get("plan_type"):
            result["identity"].setdefault("plan_type", newest_limits["plan_type"])

    result["ok"] = True
    result["meta"]["last_activity"] = iso(last_activity) if last_activity else None
    for bucket in ("daily", "by_model", "by_project"):
        result[bucket] = dict(result[bucket])
    return result
