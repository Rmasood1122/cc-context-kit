# cc-context-kit

Keep Claude Code's always-loaded context small: **measure → profiles → tier → vault/router → enforce**.
Stdlib Python 3.8+, Windows/macOS/Linux, no network, nothing phones home.

Why: every skill's *description* loads at session start and the listing gets ~1% of the context
window. Past that, Claude Code drops or shortens descriptions and skills stop triggering silently.
A skill with `disable-model-invocation: true` is left out of the listing entirely (zero cost until you
run `/name`). MCP tool schemas are already deferred by tool search; their *names* still cost ~15 tokens each.

```
cc-context-kit/
  setup.ps1 / setup.sh        create profiles, install router, wire hooks, define `cc`
  scripts/measure.py          estimate listing cost; snapshot/compare before→after
  scripts/vault.py            usage-based stale detection; move to vault; index.md generator
  scripts/tier.py             four-bucket tiering; applies disable-model-invocation (or writes a patch)
  scripts/prune.py            disable every plugin except --keep, via the claude CLI; records + rollback
  scripts/hooks/              SessionStart (1 line) + SessionEnd (silent log)
  router/SKILL.md             the one always-on skill that loads vaulted skills on demand
  profiles/                   core · evals · fde · gtm · build settings + PLAN.md
  project-templates/          .claude/settings.json, .mcp.json, CLAUDE.md snippet for your repos
  tiering/                    plans + git patches for eval-conductor, commitproof, proof-gate
  tests/                      pytest (14 tests, unit + end-to-end)
```

## One command for all five steps
```powershell
powershell -ExecutionPolicy Bypass -File .\run-steps.ps1 -Repos "$HOME\code"     # or: bash run-steps.sh --repos ~/code
```
It runs setup, takes the `before` snapshot, asks you for the three in-app numbers, checks out the
`tier-manual-only` branches in your two plugin repos (and runs `claude plugin eval .` unless `-SkipEval`),
shows the vault plan and asks before applying, then writes `before-after.md`. Each step is also
runnable alone, below.

## The five steps

### 1. Baseline (tonight)
```powershell
python scripts\measure.py snapshot before          # on your DEFAULT ~\.claude
```
Then in a Claude Code session: `/context`, `/doctor`, `/skill-doctor`. Write the numbers into the
`"manual"` block of `~\.claude\context-kit\snapshot-before.json`. Those three are the ground truth;
the script's estimate is what makes the comparison reproducible.

### 2. Profiles + project scope
```powershell
powershell -ExecutionPolicy Bypass -File .\setup.ps1      # or: bash setup.sh
. $PROFILE                                                 # reload shell
cc evals                                                   # first run per profile: /login once
```
`profiles/PLAN.md` says which plugins/MCP go in which profile. Inside each profile, install only
that profile's plugins (`claude plugin install name@marketplace`). For your three repos, copy
`project-templates/.claude/settings.json` and `.mcp.json` into `eval-harness/`, `proof-gate/`,
`commitproof/` and edit the plugin keys to match `claude plugin list`. Project and local scope
override user scope: `claude plugin disable NAME@MARKET` at user scope, then `claude plugin enable
NAME@MARKET --scope project` inside each repo that needs it writes an override into that repo's
`.claude/settings.json` (per the current plugin CLI reference). Branch checkouts in a plugin's source
clone do not change the installed copy; run `claude plugin update NAME@MARKET` after merging.

### 3. Tier your plugins
Already done and pushed as branch `tier-manual-only` on both repos (PR text in `tiering/PR-*.md`):
- https://github.com/Rmasood1122/eval-conductor/pull/new/tier-manual-only
- https://github.com/Rmasood1122/commitproof/pull/new/tier-manual-only

To apply by hand instead:
```powershell
cd path\to\eval-conductor
git checkout -b tier-manual-only
git apply path\to\cc-context-kit\tiering\patches\eval-conductor.patch
claude plugin eval .       # installs-gate must still pass: eval-init stays model-invocable
```
Same for `commitproof.patch`. proof-gate needs no change. For any other plugin or skills dir:
`python scripts\tier.py plan <root>` then `apply`.

Buckets: **always-on** (knowledge "Use when…" skills) · **auto** (read-only commands) ·
**manual-only** (`disable-model-invocation: true`: init, seal, prove, baseline, import, conductor,
receipt, receipt-init, receipt-report) · **fork** (`context: fork`, suggested only).

### 4. Router + vault
`setup` installs the `router` skill into every profile and creates `~\.claude\skill-vault\`.
```powershell
python scripts\vault.py usage              # last-used date per skill, from your transcripts
python scripts\vault.py plan --days 14     # what would move and what it saves
python scripts\vault.py apply --days 14    # moves user skills/commands; regenerates index.md
```
Plugin skills can't be moved: `plan` names the plugin and tells you to disable or project-scope it;
`--extract-plugins` copies the stale skill folders into the vault so the router can still load them
after you disable the plugin. `vault.py restore NAME` brings one back.

### 5. Re-measure, publish
```powershell
python scripts\measure.py snapshot after
python scripts\measure.py compare before after     # markdown table, paste into the write-up
```
The SessionEnd hook keeps appending to `~\.claude\context-kit\usage.jsonl`, so the trend line is free.
Worked example with real numbers: [BEFORE-AFTER.md](BEFORE-AFTER.md). The estimate covering marketplace plugins
only showed 54 entries / 5.1k tokens → 2 / 82. `/context` then showed 364 skills still pinned at the 1% cap,
because of claude.ai-synced plugins. Always confirm with `/context`.

### 6. Prune — everything off except what you name, reversibly
```powershell
python scripts\prune.py plan  --keep hubspot-sales,proof-gate,security-guidance
python scripts\prune.py apply --keep hubspot-sales,proof-gate,security-guidance
python scripts\prune.py rollback                                  # undo the last apply
```
`plan` reads `claude plugin list --json` (installed at any scope plus `name@synced` plugins from claude.ai),
prints what would be disabled with the listing tokens each one costs, and changes nothing. `apply` runs
`claude plugin disable` per id, records the ids in `~\.claude\context-kit\prune-<ts>.json`, re-lists to
verify, and refuses an empty keep list. Nothing is uninstalled; `rollback` re-enables the recorded set.
Keep entries are bare names (any marketplace) or full ids. Connectors synced from claude.ai are not
plugins and stay until you disconnect them there.

## Caveats you should know
- An open Claude Code issue reports `disable-model-invocation` being **ignored for plugin skills** on
  some versions. After applying patches, confirm with `/context`; if the entries still show, the
  fallback is project scope for that plugin.
- Each profile is a separate login and a separate plugin store. That's the point (isolation), but it
  means installing a plugin in `evals` doesn't put it in `build`.
- `.agents/skills` (from `npx skills add`) is reported as "possibly loaded", not counted — whether
  Claude Code reads it depends on version and location.
- Plugins you enable on claude.ai are **synced into Claude Code** (`~\.claude\plugins\synced\`) and load
  there too: skills, hooks and MCP servers. `measure.py` counts them as `name@synced`; turn one off with
  `claude plugin disable name@synced`, or disable it on claude.ai so it stops syncing.
- The budget is 1% of the context window and defaults to a 200k window (2k). On a 1M-window model pass
  `--context 1000000` or set `CC_CONTEXT_WINDOW`; `/context` shows Skills pinned at 1.0% when the cap binds.
- Token numbers are estimates (chars/4 + overhead). `/context` wins.

## Tests
```
python -m pytest -q tests
```
