# Before / after: cutting Claude Code's always-loaded skill listing by 98%

Date: 2026-11-04 · Windows 11, Claude Code (version: _pending_) · measured with `scripts/measure.py`,
usage window 14 days from local transcripts (`scripts/vault.py plan --days 14`).

## The problem

Every installed plugin's skill *descriptions* are injected into every session, before the first
message. The listing has a budget of roughly 1% of the context window (~2k tokens on 200k). Past
that, Claude Code shortens or drops descriptions and skills stop triggering — silently. Nothing
errors; the skill just never fires.

## Baseline (before)

| metric | value |
|---|---:|
| entries in the model listing | 54 |
| est. listing tokens | 5,143 |
| overflow factor (listing ÷ budget) | 2.57× |
| entries unused in the last 14 days | 51 of 54 (94%) |

Where the stale weight came from — all of it plugin-scope, none of it user skills:

| plugin | stale entries | est. tokens |
|---|---:|---:|
| plugin-dev@claude-plugins-official | 11 | ~1,700 |
| pr-review-toolkit@claude-plugins-official | 7 | ~1,400 |
| superpowers@claude-plugins-official | 14 | ~690 |
| eval-conductor@eval-conductor-marketplace | 9 of 12 | ~640 |
| hookify@claude-plugins-official | 6 | ~240 |
| skill-creator@claude-plugins-official | 1 | ~90 |
| proof-gate@proof-gate | 2 | ~80 |
| frontend-design@anthropic-plugin-directory | 1 | ~60 |

## What changed — seven commands

```powershell
claude plugin disable plugin-dev@claude-plugins-official
claude plugin disable pr-review-toolkit@claude-plugins-official
claude plugin disable superpowers@claude-plugins-official
claude plugin disable hookify@claude-plugins-official
claude plugin disable skill-creator@claude-plugins-official
claude plugin disable frontend-design@anthropic-plugin-directory
claude plugin disable eval-conductor@eval-conductor-marketplace
# then, inside the one repo that actually runs the gate:
claude plugin enable eval-conductor@eval-conductor-marketplace --scope project
```

- Six plugins disabled at user scope. They are still installed; `claude plugin enable` brings any
  one back, and `enable --scope project` brings it back for one repo only.
- eval-conductor: 3 of its 12 skills were in use, so it moved from user scope to project scope in
  `eval-harness/`. Zero cost everywhere else.
- Kept: proof-gate (2 entries, ~80 tokens). Its Stop hook is the product; the listing cost is noise.

## Result (after)

| metric | before | after | delta |
|---|---:|---:|---:|
| entries discovered on disk | 55 | 55 | 0 |
| in model listing | 54 | 2 | −52 (−96%) |
| est. listing tokens | 5,143 | 82 | −5,061 (−98%) |
| overflow factor | 2.57 | 0.04 | −2.53 |

The table above is the kit's estimate of the **installed-only** view. It was wrong — see the next section.

## Ground truth: `/context`, before the claude.ai purge (Nov 4, 04:47)

Model Opus 5.5, 1M-token window. Fixed overhead before the first message: **58.1k tokens** (5.8%).

| category | size | tokens |
|---|---:|---:|
| Skills | 364 skills | 9.9k (1.0% of window) |
| MCP tools (names only, deferred) | 912 tools | 8.3k |
| MCP server instructions | — | 9.0k |
| Custom agents | 30 agents | 4.3k |
| System tools | — | 21.1k |
| System prompt | — | 4.4k |
| Memory files | 1 | 1.1k |

What it says:
- 364 skills, not 54. The other ~310 are the 35 plugins synced from claude.ai plus Anthropic's built-ins.
  The "2 entries / 82 tokens" after-state counted the installed-only view and missed all of it.
- Skills sit at exactly 1.0% of the window: ~27 tokens per description. A normal description is 40–60.
  The cap is binding, so descriptions are being shortened — the silent-failure mode this kit exists for.
- Plugin + connector overhead per message, before the user types: skills 9.9k + MCP names 8.3k +
  server instructions 9.0k + agents 4.3k = **31.5k tokens**. Prompt caching makes it cheap, not free,
  and none of it is read by the model with any care.
- Budget caveat: the kit's default budget assumes a 200k window (2.0k). On a 1M window the cap is ~10k,
  so pass `--context 1000000` (or set `CC_CONTEXT_WINDOW`); the overflow factors in the first table are
  against 2k and overstate overflow for this model.

After the purge (35 synced plugins off, unused connectors disconnected): _pending — same `/context`._

## What did not work, and what was wrong

- **The vault/router did nothing here.** Zero user-scope entries were stale; 100% of the weight was
  plugin skills, which live in `~/.claude/plugins` and cannot be moved as files. The lever was
  `claude plugin disable`, not file moves. If your stale weight is in `~/.claude/skills` or
  `~/.claude/commands`, `vault.py apply` is the lever instead.
- **Checking out a tiering branch in a plugin's source clone changes nothing.** The installed copy
  is what gets measured. Merge the branch, then `claude plugin update NAME@MARKET`. The original
  runbook step implied otherwise; the README now says this.
- **A user-scope plugin can be overridden per project.** `disable` at user scope plus `enable
  --scope project` in one repo is the pattern. The first README draft claimed the opposite.
- **`run-steps.ps1` failed to parse on Windows PowerShell 5.1** — BOM-less UTF-8 with em-dashes is
  read as ANSI, and the resulting smart quote ends a string early. Fixed; `tests/test_kit.py` now
  fails if any `.ps1` is non-ASCII or BOM-less.

## Still open

- `tier-manual-only` branches on eval-conductor and commitproof: not merged. Merging them makes
  `eval-prove`, `eval-seal`, `eval-import`, `eval-baseline`, `conductor` (and `receipt*`) manual-only,
  so even where eval-conductor is enabled it costs ~half.
- **claude.ai plugins are not a separate system.** They sync into `~\.claude\plugins\synced\` and load
  in Claude Code too: 35 of 36 loaded, two SessionStart hooks erroring on every Windows startup, three
  MCP servers (one unpinned `uvx …@latest`) started on the laptop by one of them. `claude mcp list`:
  79 servers configured, 56 dead (41 never authenticated, 13 empty, 2 failed). The first kit version did
  not scan the synced folder; fixed (`name@synced` entries).

## Reproduce

```powershell
python scripts\measure.py snapshot before
python scripts\vault.py plan --days 14          # tells you which plugins carry the stale weight
# disable / project-scope what it names
python scripts\measure.py snapshot after
python scripts\measure.py compare before after
```
Confirm with `/context` in a fresh default session before and after.
