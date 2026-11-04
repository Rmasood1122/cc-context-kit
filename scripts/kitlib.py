"""Shared helpers for cc-context-kit. Stdlib only, Python 3.8+.

Everything here is filesystem-only and fast (no network, no model calls).
Token figures are ESTIMATES (chars/4 + per-entry overhead); the authority is
`/context` inside Claude Code. The estimate exists so before/after numbers are
reproducible from a script and can be logged by hooks.
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

# Claude Code truncates the combined description/when_to_use at this length.
DESCRIPTION_CAP = 1536
# The skill listing is budgeted at ~1% of the context window.
LISTING_BUDGET_FRACTION = 0.01
# Rough per-entry framing overhead in the listing ("- name: ..." plus newline).
ENTRY_OVERHEAD_TOKENS = 6
CHARS_PER_TOKEN = 4.0


# --------------------------------------------------------------------------- #
# Paths
# --------------------------------------------------------------------------- #
def config_dir() -> Path:
    """Resolve the Claude Code config dir the same way the CLI does."""
    for var in ("CLAUDE_CONFIG_DIR", "CLAUDE_DIR"):
        v = os.environ.get(var)
        if v:
            return Path(v).expanduser()
    return Path.home() / ".claude"


def vault_dir() -> Path:
    v = os.environ.get("CC_SKILL_VAULT")
    return Path(v).expanduser() if v else Path.home() / ".claude" / "skill-vault"


def kit_state_dir(cfg: Path) -> Path:
    d = cfg / "context-kit"
    d.mkdir(parents=True, exist_ok=True)
    return d


# --------------------------------------------------------------------------- #
# Frontmatter
# --------------------------------------------------------------------------- #
_FM_RE = re.compile(r"\A---\r?\n(.*?)\r?\n---\r?\n?", re.DOTALL)


def parse_frontmatter(text: str) -> Tuple[Dict[str, str], str]:
    """Minimal YAML-ish frontmatter parser: top-level `key: value` lines only.

    Handles quoted scalars, folded `>` / literal `|` blocks (joined with
    spaces), and bare lists are returned as their raw text. Good enough for
    SKILL.md / command frontmatter; not a YAML implementation.
    """
    m = _FM_RE.match(text)
    if not m:
        return {}, text
    block = m.group(1)
    body = text[m.end():]
    meta: Dict[str, str] = {}
    key: Optional[str] = None
    buf: List[str] = []
    folded = False

    def flush() -> None:
        nonlocal key, buf, folded
        if key is not None:
            val = " ".join(s.strip() for s in buf if s.strip()) if folded else "\n".join(buf).strip()
            meta[key] = _unquote(val)
        key, buf, folded = None, [], False

    for line in block.splitlines():
        if line and not line[0].isspace() and ":" in line:
            flush()
            k, _, v = line.partition(":")
            key = k.strip()
            v = v.strip()
            if v in (">", "|", ">-", "|-"):
                folded = True
                buf = []
            else:
                buf = [v]
        else:
            buf.append(line)
    flush()
    return meta, body


def _unquote(v: str) -> str:
    v = v.strip()
    if len(v) >= 2 and v[0] == v[-1] == '"':
        inner = v[1:-1]
        # YAML double-quoted escapes we emit/accept: \\ \" \n \t
        return re.sub(r"\\([\\\"nt])", lambda m: {"\\": "\\", '"': '"', "n": "\n", "t": "\t"}[m.group(1)], inner)
    if len(v) >= 2 and v[0] == v[-1] == "'":
        return v[1:-1].replace("''", "'")
    return v


def write_frontmatter(meta: Dict[str, str], body: str) -> str:
    lines = ["---"]
    for k, v in meta.items():
        v = str(v)
        if "\n" in v or ": " in v or v.startswith(("[", "{", "\"", "'", ">", "|")) or v.strip() != v:
            # safest round-trip for free text: double-quoted with escapes
            esc = v.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")
            lines.append(f'{k}: "{esc}"')
        else:
            lines.append(f"{k}: {v}")
    lines.append("---")
    return "\n".join(lines) + "\n" + body.lstrip("\n")


def truthy(v: Optional[str]) -> bool:
    return str(v).strip().lower() in ("true", "yes", "1", "on")


# --------------------------------------------------------------------------- #
# Skill discovery
# --------------------------------------------------------------------------- #
@dataclass
class SkillEntry:
    name: str
    description: str
    path: str
    source: str            # user-skill | user-command | plugin-skill | plugin-command | plugin-agent | agents-skill | project-skill | project-command | vault
    plugin: str = ""       # name@marketplace for plugin entries
    enabled: bool = True   # plugin enabled (user skills always True)
    manual_only: bool = False   # disable-model-invocation: true
    hidden_from_menu: bool = False  # user-invocable: false
    mtime: float = 0.0
    extra: Dict[str, str] = field(default_factory=dict)

    @property
    def in_listing(self) -> bool:
        """Does this entry cost model context every turn?

        `.agents/skills` (agentskills.io layout used by `npx skills add`) is counted
        separately: whether Claude Code loads it depends on version/location, so it
        is reported as "possibly loaded" rather than added to the estimate.
        """
        return self.enabled and not self.manual_only and not self.source.startswith("agents")

    @property
    def est_tokens(self) -> int:
        desc = self.description[:DESCRIPTION_CAP]
        return int((len(self.name) + len(desc)) / CHARS_PER_TOKEN) + ENTRY_OVERHEAD_TOKENS


def _entry_from_file(p: Path, source: str, plugin: str = "", enabled: bool = True) -> Optional[SkillEntry]:
    try:
        text = p.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    meta, body = parse_frontmatter(text)
    name = meta.get("name") or (p.parent.name if p.name == "SKILL.md" else p.stem)
    desc = meta.get("description") or ""
    if not desc:
        # Claude Code falls back to the first paragraph of the body.
        para = body.strip().split("\n\n", 1)[0] if body.strip() else ""
        desc = re.sub(r"\s+", " ", para).strip()[:DESCRIPTION_CAP]
    when = meta.get("when_to_use")
    if when:
        desc = (desc + " " + when)[:DESCRIPTION_CAP]
    return SkillEntry(
        name=name,
        description=desc,
        path=str(p),
        source=source,
        plugin=plugin,
        enabled=enabled,
        manual_only=truthy(meta.get("disable-model-invocation")),
        hidden_from_menu=(str(meta.get("user-invocable", "true")).strip().lower() in ("false", "no", "0")),
        mtime=p.stat().st_mtime,
        extra={k: v for k, v in meta.items() if k in ("argument-hint", "context", "model")},
    )


def _scan_tree(root: Path, source_prefix: str, plugin: str = "", enabled: bool = True) -> List[SkillEntry]:
    out: List[SkillEntry] = []
    if not root.exists():
        return out
    skills = root / "skills"
    if skills.is_dir():
        for sk in sorted(skills.glob("*/SKILL.md")):
            e = _entry_from_file(sk, f"{source_prefix}-skill", plugin, enabled)
            if e:
                out.append(e)
    cmds = root / "commands"
    if cmds.is_dir():
        for c in sorted(cmds.rglob("*.md")):
            e = _entry_from_file(c, f"{source_prefix}-command", plugin, enabled)
            if e:
                # namespaced commands (sub-dirs) keep their path-derived name
                rel = c.relative_to(cmds).with_suffix("")
                e.name = e.name if c.parent == cmds else "/".join(rel.parts)
                out.append(e)
    agents = root / "agents"
    if agents.is_dir() and source_prefix == "plugin":
        for a in sorted(agents.glob("*.md")):
            e = _entry_from_file(a, "plugin-agent", plugin, enabled)
            if e:
                out.append(e)
    return out


def _enabled_plugins(cfg: Path, project: Optional[Path]) -> Dict[str, bool]:
    """Merge enabledPlugins: user < project < local (nearer wins)."""
    merged: Dict[str, bool] = {}
    files = [cfg / "settings.json"]
    if project:
        files += [project / ".claude" / "settings.json", project / ".claude" / "settings.local.json"]
    for f in files:
        try:
            data = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        ep = data.get("enabledPlugins") or {}
        if isinstance(ep, dict):
            for k, v in ep.items():
                merged[str(k)] = bool(v)
    return merged


def _installed_plugins(cfg: Path, project: Optional[Path]) -> List[Tuple[str, Path, str]]:
    """Return (plugin_key, install_path, scope) tuples from installed_plugins.json.

    Parsed defensively: any dict carrying an `installPath` counts; the plugin
    key is the nearest enclosing mapping key. Project/local scoped installs are
    kept only when their projectPath matches `project`.
    """
    f = cfg / "plugins" / "installed_plugins.json"
    try:
        data = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    found: List[Tuple[str, Path, str]] = []

    def walk(obj, key: str) -> None:
        if isinstance(obj, dict):
            if "installPath" in obj:
                scope = str(obj.get("scope", "user"))
                pp = obj.get("projectPath")
                if scope in ("project", "local") and pp and project:
                    try:
                        if Path(pp).resolve() != project.resolve():
                            return
                    except OSError:
                        return
                elif scope in ("project", "local") and not project:
                    return
                found.append((key, Path(str(obj["installPath"])), scope))
                return
            for k, v in obj.items():
                walk(v, k if ("@" in str(k) or not key) else key)
        elif isinstance(obj, list):
            for v in obj:
                walk(v, key)

    walk(data, "")
    # de-dup on (key, path)
    seen = set()
    out = []
    for k, p, s in found:
        if (k, str(p)) in seen:
            continue
        seen.add((k, str(p)))
        out.append((k, p, s))
    return out


def _synced_plugins(cfg: Path) -> List[Tuple[str, Path, str]]:
    """Plugins synced from claude.ai: plugins/synced/<org>_<user>/<plugin-id>/.

    They are not recorded in installed_plugins.json but load exactly like an
    installed plugin (skills, commands, hooks, MCP servers), so they count.
    Key is <name>@synced (the id Claude Code's own CLI uses), name taken from
    the plugin manifest when present, else the directory name.

    A re-sync writes <id>~g2, <id>~g3 ... and can leave older generations on
    disk; only the newest one loads, so only it is returned. Dot-dirs
    (.staging) are in-flight downloads and are skipped.
    """
    root = cfg / "plugins" / "synced"
    out: List[Tuple[str, Path, str]] = []
    if not root.is_dir():
        return out
    for acct in sorted(root.iterdir()):
        if not acct.is_dir():
            continue
        newest: Dict[str, Tuple[int, Path]] = {}
        for pdir in acct.iterdir():
            if not pdir.is_dir() or pdir.name.startswith("."):
                continue
            base, sep, g = pdir.name.partition("~g")
            gen = int(g) if sep and g.isdigit() else 1
            if base not in newest or gen > newest[base][0]:
                newest[base] = (gen, pdir)
        for _, pdir in sorted(newest.values(), key=lambda t: t[1].name):
            name = pdir.name
            for mf in (pdir / ".claude-plugin" / "plugin.json", pdir / "plugin.json"):
                try:
                    n = json.loads(mf.read_text(encoding="utf-8")).get("name")
                except (OSError, ValueError, AttributeError):
                    continue
                if n:
                    name = str(n)
                    break
            out.append((f"{name}@synced", pdir, "synced"))
    return out


def discover(cfg: Optional[Path] = None, project: Optional[Path] = None, include_agents_dir: bool = True) -> List[SkillEntry]:
    cfg = cfg or config_dir()
    entries: List[SkillEntry] = []
    entries += _scan_tree(cfg, "user")
    if project:
        entries += _scan_tree(project / ".claude", "project")
        if include_agents_dir:
            entries += _scan_tree(project / ".agents", "agents")
    if include_agents_dir:
        entries += _scan_tree(Path.home() / ".agents", "agents")
    enabled = _enabled_plugins(cfg, project)
    installed = _installed_plugins(cfg, project)
    seen_paths = {str(p) for _, p, _ in installed}
    for key, ipath, scope in installed + [t for t in _synced_plugins(cfg) if str(t[1]) not in seen_paths]:
        is_on = enabled.get(key, True)  # installed-but-unlisted defaults to on
        entries += _scan_tree(ipath, "plugin", plugin=key, enabled=is_on)
    return entries


# --------------------------------------------------------------------------- #
# Usage from transcripts
# --------------------------------------------------------------------------- #
_CMD_TAG = re.compile(r"<command-name>\s*/?([^<\s]+)\s*</command-name>")


def skill_usage(cfg: Optional[Path] = None, days: int = 365) -> Dict[str, float]:
    """Return {skill_name: last_used_epoch} by scanning session transcripts.

    Signals: assistant tool_use blocks named Skill (input.skill), and user
    slash-command invocations (<command-name>/x</command-name>). Names are
    normalised to drop a plugin prefix so `eval-conductor:eval-gate` and
    `eval-gate` count as the same skill.
    """
    cfg = cfg or config_dir()
    root = cfg / "projects"
    cutoff = time.time() - days * 86400
    last: Dict[str, float] = {}
    if not root.exists():
        return last
    for jl in root.rglob("*.jsonl"):
        try:
            if jl.stat().st_mtime < cutoff:
                continue
            with jl.open("r", encoding="utf-8", errors="replace") as fh:
                for line in fh:
                    if '"Skill"' not in line and "<command-name>" not in line:
                        continue
                    try:
                        rec = json.loads(line)
                    except ValueError:
                        continue
                    ts = _ts(rec)
                    msg = rec.get("message") or {}
                    content = msg.get("content") if isinstance(msg, dict) else None
                    if isinstance(content, list):
                        for blk in content:
                            if isinstance(blk, dict) and blk.get("type") == "tool_use" and blk.get("name") == "Skill":
                                sk = str((blk.get("input") or {}).get("skill", "")).strip()
                                if sk:
                                    _bump(last, sk, ts)
                            elif isinstance(blk, dict) and blk.get("type") == "text":
                                for m in _CMD_TAG.finditer(str(blk.get("text", ""))):
                                    _bump(last, m.group(1), ts)
                    elif isinstance(content, str):
                        for m in _CMD_TAG.finditer(content):
                            _bump(last, m.group(1), ts)
        except OSError:
            continue
    return last


def _bump(d: Dict[str, float], name: str, ts: float) -> None:
    short = name.split(":")[-1]
    for n in {name, short}:
        d[n] = max(d.get(n, 0.0), ts)


def _ts(rec: dict) -> float:
    t = rec.get("timestamp")
    if isinstance(t, (int, float)):
        return float(t) / (1000.0 if t > 1e12 else 1.0)
    if isinstance(t, str):
        try:
            from datetime import datetime, timezone
            return datetime.fromisoformat(t.replace("Z", "+00:00")).timestamp()
        except ValueError:
            pass
    return time.time()


# --------------------------------------------------------------------------- #
# Reporting
# --------------------------------------------------------------------------- #
def summarize(entries: Iterable[SkillEntry], context_window: int = 200_000) -> Dict[str, object]:
    entries = list(entries)
    listed = [e for e in entries if e.in_listing]
    manual = [e for e in entries if e.enabled and e.manual_only]
    off = [e for e in entries if not e.enabled]
    agents_dir = [e for e in entries if e.source.startswith("agents")]
    est = sum(e.est_tokens for e in listed)
    budget = int(context_window * LISTING_BUDGET_FRACTION)
    by_plugin: Dict[str, int] = {}
    for e in listed:
        k = e.plugin or e.source
        by_plugin[k] = by_plugin.get(k, 0) + e.est_tokens
    return {
        "total_entries": len(entries),
        "listed": len(listed),
        "manual_only": len(manual),
        "disabled_plugin_entries": len(off),
        "agents_dir_entries": len(agents_dir),
        "agents_dir_est_tokens": sum(e.est_tokens for e in agents_dir),
        "est_listing_tokens": est,
        "listing_budget_tokens": budget,
        "over_budget": est > budget,
        "overflow_factor": round(est / budget, 2) if budget else None,
        "top_sources": sorted(by_plugin.items(), key=lambda kv: -kv[1])[:15],
        "context_window": context_window,
    }


def to_jsonable(entries: Iterable[SkillEntry]) -> List[dict]:
    return [asdict(e) for e in entries]


def human(n: int) -> str:
    return f"{n/1000:.1f}k" if n >= 1000 else str(n)


def eprint(*a, **k) -> None:
    print(*a, file=sys.stderr, **k)
