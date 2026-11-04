# Before / after: Claude Code's skill listing

Date: 2026-11-04 · Windows 11 · Claude Code 2.1.318 · Opus 5.5, 1M context · measured with
`scripts/measure.py` and `/context`; usage window 14 days from local transcripts
(`scripts/vault.py plan --days 14`).

**Result so far:** disabling seven marketplace plugins cut *their* share of the listing by 98% (kit
estimate). `/context` shows the real listing has not shrunk to that. It still holds 364 skills, it is
pinned at its 1% cap, and 300 of the 364 appear **by name only**. Nearly all of that weight comes from
plugins synced from claude.ai, which the first measurement never scanned. The claude.ai purge that
should fix this is still pending.

## The problem

Every enabled plugin's skill *descriptions* are injected into every session, before the first
message. The listing gets roughly 1% of the context window: ~2k tokens on a 200k window, ~10k on 1M.
When it doesn't fit, Claude Code shortens or drops descriptions, and the affected skills stop
triggering. Nothing errors; the skill just never fires.

## Baseline (before): marketplace plugins only

This scan covered `~\.claude\skills`, `~\.claude\commands` and `installed_plugins.json`. It did **not**
cover `~\.claude\plugins\synced\`, so it is not the whole listing.

| metric | value |
|---|---:|
| entries in the model listing | 54 |
| est. listing tokens | 5,143 |
| overflow factor (listing ÷ 2k budget, 200k window) | 2.57× |
| entries unused in the last 14 days | 51 of 54 (94%) |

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

No `/context` was taken before this change, so there is no ground truth for it.

## What changed: seven commands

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

- Six plugins were disabled at user scope. They stay installed: `claude plugin enable` brings one back,
  and `enable --scope project` brings it back for one repo only.
- eval-conductor moved from user scope to project scope in `eval-harness/`.
- proof-gate was kept (2 entries, ~80 tokens). Its Stop hook is the product.

## Result: kit estimate, marketplace plugins only

| metric | before | after | delta |
|---|---:|---:|---:|
| in model listing | 54 | 2 | −52 (−96%) |
| est. listing tokens | 5,143 | 82 | −5,061 (−98%) |
| overflow factor (2k budget) | 2.57 | 0.04 | −2.53 |

These numbers are accurate for the eight plugins above, and only for them. The next section shows the
whole listing.

## Ground truth: `/context` before the claude.ai purge

There were two fresh default sessions on Nov 4:

- 04:47: 58.1k tokens before the first message
- this write-up: 59.9k, the same 58.1k plus 1.8k of SessionStart hook output

| category | size | tokens |
|---|---:|---:|
| skills | 364 | 9.9k (1.0% of window: **at the cap**) |
| MCP tool names (schemas deferred) | 912 tools | 8.3k |
| MCP server instructions | | 9.0k |
| custom agents | 30, all from synced plugins | 4.3k |
| system tools + system prompt | | 25.5k (fixed) |
| memory files | 1 | 1.1k |
| messages at start (hook output) | | 1.8k |

Where the 364 skills come from:

- 327 from plugins: 325 from claude.ai-synced plugins, plus proof-gate's 2
- 18 built in
- 19 claude.ai skills

What it says:

- **The cap is binding, and descriptions are dropped, not just shortened.** The average is ~27 tokens
  per skill, but that average hides the split: 64 skills keep a description and **300 show `< 20`
  tokens, meaning only the name is left**. This is the silent failure the kit exists to prevent. The
  name-only skills include ones this machine's own SessionStart hooks tell the model to use
  (`turbocharge:build`, `turbocharge:review`, `arxitect:architect`).
- **Plugin and connector overhead is 31.5k tokens on every message**, before the user types: skills
  9.9k + MCP names 8.3k + server instructions 9.0k + agents 4.3k. Prompt caching makes it cheap, not
  free.
- **Disabling a marketplace plugin did not remove its synced copy.** eval-conductor is disabled as
  `@eval-conductor-marketplace` but still loads 9 skills as `eval-conductor@synced`.
- **Budget caveat.** The kit's default budget assumes a 200k window (2k). On a 1M window the cap is
  ~10k: pass `--context 1000000` or set `CC_CONTEXT_WINDOW`. The overflow factors in the first two
  tables are against 2k.

### Kit vs `/context`

Kit numbers are from `snapshot-after-context` (`--context 1000000`). The `/context` numbers are in that
file's `"manual"` block.

| | kit (fixed) | `/context` / CLI |
|---|---:|---:|
| synced plugins | 37 | 37 in `claude plugin list` (36 loaded; mlflow disabled) |
| plugin skills + commands in listing | 327 | 327 (364 − 18 built-in − 19 claude.ai skills) |
| plugin agents | 27 | 30 |
| skill listing tokens | 29.5k (full descriptions) | 9.9k (after truncation) |

The token rows measure different things. The kit estimates what the full descriptions would cost.
`/context` reports what is left after Claude Code truncates the listing to fit its cap. Together they
say the listing is about **3× over budget** on a 1M window. On a 200k window it would be about 15×.

## After the purge (synced plugins off, unused connectors disconnected)

_Pending: take the same `/context` in a fresh default session._ Target: skills well under 10k with no
`< 20` rows except deliberate manual-only skills, and MCP under ~5k.

## What did not work, and what was wrong

- **The 98% headline was wrong.** It came from a scan that skipped `plugins/synced` and was never
  checked against `/context`. When `/context` was finally run, it showed the listing still at its cap.
- **The first synced-plugin scan double-counted.** When a plugin re-syncs, claude.ai writes
  `<id>~g2`, `<id>~g3` and leaves the older folders on disk. The kit counted every generation: 466
  entries where there are 362. It now counts only the newest generation and skips `.staging`, and a
  test covers both. `claude plugin list` confirms the newest generation is the one that loads; for
  zizi-skills that is `~g3`.
- **The vault/router did nothing here.** None of the stale weight was in user-scope skills; all of it
  was plugin skills. Plugin skills live in `~/.claude/plugins` and cannot be moved as files, so the
  lever is disabling the plugin, not `vault.py apply`.
- **Checking out a tiering branch in a plugin's source clone changes nothing.** Claude Code loads the
  installed copy. Merge the branch, then run `claude plugin update NAME@MARKET`.
- **A user-scope plugin can be overridden per project.** The pattern is `disable` at user scope plus
  `enable --scope project` in one repo.
- **`run-steps.ps1` failed to parse on Windows PowerShell 5.1.** The file was BOM-less UTF-8 with em
  dashes, which PowerShell 5.1 reads as ANSI; the mangled text produced a smart quote that ended a string
  early. Fixed, and `tests/test_kit.py` now fails on any non-ASCII or BOM-less `.ps1`.

## Still open

- **The claude.ai purge.** In the 14-day window, 350 of the 354 listed entries went unused
  (`vault.py plan`). The largest by estimated tokens:
  - analytics-skills: 3.6k
  - sales: 3.4k
  - zizi-skills: 3.1k
  - aws-startup-advisor: 2.9k
  - sharedbrief (66 entries): 2.7k
  - honeycomb: 2.2k
  - hubspot-sales: 1.7k

  `claude plugin disable name@synced` writes `enabledPlugins["name@synced"]: false`, which is how
  mlflow is off today. Untested: whether that survives the next claude.ai sync. Turning a plugin off on
  claude.ai stops it at the source.
- **claude.ai plugins are not a separate system.** They sync into `~\.claude\plugins\synced\` and load in
  Claude Code too:
  - two SessionStart hooks error on every Windows startup
  - one plugin starts three MCP servers on the laptop, one of them an unpinned `uvx …@latest`
  - `claude mcp list` shows 79 servers configured and 56 dead: 41 never authenticated, 13 empty, 2 failed
- **MCP costs more than the skill listing:** 17.3k tokens, mostly claude.ai connectors. Toggle them per
  profile (`profiles/PLAN.md`).
- `tier-manual-only` branches on eval-conductor and commitproof are not merged. Merging them makes
  `eval-prove`, `eval-seal`, `eval-import`, `eval-baseline`, `conductor` (and `receipt*`) manual-only,
  so even where eval-conductor is enabled it costs about half.
- Kit discovery gaps:
  - agents laid out as `agents/<name>/AGENT.md` are not found (3 missing, all searchfit-seo)
  - skill folders declared in `plugin.json` `"skills": [...]` are not found (mlflow has 10 of these;
    no effect while mlflow is disabled)
  - `--context` placed before the subcommand is silently ignored

## Reproduce

```powershell
python scripts\measure.py snapshot before --context 1000000   # flags go AFTER the subcommand
python scripts\vault.py --days 14 plan                         # which plugins carry the stale weight
# disable / project-scope what it names
python scripts\measure.py snapshot after --context 1000000
python scripts\measure.py compare before after
```
Run `/context` in a fresh default session before and after. It is the ground truth, and this write-up
went wrong by skipping it.
