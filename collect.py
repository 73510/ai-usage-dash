#!/usr/bin/env python3
"""AI account usage collector.

  python collect.py --init     write accounts.json from what is on this machine
  python collect.py            refresh data/usage.json
  python collect.py --print    refresh and print a terminal summary
  python collect.py --probe    run each source's probe_command first, then refresh
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from aiusage import config, report  # noqa: E402
from aiusage.util import now_utc, parse_ts, total_tokens  # noqa: E402


def human(number: float) -> str:
    for unit, size in (("B", 1e9), ("M", 1e6), ("K", 1e3)):
        if abs(number) >= size:
            return f"{number / size:.2f}{unit}"
    return f"{number:.0f}"


def do_which_codex() -> int:
    """Print the codex binary path so shell helpers don't have to hunt for it."""
    from aiusage.collectors.codex_appserver import find_binary

    binary, error = find_binary(None)
    if error:
        print(error, file=sys.stderr)
        return 1
    print(binary)
    return 0


def _claude_status(config_dir: Path) -> dict:
    """Ask the CLI who is logged into a profile. Slow-ish, so listing-only.

    The default profile must run with CLAUDE_CONFIG_DIR unset: setting it to ~/.claude
    makes Claude Code look for its state at ~/.claude/.claude.json instead of the real
    ~/.claude.json and start fresh.
    """
    import subprocess

    env = dict(os.environ)
    default_dir = (Path.home() / ".claude").absolute()
    if config_dir.expanduser().absolute() != default_dir:
        env["CLAUDE_CONFIG_DIR"] = str(config_dir)
    else:
        env.pop("CLAUDE_CONFIG_DIR", None)
    try:
        done = subprocess.run(
            ["claude", "auth", "status"],
            capture_output=True, text=True, env=env, timeout=30,
        )
        start = done.stdout.find("{")
        if start < 0:
            return {}
        status = json.loads(done.stdout[start:]) or {}
        return status if isinstance(status, dict) else {}
    except Exception:
        return {}


def do_whoami(directory: str) -> int:
    """Print the account logged into one profile directory, or nothing if empty.

    Used by account.ps1 to say who is already in a profile before overwriting it,
    and to confirm who actually landed there after a login.
    """
    from aiusage.collectors.claude_local import _identity as claude_identity
    from aiusage.collectors.codex_local import _identity as codex_identity

    path = Path(os.path.expandvars(os.path.expanduser(directory)))
    if not path.is_dir():
        return 1

    if (path / "auth.json").is_file() or path.name.startswith(".codex"):
        info = codex_identity(path)
        who = info.get("email")
        plan = info.get("chatgpt_plan_type") or info.get("plan_type") or ""
    elif (
        (path / ".credentials.json").is_file()
        or (path / "projects").is_dir()
        or path.name.startswith(".claude")
    ):
        info = claude_identity(path)
        status = _claude_status(path)
        if not status.get("loggedIn") and not info:
            return 1
        who = status.get("email") or "(이메일 확인 불가)"
        plan = status.get("subscriptionType") or info.get("subscription_type") or ""
    else:
        return 1

    if not who:
        return 1
    print(f"{who}|{plan}")
    return 0


def do_list_profiles() -> int:
    """Show every CLI profile directory on this machine and who is logged into it."""
    from aiusage.collectors.claude_local import _identity as claude_identity
    from aiusage.collectors.codex_local import _identity as codex_identity

    home = Path.home()
    configured = set()
    for account in config.load(ROOT)["accounts"]:
        for source in account.get("sources") or []:
            for field in ("claude_config_dir", "codex_home"):
                if source.get(field):
                    configured.add(str(Path(source[field]).resolve()).lower())

    rows = []
    for pattern, tool, marker, identify in (
        (".claude", "claude", "projects", claude_identity),
        (".claude-*", "claude", "projects", claude_identity),
        (".codex", "codex", "sessions", codex_identity),
        (".codex-*", "codex", "sessions", codex_identity),
    ):
        for directory in sorted(home.glob(pattern)):
            if not directory.is_dir():
                continue
            info = identify(directory)
            status = _claude_status(directory) if tool == "claude" else {}
            logged_in = bool(info) or bool(status.get("loggedIn"))
            # Claude's credentials file carries no email, but `claude auth status` does,
            # and knowing which login is which is the whole point of this listing.
            who = (
                info.get("email")
                or status.get("email")
                or ("(로그인됨)" if logged_in else "")
            )
            plan = (
                info.get("plan_type")
                or info.get("chatgpt_plan_type")
                or info.get("subscription_type")
                or status.get("subscriptionType")
                or ""
            )
            rows.append({
                "tool": tool,
                "name": directory.name,
                "path": directory,
                "who": who or ("(로그인 안 됨)" if not logged_in else "?"),
                "plan": plan,
                "tracked": str(directory.resolve()).lower() in configured,
                "used": (directory / marker).is_dir(),
            })

    seen = set()
    unique = []
    for row in rows:
        key = str(row["path"]).lower()
        if key not in seen:
            seen.add(key)
            unique.append(row)

    if not unique:
        print("프로필 디렉터리를 찾지 못했습니다.")
        return 0

    print(f"{'TOOL':<7} {'PROFILE':<20} {'ACCOUNT':<34} {'PLAN':<8} 대시보드")
    print("-" * 84)
    for row in unique:
        mark = "예" if row["tracked"] else "아니오 (--init 필요)"
        print(f"{row['tool']:<7} {row['name']:<20} {str(row['who'])[:33]:<34} {row['plan']:<8} {mark}")
    print()
    helper = ".\\account.ps1" if os.name == "nt" else "./account.sh"
    print(f"계정 추가:  {helper} add claude <이름>   /   {helper} add codex <이름>")
    return 0


def do_init(force: bool) -> int:
    path = config.config_path(ROOT)
    if path.exists() and not force:
        print(f"{path} already exists. Use --force to overwrite.")
        return 1
    detected = config.autodetect(ROOT)
    path.write_text(json.dumps(detected, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Wrote {path} with {len(detected['accounts'])} account(s):")
    for account in detected["accounts"]:
        kinds = ", ".join(source["type"] for source in account["sources"])
        print(f"  - {account['id']:<24} {account['label']}  [{kinds}]")
    if not detected["accounts"]:
        print("  (nothing detected -- see README for adding accounts by hand)")
    return 0


def until(resets_at) -> str | None:
    """Codex reports epoch seconds, Claude an ISO string -- accept either."""
    moment = parse_ts(resets_at)
    if moment is None:
        return None
    minutes = (moment - now_utc()).total_seconds() / 60
    if minutes <= 0:
        return "now"
    if minutes < 60:
        return f"{minutes:.0f}m"
    if minutes < 1440:
        return f"{minutes / 60:.0f}h"
    return f"{minutes / 1440:.0f}d"


def print_summary(payload: dict) -> None:
    print(f"\ngenerated {payload['generated_at']}  |  window {payload['window_days']}d\n")
    for entry in payload["accounts"]:
        head = f"{entry['label']}  ({entry['provider']}/{entry['kind']})"
        print(head)
        print("-" * len(head))
        identity = entry["identity"]
        bits = [
            f"{key}={value}"
            for key, value in identity.items()
            if key in ("email", "plan_type", "subscription_type", "rate_limit_tier", "auth_mode")
        ]
        if bits:
            print("  " + "  ".join(bits))
        windows = [
            quota
            for quota in entry["quota"]
            if quota.get("kind") == "live_window" and quota.get("used_percent") is not None
        ]
        width = max((len(quota["window"]) for quota in windows), default=4)
        for quota in sorted(windows, key=lambda q: -q["used_percent"]):
            used = quota["used_percent"]
            bar_len = 24
            filled = int(round(used / 100 * bar_len))
            bar = "#" * filled + "." * (bar_len - filled)
            reset = until(quota.get("resets_at"))
            marks = []
            if reset:
                marks.append(f"resets in {reset}")
            if quota.get("stale"):
                marks.append("STALE")
            suffix = f"   ({', '.join(marks)})" if marks else ""
            print(
                f"  {quota['window']:<{width}}  [{bar}] {used:5.1f}% used"
                f"  {100 - used:5.1f}% left{suffix}"
            )
        for quota in entry["quota"]:
            if quota.get("kind") == "rejection_event":
                print(f"  (past limit hit on {quota.get('window')} at {quota.get('observed_at')})")
        if entry["credits"] and entry["credits"].get("balance") not in (None, "0"):
            print(f"  credits: {entry['credits'].get('balance')}")

        totals = entry["totals"]
        print(f"  tokens (last {payload['window_days']}d, this machine): {human(total_tokens(totals))}")
        for model, counts in sorted(
            entry["by_model"].items(), key=lambda kv: -total_tokens(kv[1])
        ):
            print(f"    {model:<28} {human(total_tokens(counts)):>9}")
        for error in entry["errors"]:
            print(f"  ! {error}")
        print()

    ranked = [
        entry for entry in payload["accounts"] if entry.get("headroom_percent") is not None
    ]
    if ranked:
        ranked.sort(key=lambda entry: -entry["headroom_percent"])
        print("headroom (most free first) -- where to send the next command:")
        for entry in ranked:
            flag = " (stale reading)" if entry.get("headroom_stale") else ""
            print(
                f"  {entry['headroom_percent']:5.1f}% free   {entry['label']}"
                f"   (tightest: {entry['headroom_basis']}){flag}"
            )
        print()
    for warning in payload["warnings"]:
        print(f"! {warning}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--init", action="store_true", help="autodetect accounts.json")
    parser.add_argument("--force", action="store_true", help="overwrite on --init")
    parser.add_argument("--days", type=int, default=None, help="lookback window")
    parser.add_argument("--probe", action="store_true", help="run probe_command first")
    parser.add_argument("--print", dest="show", action="store_true", help="terminal summary")
    parser.add_argument("--no-history", action="store_true", help="skip history append")
    parser.add_argument("--which-codex", action="store_true", help="print the codex binary path")
    parser.add_argument(
        "--list-profiles", action="store_true", help="list CLI profiles and their logins"
    )
    parser.add_argument("--whoami", metavar="DIR", help="print the account in one profile dir")
    args = parser.parse_args()

    if args.which_codex:
        return do_which_codex()
    if args.whoami:
        return do_whoami(args.whoami)
    if args.list_profiles:
        return do_list_profiles()
    if args.init:
        return do_init(args.force)

    payload = report.build(ROOT, since_days=args.days, probe=args.probe)
    settings = config.load(ROOT)["settings"]
    target = report.write(
        ROOT, payload, keep_history=settings.get("keep_history", True) and not args.no_history
    )
    if args.show:
        print_summary(payload)
    accounts = len(payload["accounts"])
    print(f"wrote {target}  ({accounts} account(s), {human(payload['total_tokens'])} tokens)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
