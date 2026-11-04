#!/usr/bin/env bash
# One-command runbook for the five steps (bash/zsh, Git Bash, WSL, macOS, Linux).
#   bash run-steps.sh [--repos DIR] [--skip-eval] [--days N]
set -euo pipefail
KIT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"; cd "$KIT"
REPOS=""; SKIP_EVAL=0; DAYS=14
while [[ $# -gt 0 ]]; do case "$1" in
  --repos) REPOS="$2"; shift 2;; --skip-eval) SKIP_EVAL=1; shift;; --days) DAYS="$2"; shift 2;; *) echo "unknown $1"; exit 2;; esac; done
PY=""; for c in python3 python py; do "$c" -c 'import sys;sys.exit(sys.version_info<(3,8))' >/dev/null 2>&1 && { PY="$c"; break; }; done
[[ -z "$PY" ]] && { echo "Python 3.8+ required"; exit 1; }
step() { printf '\n== Step %s — %s\n' "$1" "$2"; }

step 0 "setup profiles, router, hooks, vault, cc launcher"
bash "$KIT/setup.sh"

step 1 "baseline on the DEFAULT ~/.claude"
unset CLAUDE_CONFIG_DIR
"$PY" scripts/measure.py snapshot before
echo; echo "Open ANOTHER terminal, run \`claude\` (default profile) and type:  /context   /doctor   /skill-doctor"
echo "Enter the numbers here (Enter to skip any):"
SNAP="$HOME/.claude/context-kit/snapshot-before.json"
for k in /context_total_tokens /context_skills_tokens /context_mcp_tokens /doctor_listing_estimate /skill-doctor_unused; do
  read -r -p "  $k: " v || v=""
  if [[ "$v" =~ ^[0-9]+$ ]]; then "$PY" - "$SNAP" "$k" "$v" <<'EOF'
import json,sys; p,k,v=sys.argv[1:4]; d=json.load(open(p,encoding="utf-8")); d.setdefault("manual",{})[k]=int(v); json.dump(d,open(p,"w",encoding="utf-8"),indent=2)
EOF
  fi
done

step 2 "tiering branches in your plugin repos"
[[ -z "$REPOS" ]] && read -r -p "Folder containing eval-conductor and commitproof clones (blank = skip): " REPOS || true
if [[ -n "$REPOS" ]]; then
  for r in eval-conductor commitproof; do
    p="$REPOS/$r"
    [[ -d "$p/.git" ]] || { echo "  $p not found — git clone https://github.com/Rmasood1122/$r there and re-run"; continue; }
    ( cd "$p" && git fetch -q origin && (git checkout -q tier-manual-only 2>/dev/null || git checkout -q -b tier-manual-only origin/tier-manual-only)
      echo "  $r on branch tier-manual-only ($(git rev-parse --short HEAD))"
      if [[ "$r" == "eval-conductor" && $SKIP_EVAL -eq 0 ]] && command -v claude >/dev/null; then
        echo "  running: claude plugin eval .   (installs-gate must stay green)"; claude plugin eval . || true
      fi )
  done
fi

step 3 "vault plan ($DAYS days)"
unset CLAUDE_CONFIG_DIR
"$PY" scripts/vault.py plan --days "$DAYS"
read -r -p "Apply (moves stale USER skills/commands into ~/.claude/skill-vault)? [y/N] " go || go=""
[[ "$go" =~ ^[Yy] ]] && "$PY" scripts/vault.py apply --days "$DAYS" || echo "  skipped apply"

step 4 "re-measure"
"$PY" scripts/measure.py snapshot after
"$PY" scripts/measure.py compare before after | tee "$KIT/before-after.md"
echo; echo "Saved $KIT/before-after.md — paste it into the write-up / next chat."
echo "Remaining by hand: claude.ai plugin/connector toggles (profiles/PLAN.md), and \`cc <profile>\` + plugin installs per profile."
