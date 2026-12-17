<#
.SYNOPSIS
    Register the Synmory memory host as a startup task (documented equivalent
    supervisor for Phase 1.0).

.DESCRIPTION
    Phase 1.0 does not ship a native Windows service wrapper. This task
    starts `synmory host` at boot under the SYSTEM account, with restart on
    failure, so recovery and a heartbeat exist without an interactive login.
    It does NOT serve MCP: each MCP client launches its own stdio server
    process against the same WAL database.

    PREFERRED: `synmory install-supervisor` (or the guided offer inside
    `synmory install-engine`). It registers this same task behind an explicit
    owner-consent prompt, elevates via UAC (which the owner answers), uses the
    resolved interpreter (works without a repo checkout), and verifies the
    result. This script remains the manual fallback for a repo checkout.

    This script changes machine state. It refuses to run unless the operator
    passes -ConfirmMachineChange. It must be run in an elevated shell, by
    the owner, while present at the machine.

.PARAMETER DataDir
    The owner-selected persistent data directory.

.PARAMETER Repo
    The Synmory installation directory (defaults to two levels above this file).
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)][string]$DataDir,
    [string]$Repo = (Split-Path -Parent (Split-Path -Parent $PSScriptRoot)),
    [switch]$ConfirmMachineChange
)

$ErrorActionPreference = "Stop"

if (-not $ConfirmMachineChange) {
    throw "Refusing to change machine state. Re-run with -ConfirmMachineChange after reviewing this script."
}
if (-not (Test-Path (Join-Path $Repo "src\synmory\__main__.py"))) {
    throw "Repo path does not look like a Synmory checkout: $Repo"
}
$python = Join-Path $Repo ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) {
    throw "Python venv not found at $python; create it first (docs/install.md)."
}
if (-not (Test-Path $DataDir)) {
    throw "Data directory does not exist: $DataDir. Run 'synmory init' first."
}

$taskName = "Synmory Memory Host"
$argument = "-m synmory host --data-dir `"$DataDir`""

$action = New-ScheduledTaskAction -Execute $python -Argument $argument -WorkingDirectory $Repo
$trigger = New-ScheduledTaskTrigger -AtStartup
$principal = New-ScheduledTaskPrincipal -UserId "SYSTEM" -LogonType ServiceAccount -RunLevel Highest
$settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -RestartCount 3 `
    -RestartInterval (New-TimeSpan -Minutes 1) `
    -ExecutionTimeLimit ([TimeSpan]::Zero)

Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $trigger `
    -Principal $principal -Settings $settings -Force | Out-Null

# Dual mutual watchdog pair: Watchdog A runs in the foreground (restart on
# failure); it spawns Watchdog B and the managed MCP server, and B restarts
# A if it dies. A fresh stop.sentinel ends both without respawning.
$watchdogTask = "Synmory Watchdog A"
$watchdogArgument = "-m synmory dual-watchdog --role a --data-dir `"$DataDir`""
$watchdogAction = New-ScheduledTaskAction -Execute $python -Argument $watchdogArgument -WorkingDirectory $Repo
Register-ScheduledTask -TaskName $watchdogTask -Action $watchdogAction -Trigger $trigger `
    -Principal $principal -Settings $settings -Force | Out-Null

Write-Host "Registered startup tasks '$taskName' and '$watchdogTask' for $DataDir"
Write-Host "Verification is still required: reboot, then run 'synmory status' and check diagnostics/host.json."
