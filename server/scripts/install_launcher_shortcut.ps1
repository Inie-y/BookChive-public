<#
.SYNOPSIS
  Put a "BookChive" icon on the Desktop that opens the control panel (server\launcher.py) with no console window.

  Create:  powershell -ExecutionPolicy Bypass -File server\scripts\install_launcher_shortcut.ps1
  Remove:  delete "BookChive.lnk" from the Desktop
#>
$Repo = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$py = (Get-Command python.exe -ErrorAction Stop).Source
$pythonw = Join-Path (Split-Path $py) 'pythonw.exe'
if (-not (Test-Path $pythonw)) { throw "pythonw.exe not found next to python.exe ($pythonw)" }

$lnkPath = Join-Path ([Environment]::GetFolderPath('Desktop')) 'BookChive.lnk'
Remove-Item $lnkPath -ErrorAction SilentlyContinue   # CreateShortcut would otherwise keep the old file's icon
$lnk = (New-Object -ComObject WScript.Shell).CreateShortcut($lnkPath)
$lnk.TargetPath = $pythonw
$lnk.Arguments = "`"$(Join-Path $Repo 'server\launcher.py')`""
$lnk.WorkingDirectory = $Repo
$lnk.Description = 'BookChive control panel'
$lnk.Save()
Write-Host "Created $lnkPath"
