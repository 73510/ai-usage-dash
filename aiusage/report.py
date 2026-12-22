"""Run every configured collector and fold the results into one dashboard payload."""
from __future__ import annotations

import datetime as dt
import json
import subprocess
from collections import defaultdict
from pathlib import Path

from . import config
from .collectors import (
    anthropic_admin,
    claude_local,
    claude_oauth,
    codex_appserver,
    codex_local,
    openai_admin,
)
from .util import add_totals, blank_totals, iso, now_utc, parse_ts, total_tokens
from . import usage

LOCAL_COLLECTORS = {
    "claude_local": claude_local,
    "claude_oauth": claude_oauth,
    "codex_local": codex_local,
    "codex_appserver": codex_appserver,
}
API_COLLECTORS = {"anthropic_admin": anthropic_admin, "openai_admin": openai_admin}


def _run_probe(source: dict, timeout: int = 120) -> str | None:
    """Optionally poke a CLI so it writes a fresh quota reading before we read the logs.

    Configure per source as {"probe_command": ["codex", "exec", "hi"]}. The CLI's own
    profile env var is injected so the probe hits the account we are measuring.
    """
    command = source.get("probe_command")
    if not command:
        return None
    import os

    env = dict(os.environ)
    if source.get("claude_config_dir"):
        env["CLAUDE_CONFIG_DIR"] = str(Path(source["claude_config_dir"]).expanduser())
    if source.get("codex_home"):
        env["CODEX_HOME"] = str(Path(source["codex_home"]).expanduser())
    try:
        completed = subprocess.run(
            command, capture_output=True, text=True, env=env, timeout=timeout
        )
    except Exception as exc:
        return f"probe failed: {type(exc).__name__}: {exc}"
    if completed.returncode != 0:
        return f"probe exited {completed.returncode}: {(completed.stderr or '')[:200]}"
    return None


def _merge_bucket(target: dict, incoming: dict) -> None:
    for key, counts in incoming.items():
        add_totals(target.setdefault(key, blank_totals()), counts)


# Lower wins. A window asked for on demand beats the same window scraped out of a log,
# and a past rejection is only worth showing when nothing live covers the account.
SOURCE_RANK = {"claude_oauth": 0, "codex_appserver": 0, "codex_local": 1, "claude_local": 1}


def _dedupe_quota(entries: list[dict]) -> list[dict]:
    live = [item for item in entries if item.get("kind") == "live_window"]
    best: dict[str, dict] = {}
    for item in live:
        key = item.get("window") or "?"
        rank = SOURCE_RANK.get(item.get("source"), 5)
        current = best.get(key)
        if current is None:
            best[key] = item
            continue
        current_rank = SOURCE_RANK.get(current.get("source"), 5)
        if rank < current_rank or (
            rank == current_rank
            and (item.get("observed_at") or "") > (current.get("observed_at") or "")
        ):
            best[key] = item

    kept = sorted(best.values(), key=lambda item: (-item["used_percent"], item["window"]))
    if kept:
        # Live numbers make an old rejection record redundant noise.
        return kept
    return entries


def _freshness(quota: dict, stale_after_minutes: int) -> dict:
    observed = parse_ts(quota.get("observed_at"))
    if observed is None:
        quota["age_minutes"] = None
        quota["stale"] = True
        return quota
    age = (now_utc() - observed).total_seconds() / 60
    quota["age_minutes"] = round(age, 1)
    quota["stale"] = age > stale_after_minutes
    return quota


def build(root: Path, since_days: int | None = None, probe: bool = False, manual: bool = False) -> dict:
    conf = config.load(root)
    settings = conf["settings"]
    window = since_days or settings["since_days"]
    stale_after = settings.get("quota_stale_after_minutes", 180)

    payload = {
        "generated_at": iso(now_utc()),
        "window_days": window,
        "timezone": str(dt.datetime.now().astimezone().tzinfo),
        "accounts": [],
        "warnings": [],
    }

    if not conf["accounts"]:
        payload["warnings"].append(
            "No accounts configured. Run `python collect.py --init` to autodetect them."
        )

    for account in conf["accounts"]:
        entry = {
            "id": account.get("id") or "unnamed",
            "label": account.get("label") or account.get("id") or "unnamed",
            "provider": account.get("provider") or "unknown",
            "kind": account.get("kind") or "unknown",
            "budget_usd": account.get("budget_usd"),
            "note": account.get("note"),
            "totals": blank_totals(),
            "daily": {},
            "by_model": {},
            "by_project": {},
            "quota": [],
            "credits": None,
            "identity": {},
            "sources": [],
            "errors": [],
            "last_activity": None,
        }

        for source in account.get("sources") or []:
            kind = source.get("type")
            probe_error = _run_probe(source) if probe and kind not in usage.ONLINE else None
            if probe_error:
                entry["errors"].append(f"{kind}: {probe_error}")

            if kind in LOCAL_COLLECTORS:
                result = usage.collect(root, account, source, lambda: LOCAL_COLLECTORS[kind].collect(source, root, window), manual)
            elif kind in API_COLLECTORS:
                key, key_error = config.resolve_secret(source)
                if key_error:
                    entry["errors"].append(f"{kind}: {key_error}")
                    entry["sources"].append({"type": kind, "ok": False, "meta": {}})
                    continue
                result = usage.collect(root, account, source, lambda: API_COLLECTORS[kind].collect(source, root, window, key), manual)
            else:
                entry["errors"].append(f"unknown source type: {kind}")
                continue

            add_totals(entry["totals"], result["totals"])
            _merge_bucket(entry["daily"], result["daily"])
            _merge_bucket(entry["by_model"], result["by_model"])
            _merge_bucket(entry["by_project"], result.get("by_project") or {})
            entry["quota"].extend(result.get("quota") or [])
            entry["credits"] = result.get("credits") or entry["credits"]
            entry["identity"].update(result.get("identity") or {})
            entry["errors"].extend(result.get("errors") or [])
            entry["sources"].append(
                {"type": kind, "ok": result["ok"], "meta": result.get("meta") or {}}
            )
            last = result.get("meta", {}).get("last_activity")
            if last and (entry["last_activity"] is None or last > entry["last_activity"]):
                entry["last_activity"] = last

        entry["quota"] = [
            _freshness(item, stale_after) for item in _dedupe_quota(entry["quota"])
        ]
        entry["total_tokens"] = total_tokens(entry["totals"])

        # Headroom drives the routing panel: the tightest live window wins.
        live = [
            item
            for item in entry["quota"]
            if item.get("kind") == "live_window" and item.get("used_percent") is not None
        ]
        if live:
            worst = max(live, key=lambda item: item["used_percent"])
            entry["headroom_percent"] = round(100 - worst["used_percent"], 1)
            entry["headroom_basis"] = worst["window"]
            entry["headroom_stale"] = worst.get("stale", False)
        else:
            entry["headroom_percent"] = None
            entry["headroom_basis"] = None
            entry["headroom_stale"] = True

        payload["accounts"].append(entry)

    summarize(payload)
    return payload


def summarize(payload: dict) -> None:
    """Recompute summary figures after collection or a change to the visible accounts."""
    totals = blank_totals()
    daily: dict[str, dict] = {}
    by_model: dict[str, dict] = defaultdict(blank_totals)
    for entry in payload["accounts"]:
        add_totals(totals, entry["totals"])
        _merge_bucket(daily, entry["daily"])
        for model, counts in entry["by_model"].items():
            add_totals(by_model[f"{entry['provider']}/{model}"], counts)
    payload["totals"] = totals
    payload["total_tokens"] = total_tokens(totals)
    payload["daily"] = dict(sorted(daily.items()))
    payload["by_model"] = dict(by_model)


def write(root: Path, payload: dict, keep_history: bool = True) -> Path:
    data_dir = root / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    target = data_dir / "usage.json"
    temporary = target.with_suffix('.tmp')
    temporary.write_text(json.dumps(payload, indent=1, ensure_ascii=False), encoding="utf-8")
    temporary.replace(target)

    if keep_history:
        # Quota readings are the one thing the source logs do not keep a series of,
        # so append every observation -- that is what makes a trend chart possible later.
        history = data_dir / "history"
        history.mkdir(parents=True, exist_ok=True)
        with (history / "quota.jsonl").open("a", encoding="utf-8") as handle:
            for entry in payload["accounts"]:
                for quota in entry["quota"]:
                    handle.write(
                        json.dumps(
                            {
                                "recorded_at": payload["generated_at"],
                                "account": entry["id"],
                                **quota,
                            },
                            ensure_ascii=False,
                        )
                        + "\n"
                    )
    return target
