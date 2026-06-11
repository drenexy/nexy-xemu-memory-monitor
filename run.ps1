$ErrorActionPreference = "Stop"
Set-Location -LiteralPath $PSScriptRoot

function Find-Python {
    $commands = @(
        @("py", "-3"),
        @("python", ""),
        @("python3", "")
    )
    foreach ($candidate in $commands) {
        $exe = $candidate[0]
        $arg = $candidate[1]
        try {
            if ($arg) {
                & $exe $arg -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" | Out-Null
            } else {
                & $exe -c "import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)" | Out-Null
            }
            if ($LASTEXITCODE -eq 0) {
                return @($exe, $arg)
            }
        } catch {
            continue
        }
    }
    throw "Python 3.10+ was not found. Install Python from https://www.python.org/downloads/windows/ and check 'Add python.exe to PATH'."
}

$venvPython = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
if (-not (Test-Path -LiteralPath $venvPython)) {
    Write-Host "Creating local Python environment..."
    $python = Find-Python
    if ($python[1]) {
        & $python[0] $python[1] -m venv .venv
    } else {
        & $python[0] -m venv .venv
    }
}

Write-Host "Installing/updating dependencies..."
& $venvPython -m pip install --upgrade pip
& $venvPython -m pip install -r requirements.txt

Write-Host "Starting Nexy Xemu Memory Monitor..."
& $venvPython -m nexy_xemu_memory_monitor
