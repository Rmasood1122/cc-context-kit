<#
.SYNOPSIS
  cc-context-kit setup for Windows PowerShell.
  Creates the five Claude Code profiles under ~\.claude-profiles, installs the router
  skill, wires the two hooks, creates the skill vault, and defines the `cc` launcher.

.USAGE
  powershell -ExecutionPolicy Bypass -File .\setup.ps1
  powershell -ExecutionPolicy Bypass -File .\setup.ps1 -AlsoDefault   # router+hooks into ~\.claude too
#>
param(
  [string]$Root = (Join-Path $HOME ".claude-profiles"),
  [string[]]$Profiles = @("core", "evals", "fde", "gtm", "build"),
  [switch]$AlsoDefault
)
$ErrorActionPreference = "Stop"
$Kit = $PSScriptRoot
$KitFwd = $Kit -replace '\\', '/'

# 1. Python check (hooks and scripts need 3.8+)
$py = $null
foreach ($cand in @("python", "py")) {
  try { $v = & $cand -c "import sys;print(sys.version_info>=(3,8))" 2>$null; if ($v -eq "True") { $py = $cand; break } } catch {}
}
if (-not $py) { Write-Error "Python 3.8+ not found on PATH (tried python, py)."; exit 1 }

# 2. Hooks block with absolute kit path
$hooksJson = (Get-Content (Join-Path $Kit "hooks.json") -Raw) -replace '__KIT__', $KitFwd
$hooks = ($hooksJson | ConvertFrom-Json).hooks
if ($py -eq "py") {
  foreach ($ev in @("SessionStart","SessionEnd")) { foreach ($h in $hooks.$ev[0].hooks) { $h.command = $h.command -replace '^python ', 'py -3 ' } }
}

function Install-Profile([string]$dir, [string]$name) {
  New-Item -ItemType Directory -Force -Path $dir | Out-Null
  $settingsPath = Join-Path $dir "settings.json"
  $template = Join-Path $Kit "profiles\$name\settings.json"
  if (Test-Path $settingsPath) { $cfg = Get-Content $settingsPath -Raw | ConvertFrom-Json }
  elseif (Test-Path $template) { $cfg = Get-Content $template -Raw | ConvertFrom-Json }
  else { $cfg = [pscustomobject]@{ '$schema' = "https://json.schemastore.org/claude-code-settings.json"; mcpToolSearch = "auto:5"; enabledPlugins = @{} } }
  if (-not ($cfg.PSObject.Properties.Name -contains "hooks")) { $cfg | Add-Member -NotePropertyName hooks -NotePropertyValue ([pscustomobject]@{}) }
  $cfg.hooks | Add-Member -Force -NotePropertyName SessionStart -NotePropertyValue $hooks.SessionStart
  $cfg.hooks | Add-Member -Force -NotePropertyName SessionEnd   -NotePropertyValue $hooks.SessionEnd
  if (-not ($cfg.PSObject.Properties.Name -contains "mcpToolSearch")) { $cfg | Add-Member -NotePropertyName mcpToolSearch -NotePropertyValue "auto:5" }
  ($cfg | ConvertTo-Json -Depth 12) | Set-Content -Encoding UTF8 $settingsPath
  # router skill
  $routerDst = Join-Path $dir "skills\router"
  New-Item -ItemType Directory -Force -Path $routerDst | Out-Null
  Copy-Item (Join-Path $Kit "router\SKILL.md") (Join-Path $routerDst "SKILL.md") -Force
  Write-Host "  profile ready: $dir"
}

# 3. Profiles
New-Item -ItemType Directory -Force -Path $Root | Out-Null
foreach ($p in $Profiles) { Install-Profile (Join-Path $Root $p) $p }
if ($AlsoDefault) { Install-Profile (Join-Path $HOME ".claude") "core" }

# 4. Vault + index
$vault = Join-Path $HOME ".claude\skill-vault"
New-Item -ItemType Directory -Force -Path (Join-Path $vault "commands") | Out-Null
& $py (Join-Path $Kit "scripts\vault.py") index | Out-Null
Write-Host "  vault: $vault"

# 5. `cc` launcher in the PowerShell profile
$fn = @"

# --- cc-context-kit launcher (added by setup.ps1) ---
function cc {
  param([string]`$Profile = "core", [Parameter(ValueFromRemainingArguments = `$true)][string[]]`$Rest)
  `$env:CLAUDE_CONFIG_DIR = Join-Path `$HOME ".claude-profiles\`$Profile"
  if (-not (Test-Path `$env:CLAUDE_CONFIG_DIR)) { Write-Warning "no profile '`$Profile' under ~\.claude-profiles"; return }
  & claude @Rest
  Remove-Item Env:CLAUDE_CONFIG_DIR -ErrorAction SilentlyContinue
}
# --- end cc-context-kit ---
"@
if (-not (Test-Path $PROFILE)) { New-Item -ItemType File -Force -Path $PROFILE | Out-Null }
if (-not (Select-String -Path $PROFILE -Pattern "cc-context-kit launcher" -Quiet)) { Add-Content -Path $PROFILE -Value $fn; Write-Host "  added cc() to $PROFILE" }

Write-Host ""
Write-Host "Done. Next:"
Write-Host "  1. . `$PROFILE              # reload shell, or open a new terminal"
Write-Host "  2. $py `"$Kit\scripts\measure.py`" snapshot before   # baseline on the DEFAULT config dir"
Write-Host "  3. cc evals                 # first run per profile asks you to /login once"
Write-Host "  4. inside each profile: claude plugin install <plugin>@<marketplace>  (see profiles\PLAN.md)"
Write-Host "  5. $py `"$Kit\scripts\vault.py`" plan --days 14   # then apply"
