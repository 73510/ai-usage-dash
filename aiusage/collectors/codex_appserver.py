"""Live Codex quota, asked directly of `codex app-server` over JSON-RPC.

The rollout logs only carry whatever quota reading the last session happened to see,
so they go stale the moment you stop using Codex. The app-server answers on demand:

    -> {"id":1,"method":"initialize","params":{"clientInfo":{...}}}
    -> {"id":2,"method":"account/rateLimits/read","params":null}
    <- {"id":2,"result":{"rateLimits":{...},"rateLimitsByLimitId":{...},
                         "rateLimitResetCredits":{...},"accountId":"..."}}

`rateLimitsByLimitId` is the useful one -- it splits out per-model limits (each with its
own primary/secondary window) that the flat `rateLimits` block collapses into one.
CODEX_HOME selects which logged-in account answers, so this works per profile.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
from pathlib import Path

from ..util import blank_totals, expand, iso, now_utc
from ..process import cli_command

DEFAULT_CODEX_HOME = "~/.codex"
RPC_TIMEOUT = 60


def find_binary(explicit: str | None = None) -> tuple[Path | None, str | None]:
    """PATH first, then the copy bundled with the VS Code / Cursor ChatGPT extension."""
    if explicit:
        path = expand(explicit)
        if path and path.exists():
            return path, None
        return None, f"codex_bin not found: {explicit}"

    found = shutil.which("codex")
    if found:
        return Path(found), None

    exe = "codex.exe" if sys.platform == "win32" else "codex"
    roots = [Path.home() / ".cursor" / "extensions", Path.home() / ".vscode" / "extensions"]
    candidates: list[Path] = []
    for root in roots:
        if not root.is_dir():
            continue
        for ext_dir in root.glob("openai.chatgpt-*"):
            candidates.extend(ext_dir.glob(f"bin/*/{exe}"))
    if candidates:
        return max(candidates, key=lambda path: _version_key(path)), None
    return None, "codex binary not found (PATH or VS Code/Cursor ChatGPT extension)"


def _version_key(path: Path) -> tuple:
    """Order extension dirs numerically -- '26.5901.x' is newer than '26.721.x',
    which a plain string sort gets backwards."""
    name = path.parents[2].name  # openai.chatgpt-<version>[-<platform>]
    version = name.split("openai.chatgpt-", 1)[-1]
    parts = []
    for chunk in version.split("."):
        digits = "".join(c for c in chunk if c.isdigit())
        parts.append(int(digits) if digits else 0)
    return tuple(parts)


def _rpc(binary: Path, codex_home: Path) -> tuple[dict | None, str | None]:
    env = dict(os.environ)
    env["CODEX_HOME"] = str(codex_home)
    try:
        proc = subprocess.Popen(
            cli_command([str(binary), "app-server"]),
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, encoding="utf-8", env=env, bufsize=1,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0,
        )
    except Exception as exc:
        return None, f"cannot start codex app-server: {type(exc).__name__}: {exc}"

    answer: dict = {}
    done = threading.Event()

    def reader():
        try:
            for line in proc.stdout:
                try:
                    message = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if message.get("id") == 2:
                    answer["message"] = message
                    done.set()
                    return
        except Exception:
            done.set()

    threading.Thread(target=reader, daemon=True).start()

    def send(obj):
        proc.stdin.write(json.dumps(obj) + "\n")
        proc.stdin.flush()

    try:
        send({"jsonrpc": "2.0", "id": 1, "method": "initialize",
              "params": {"clientInfo": {"name": "ai-usage-dashboard", "version": "0.1"}}})
        send({"jsonrpc": "2.0", "method": "initialized", "params": {}})
        send({"jsonrpc": "2.0", "id": 2, "method": "account/rateLimits/read", "params": None})
        ok = done.wait(timeout=RPC_TIMEOUT)
    except Exception as exc:
        proc.kill()
        return None, f"app-server write failed: {type(exc).__name__}: {exc}"
    finally:
        if proc.poll() is None:
            proc.kill()

    if not ok:
        return None, f"codex app-server did not answer within {RPC_TIMEOUT}s"
    message = answer.get("message") or {}
    if "error" in message:
        detail = message["error"]
        return None, f"app-server error: {detail.get('message') or detail}"
    return message.get("result") or {}, None


def _window_label(minutes) -> str:
    if not minutes:
        return "?"
    minutes = int(minutes)
    if minutes % (60 * 24) == 0:
        return f"{minutes // (60 * 24)}d"
    if minutes % 60 == 0:
        return f"{minutes // 60}h"
    return f"{minutes}m"


def _entries(limit_id: str, block: dict, observed: str) -> list[dict]:
    out = []
    name = block.get("limitName")
    for slot in ("primary", "secondary"):
        window = block.get(slot)
        if not isinstance(window, dict) or window.get("usedPercent") is None:
            continue
        label = _window_label(window.get("windowDurationMins"))
        if name:
            label = f"{label} · {name}"
        out.append({
            "kind": "live_window",
            "source": "codex_appserver",
            "window": label,
            "used_percent": float(window["usedPercent"]),
            "resets_at": window.get("resetsAt"),
            "observed_at": observed,
            "status": block.get("rateLimitReachedType") or "ok",
            "is_binding": limit_id == "codex" and slot == "primary",
            "note": None,
        })
    return out


def collect(account: dict, root: Path, since_days: int) -> dict:
    codex_home = expand(account.get("codex_home") or DEFAULT_CODEX_HOME)
    result = {
        "source": "codex_appserver",
        "ok": False,
        "errors": [],
        "totals": blank_totals(),
        "daily": {},
        "by_model": {},
        "by_project": {},
        "quota": [],
        "credits": None,
        "identity": {},
        "meta": {"codex_home": str(codex_home)},
    }

    binary, error = find_binary(account.get("codex_bin"))
    if error:
        result["errors"].append(error)
        return result
    result["meta"]["codex_bin"] = str(binary)

    data, error = _rpc(binary, codex_home)
    if error:
        result["errors"].append(error)
        return result

    observed = iso(now_utc())
    by_id = data.get("rateLimitsByLimitId")
    if isinstance(by_id, dict) and by_id:
        for limit_id, block in by_id.items():
            if isinstance(block, dict):
                result["quota"].extend(_entries(limit_id, block, observed))
    elif isinstance(data.get("rateLimits"), dict):
        result["quota"].extend(_entries("codex", data["rateLimits"], observed))

    flat = data.get("rateLimits") or {}
    if flat.get("planType"):
        result["identity"]["plan_type"] = flat["planType"]
    if data.get("accountId"):
        result["identity"]["account_id"] = data["accountId"]

    credits = flat.get("credits")
    if isinstance(credits, dict):
        result["credits"] = {
            "balance": credits.get("balance"),
            "has_credits": credits.get("hasCredits"),
            "unlimited": credits.get("unlimited"),
            "observed_at": observed,
        }
    resets = data.get("rateLimitResetCredits") or {}
    if resets.get("availableCount") is not None:
        result["identity"]["reset_credits_available"] = resets["availableCount"]

    result["ok"] = True
    result["meta"]["windows"] = len(result["quota"])
    return result
