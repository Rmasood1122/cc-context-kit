## Tier side-effect commands manual-only

Branch: `tier-manual-only` → open at https://github.com/Rmasood1122/commitproof/pull/new/tier-manual-only

### What changes
Three commands gain `disable-model-invocation: true` and leave the model's skill listing (≈163
fewer tokens on every turn). They still run as `/commitproof:<name>` and from the post-commit hook.

| command | bucket | why |
|---|---|---|
| receipt | manual-only | writes a signed receipt (the hook calls it, not the model) |
| receipt-init | manual-only | creates a signing key and a git hook |
| receipt-report | manual-only | writes report + badge files |

Unchanged and still model-invocable: `receipt-integrity` (knowledge skill), `ai-history` and
`verify-chain` (read-only).

### Verification
- `claude plugin validate .` ✔
- `pytest -q tests` ✔ 125 passed
- The PostToolUse hook is untouched; it never depended on model invocation of `receipt`.
