#!/usr/bin/env python3
"""prune.py — turn every plugin off except the ones you name, reversibly.

    python scripts/prune.py plan  --keep hubspot-sales,proof-gate,security-guidance
    python scripts/prune.py apply --keep hubspot-sales,proof-gate,security-guidance
    python scripts/prune.py rollback                 # re-enable what the last apply disabled
    python scripts/prune.py rollback <prune-file>    # ... or a specific one

Why a script and not 35 clicks: `claude plugin list --json` is the source of truth for what is
loaded (installed at any scope, plus plugins synced from claude.ai, which carry the id
`<name>@synced`). `apply` runs `claude plugin disable <id>` for every enabled plugin not on the
keep list, records the exact ids in ~/.claude/context-kit/prune-<timestamp>.json, and re-lists
to verify. `rollback` runs `claude plugin enable` on that list. Nothing is uninstalled.

Keep list entries match a bare name (`proof-gate`, any marketplace) or a full id
(`eval-conductor@eval-conductor-marketplace`). Stdlib only; `claude` must be on PATH
(or pass --claude <path>).
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
import kitlib  # noqa: E402

_SYNCED_RE = re.compile(r"([A-Za-z0-9][\w.-]*@synced)")


def _run(claude: str, *args: str) -> Tuple[int, str, str]:
    try:
        r = subprocess.run([claude, "plugin", *args], capture_output=True, text=True, encoding="utf-8", errors="replace")
    except OSError as e:
        return 127, "", str(e)
    return r.returncode, r.stdout, r.stderr


def plugin_list(claude: str) -> List[Dict[str, object]]:
    """Enabled/disabled plugins as [{id, scope, enabled}], from `claude plugin list --json`.

    Falls back to scraping the text listing for `name@synced` ids (treated as enabled) when the
    JSON form is unavailable, so an older CLI still gets the synced plugins pruned.
    """
    code, out, err = _run(claude, "list", "--json")
    if code == 0:
        start = out.find("[")
        if start >= 0:
            try:
                data = json.loads(out[start:])
                rows = []
                for d in data:
                    if not isinstance(d, dict) or "id" not in d:
                        continue
                    rows.append({"id": str(d["id"]), "scope": str(d.get("scope", "")), "enabled": bool(d.get("enabled", True))})
                if rows:
                    return rows
            except ValueError:
                pass
    code, out, err = _run(claude, "list")
    if code != 0 and not out:
        raise SystemExit(f"`{claude} plugin list` failed: {err.strip() or code}")
    ids = sorted(set(_SYNCED_RE.findall(out)))
    return [{"id": i, "scope": "synced", "enabled": True} for i in ids]


def _base(pid: str) -> str:
    return pid.split("@", 1)[0]


def _kept(pid: str, keep: List[str]) -> bool:
    return pid in keep or _base(pid) in keep


def candidates(rows: List[Dict[str, object]], keep: List[str]) -> List[str]:
    seen, out = set(), []
    for r in rows:
        pid = str(r["id"])
        if not r.get("enabled", True) or _kept(pid, keep) or pid in seen:
            continue
        seen.add(pid)
        out.append(pid)
    return out


def est_by_plugin(cfg: Path) -> Dict[str, int]:
    """Listing tokens per plugin key, from the kit's own discovery (0 when unknown)."""
    by: Dict[str, int] = {}
    try:
        for e in kitlib.discover(cfg, include_agents_dir=False):
            if e.plugin and e.in_listing:
                by[e.plugin] = by.get(e.plugin, 0) + e.est_tokens
    except Exception:  # discovery is advisory here; never block the prune on it
        pass
    return by


def _est_for(pid: str, by: Dict[str, int]) -> int:
    if pid in by:
        return by[pid]
    base = _base(pid)
    return sum(v for k, v in by.items() if _base(k) == base)


def cmd_plan(args: argparse.Namespace) -> int:
    rows = plugin_list(args.claude)
    cand = candidates(rows, args.keep)
    by = est_by_plugin(kitlib.config_dir())
    kept = [str(r["id"]) for r in rows if r.get("enabled", True) and _kept(str(r["id"]), args.keep)]
    print(f"enabled plugins: {sum(1 for r in rows if r.get('enabled', True))}   keep: {len(kept)}   would disable: {len(cand)}")
    total = 0
    for pid in cand:
        t = _est_for(pid, by)
        total += t
        print(f"  disable  {pid:<55} ~{kitlib.human(t):>6} listing tokens")
    print(f"  est. listing tokens freed: ~{kitlib.human(total)}  (plus the plugins' hooks, agents and MCP servers, not estimated)")
    for pid in kept:
        print(f"  keep     {pid}")
    if not cand:
        print("nothing to do")
    else:
        print("\nrun `apply` with the same --keep to do it; `rollback` undoes it.")
    return 0


def cmd_apply(args: argparse.Namespace) -> int:
    rows = plugin_list(args.claude)
    cand = candidates(rows, args.keep)
    if not cand:
        print("nothing to disable")
        return 0
    state = kitlib.kit_state_dir(kitlib.config_dir())
    state.mkdir(parents=True, exist_ok=True)
    rec: Dict[str, object] = {"ts": time.time(), "keep": args.keep, "disabled": [], "failed": {}}
    for pid in cand:
        code, out, err = _run(args.claude, "disable", pid)
        msg = (out + err).strip().splitlines()[-1] if (out + err).strip() else ""
        if code == 0 or "already disabled" in msg.lower():
            rec["disabled"].append(pid)  # type: ignore[union-attr]
            print(f"  off  {pid}")
        else:
            rec["failed"][pid] = msg  # type: ignore[index]
            print(f"  FAIL {pid}: {msg}")
    out_file = state / f"prune-{time.strftime('%Y%m%d-%H%M%S')}.json"
    out_file.write_text(json.dumps(rec, indent=2), encoding="utf-8")
    # verify against a fresh listing
    still = candidates(plugin_list(args.claude), args.keep)
    print(f"\ndisabled {len(rec['disabled'])}, failed {len(rec['failed'])}; still enabled and not kept: {len(still)}")  # type: ignore[arg-type]
    for pid in still:
        print(f"  still on: {pid}   (enabled at more than one scope? run apply again, or `claude plugin disable {pid} --scope user`)")
    print(f"recorded {out_file}  ->  python scripts/prune.py rollback")
    return 1 if rec["failed"] else 0


def _latest_prune_file(state: Path) -> Optional[Path]:
    files = sorted(state.glob("prune-*.json"))
    return files[-1] if files else None


def cmd_rollback(args: argparse.Namespace) -> int:
    state = kitlib.kit_state_dir(kitlib.config_dir())
    f = Path(args.file) if args.file else _latest_prune_file(state)
    if not f or not f.exists():
        print("no prune record found", file=sys.stderr)
        return 1
    rec = json.loads(f.read_text(encoding="utf-8"))
    bad = 0
    for pid in rec.get("disabled", []):
        code, out, err = _run(args.claude, "enable", pid)
        msg = (out + err).strip().splitlines()[-1] if (out + err).strip() else ""
        ok = code == 0 or "already enabled" in msg.lower()
        bad += 0 if ok else 1
        print(f"  {'on  ' if ok else 'FAIL'} {pid}{'' if ok else ': ' + msg}")
    print(f"re-enabled from {f.name}; failures: {bad}")
    return 1 if bad else 0


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--claude", default="claude", help="claude CLI to call (default: claude on PATH)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("plan", "apply"):
        p = sub.add_parser(name)
        p.add_argument("--keep", default="", help="comma-separated names or ids to leave enabled")
    r = sub.add_parser("rollback")
    r.add_argument("file", nargs="?", help="prune-<ts>.json to undo (default: most recent)")
    args = ap.parse_args(argv)
    if hasattr(args, "keep"):
        args.keep = [k.strip() for k in args.keep.split(",") if k.strip()]
        if args.cmd == "apply" and not args.keep:
            ap.error("apply requires --keep (name everything that stays on; empty would disable every plugin)")
    return {"plan": cmd_plan, "apply": cmd_apply, "rollback": cmd_rollback}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
