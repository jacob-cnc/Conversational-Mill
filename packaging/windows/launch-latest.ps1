# Conversational Mill, latest build (Jacob's Windows PC, offline programming).
#
# Each start: fetch the newest commit of one branch from GitHub (public repo,
# no sign-in), refresh a private Python environment when the pinned
# requirements change, then open the app from that source. Offline or on a
# GitHub error it opens the copy it already has. Nothing here touches the
# installed bundle in Downloads, the lathe, or any other program.
#
#   Folder:  %LOCALAPPDATA%\ConversationalMill\latest   (src, venv, update.log)
#   Branch:  branch.txt in that folder (one line), else the -Branch argument
#
# Install: packaging\windows\install-latest.ps1 (copies this script there and
# makes the desktop shortcut). The title bar shows the revision it runs.

param(
    [string]$Branch = "main",
    [string]$Repo = "https://github.com/jacob-cnc/Conversational-Mill.git"
)

$ErrorActionPreference = "Stop"
$Root = Join-Path $env:LOCALAPPDATA "ConversationalMill\latest"
$Src = Join-Path $Root "src"
$Venv = Join-Path $Root "venv"
$Log = Join-Path $Root "update.log"
New-Item -ItemType Directory -Force -Path $Root | Out-Null
$BranchFile = Join-Path $Root "branch.txt"
if (Test-Path $BranchFile) {
    $b = (Get-Content $BranchFile -TotalCount 1).Trim()
    if ($b -eq "claude/integration") {
        # The integration branch was merged into main (2026-12-20): follow main.
        $b = "main"
        Set-Content -Path $BranchFile -Value $b
    }
    if ($b) { $Branch = $b }
}

function Say($text) {
    $line = "$(Get-Date -Format s)  $text"
    Write-Host $text
    Add-Content -Path $Log -Value $line
}

function Fail($text) {
    Say "ERROR: $text"
    Add-Type -AssemblyName PresentationFramework
    [System.Windows.MessageBox]::Show("$text`n`nDetails: $Log", "Conversational Mill (latest)") | Out-Null
    exit 1
}

$host.UI.RawUI.WindowTitle = "Conversational Mill - checking for updates"
Say "Branch $Branch"

$git = Get-Command git -ErrorAction SilentlyContinue
if (-not $git) { Fail "Git for Windows is needed to fetch the latest build (https://git-scm.com)." }

# 1. Source: a private clone of one branch, reset to the newest commit.
$updated = $false
if (-not (Test-Path (Join-Path $Src ".git"))) {
    Say "First start: downloading the source..."
    & git clone --quiet --depth 50 --branch $Branch --single-branch $Repo $Src 2>&1 | ForEach-Object { Say $_ }
    if ($LASTEXITCODE -ne 0) { Fail "Could not download the source from GitHub (offline?)." }
    $updated = $true
} else {
    $before = (& git -C $Src rev-parse HEAD).Trim()
    & git -C $Src fetch --quiet --depth 50 origin $Branch 2>&1 | ForEach-Object { Say $_ }
    if ($LASTEXITCODE -eq 0) {
        & git -C $Src checkout --quiet --force -B latest FETCH_HEAD 2>&1 | ForEach-Object { Say $_ }
        & git -C $Src clean --quiet -fdx -e convmill/BUILD 2>&1 | Out-Null
        $after = (& git -C $Src rev-parse HEAD).Trim()
        $updated = $before -ne $after
        if ($updated) { Say "Updated $($before.Substring(0,7)) -> $($after.Substring(0,7))" }
        else { Say "Up to date ($($after.Substring(0,7)))" }
    } else {
        Say "Could not reach GitHub; opening the copy already here."
    }
}

# The launcher keeps itself current too (used from the next start on).
$fresh = Join-Path $Src "packaging\windows\launch-latest.ps1"
$self = $MyInvocation.MyCommand.Path
if ((Test-Path $fresh) -and $self -and ((Get-FileHash $fresh).Hash -ne (Get-FileHash $self).Hash)) {
    Copy-Item $fresh $self -Force
    Say "Launcher updated for the next start."
}

# 2. Python environment (Python 3.13, as the bundle and the mill PC use).
$py = Join-Path $Venv "Scripts\python.exe"
if (-not (Test-Path $py)) {
    Say "Creating the Python environment..."
    # Prefer 3.13; fall back to any Python 3.11 or newer (py -3.13 fails
    # when the py launcher is there but 3.13 is not installed).
    $launcher = Get-Command py -ErrorAction SilentlyContinue
    $tries = @()
    if ($launcher) { $tries += ,@("py", "-3.13"); $tries += ,@("py", "-3") }
    $tries += ,@("python")
    foreach ($t in $tries) {
        if (Test-Path $py) { break }
        $exe = $t[0]; $rest = @($t | Select-Object -Skip 1)
        & $exe @rest -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)" 2>$null
        if ($LASTEXITCODE -ne 0) { continue }
        & $exe @rest -m venv $Venv 2>&1 | ForEach-Object { Say $_ }
    }
    if (-not (Test-Path $py)) { Fail "Python 3.11 or newer is needed (3.13 recommended, https://www.python.org/downloads/)." }
}
$req = Join-Path $Src "packaging\requirements-windows.txt"
$want = (Get-FileHash $req -Algorithm SHA256).Hash
$stamp = Join-Path $Venv "requirements.sha256"
$have = if (Test-Path $stamp) { (Get-Content $stamp -TotalCount 1).Trim() } else { "" }
if ($want -ne $have) {
    Say "Installing the app's Python packages (first start or new versions)..."
    $pins = Get-Content $req | Where-Object { $_ -match '^\s*[A-Za-z]' -and $_ -notmatch '^\s*pyinstaller' }
    # A virus scanner can briefly lock a file pip is writing; retry once.
    foreach ($attempt in 1, 2) {
        & $py -m pip install --quiet --disable-pip-version-check @pins numpy 2>&1 | ForEach-Object { Say $_ }
        if ($LASTEXITCODE -eq 0) { break }
        if ($attempt -eq 1) { Say "pip failed; retrying in 5 s..."; Start-Sleep -Seconds 5 }
    }
    if ($LASTEXITCODE -ne 0) { Fail "Installing the Python packages failed." }
    Set-Content -Path $stamp -Value $want
}

# 3. Revision stamp for the title bar and `convmill doctor`.
$rev = (& git -C $Src log -1 --format="%h %cs").Trim()
Set-Content -NoNewline -Encoding ascii -Path (Join-Path $Src "convmill\BUILD") -Value "$rev $Branch"
Say "Opening Conversational Mill $rev"

# 4. Open the app without a console window, passing any file given (a job).
$pyw = Join-Path $Venv "Scripts\pythonw.exe"
$appArgs = @("-m", "convmill") + $args
Start-Process -FilePath $pyw -ArgumentList $appArgs -WorkingDirectory $Src
