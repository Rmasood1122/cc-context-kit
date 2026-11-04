<#
.SYNOPSIS
  One-command runbook for the five steps (Windows PowerShell).

  powershell -ExecutionPolicy Bypass -File .\run-steps.ps1 -Repos "$HOME\code"
      -Repos     folder that contains your eval-conductor and commitproof clones (prompted if missing)
      -SkipEval  skip `claude plugin eval .` (it calls the model and uses plan credits, ~10 min)
      -Days 14   stale threshold for the vault

  Pauses are deliberate: it asks before applying anything that moves files.
#>
param(
  [string]$Repos = "",
  [switch]$SkipEval,
  [int]$Days = 14
)
$ErrorActionPreference = "Stop"
$Kit = $PSScriptRoot
Set-Location $Kit

function Step($n, $t) { Write-Host ""; Write-Host "== Step $n — $t" -ForegroundColor Cyan }
function Py { param([Parameter(ValueFromRemainingArguments)]$a) & python @a }
try { $null = & python -c "import sys;sys.exit(sys.version_info<(3,8))" } catch { Write-Error "Python 3.8+ required on PATH as `python`"; exit 1 }

Step 0 "setup profiles, router, hooks, vault, cc launcher"
& powershell -ExecutionPolicy Bypass -File (Join-Path $Kit "setup.ps1")

Step 1 "baseline on the DEFAULT ~\.claude"
Remove-Item Env:CLAUDE_CONFIG_DIR -ErrorAction SilentlyContinue
Py scripts\measure.py snapshot before
Write-Host ""
Write-Host "Now open ANOTHER terminal, run `claude` (default profile) and type:  /context   /doctor   /skill-doctor" -ForegroundColor Yellow
Write-Host "Enter the numbers here (press Enter to skip any):"
$vals = @{}
foreach ($k in @("/context_total_tokens", "/context_skills_tokens", "/context_mcp_tokens", "/doctor_listing_estimate", "/skill-doctor_unused")) {
  $v = Read-Host "  $k"
  if ($v -match '^\d+$') { $vals[$k] = [int]$v }
}
if ($vals.Count -gt 0) {
  $snap = Join-Path $HOME ".claude\context-kit\snapshot-before.json"
  $j = Get-Content $snap -Raw | ConvertFrom-Json
  foreach ($k in $vals.Keys) { $j.manual.$k = $vals[$k] }
  ($j | ConvertTo-Json -Depth 20) | Set-Content -Encoding UTF8 $snap
  Write-Host "  recorded into snapshot-before.json"
}

Step 2 "tiering branches in your plugin repos"
if (-not $Repos) { $Repos = Read-Host "Folder containing eval-conductor and commitproof clones (blank = skip)" }
if ($Repos) {
  foreach ($r in @("eval-conductor", "commitproof")) {
    $path = Join-Path $Repos $r
    if (-not (Test-Path (Join-Path $path ".git"))) { Write-Warning "  $path not found — git clone https://github.com/Rmasood1122/$r there and re-run"; continue }
    Push-Location $path
    git fetch -q origin
    git checkout -q tier-manual-only 2>$null
    if ($LASTEXITCODE -ne 0) { git checkout -q -b tier-manual-only origin/tier-manual-only }
    Write-Host "  $r on branch tier-manual-only ($(git rev-parse --short HEAD))"
    if ($r -eq "eval-conductor" -and -not $SkipEval) {
      Write-Host "  running: claude plugin eval .   (installs-gate must stay green)" -ForegroundColor Yellow
      claude plugin eval .
    }
    Pop-Location
  }
}

Step 3 "vault plan ($Days days)"
Remove-Item Env:CLAUDE_CONFIG_DIR -ErrorAction SilentlyContinue
Py scripts\vault.py plan --days $Days
$go = Read-Host "Apply (moves stale USER skills/commands into ~\.claude\skill-vault)? [y/N]"
if ($go -match '^[Yy]') { Py scripts\vault.py apply --days $Days } else { Write-Host "  skipped apply" }

Step 4 "re-measure"
Py scripts\measure.py snapshot after
$table = (Py scripts\measure.py compare before after) -join "`n"
$out = Join-Path $Kit "before-after.md"
$table | Set-Content -Encoding UTF8 $out
Write-Host ""
Write-Host $table
Write-Host ""
Write-Host "Saved $out — paste it into the write-up / next chat." -ForegroundColor Green
Write-Host "Remaining by hand: claude.ai plugin/connector toggles (profiles\PLAN.md), and `cc <profile>` + plugin installs per profile."
