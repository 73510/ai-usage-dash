"""Anthropic Admin API: org-wide message usage and cost.

Needs an Admin API key (sk-ant-admin...) from Console -> Settings -> Admin keys.
This covers API/Console spend for an organization. It does NOT report Claude Pro/Max
subscription quota -- that is a different product with no public reporting endpoint.
"""
from __future__ import annotations

import datetime as dt
from collections import defaultdict
from pathlib import Path

from ..util import add_totals, blank_totals, http_get_json, iso, now_utc, parse_ts

BASE = "https://api.anthropic.com/v1/organizations"
VERSION = "2023-06-01"
MAX_BUCKETS = 31


def _headers(key: str) -> dict:
    header = {"anthropic-version": VERSION, "content-type": "application/json"}
    # Admin keys authenticate with x-api-key; org-scoped OAuth tokens use Bearer.
    if key.startswith("sk-ant-"):
        header["x-api-key"] = key
    else:
        header["Authorization"] = f"Bearer {key}"
    return header


def _paged(url: str, key: str, params: dict, max_pages: int = 10):
    """Yield each page; yield the error string instead and stop if a request fails."""
    page = None
    for _ in range(max_pages):
        query = dict(params)
        if page:
            query["page"] = page
        data, error = http_get_json(url, _headers(key), query)
        if error:
            yield error
            return
        yield data
        if not data.get("has_more"):
            return
        page = data.get("next_page")
        if not page:
            return


def collect(account: dict, root: Path, since_days: int, api_key: str) -> dict:
    result = {
        "source": "anthropic_admin",
        "ok": False,
        "errors": [],
        "totals": blank_totals(),
        "daily": defaultdict(blank_totals),
        "by_model": defaultdict(blank_totals),
        "by_project": defaultdict(blank_totals),
        "quota": [],
        "identity": {"auth": "admin_api_key"},
        "meta": {"endpoint": BASE},
    }
    days = max(1, min(since_days, MAX_BUCKETS))
    start = (now_utc() - dt.timedelta(days=days)).replace(
        hour=0, minute=0, second=0, microsecond=0
    )

    usage_params = {
        "starting_at": iso(start),
        "bucket_width": "1d",
        "limit": days,
        "group_by[]": ["model"],
    }
    for data in _paged(f"{BASE}/usage_report/messages", api_key, usage_params):
        if isinstance(data, str):
            result["errors"].append(f"usage_report: {data}")
            break
        for bucket in data.get("data") or []:
            ts = parse_ts(bucket.get("starting_at"))
            day = ts.astimezone().strftime("%Y-%m-%d") if ts else "unknown"
            for item in bucket.get("results") or []:
                creation = item.get("cache_creation") or {}
                counts = {
                    "input_tokens": item.get("uncached_input_tokens") or 0,
                    "output_tokens": item.get("output_tokens") or 0,
                    "cache_read_tokens": item.get("cache_read_input_tokens") or 0,
                    "cache_write_tokens": creation.get("ephemeral_5m_input_tokens") or 0,
                    "cache_write_1h_tokens": creation.get("ephemeral_1h_input_tokens") or 0,
                    "reasoning_tokens": 0,
                    "requests": 0,
                    # Dollars come from the cost report below, not a local price table.
                    "cost_usd": 0.0,
                    "cost_complete": True,
                }
                add_totals(result["totals"], counts)
                add_totals(result["daily"][day], counts)
                add_totals(result["by_model"][item.get("model") or "unknown"], counts)

    cost_params = {"starting_at": iso(start), "bucket_width": "1d", "limit": days}
    billed = 0.0
    for data in _paged(f"{BASE}/cost_report", api_key, cost_params):
        if isinstance(data, str):
            result["errors"].append(f"cost_report: {data}")
            break
        for bucket in data.get("data") or []:
            ts = parse_ts(bucket.get("starting_at"))
            day = ts.astimezone().strftime("%Y-%m-%d") if ts else "unknown"
            day_cost = 0.0
            for item in bucket.get("results") or []:
                try:
                    day_cost += float(item.get("amount") or 0)
                except (TypeError, ValueError):
                    continue
            billed += day_cost
            result["daily"][day]["cost_usd"] = (
                result["daily"][day].get("cost_usd", 0.0) + day_cost
            )
    result["totals"]["cost_usd"] = billed
    result["meta"]["cost_source"] = "cost_report (actually billed)"

    result["ok"] = not result["errors"]
    for bucket in ("daily", "by_model", "by_project"):
        result[bucket] = dict(result[bucket])
    return result
