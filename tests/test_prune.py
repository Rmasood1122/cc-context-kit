"""prune.py end-to-end against a fake `claude` CLI. Run: python -m pytest -q tests"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

KIT = Path(__file__).resolve().parents[1]

FAKE_CLAUDE = r'''#!/usr/bin/env python3
import json, sys
from pathlib import Path
state = Path(__file__).with_name("state.json")
log = Path(__file__).with_name("calls.log")
rows = json.loads(state.read_text())
args = sys.argv[1:]
log.open("a").write(" ".join(args) + "\n")
if args[:2] == ["plugin", "list"]:
    if "--json" in args:
        print(json.dumps(rows)); sys.exit(0)
    for r in rows:
        print(f"| {r['id']} | {r['scope']} | {'enabled' if r['enabled'] else 'disabled'} |")
    sys.exit(0)
if args[0] == "plugin" and args[1] in ("disable", "enable"):
    pid = args[2]
    for r in rows:
        if r["id"] == pid:
            r["enabled"] = args[1] == "enable"
            state.write_text(json.dumps(rows))
            print(f"Successfully {args[1]}d plugin: {pid} (scope: {r['scope']})"); sys.exit(0)
    print(f'Plugin "{pid}" not found', file=sys.stderr); sys.exit(1)
sys.exit(2)
'''

ROWS = [
    {"id": "proof-gate@proof-gate", "scope": "user", "enabled": True},
    {"id": "gopls-lsp@claude-plugins-official", "scope": "user", "enabled": True},
    {"id": "superpowers@claude-plugins-official", "scope": "user", "enabled": False},
    {"id": "hubspot-sales@synced", "scope": "synced", "enabled": True},
    {"id": "sharedbrief@synced", "scope": "synced", "enabled": True},
    {"id": "zizi-skills@synced", "scope": "synced", "enabled": True},
    {"id": "eval-conductor@eval-conductor-marketplace", "scope": "project", "enabled": True},
]


def _setup(tmp_path: Path):
    fake = tmp_path / "fake_claude.py"
    fake.write_text(FAKE_CLAUDE, encoding="utf-8")
    (tmp_path / "state.json").write_text(json.dumps(ROWS), encoding="utf-8")
    cfg = tmp_path / "cfg"
    cfg.mkdir()
    env = {**os.environ, "CLAUDE_CONFIG_DIR": str(cfg), "HOME": str(tmp_path), "USERPROFILE": str(tmp_path)}
    # a wrapper so `--claude` is one executable path on every OS
    if os.name == "nt":
        wrapper = tmp_path / "claude.cmd"
        wrapper.write_text(f'@"{sys.executable}" "{fake}" %*\n', encoding="utf-8")
    else:
        wrapper = tmp_path / "claude"
        wrapper.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{fake}" "$@"\n', encoding="utf-8")
        wrapper.chmod(0o755)
    return cfg, env, wrapper


def _prune(env, wrapper, *args):
    return subprocess.run([sys.executable, str(KIT / "scripts" / "prune.py"), "--claude", str(wrapper), *args],
                          capture_output=True, text=True, env=env)


def test_plan_apply_rollback(tmp_path):
    cfg, env, wrapper = _setup(tmp_path)
    keep = "hubspot-sales,proof-gate,eval-conductor@eval-conductor-marketplace"

    r = _prune(env, wrapper, "plan", "--keep", keep)
    assert r.returncode == 0, r.stderr
    assert "would disable: 3" in r.stdout
    for pid in ("gopls-lsp@claude-plugins-official", "sharedbrief@synced", "zizi-skills@synced"):
        assert f"disable  {pid}" in r.stdout
    assert "keep     hubspot-sales@synced" in r.stdout
    assert "superpowers" not in r.stdout.split("keep")[0].replace("disable", "")  # already-disabled is not a candidate
    assert not (tmp_path / "calls.log").read_text().count("disable ")  # plan changes nothing

    r = _prune(env, wrapper, "apply", "--keep", keep)
    assert r.returncode == 0, r.stderr + r.stdout
    assert "disabled 3, failed 0; still enabled and not kept: 0" in r.stdout
    state = json.loads((tmp_path / "state.json").read_text())
    on = sorted(x["id"] for x in state if x["enabled"])
    assert on == ["eval-conductor@eval-conductor-marketplace", "hubspot-sales@synced", "proof-gate@proof-gate"]
    recs = list((cfg / "context-kit").glob("prune-*.json"))
    assert len(recs) == 1 and json.loads(recs[0].read_text())["disabled"] == [
        "gopls-lsp@claude-plugins-official", "sharedbrief@synced", "zizi-skills@synced"]

    r = _prune(env, wrapper, "rollback")
    assert r.returncode == 0, r.stderr + r.stdout
    state = json.loads((tmp_path / "state.json").read_text())
    assert sorted(x["id"] for x in state if x["enabled"]) == sorted(x["id"] for x in ROWS if x["enabled"])


def test_apply_refuses_empty_keep(tmp_path):
    cfg, env, wrapper = _setup(tmp_path)
    r = _prune(env, wrapper, "apply")
    assert r.returncode != 0 and "requires --keep" in r.stderr
    assert "disable " not in (tmp_path / "calls.log").read_text() if (tmp_path / "calls.log").exists() else True


def test_text_fallback_finds_synced_ids(tmp_path):
    cfg, env, wrapper = _setup(tmp_path)
    # break --json: fake prints JSON only when asked; simulate an older CLI by stripping the flag support
    fake = tmp_path / "fake_claude.py"
    fake.write_text(FAKE_CLAUDE.replace('if "--json" in args:', 'if False:'), encoding="utf-8")
    r = _prune(env, wrapper, "plan", "--keep", "hubspot-sales")
    assert r.returncode == 0, r.stderr
    assert "sharedbrief@synced" in r.stdout and "zizi-skills@synced" in r.stdout
    assert "gopls-lsp" not in r.stdout  # text fallback only knows synced ids
