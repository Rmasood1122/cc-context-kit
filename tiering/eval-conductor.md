# Tiering plan: eval-conductor

Listing cost now ≈ 741 tokens/turn → after ≈ 496 tokens/turn (-245 tokens).

Eval-protected (must stay model-invocable): eval-gates, eval-init

| skill | kind | bucket | est tok | why |
|---|---|---|---:|---|
| eval-gates | skill | **always-on** | 167 | knowledge skill (description starts with 'Use when') |
| evidence-discipline | skill | **always-on** | 134 | knowledge skill (description starts with 'Use when') |
| eval-explain | command | **auto** | 52 | read-only wording, no side-effect verbs |
| eval-gate | command | **auto** | 46 | forced --auto |
| eval-init | command | **auto** | 50 | eval grader requires model invocation of 'eval-init' (use --force to override) |
| eval-verify | command | **auto** | 47 | read-only wording, no side-effect verbs |
| conductor | command | **manual-only** | 51 | forced --manual |
| eval-baseline | command | **manual-only** | 49 | forced --manual |
| eval-import | command | **manual-only** | 45 | forced --manual |
| eval-prove | command | **manual-only** | 48 | forced --manual |
| eval-seal | command | **manual-only** | 52 | forced --manual |

Apply with: `python scripts/tier.py apply <plugin-root>` (adds `disable-model-invocation: true` to manual-only entries). Verify with `/context` and `claude plugin eval .` — note that an open Claude Code issue reports the flag being ignored for *plugin* skills on some versions; if `/context` still shows them, project-scope the plugin instead.
