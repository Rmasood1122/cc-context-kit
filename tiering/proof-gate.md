# Tiering plan: proof-gate

Listing cost now ≈ 82 tokens/turn → after ≈ 82 tokens/turn (+0 tokens).

| skill | kind | bucket | est tok | why |
|---|---|---|---:|---|
| proof-gate | skill | **always-on** | 53 | knowledge skill (description starts with 'Use when') |
| proof | command | **auto** | 29 | read-only wording, no side-effect verbs |

Apply with: `python scripts/tier.py apply <plugin-root>` (adds `disable-model-invocation: true` to manual-only entries). Verify with `/context` and `claude plugin eval .` — note that an open Claude Code issue reports the flag being ignored for *plugin* skills on some versions; if `/context` still shows them, project-scope the plugin instead.
