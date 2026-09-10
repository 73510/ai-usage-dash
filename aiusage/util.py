"""Shared helpers: no third-party dependencies anywhere in this project."""
from __future__ import annotations

import base64
import datetime as dt
import json
import os
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

UTC = dt.timezone.utc


def now_utc() -> dt.datetime:
    return dt.datetime.now(UTC)


def iso(ts: dt.datetime) -> str:
    return ts.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def parse_ts(value) -> dt.datetime | None:
    """Accept ISO-8601 strings (with or without Z) and unix epoch seconds/millis."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        # Codex/Anthropic both hand out epoch seconds; millis show up occasionally.
        seconds = value / 1000 if value > 1e11 else value
        return dt.datetime.fromtimestamp(seconds, UTC)
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        try:
            parsed = dt.datetime.fromisoformat(text)
        except ValueError:
            return None
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)
    return None


def local_date(ts: dt.datetime) -> str:
    """Bucket by the machine's local day -- that is how the user experiences a 'day'."""
    return ts.astimezone().strftime("%Y-%m-%d")


def expand(path: str | None) -> Path | None:
    if not path:
        return None
    return Path(os.path.expandvars(os.path.expanduser(str(path))))


def read_jsonl(path: Path):
    """Yield parsed objects, tolerating the partial last line of a live-written log."""
    try:
        with path.open("r", encoding="utf-8", errors="replace") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    yield json.loads(line)
                except json.JSONDecodeError:
                    continue
    except OSError:
        return


def jwt_claims(token: str) -> dict:
    """Decode a JWT payload without verifying. Used only to label local accounts."""
    try:
        payload = token.split(".")[1]
        payload += "=" * (-len(payload) % 4)
        return json.loads(base64.urlsafe_b64decode(payload))
    except Exception:
        return {}


def http_get_json(url: str, headers: dict, params: dict | None = None, timeout: int = 30):
    """Return (data, error). Never raises -- one dead credential must not kill the run."""
    if params:
        pairs = []
        for key, value in params.items():
            if value is None:
                continue
            if isinstance(value, (list, tuple)):
                pairs.extend((key, str(item)) for item in value)
            else:
                pairs.append((key, str(value)))
        url = f"{url}?{urllib.parse.urlencode(pairs)}"
    request = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8")), None
    except urllib.error.HTTPError as exc:
        try:
            body = exc.read().decode("utf-8")[:400]
        except Exception:
            body = ""
        return None, f"HTTP {exc.code} {exc.reason} {body}".strip()
    except Exception as exc:
        return None, f"{type(exc).__name__}: {exc}"


def blank_totals() -> dict:
    return {
        "input_tokens": 0,
        "output_tokens": 0,
        "cache_read_tokens": 0,
        "cache_write_tokens": 0,
        "cache_write_1h_tokens": 0,
        "reasoning_tokens": 0,
        "requests": 0,
        "cost_usd": 0.0,
        "cost_complete": True,
    }


def add_totals(target: dict, other: dict) -> dict:
    for key, value in other.items():
        if key == "cost_complete":
            target["cost_complete"] = target.get("cost_complete", True) and value
        elif isinstance(value, (int, float)):
            target[key] = target.get(key, 0) + value
    return target


def total_tokens(totals: dict) -> int:
    return (
        totals.get("input_tokens", 0)
        + totals.get("output_tokens", 0)
        + totals.get("cache_read_tokens", 0)
        + totals.get("cache_write_tokens", 0)
        + totals.get("cache_write_1h_tokens", 0)
    )
