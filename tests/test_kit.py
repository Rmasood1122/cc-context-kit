"""Unit + end-to-end tests for cc-context-kit. Run: python -m pytest -q"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

KIT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(KIT / "scripts"))
import kitlib  # noqa: E402
import tier  # noqa: E402
import vault  # noqa: E402


# ---------------------------------------------------------------- frontmatter
def test_parse_frontmatter_basic():
    meta, body = kitlib.parse_frontmatter("---\nname: x\ndescription: \"a: b\"\n---\n# body\n")
    assert meta == {"name": "x", "description": "a: b"}
    assert body.strip() == "# body"


def test_parse_frontmatter_folded_and_missing():
    meta, _ = kitlib.parse_frontmatter("---\nname: y\ndescription: >\n  one\n  two\nuser-invocable: false\n---\n")
    assert meta["description"] == "one two"
    assert meta["user-invocable"] == "false"
    assert kitlib.parse_frontmatter("no frontmatter here") == ({}, "no frontmatter here")


def test_write_frontmatter_roundtrip():
    meta = {"name": "z", "description": "Did it: work? \"yes\"", "disable-model-invocation": "true"}
    text = kitlib.write_frontmatter(meta, "# b\n")
    back, body = kitlib.parse_frontmatter(text)
    assert back["description"] == meta["description"]
    assert back["disable-model-invocation"] == "true"
    assert body == "# b\n"


# ---------------------------------------------------------------- token model
def test_est_tokens_and_cap():
    e = kitlib.SkillEntry(name="n" * 4, description="d" * 4000, path="", source="user-skill")
    assert e.est_tokens == int((4 + kitlib.DESCRIPTION_CAP) / 4) + kitlib.ENTRY_OVERHEAD_TOKENS
    manual = kitlib.SkillEntry(name="m", description="x", path="", source="user-skill", manual_only=True)
    assert not manual.in_listing
    s = kitlib.summarize([e, manual], 200_000)
    assert s["listing_budget_tokens"] == 2000 and s["listed"] == 1 and s["manual_only"] == 1


# ---------------------------------------------------------------- discovery
def make_cfg(tmp: Path) -> Path:
    cfg = tmp / "cfg"
    (cfg / "skills" / "alpha").mkdir(parents=True)
    (cfg / "skills" / "alpha" / "SKILL.md").write_text("---\nname: alpha\ndescription: Use when alpha things\n---\nbody", encoding="utf-8")
    (cfg / "skills" / "deploy").mkdir(parents=True)
    (cfg / "skills" / "deploy" / "SKILL.md").write_text("---\nname: deploy\ndescription: Deploy to prod\ndisable-model-invocation: true\n---\nbody", encoding="utf-8")
    (cfg / "commands").mkdir()
    (cfg / "commands" / "ship.md").write_text("---\ndescription: Ship it\n---\nDo the thing", encoding="utf-8")
    # plugin cache + registry
    plug = cfg / "plugins" / "cache" / "mk" / "pl" / "1.0.0"
    (plug / "skills" / "psk").mkdir(parents=True)
    (plug / "skills" / "psk" / "SKILL.md").write_text("---\nname: psk\ndescription: plugin skill\n---\n", encoding="utf-8")
    (plug / "commands").mkdir()
    (plug / "commands" / "pcmd.md").write_text("---\ndescription: plugin cmd\n---\n", encoding="utf-8")
    (cfg / "plugins").mkdir(exist_ok=True)
    (cfg / "plugins" / "installed_plugins.json").write_text(json.dumps({
        "version": 2, "plugins": {"pl@mk": [{"scope": "user", "installPath": str(plug), "version": "1.0.0"}],
                                 "off@mk": [{"scope": "user", "installPath": str(plug), "version": "1.0.0"}]}}), encoding="utf-8")
    (cfg / "settings.json").write_text(json.dumps({"enabledPlugins": {"pl@mk": True, "off@mk": False}}), encoding="utf-8")
    # transcripts: alpha used today, ship never
    proj = cfg / "projects" / "p1"
    proj.mkdir(parents=True)
    now = time.time()
    lines = [
        json.dumps({"type": "assistant", "timestamp": int(now * 1000),
                    "message": {"content": [{"type": "tool_use", "name": "Skill", "input": {"skill": "alpha"}}]}}),
        json.dumps({"type": "user", "timestamp": int((now - 40 * 86400) * 1000),
                    "message": {"content": "<command-name>/pcmd</command-name>"}}),
    ]
    (proj / "s.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return cfg


def test_discover_and_usage(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", staticmethod(lambda: tmp_path))  # no ~/.agents noise
    cfg = make_cfg(tmp_path)
    ents = kitlib.discover(cfg, None)
    names = {(e.name, e.source, e.enabled, e.manual_only) for e in ents}
    assert ("alpha", "user-skill", True, False) in names
    assert ("deploy", "user-skill", True, True) in names
    assert ("ship", "user-command", True, False) in names
    assert ("psk", "plugin-skill", True, False) in names
    assert any(e.name == "psk" and e.plugin == "off@mk" and e.enabled is False for e in ents)
    usage = kitlib.skill_usage(cfg, days=365)
    assert "alpha" in usage and "pcmd" in usage
    assert usage["alpha"] > usage["pcmd"]


# ---------------------------------------------------------------- vault e2e
def test_vault_plan_apply_index_restore(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(Path, "home", staticmethod(lambda: tmp_path))
    cfg = make_cfg(tmp_path)
    vdir = tmp_path / "vault"
    monkeypatch.setenv("CC_SKILL_VAULT", str(vdir))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(cfg))
    assert vault.main(["--days", "14", "plan"]) == 0
    out = capsys.readouterr().out
    assert "ship" in out and "alpha" not in out.split("PLUGIN")[0]  # alpha used today; ship never
    assert vault.main(["--days", "14", "apply"]) == 0
    assert (vdir / "commands" / "ship.md").exists() and not (cfg / "commands" / "ship.md").exists()
    assert (cfg / "skills" / "alpha").exists()          # kept: used recently
    assert (cfg / "skills" / "deploy").exists()         # kept: manual-only already free
    idx = (vdir / "index.md").read_text(encoding="utf-8")
    assert "| ship |" in idx
    assert vault.main(["restore", "ship"]) == 0
    assert (cfg / "commands" / "ship.md").exists()


# ---------------------------------------------------------------- tiering
def test_classify_buckets():
    mk = lambda d, src="plugin-command", manual=False: kitlib.SkillEntry("n", d, "", src, manual_only=manual)
    assert tier.classify(mk("Use when the question is whether X", "plugin-skill"))[0] == "always-on"
    assert tier.classify(mk("Why did the gate block? Plain-English diagnosis"))[0] == "auto"
    assert tier.classify(mk("Seal thresholds before the run"))[0] == "manual-only"
    assert tier.classify(mk("Run your eval several times and measure noise"))[0] == "fork"
    assert tier.classify(mk("anything", manual=True))[0] == "manual-only"


def test_tier_eval_protection_and_patch(tmp_path):
    root = tmp_path / "plug"
    (root / "commands").mkdir(parents=True)
    (root / "commands" / "init.md").write_text("---\ndescription: Installs a gate in this repo\n---\nx", encoding="utf-8")
    (root / "commands" / "seal.md").write_text("---\ndescription: Seal thresholds before the run\n---\ny", encoding="utf-8")
    g = root / "evals" / "case" / "graders"
    g.mkdir(parents=True)
    (g / "fired.md").write_text("---\ntype: tool_used\ntool: Skill\ninput_match: '\"skill\"\\s*:\\s*\"(?:plug:)?init\"'\n---\n", encoding="utf-8")
    assert "init" in tier.eval_protected(root)
    rows, protected = tier.plan(root, set(), set(), force=False)
    buckets = {e.name: b for e, b, _ in rows}
    assert buckets["init"] == "auto" and buckets["seal"] == "manual-only"
    patch = tmp_path / "out.patch"
    assert tier.apply(root, rows, patch) == 1
    text = patch.read_text(encoding="utf-8")
    assert "+disable-model-invocation: true" in text and "init.md" not in text
    # apply for real
    assert tier.apply(root, rows, None) == 1
    meta, _ = kitlib.parse_frontmatter((root / "commands" / "seal.md").read_text(encoding="utf-8"))
    assert meta["disable-model-invocation"] == "true"
    meta2, _ = kitlib.parse_frontmatter((root / "commands" / "init.md").read_text(encoding="utf-8"))
    assert "disable-model-invocation" not in meta2


# ---------------------------------------------------------------- hooks + cli
def test_hooks_and_measure_cli(tmp_path, monkeypatch):
    monkeypatch.setattr(Path, "home", staticmethod(lambda: tmp_path))
    cfg = make_cfg(tmp_path)
    env = {**os.environ, "CLAUDE_CONFIG_DIR": str(cfg), "HOME": str(tmp_path), "USERPROFILE": str(tmp_path)}
    r = subprocess.run([sys.executable, str(KIT / "scripts" / "hooks" / "session_start.py")], capture_output=True, text=True, env=env, cwd=str(tmp_path))
    assert r.returncode == 0 and r.stdout.count("\n") == 1 and "[context-kit] profile=" in r.stdout
    r = subprocess.run([sys.executable, str(KIT / "scripts" / "hooks" / "session_end.py")], capture_output=True, text=True, env=env, cwd=str(tmp_path))
    assert r.returncode == 0 and r.stdout == ""
    assert (cfg / "context-kit" / "usage.jsonl").exists()
    r = subprocess.run([sys.executable, str(KIT / "scripts" / "measure.py"), "--config", str(cfg), "snapshot", "t0"], capture_output=True, text=True, env=env)
    assert r.returncode == 0 and (cfg / "context-kit" / "snapshot-t0.json").exists()
    r = subprocess.run([sys.executable, str(KIT / "scripts" / "measure.py"), "--config", str(cfg), "compare", "t0", "t0"], capture_output=True, text=True, env=env)
    assert r.returncode == 0 and "| in model listing |" in r.stdout


# ---------------------------------------------------------------- windows powershell 5.1 encoding
def test_ps1_scripts_parse_under_windows_powershell():
    """Windows PowerShell 5.1 reads a BOM-less .ps1 as ANSI (cp1252). A UTF-8 em-dash then decodes
    to 'â€”', and U+201D is a quote delimiter to the parser -> the whole script fails to parse.
    Guard: every .ps1 carries a UTF-8 BOM and is ASCII-only after it."""
    for ps1 in KIT.rglob("*.ps1"):
        raw = ps1.read_bytes()
        assert raw.startswith(b"\xef\xbb\xbf"), f"{ps1.name}: missing UTF-8 BOM"
        body = raw[3:]
        assert all(b < 0x80 for b in body), f"{ps1.name}: non-ASCII byte would be misread by PowerShell 5.1"
        # the exact failure mode: decode as cp1252 and look for smart quotes the parser treats as delimiters
        assert not set("‘’“”") & set(body.decode("cp1252")), f"{ps1.name}: smart quote"


# ---------------------------------------------------------------- synced (claude.ai) plugins
def test_synced_plugins_are_discovered_and_honour_disable(tmp_path):
    cfg = make_cfg(tmp_path)
    syn = cfg / "plugins" / "synced" / "org_user" / "3268d6cd-uuid"
    (syn / ".claude-plugin").mkdir(parents=True)
    (syn / ".claude-plugin" / "plugin.json").write_text(json.dumps({"name": "aws-startup-advisor"}), encoding="utf-8")
    (syn / "skills" / "gcp-to-aws").mkdir(parents=True)
    (syn / "skills" / "gcp-to-aws" / "SKILL.md").write_text("---\nname: gcp-to-aws\ndescription: migrate\n---\n", encoding="utf-8")
    ents = [e for e in kitlib.discover(cfg, include_agents_dir=False) if e.plugin.endswith("@synced")]
    assert [e.name for e in ents] == ["gcp-to-aws"] and ents[0].plugin == "aws-startup-advisor@synced" and ents[0].enabled
    # `claude plugin disable aws-startup-advisor@synced` writes enabledPlugins[name@synced]=false
    (cfg / "settings.json").write_text(json.dumps({"enabledPlugins": {"pl@mk": True, "off@mk": False, "aws-startup-advisor@synced": False}}), encoding="utf-8")
    ents = [e for e in kitlib.discover(cfg, include_agents_dir=False) if e.plugin.endswith("@synced")]
    assert ents and not ents[0].enabled


def test_synced_plugins_count_only_the_newest_generation(tmp_path):
    """claude.ai re-syncs a plugin into <id>~g2, <id>~g3 and can leave the old folder behind.
    Only the newest generation loads (/context shows one copy), so only it is counted."""
    cfg = make_cfg(tmp_path)
    acct = cfg / "plugins" / "synced" / "org_user"

    def gen(dirname, skills):
        d = acct / dirname
        (d / ".claude-plugin").mkdir(parents=True)
        (d / ".claude-plugin" / "plugin.json").write_text(json.dumps({"name": "zizi"}), encoding="utf-8")
        for s in skills:
            (d / "skills" / s).mkdir(parents=True)
            (d / "skills" / s / "SKILL.md").write_text(f"---\nname: {s}\ndescription: d\n---\n", encoding="utf-8")

    gen("1192-uuid", ["old"])
    gen("1192-uuid~g2", ["old", "mid"])
    gen("1192-uuid~g3", ["old", "mid", "new"])
    (acct / ".staging" / "skills" / "tmp").mkdir(parents=True)
    (acct / ".staging" / "skills" / "tmp" / "SKILL.md").write_text("---\nname: tmp\ndescription: d\n---\n", encoding="utf-8")
    ents = [e for e in kitlib.discover(cfg, include_agents_dir=False) if e.plugin.endswith("@synced")]
    assert sorted(e.name for e in ents) == ["mid", "new", "old"]
    assert all(e.plugin == "zizi@synced" and "~g3" in e.path for e in ents)
