#!/usr/bin/env python3
"""SessionStart hook: print ONE line so Claude (and you) know the profile and budget.

SessionStart stdout is injected into Claude's context, so this prints a single
short line and nothing else. Warnings go to stderr (visible in /hooks output,
not to the model). It never blocks a session (always exit 0).

Env knobs: CC_CONTEXT_WINDOW (default 200000), CC_MAX_LISTED (default 12).
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

try:
    import kitlib  # noqa: E402

    cfg = kitlib.config_dir()
    project = Path(os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd())
    entries = kitlib.discover(cfg, project if (project / ".claude").exists() else None)
    s = kitlib.summarize(entries, int(os.environ.get("CC_CONTEXT_WINDOW", "200000")))
    profile = cfg.name if cfg.name != ".claude" else "default"
    print(f"[context-kit] profile={profile} listed_skills={s['listed']} "
          f"est={kitlib.human(s['est_listing_tokens'])}/{kitlib.human(s['listing_budget_tokens'])} "
          f"{'OVER' if s['over_budget'] else 'ok'}. Vaulted skills load via the `router` skill.")
    max_listed = int(os.environ.get("CC_MAX_LISTED", "12"))
    if s["listed"] > max_listed:
        print(f"[context-kit] {s['listed']} listed skills > {max_listed}: run `python scripts/vault.py plan`",
              file=sys.stderr)
except Exception as exc:  # hooks must never break a session
    print(f"[context-kit] start hook error: {exc}", file=sys.stderr)
sys.exit(0)
