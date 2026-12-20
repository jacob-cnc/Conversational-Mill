# Put a "Conversational Mill (latest)" icon on the desktop that opens the
# newest build of a branch each time (launch-latest.ps1). Run once:
#
#   powershell -ExecutionPolicy Bypass -File packaging\windows\install-latest.ps1 [-Branch claude/integration]
#
# Needs Git for Windows and Python 3.13. Leaves the bundled install in
# Downloads and its shortcuts alone.

param([string]$Branch = "claude/integration")

$ErrorActionPreference = "Stop"
$Here = Split-Path -Parent $MyInvocation.MyCommand.Path
$Root = Join-Path $env:LOCALAPPDATA "ConversationalMill\latest"
New-Item -ItemType Directory -Force -Path $Root | Out-Null
Copy-Item (Join-Path $Here "launch-latest.ps1") (Join-Path $Root "launch-latest.ps1") -Force
Copy-Item (Join-Path $Here "conversational-mill.ico") (Join-Path $Root "conversational-mill.ico") -Force
Set-Content -Path (Join-Path $Root "branch.txt") -Value $Branch

$desktop = [Environment]::GetFolderPath("Desktop")
$lnk = Join-Path $desktop "Conversational Mill (latest).lnk"
$sh = New-Object -ComObject WScript.Shell
$s = $sh.CreateShortcut($lnk)
$s.TargetPath = Join-Path $env:SystemRoot "System32\WindowsPowerShell\v1.0\powershell.exe"
$s.Arguments = "-NoProfile -ExecutionPolicy Bypass -WindowStyle Minimized -File `"$(Join-Path $Root 'launch-latest.ps1')`""
$s.WorkingDirectory = $Root
$s.IconLocation = (Join-Path $Root "conversational-mill.ico") + ",0"
$s.Description = "Conversational Mill, newest build of $Branch (updates itself at each start)"
$s.Save()
Write-Host "Shortcut: $lnk  (branch $Branch)"
