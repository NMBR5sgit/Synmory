<#
.SYNOPSIS
    Remove the Synmory startup task and stop the host.

.DESCRIPTION
    Removes the scheduled task only. It never deletes the data directory or
    the database. Machine-state change requires -ConfirmMachineChange.
#>
[CmdletBinding()]
param(
    [switch]$ConfirmMachineChange
)

$ErrorActionPreference = "Stop"
$taskName = "Synmory Memory Host"

if (-not $ConfirmMachineChange) {
    throw "Refusing to change machine state. Re-run with -ConfirmMachineChange."
}

$task = Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
if ($null -eq $task) {
    Write-Host "Startup task '$taskName' is not registered."
    exit 0
}

Stop-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
Unregister-ScheduledTask -TaskName $taskName -Confirm:$false
Write-Host "Removed startup task '$taskName'. Data was not touched."
