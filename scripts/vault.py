#!/usr/bin/env python3
"""vault.py — move stale skills out of the always-loaded listing into a vault
the router can still load on demand, and keep the vault index current.

    python scripts/vault.py usage                  # last-used date per skill (from transcripts)
    python scripts/vault.py plan  --days 14        # what would move, and why
    python scripts/vault.py apply --days 14        # move user skills/commands into the vault
    python scripts/vault.py apply --days 14 --extract-plugins   # also COPY stale plugin skills
    python scripts/vault.py index                  # regenerate <vault>/index.md
    python scripts/vault.py restore NAME           # move a vaulted user skill back

Rules
- User skills (<cfg>/skills/<name>/) and user commands (<cfg>/commands/*.md) are MOVED.
- Plugin skills cannot be moved (Claude Code owns the plugin cache). `plan` lists the
  plugin and tells you to project-scope or disable it; `--extract-plugins` copies the
  skill folder into the vault so the router can load it after you disable the plugin.
- A skill with `disable-model-invocation: true` is already free; it is never vaulted.
- The router skill itself and anything in --keep are never vaulted.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
import time
from pathlib import Path
from typing import Dict, List

sys.path.insert(0, str(Path(__file__).resolve().parent))
import kitlib  # noqa: E402

ALWAYS_KEEP = {"router"}


def _stale(entries: List[kitlib.SkillEntry], usage: Dict[str, float], days: int, keep: set):
    cutoff = time.time() - days * 86400
    out = []
    for e in entries:
        if not e.in_listing or e.name in keep or e.name.split(":")[-1] in keep:
            continue
        last = max(usage.get(e.name, 0.0), usage.get(e.name.split("/")[-1], 0.0))
        used_recently = last >= cutoff
        if used_recently:
            continue
        reason = "never used in transcripts" if last == 0.0 else f"last used {int((time.time() - last) / 86400)}d ago"
        out.append((e, reason))
    return out


def cmd_usage(args) -> int:
    cfg = Path(args.config).expanduser() if args.config else kitlib.config_dir()
    usage = kitlib.skill_usage(cfg, days=args.days)
    if not usage:
        print("no Skill invocations or slash commands found in transcripts under", cfg / "projects")
        return 0
    for name, ts in sorted(usage.items(), key=lambda kv: -kv[1]):
        print(f"{time.strftime('%Y-%m-%d', time.localtime(ts))}  {name}")
    return 0


def cmd_plan(args) -> int:
    cfg = Path(args.config).expanduser() if args.config else kitlib.config_dir()
    project = Path(args.project).resolve() if args.project else None
    entries = kitlib.discover(cfg, project)
    usage = kitlib.skill_usage(cfg, days=max(args.days, 90))
    keep = ALWAYS_KEEP | set(args.keep)
    stale = _stale(entries, usage, args.days, keep)
    movable = [(e, r) for e, r in stale if e.source in ("user-skill", "user-command")]
    plugin_stale = [(e, r) for e, r in stale if e.source.startswith("plugin")]
    other = [(e, r) for e, r in stale if (e, r) not in movable and (e, r) not in plugin_stale]
    saved = sum(e.est_tokens for e, _ in stale)
    print(f"stale after {args.days}d: {len(stale)} entries, ~{kitlib.human(saved)} est tokens/turn\n")
    if movable:
        print("WILL MOVE to vault (user skills/commands):")
        for e, r in movable:
            print(f"  {e.est_tokens:>4}  {e.name:<40} {r}")
    if plugin_stale:
        print("\nPLUGIN entries (cannot move; disable or project-scope the plugin, or --extract-plugins):")
        by_plugin: Dict[str, List] = {}
        for e, r in plugin_stale:
            by_plugin.setdefault(e.plugin, []).append((e, r))
        for plug, items in sorted(by_plugin.items(), key=lambda kv: -sum(e.est_tokens for e, _ in kv[1])):
            tok = sum(e.est_tokens for e, _ in items)
            print(f"  ~{kitlib.human(tok):>5}  {plug}  ({len(items)} stale of this plugin's listed entries)")
            print(f"           claude plugin disable {plug}   # or install it with --scope project where it is used")
    if other:
        print("\nOTHER (agents/ dirs, project skills) — handle by hand:")
        for e, r in other:
            print(f"  {e.est_tokens:>4}  {e.name:<40} {e.source}  {r}")
    print("\nrun `apply` with the same flags to move the user entries.")
    return 0


def cmd_apply(args) -> int:
    cfg = Path(args.config).expanduser() if args.config else kitlib.config_dir()
    project = Path(args.project).resolve() if args.project else None
    vault = kitlib.vault_dir()
    vault.mkdir(parents=True, exist_ok=True)
    (vault / "commands").mkdir(exist_ok=True)
    entries = kitlib.discover(cfg, project)
    usage = kitlib.skill_usage(cfg, days=max(args.days, 90))
    keep = ALWAYS_KEEP | set(args.keep)
    stale = _stale(entries, usage, args.days, keep)
    moved = 0
    for e, _ in stale:
        src = Path(e.path)
        if e.source == "user-skill":
            dst = vault / src.parent.name
            if dst.exists():
                kitlib.eprint(f"skip {e.name}: already in vault"); continue
            shutil.move(str(src.parent), str(dst)); moved += 1
            print(f"moved  {src.parent}  ->  {dst}")
        elif e.source == "user-command":
            dst = vault / "commands" / src.name
            if dst.exists():
                kitlib.eprint(f"skip {e.name}: already in vault"); continue
            shutil.move(str(src), str(dst)); moved += 1
            print(f"moved  {src}  ->  {dst}")
        elif e.source.startswith("plugin") and args.extract_plugins:
            safe = re.sub(r"[^A-Za-z0-9_.-]+", "-", e.plugin.split("@")[0])
            if src.name == "SKILL.md":
                dst = vault / f"{safe}--{src.parent.name}"
                if not dst.exists():
                    shutil.copytree(src.parent, dst); moved += 1
                    print(f"copied {src.parent}  ->  {dst}")
            else:
                dst = vault / "commands" / f"{safe}--{src.name}"
                if not dst.exists():
                    shutil.copy2(src, dst); moved += 1
                    print(f"copied {src}  ->  {dst}")
    print(f"\n{moved} entries vaulted. Regenerating index…")
    return cmd_index(args)


def cmd_restore(args) -> int:
    cfg = Path(args.config).expanduser() if args.config else kitlib.config_dir()
    vault = kitlib.vault_dir()
    name = args.name
    if (vault / name).is_dir():
        dst = cfg / "skills" / name
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(vault / name), str(dst)); print(f"restored {dst}")
    elif (vault / "commands" / f"{name}.md").is_file():
        dst = cfg / "commands" / f"{name}.md"
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(vault / "commands" / f"{name}.md"), str(dst)); print(f"restored {dst}")
    else:
        kitlib.eprint(f"{name} not found in {vault}"); return 1
    return cmd_index(args)


def build_index(vault: Path) -> str:
    rows = []
    for sk in sorted(vault.glob("*/SKILL.md")):
        meta, body = kitlib.parse_frontmatter(sk.read_text(encoding="utf-8", errors="replace"))
        rows.append((meta.get("name") or sk.parent.name, _triggers(meta.get("description") or body), str(sk)))
    for c in sorted((vault / "commands").glob("*.md")) if (vault / "commands").is_dir() else []:
        meta, body = kitlib.parse_frontmatter(c.read_text(encoding="utf-8", errors="replace"))
        rows.append((c.stem, _triggers(meta.get("description") or body), str(c)))
    lines = ["# Skill vault index", "",
             "Generated by vault.py. The `router` skill greps this file, then Reads one matching path.",
             f"Vaulted entries: {len(rows)}", "",
             "| skill | triggers | path |", "|---|---|---|"]
    for name, trig, path in rows:
        lines.append(f"| {name} | {trig} | {path} |")
    return "\n".join(lines) + "\n"


def _triggers(desc: str, limit: int = 160) -> str:
    d = re.sub(r"\s+", " ", desc or "").strip().replace("|", "/")
    return (d[: limit - 1] + "…") if len(d) > limit else d


def cmd_index(args) -> int:
    vault = kitlib.vault_dir()
    vault.mkdir(parents=True, exist_ok=True)
    idx = vault / "index.md"
    idx.write_text(build_index(vault), encoding="utf-8")
    n = sum(1 for _ in vault.glob("*/SKILL.md")) + (sum(1 for _ in (vault / "commands").glob("*.md")) if (vault / "commands").is_dir() else 0)
    print(f"index written: {idx} ({n} entries)")
    return 0


def main(argv=None) -> int:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--config", help="config dir (default: $CLAUDE_CONFIG_DIR or ~/.claude)")
    common.add_argument("--project", help="project root whose .claude/ skills to include")
    common.add_argument("--days", type=int, default=14, help="stale threshold in days (default 14)")
    common.add_argument("--keep", action="append", default=[], help="skill name to never vault (repeatable)")
    common.add_argument("--extract-plugins", action="store_true", help="copy stale plugin skills into the vault")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter, parents=[common])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("usage", parents=[common]).set_defaults(fn=cmd_usage)
    sub.add_parser("plan", parents=[common]).set_defaults(fn=cmd_plan)
    sub.add_parser("apply", parents=[common]).set_defaults(fn=cmd_apply)
    sub.add_parser("index", parents=[common]).set_defaults(fn=cmd_index)
    r = sub.add_parser("restore", parents=[common]); r.add_argument("name"); r.set_defaults(fn=cmd_restore)
    args = ap.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    raise SystemExit(main())
