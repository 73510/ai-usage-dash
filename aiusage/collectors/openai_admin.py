"""OpenAI Admin API: org-wide completions usage and cost.

Needs an Admin API key (sk-admin-...) from platform.openai.com -> Settings ->
Organization -> Admin keys. Like the Anthropic one this reports the API/platform
bill; a ChatGPT Plus/Pro subscription is billed separately and never appears here.
"""
from __future__ import annotations

import datetime as dt
from collections import defaultdict
from pathlib import Path

from ..util import add_totals, blank_totals, http_get_json, now_utc


USAGE_URL = "https://api.openai.com/v1/organization/usage/completions"
COST_URL = "https://api.openai.com/v1/organization/costs"


def _paged(url: str, key: str, params: dict, max_pages: int = 10):
    """Yield each page; yield the error string instead and stop if a request fails."""
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    page = None
    for _ in range(max_pages):
        query = dict(params)
        if page:
            query["page"] = page
        data, error = http_get_json(url, headers, query)
        if error:
            yield error
            return
        yield data
        if not data.get("has_more"):
            return
        page = data.get("next_page")
        if not page:
            return


def _day(epoch) -> str:
    try:
        moment = dt.datetime.fromtimestamp(int(epoch), dt.timezone.utc)
    except (TypeError, ValueError, OSError):
        return "unknown"
    return moment.astimezone().strftime("%Y-%m-%d")


def collect(account: dict, root: Path, since_days: int, api_key: str) -> dict:
    result = {
        "source": "openai_admin",
        "ok": False,
        "errors": [],
        "totals": blank_totals(),
        "daily": defaultdict(blank_totals),
        "by_model": defaultdict(blank_totals),
        "by_project": defaultdict(blank_totals),
        "quota": [],
        "identity": {"auth": "admin_api_key"},
        "meta": {"endpoint": USAGE_URL},
    }
    days = max(1, min(since_days, 31))
    start = int(
        (now_utc() - dt.timedelta(days=days))
        .replace(hour=0, minute=0, second=0, microsecond=0)
        .timestamp()
    )

    usage_params = {
        "start_time": start,
        "bucket_width": "1d",
        "limit": days,
        "group_by[]": ["model"],
    }
    for data in _paged(USAGE_URL, api_key, usage_params):
        if isinstance(data, str):
            result["errors"].append(f"usage: {data}")
            break
        for bucket in data.get("data") or []:
            day = _day(bucket.get("start_time"))
            for item in bucket.get("results") or []:
                cached = item.get("input_cached_tokens") or 0
                counts = {
                    "input_tokens": max((item.get("input_tokens") or 0) - cached, 0),
                    "output_tokens": item.get("output_tokens") or 0,
                    "cache_read_tokens": cached,
                    "cache_write_tokens": 0,
                    "cache_write_1h_tokens": 0,
                    "reasoning_tokens": 0,
                    "requests": item.get("num_model_requests") or 0,
                    "cost_usd": 0.0,
                    "cost_complete": True,
                }
                add_totals(result["totals"], counts)
                add_totals(result["daily"][day], counts)
                add_totals(result["by_model"][item.get("model") or "unknown"], counts)

    cost_params = {"start_time": start, "bucket_width": "1d", "limit": days}
    billed = 0.0
    for data in _paged(COST_URL, api_key, cost_params):
        if isinstance(data, str):
            result["errors"].append(f"costs: {data}")
            break
        for bucket in data.get("data") or []:
            day = _day(bucket.get("start_time"))
            day_cost = 0.0
            for item in bucket.get("results") or []:
                amount = item.get("amount") or {}
                try:
                    day_cost += float(amount.get("value") or 0)
                except (TypeError, ValueError):
                    continue
            billed += day_cost
            result["daily"][day]["cost_usd"] = (
                result["daily"][day].get("cost_usd", 0.0) + day_cost
            )
    result["totals"]["cost_usd"] = billed
    result["meta"]["cost_source"] = "costs endpoint (actually billed)"

    result["ok"] = not result["errors"]
    for bucket in ("daily", "by_model", "by_project"):
        result[bucket] = dict(result[bucket])
    return result
