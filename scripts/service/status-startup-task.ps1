<#
.SYNOPSIS
    Read-only status of the Synmory startup task and host heartbeat.
#>
[CmdletBinding()]
param(
    [string]$DataDir = $env:SYNMORY_DATA_DIR
)

$ErrorActionPreference = "Stop"
$taskName = "Synmory Memory Host"

$task = Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
if ($null -eq $task) {
    Write-Host "startup task: not registered"
} else {
    $info = Get-ScheduledTaskInfo -TaskName $taskName
    Write-Host "startup task: $($task.State)"
    Write-Host "last run: $($info.LastRunTime) result: $($info.LastTaskResult)"
}

if ([string]::IsNullOrWhiteSpace($DataDir)) {
    Write-Host "host heartbeat: SYNMORY_DATA_DIR not set"
    exit 0
}
$health = Join-Path $DataDir "diagnostics\host.json"
if (Test-Path $health) {
    Get-Content $health -Raw
} else {
    Write-Host "host heartbeat: missing ($health)"
}
