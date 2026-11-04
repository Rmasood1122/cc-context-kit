---
name: router
description: Loads vaulted skills on demand so they cost no context until needed. Use when a request mentions a workflow that is not in the current skill list — evals, release gates, receipts, outbound, cold email, prospecting, CRM, fundraising, pitch decks, SEO, MLflow, Honeycomb, OpenTelemetry, AWS, Stripe, code review, security audit, docs, ADRs, pricing, customer discovery — or when the user says "load the X skill", "do you have a skill for", or names a slash command that is not available.
---

# Router — load one vaulted skill, then follow it

The vault index is at `~/.claude/skill-vault/index.md` (or `$CC_SKILL_VAULT/index.md`).
Vaulted skills are complete SKILL.md folders (or command .md files) that were moved out
of the always-loaded listing. They are not disabled — they are lazy.

## Procedure

1. **Grep the index, don't read it whole.** Pick 2–4 nouns from the request and run
   `Grep` on the index file with them (case-insensitive). The index is one row per
   skill: `| name | triggers | path |`.
2. **Load at most two.** `Read` the matching `SKILL.md` (or command `.md`). Load a
   second only if the first clearly covers less than half the request. Never load
   three in one task — ask the user to pick instead.
3. **Follow the loaded skill exactly** as if it were listed normally, including its
   `references/` files, but open those only when the skill tells you to.
4. **Argument hints:** a vaulted command's `argument-hint` tells you the flags; pass the
   user's words through unchanged.
5. **No match → say so.** Reply "no vaulted skill matches <nouns>; the listed skills
   are <two closest>" and proceed without improvising a workflow that a skill would own.

## Rules

- Loading a skill is cheap; loading five is the bloat this router exists to prevent.
- Never copy a vaulted skill back into `~/.claude/skills` on your own; the user runs
  `vault.py restore NAME` when something becomes a daily tool again.
- If the index is missing or empty, tell the user to run `python scripts/vault.py index`.
