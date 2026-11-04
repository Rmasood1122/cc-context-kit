# Profile plan — what lives where

Each profile is a separate Claude Code config dir (`CLAUDE_CONFIG_DIR`). It has its own
`settings.json`, `plugins/`, `skills/`, hooks and MCP servers. Launch with `cc <profile>`.
First launch of each profile asks you to `/login` once — that is expected.

Targets per profile: **≤ 10 listed skills, ≤ 3 MCP servers, listing ≤ 2k est. tokens.**
Everything else is reachable through the `router` skill + vault, or by `cc <other-profile>`.

| Profile | Purpose | Claude Code plugins (install here, `--scope user` inside this profile) | MCP servers | Always-on skills |
|---|---|---|---|---|
| **core** | Research, writing, chat, anything not below | — | github | router, docs/office skills (Anthropic built-ins) |
| **evals** | eval-harness, AppealForge, Proof Gate, eval write-ups | `eval-conductor`, `proof-gate`, `commitproof`, Hamel/Shreya `evals-skills` (as user skills), `promptfoo` | github, mlflow (only in MLflow repos via `.mcp.json`) | router, eval-gates, evidence-discipline, proof-gate, receipt-integrity |
| **fde** | Client/pilot work, discovery, scoping, integration | `agent-engineering`, `review-council`, `security-guidance`, `context7`, FDEstack (user skills) | github, context7 | router, fdestack `/customer-context` … `/engagement-retro` |
| **gtm** | Pipeline, outbound, calls, CRM | Anthropic `sales`, `hubspot-sales` | hubspot, apollo (gmail/calendar per chat) | router, sales:pipeline-review, call-prep, weekly-wrap |
| **build** | Shipping code on your own products | ONE workflow (`agent-engineering` **or** turbocharge), `review-council`, `security-guidance`, `plugin-dev`, `skill-creator` | github, (vercel/render per project via `.mcp.json`) | router, sdlc-tracks |

## Claude.ai (web/desktop) plugins — the account-level set
These are toggled in claude.ai, not in a profile. Recommended end state from the audit:

Keep: eval-conductor, titan-receipts/CommitProof, cairn-verify, cairn-signals, agent-engineering,
review-council, sales, hubspot-sales, data, product-management, cowork-plugin-management, GitHub.

Disable: turbocharge (hook overrides every session), zizi-skills, audit-project, code-review-harness,
project-review, arxitect, learn, learning-tutor, pitch-deck-advisor, brouky, SharedBrief (enable per chat),
hunter, searchfit-seo, aws-startup-advisor, analytics-skills, marketing, design, cairn-memory,
repoaccess, postiz.

Connectors always-on: GitHub, Google Drive, Google Calendar. Per chat: Gmail, Slack, Apollo, Lusha,
HubSpot, Vercel, Render, Airtable, Notion, UptimeRobot, Semrush, Firecrawl. Fix or remove:
Zia Tutor AI, Agent Factory (needs_reconnect), Ahrefs, Docusign (connect_incomplete).

## Project scope (inside your three plugin repos)
`project-templates/.claude/settings.json` enables only what that repo needs; `.mcp.json`
declares the one MCP server it needs. Copy both into `eval-harness/`, `proof-gate/`,
`commitproof/` and edit the plugin keys to match `claude plugin list`.

## Why not one profile with everything?
The skill listing gets ~1% of the context window. Past that, Claude Code drops or shortens
descriptions, so skills stop triggering silently — the cost is accuracy, not just tokens.
