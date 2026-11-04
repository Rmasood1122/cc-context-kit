## Tier side-effect commands manual-only

Branch: `tier-manual-only` → open at https://github.com/Rmasood1122/eval-conductor/pull/new/tier-manual-only

### What changes
Five commands gain `disable-model-invocation: true` and leave the model's skill listing (≈245 fewer
tokens on every turn for every user of the plugin). They still run as `/eval-conductor:<name>`.

| command | bucket | why |
|---|---|---|
| conductor | manual-only | writes the 27-step ledger |
| eval-baseline | manual-only | runs the eval N times (cost) |
| eval-import | manual-only | writes `evals/candidate.json` |
| eval-prove | manual-only | runs tests, signs receipts |
| eval-seal | manual-only | commits the bar; the model must never re-seal on its own |

Unchanged and still model-invocable: `eval-gates`, `evidence-discipline` (knowledge skills),
`eval-explain`, `eval-verify`, `eval-gate`, and **`eval-init`** — the `installs-gate` eval's
`tool_used: Skill` grader requires the model to invoke it on natural phrasing.

### Verification
- `claude plugin validate .` ✔
- `pytest -q tests` ✔ 366 passed
- Reviewer: run `claude plugin eval .` — `installs-gate` must stay green; the five manual-only
  commands are not referenced by any grader.
- Known caveat: an open Claude Code issue reports the flag being ignored for plugin skills on some
  versions. If `/context` still lists these five after install, the plugin-level fallback is
  project scope; this change is still correct frontmatter.
