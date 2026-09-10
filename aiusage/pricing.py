"""Token counts -> dollars, with an explicit 'we don't know this model' signal."""
from __future__ import annotations

import json
from pathlib import Path

_TABLE: dict | None = None


def load(root: Path) -> dict:
    global _TABLE
    if _TABLE is None:
        try:
            _TABLE = json.loads((root / "pricing.json").read_text(encoding="utf-8"))
        except Exception:
            _TABLE = {"anthropic": {}, "openai": {}}
    return _TABLE


def rates_for(root: Path, provider: str, model: str) -> dict | None:
    """Longest-prefix match, so 'claude-opus-5[1m]' resolves to the 'claude-opus-5' row."""
    table = load(root).get(provider) or {}
    if not model:
        return None
    normalized = model.strip().lower()
    best_key, best_len = None, -1
    for key in table:
        if normalized.startswith(key) and len(key) > best_len:
            best_key, best_len = key, len(key)
    if best_key is None:
        return None
    rates = table[best_key]
    if not isinstance(rates, dict) or rates.get("input") is None:
        return None
    return rates


def cost_usd(root: Path, provider: str, model: str, counts: dict) -> tuple[float, bool]:
    """Returns (dollars, known). known=False means the model has no price row yet."""
    rates = rates_for(root, provider, model)
    if rates is None:
        return 0.0, False
    million = 1_000_000
    total = (
        counts.get("input_tokens", 0) * (rates.get("input") or 0)
        + counts.get("output_tokens", 0) * (rates.get("output") or 0)
        + counts.get("cache_write_tokens", 0) * (rates.get("cache_write") or 0)
        + counts.get("cache_write_1h_tokens", 0) * (rates.get("input") or 0) * 2
        + counts.get("cache_read_tokens", 0) * (rates.get("cache_read") or 0)
    ) / million
    return total, True
