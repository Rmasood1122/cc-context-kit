#!/usr/bin/env python3
"""SessionEnd hook: append one JSON line per session to <cfg>/context-kit/usage.jsonl.

Silent (prints nothing to stdout), never fails the session. The log feeds
`measure.py compare`-style trend lines and gives vault.py a second usage signal
that survives transcript cleanup.
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

try:
    import kitlib  # noqa: E402

    cfg = kitlib.config_dir()
    project = Path(os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd())
    entries = kitlib.discover(cfg, project if (project / ".claude").exists() else None)
    s = kitlib.summarize(entries, int(os.environ.get("CC_CONTEXT_WINDOW", "200000")))
    used = kitlib.skill_usage(cfg, days=1)
    rec = {
        "t": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "profile": cfg.name,
        "project": str(project),
        "listed": s["listed"],
        "est_listing_tokens": s["est_listing_tokens"],
        "over_budget": s["over_budget"],
        "skills_used_last_24h": sorted(used),
    }
    with (kitlib.kit_state_dir(cfg) / "usage.jsonl").open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(rec) + "\n")
except Exception as exc:
    print(f"[context-kit] end hook error: {exc}", file=sys.stderr)
sys.exit(0)
