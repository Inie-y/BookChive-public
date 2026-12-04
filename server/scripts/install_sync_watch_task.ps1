<#
.SYNOPSIS
  Start `manage.py sync-watch` automatically at Windows logon (hidden, restarted on failure).

.DESCRIPTION
  sync-watch pushes library changes to your-domain.example and runs web-initiated admin
  ops queued while the PC was off. It only helps while it is running, so this
  registers a per-user Scheduled Task named "BookChive sync-watch".

  Install:    powershell -ExecutionPolicy Bypass -File server\scripts\install_sync_watch_task.ps1
  Check:      python server\manage.py sync-watch --status
  Remove:     powershell -ExecutionPolicy Bypass -File server\scripts\install_sync_watch_task.ps1 -Uninstall
#>
param([switch]$Uninstall)

$TaskName = 'BookChive sync-watch'
$Repo = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path

if ($Uninstall) {
    if (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) {
        Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
        Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
        Write-Host "Removed scheduled task '$TaskName'."
    } else {
        Write-Host "No scheduled task '$TaskName' to remove."
    }
    return
}

# pythonw = no console window.
$python = (Get-Command pythonw.exe -ErrorAction SilentlyContinue).Source
if (-not $python) {
    $py = (Get-Command python.exe -ErrorAction Stop).Source
    $python = Join-Path (Split-Path $py) 'pythonw.exe'
}
if (-not (Test-Path $python)) { throw "pythonw.exe not found next to python.exe ($python)" }

$manage = Join-Path $Repo 'server\manage.py'
$action = New-ScheduledTaskAction -Execute $python -Argument "`"$manage`" sync-watch" -WorkingDirectory $Repo
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
$settings = New-ScheduledTaskSettingsSet `
    -RestartCount 99 -RestartInterval (New-TimeSpan -Minutes 1) `
    -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew `
    -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
$principal = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive -RunLevel Limited

Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger `
    -Settings $settings -Principal $principal -Force | Out-Null
Write-Host "Registered '$TaskName': $python `"$manage`" sync-watch (at logon, restarts on failure)."
Write-Host "Start it now:  Start-ScheduledTask -TaskName '$TaskName'"
Write-Host "Check status:  python server\manage.py sync-watch --status"
