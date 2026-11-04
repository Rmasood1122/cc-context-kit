#!/usr/bin/env python3
"""measure.py — estimate what your skill listing costs, and track it over time.

    python scripts/measure.py report                 # current config dir
    python scripts/measure.py report --project .     # + this repo's project skills
    python scripts/measure.py snapshot before        # save numbers under a label
    python scripts/measure.py compare before after   # markdown before/after table
    python scripts/measure.py json                   # machine-readable

Config dir follows CLAUDE_CONFIG_DIR (so each profile measures itself).
Numbers are estimates; confirm with /context, /doctor and /skill-doctor.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import kitlib  # noqa: E402


def _snap_path(cfg: Path, label: str) -> Path:
    return kitlib.kit_state_dir(cfg) / f"snapshot-{label}.json"


def cmd_report(args) -> int:
    cfg = Path(args.config).expanduser() if args.config else kitlib.config_dir()
    project = Path(args.project).resolve() if args.project else None
    entries = kitlib.discover(cfg, project)
    s = kitlib.summarize(entries, args.context)
    print(f"config dir : {cfg}")
    if project:
        print(f"project    : {project}")
    print(f"entries    : {s['total_entries']} total | {s['listed']} in model listing | "
          f"{s['manual_only']} manual-only (free) | {s['disabled_plugin_entries']} in disabled plugins")
    flag = "OVER BUDGET" if s["over_budget"] else "ok"
    print(f"est tokens : {kitlib.human(s['est_listing_tokens'])} of ~{kitlib.human(s['listing_budget_tokens'])} "
          f"listing budget ({s['overflow_factor']}x) -> {flag}")
    if s["agents_dir_entries"]:
        print(f"agents dirs: {s['agents_dir_entries']} entries (~{kitlib.human(s['agents_dir_est_tokens'])}) in .agents/skills — "
              "possibly loaded; not counted above")
    if s["over_budget"]:
        print("             when the listing overflows, Claude Code drops/shortens descriptions: "
              "some skills silently stop triggering.")
    print("\ntop sources by estimated tokens:")
    for k, v in s["top_sources"]:
        print(f"  {kitlib.human(v):>6}  {k}")
    if args.verbose:
        print("\nlisted entries (largest first):")
        for e in sorted((e for e in entries if e.in_listing), key=lambda e: -e.est_tokens):
            tag = e.plugin or e.source
            print(f"  {e.est_tokens:>4}  {e.name:<40} {tag}")
    return 0


def cmd_snapshot(args) -> int:
    cfg = Path(args.config).expanduser() if args.config else kitlib.config_dir()
    project = Path(args.project).resolve() if args.project else None
    entries = kitlib.discover(cfg, project)
    s = kitlib.summarize(entries, args.context)
    payload = {
        "label": args.label,
        "taken_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "config_dir": str(cfg),
        "project": str(project) if project else None,
        "summary": s,
        "entries": kitlib.to_jsonable(entries),
        # Fill these in by hand from Claude Code; they are the ground truth.
        "manual": {"/context_total_tokens": None, "/context_skills_tokens": None, "/context_mcp_tokens": None,
                    "/doctor_listing_estimate": None, "/skill-doctor_unused": None},
    }
    p = _snap_path(cfg, args.label)
    p.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(f"saved {p}")
    print(f"listed={s['listed']} est={kitlib.human(s['est_listing_tokens'])} "
          f"budget={kitlib.human(s['listing_budget_tokens'])}")
    print("now run /context, /doctor and /skill-doctor in Claude Code and paste the numbers into the "
          "\"manual\" block of that file.")
    return 0


def cmd_compare(args) -> int:
    cfg = Path(args.config).expanduser() if args.config else kitlib.config_dir()
    a = json.loads(_snap_path(cfg, args.before).read_text(encoding="utf-8"))
    b = json.loads(_snap_path(cfg, args.after).read_text(encoding="utf-8"))
    sa, sb = a["summary"], b["summary"]
    rows = [
        ("entries discovered", sa["total_entries"], sb["total_entries"]),
        ("in model listing", sa["listed"], sb["listed"]),
        ("manual-only (free)", sa["manual_only"], sb["manual_only"]),
        ("est. listing tokens", sa["est_listing_tokens"], sb["est_listing_tokens"]),
        ("overflow factor", sa["overflow_factor"], sb["overflow_factor"]),
    ]
    for key, label in (("/context_total_tokens", "/context total"),
                       ("/context_skills_tokens", "/context skills"),
                       ("/context_mcp_tokens", "/context MCP tools"),
                       ("/doctor_listing_estimate", "/doctor listing"),
                       ("/skill-doctor_unused", "/skill-doctor unused")):
        va, vb = a.get("manual", {}).get(key), b.get("manual", {}).get(key)
        if va is not None or vb is not None:
            rows.append((label, va, vb))
    print(f"| metric | {args.before} | {args.after} | delta |")
    print("|---|---:|---:|---:|")
    for name, va, vb in rows:
        d = ""
        if isinstance(va, (int, float)) and isinstance(vb, (int, float)):
            d = f"{vb - va:+}" if isinstance(va, int) and isinstance(vb, int) else f"{vb - va:+.2f}"
            if va:
                d += f" ({(vb - va) / va * 100:+.0f}%)"
        print(f"| {name} | {va} | {vb} | {d} |")
    removed = {e["name"] for e in a["entries"] if e["enabled"] and not e["manual_only"]} - \
              {e["name"] for e in b["entries"] if e["enabled"] and not e["manual_only"]}
    if removed:
        print(f"\nno longer in listing ({len(removed)}): " + ", ".join(sorted(removed)[:40]) +
              (" ..." if len(removed) > 40 else ""))
    return 0


def cmd_json(args) -> int:
    cfg = Path(args.config).expanduser() if args.config else kitlib.config_dir()
    project = Path(args.project).resolve() if args.project else None
    entries = kitlib.discover(cfg, project)
    print(json.dumps({"summary": kitlib.summarize(entries, args.context), "entries": kitlib.to_jsonable(entries)}, indent=2))
    return 0


def main(argv=None) -> int:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--config", help="config dir (default: $CLAUDE_CONFIG_DIR or ~/.claude)")
    common.add_argument("--project", help="project root to include .claude/ and .agents/ skills from")
    common.add_argument("--context", type=int, default=int(os.environ.get("CC_CONTEXT_WINDOW", "200000")),
                        help="context window used for the 1%% listing budget (default 200000)")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter, parents=[common])
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("report", parents=[common]); r.add_argument("-v", "--verbose", action="store_true"); r.set_defaults(fn=cmd_report)
    s = sub.add_parser("snapshot", parents=[common]); s.add_argument("label"); s.set_defaults(fn=cmd_snapshot)
    c = sub.add_parser("compare", parents=[common]); c.add_argument("before"); c.add_argument("after"); c.set_defaults(fn=cmd_compare)
    j = sub.add_parser("json", parents=[common]); j.set_defaults(fn=cmd_json)
    args = ap.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    raise SystemExit(main())
