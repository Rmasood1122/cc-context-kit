#!/usr/bin/env python3
"""tier.py — put every skill/command in a plugin (or skills dir) into one of four
buckets and apply `disable-model-invocation: true` to the manual-only ones.

    python scripts/tier.py plan  PATH                 # table + reasons, changes nothing
    python scripts/tier.py apply PATH                 # writes frontmatter for manual-only
    python scripts/tier.py apply PATH --manual eval-seal,eval-prove --auto eval-init
    python scripts/tier.py apply PATH --patch out.patch   # write a unified diff instead

Buckets
  always-on      knowledge skills that should fire on their own (kept as-is)
  auto           model may invoke; description stays in the listing
  manual-only    side effects / expensive / deliberate; `disable-model-invocation: true`
                 -> removed from the listing, zero context cost until /name
  fork           long-running or noisy; suggest `context: fork` (not applied automatically)

Guardrail: if the plugin ships `evals/` with a `tool_used: Skill` grader naming a
skill, that skill MUST stay model-invocable or the plugin's own eval breaks. tier.py
detects that and refuses to mark it manual-only unless --force.
"""
from __future__ import annotations

import argparse
import difflib
import re
import sys
from pathlib import Path
from typing import Dict, List, Set, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
import kitlib  # noqa: E402

SIDE_EFFECT = re.compile(
    r"\b(init|initiali[sz]e|install|setup|set up|seal|sign|prove|publish|deploy|release|ship|"
    r"send|email|post|commit|push|delete|remove|write[s]? (a|the|to)|generat(e|es) (a|the) (file|report)|"
    r"create[s]? (a|the) (file|key|hook)|migrat|rewrite|purchase|pay|charge|import|export|"
    r"run(s)? (your|the) (eval|tests?) (several|n|multiple) times)\b", re.I)
READ_ONLY = re.compile(r"\b(explain|verify|verifies|audit|status|check[s]?|diagnos|inspect|read[- ]only|writes nothing|no setup|report[s]? (on|what)|why did)\b", re.I)
KNOWLEDGE = re.compile(r"^(use when|load when|always use when|use whenever|consult when)", re.I)
LONG_RUNNING = re.compile(r"\b(several times|n times|multiple runs|parallel|whole repo|entire|exhaustive)\b", re.I)


def classify(e: kitlib.SkillEntry) -> Tuple[str, str]:
    d = e.description
    if e.manual_only:
        return "manual-only", "already disable-model-invocation: true"
    if e.source.endswith("-skill") and KNOWLEDGE.search(d.strip()):
        return "always-on", "knowledge skill (description starts with 'Use when')"
    if READ_ONLY.search(d) and not SIDE_EFFECT.search(d):
        return "auto", "read-only wording, no side-effect verbs"
    if SIDE_EFFECT.search(d):
        hit = SIDE_EFFECT.search(d).group(0)
        bucket = "fork" if LONG_RUNNING.search(d) and not re.search(r"\b(seal|sign|init|install)\b", d, re.I) else "manual-only"
        return bucket, f"side-effect verb: '{hit}'"
    return "auto", "no signal either way; left model-invocable"


def eval_protected(plugin_root: Path) -> Set[str]:
    """Skills named by `tool_used: Skill` graders in the plugin's eval suite."""
    out: Set[str] = set()
    for g in plugin_root.glob("evals/**/graders/*.md"):
        text = g.read_text(encoding="utf-8", errors="replace")
        if re.search(r"type:\s*tool_used", text) and re.search(r"tool:\s*Skill", text):
            m = re.search(r"input_match:\s*(.+)", text)
            if m:
                pat = m.group(1).strip()
                if len(pat) >= 2 and pat[0] == pat[-1] and pat[0] in "'\"":
                    pat = pat[1:-1]                              # one outer YAML quote pair only
                pat = re.sub(r"\(\?:[^)]*\)\??", "", pat)          # drop optional prefix groups
                for name in re.findall(r'\\?"([A-Za-z0-9_\-]+)\\?"', pat):
                    if name != "skill":
                        out.add(name)
    return out


def load_entries(root: Path) -> List[kitlib.SkillEntry]:
    ents = kitlib._scan_tree(root, "plugin", plugin=root.name)  # noqa: SLF001 (same package)
    return [e for e in ents if e.source in ("plugin-skill", "plugin-command")]


def plan(root: Path, manual: Set[str], auto: Set[str], force: bool):
    protected = eval_protected(root)
    rows = []
    for e in load_entries(root):
        bucket, why = classify(e)
        if e.name in auto:
            bucket, why = ("auto" if bucket != "always-on" else bucket), "forced --auto"
        if e.name in manual:
            bucket, why = "manual-only", "forced --manual"
        if bucket == "manual-only" and e.name in protected and not force:
            bucket, why = "auto", f"eval grader requires model invocation of '{e.name}' (use --force to override)"
        rows.append((e, bucket, why))
    return rows, protected


def render(root: Path, rows, protected: Set[str]) -> str:
    listed_before = sum(e.est_tokens for e, _, _ in rows if e.in_listing)
    listed_after = sum(e.est_tokens for e, b, _ in rows if b != "manual-only")
    out = [f"# Tiering plan: {root.name}", "",
           f"Listing cost now ≈ {listed_before} tokens/turn → after ≈ {listed_after} tokens/turn "
           f"({listed_after - listed_before:+d} tokens).", ""]
    if protected:
        out.append(f"Eval-protected (must stay model-invocable): {', '.join(sorted(protected))}")
        out.append("")
    out += ["| skill | kind | bucket | est tok | why |", "|---|---|---|---:|---|"]
    for e, b, why in sorted(rows, key=lambda r: ({"always-on": 0, "auto": 1, "fork": 2, "manual-only": 3}[r[1]], r[0].name)):
        out.append(f"| {e.name} | {e.source.split('-')[1]} | **{b}** | {e.est_tokens} | {why} |")
    out += ["", "Apply with: `python scripts/tier.py apply <plugin-root>` (adds `disable-model-invocation: true` "
            "to manual-only entries). Verify with `/context` and `claude plugin eval .` — note that an open "
            "Claude Code issue reports the flag being ignored for *plugin* skills on some versions; if `/context` "
            "still shows them, project-scope the plugin instead.", ""]
    return "\n".join(out)


def apply(root: Path, rows, patch_path: Path = None) -> int:
    diffs = []
    changed = 0
    for e, bucket, _ in rows:
        if bucket != "manual-only" or e.manual_only:
            continue
        p = Path(e.path)
        old = p.read_text(encoding="utf-8")
        meta, _ = kitlib.parse_frontmatter(old)
        if not meta:
            kitlib.eprint(f"skip {e.name}: no frontmatter to edit")
            continue
        # Minimal, byte-preserving edit: insert one line before the closing '---'.
        block_end = old.index("\n---", 3)          # start of the closing fence
        nl = "\r\n" if "\r\n" in old[:block_end] else "\n"
        new = old[:block_end] + nl + "disable-model-invocation: true" + old[block_end:]
        if patch_path:
            rel = str(p.relative_to(root)).replace("\\", "/")
            diffs.append("".join(difflib.unified_diff(old.splitlines(True), new.splitlines(True),
                                                      fromfile=f"a/{rel}", tofile=f"b/{rel}")))
        else:
            p.write_text(new, encoding="utf-8")
            print(f"updated {p}")
        changed += 1
    if patch_path:
        patch_path.write_text("".join(diffs), encoding="utf-8")
        print(f"patch written: {patch_path} ({changed} files)  -> git apply {patch_path}")
    return changed


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("plan", "apply"):
        s = sub.add_parser(name)
        s.add_argument("path", help="plugin root (has skills/ and/or commands/)")
        s.add_argument("--manual", default="", help="comma-separated names to force manual-only")
        s.add_argument("--auto", default="", help="comma-separated names to force model-invocable")
        s.add_argument("--force", action="store_true", help="override eval-protection")
        s.add_argument("--out", help="write the plan markdown here")
        if name == "apply":
            s.add_argument("--patch", help="write a unified diff instead of editing files")
    args = ap.parse_args(argv)
    root = Path(args.path).resolve()
    manual = {x.strip() for x in args.manual.split(",") if x.strip()}
    auto = {x.strip() for x in args.auto.split(",") if x.strip()}
    rows, protected = plan(root, manual, auto, args.force)
    md = render(root, rows, protected)
    if args.out:
        Path(args.out).write_text(md, encoding="utf-8")
        print(f"plan written: {args.out}")
    else:
        print(md)
    if args.cmd == "apply":
        apply(root, rows, Path(args.patch) if args.patch else None)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
