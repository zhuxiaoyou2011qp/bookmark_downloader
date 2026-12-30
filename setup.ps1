$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $Root
$Mirror = "https://pypi.tuna.tsinghua.edu.cn/simple"

function Test-UsablePython {
    param([string]$Exe)
    try {
        & $Exe -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" 2>$null
        return ($LASTEXITCODE -eq 0)
    }
    catch {
        return $false
    }
}

$python = $null
foreach ($relative in @(".python\python.exe", ".venv\Scripts\python.exe")) {
    $candidate = Join-Path $Root $relative
    if (Test-Path -LiteralPath $candidate) {
        if (Test-UsablePython $candidate) {
            $python = $candidate
            break
        }
        Write-Host "Ignoring $relative because it is older than Python 3.10."
    }
}

if (-not $python) {
    $base = Get-Command python -ErrorAction SilentlyContinue
    if ($base -and (Test-UsablePython $base.Source)) {
        Write-Host "Creating virtual environment in .venv ..."
        & $base.Source -m venv (Join-Path $Root ".venv")
        if ($LASTEXITCODE -ne 0) {
            throw "Failed to create .venv"
        }
        $python = Join-Path $Root ".venv\Scripts\python.exe"
    }
}

if (-not $python) {
    Write-Host "Python 3.10 or newer was not found."
    Write-Host "Install Python 3.12 (for example from https://mirrors.huaweicloud.com/python/) and run setup.ps1 again."
    exit 1
}

Write-Host "Using Python: $python"
& $python -m pip install --disable-pip-version-check --upgrade pip -i $Mirror
if ($LASTEXITCODE -ne 0) {
    throw "Failed to upgrade pip from $Mirror"
}
& $python -m pip install --disable-pip-version-check -r (Join-Path $Root "requirements.txt") -i $Mirror
if ($LASTEXITCODE -ne 0) {
    throw "Failed to install requirements from $Mirror"
}

$browserPaths = @(
    "${env:ProgramFiles(x86)}\Microsoft\Edge\Application\msedge.exe",
    "$env:ProgramFiles\Microsoft\Edge\Application\msedge.exe",
    "$env:ProgramFiles\Google\Chrome\Application\chrome.exe",
    "${env:ProgramFiles(x86)}\Google\Chrome\Application\chrome.exe"
)
$hasBrowser = $false
foreach ($path in $browserPaths) {
    if ($path -and (Test-Path -LiteralPath $path)) {
        $hasBrowser = $true
        break
    }
}

if (-not $hasBrowser) {
    Write-Host "No system Edge/Chrome detected; downloading Playwright Chromium from npmmirror ..."
    $env:PLAYWRIGHT_DOWNLOAD_HOST = "https://npmmirror.com/mirrors/playwright"
    & $python -m playwright install chromium
    if ($LASTEXITCODE -ne 0) {
        Write-Host "npmmirror download failed; retrying with the Playwright default host ..."
        Remove-Item Env:PLAYWRIGHT_DOWNLOAD_HOST -ErrorAction SilentlyContinue
        & $python -m playwright install chromium
        if ($LASTEXITCODE -ne 0) {
            throw "Failed to install Playwright Chromium"
        }
    }
}

Write-Host ""
Write-Host "Setup complete. Try:"
Write-Host "  .\run.bat import bookmarks.html"
Write-Host "  .\run.bat download"
