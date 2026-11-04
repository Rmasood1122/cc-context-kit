# Tiering plan: commitproof

Listing cost now ≈ 422 tokens/turn → after ≈ 259 tokens/turn (-163 tokens).

| skill | kind | bucket | est tok | why |
|---|---|---|---:|---|
| receipt-integrity | skill | **always-on** | 153 | knowledge skill (description starts with 'Use when') |
| ai-history | command | **auto** | 55 | forced --auto |
| verify-chain | command | **auto** | 51 | forced --auto |
| receipt | command | **manual-only** | 46 | forced --manual |
| receipt-init | command | **manual-only** | 62 | forced --manual |
| receipt-report | command | **manual-only** | 55 | forced --manual |

Apply with: `python scripts/tier.py apply <plugin-root>` (adds `disable-model-invocation: true` to manual-only entries). Verify with `/context` and `claude plugin eval .` — note that an open Claude Code issue reports the flag being ignored for *plugin* skills on some versions; if `/context` still shows them, project-scope the plugin instead.
