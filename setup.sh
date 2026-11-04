#!/usr/bin/env bash
# cc-context-kit setup for bash/zsh (macOS, Linux, WSL, Git Bash on Windows).
#   bash setup.sh            # profiles under ~/.claude-profiles
#   bash setup.sh --also-default   # router + hooks into ~/.claude as well
set -euo pipefail
KIT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT="${CC_PROFILE_ROOT:-$HOME/.claude-profiles}"
PROFILES=(core evals fde gtm build)
ALSO_DEFAULT=0
[[ "${1:-}" == "--also-default" ]] && ALSO_DEFAULT=1

PY=""
for c in python3 python py; do
  if "$c" -c 'import sys; sys.exit(sys.version_info < (3, 8))' >/dev/null 2>&1; then PY="$c"; break; fi
done
[[ -z "$PY" ]] && { echo "Python 3.8+ not found (python3/python/py)"; exit 1; }

install_profile() {
  local dir="$1" name="$2"
  mkdir -p "$dir/skills/router"
  cp "$KIT/router/SKILL.md" "$dir/skills/router/SKILL.md"
  "$PY" - "$dir/settings.json" "$KIT/profiles/$name/settings.json" "$KIT/hooks.json" "$KIT" "$PY" <<'EOF'
import json, sys, pathlib
settings, template, hooks_file, kit, py = sys.argv[1:6]
p = pathlib.Path(settings)
if p.exists():
    cfg = json.loads(p.read_text(encoding="utf-8"))
elif pathlib.Path(template).exists():
    cfg = json.loads(pathlib.Path(template).read_text(encoding="utf-8"))
else:
    cfg = {"$schema": "https://json.schemastore.org/claude-code-settings.json", "mcpToolSearch": "auto:5", "enabledPlugins": {}}
hooks = json.loads(pathlib.Path(hooks_file).read_text(encoding="utf-8").replace("__KIT__", kit))["hooks"]
if py != "python":
    for ev in hooks.values():
        for grp in ev:
            for h in grp["hooks"]:
                h["command"] = h["command"].replace("python ", py + " ", 1)
cfg.setdefault("hooks", {})
cfg["hooks"]["SessionStart"] = hooks["SessionStart"]
cfg["hooks"]["SessionEnd"] = hooks["SessionEnd"]
cfg.setdefault("mcpToolSearch", "auto:5")
p.parent.mkdir(parents=True, exist_ok=True)
p.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
EOF
  echo "  profile ready: $dir"
}

mkdir -p "$ROOT"
for p in "${PROFILES[@]}"; do install_profile "$ROOT/$p" "$p"; done
[[ $ALSO_DEFAULT -eq 1 ]] && install_profile "$HOME/.claude" core

mkdir -p "$HOME/.claude/skill-vault/commands"
"$PY" "$KIT/scripts/vault.py" index >/dev/null
echo "  vault: $HOME/.claude/skill-vault"

RC="$HOME/.bashrc"; [[ -n "${ZSH_VERSION:-}" || "$(basename "${SHELL:-}")" == "zsh" ]] && RC="$HOME/.zshrc"
if ! grep -q "cc-context-kit launcher" "$RC" 2>/dev/null; then
cat >> "$RC" <<'EOF'

# --- cc-context-kit launcher (added by setup.sh) ---
cc() {
  local profile="${1:-core}"; shift || true
  local dir="$HOME/.claude-profiles/$profile"
  [[ -d "$dir" ]] || { echo "no profile '$profile' under ~/.claude-profiles" >&2; return 1; }
  CLAUDE_CONFIG_DIR="$dir" claude "$@"
}
# --- end cc-context-kit ---
EOF
  echo "  added cc() to $RC"
fi

cat <<EOF

Done. Next:
  1. source "$RC"                      # or open a new terminal
  2. $PY "$KIT/scripts/measure.py" snapshot before     # baseline on the DEFAULT config dir
  3. cc evals                           # first run per profile asks you to /login once
  4. inside each profile: claude plugin install <plugin>@<marketplace>   (see profiles/PLAN.md)
  5. $PY "$KIT/scripts/vault.py" plan --days 14     # then: apply
EOF
