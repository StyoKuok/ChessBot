param()

$ErrorActionPreference = "Stop"

$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$venvPython = Join-Path $root ".venv\Scripts\python.exe"
$venvActivate = Join-Path $root ".venv\Scripts\Activate.ps1"
$frontendDir = Join-Path $root "frontend"
$backendRequirements = Join-Path $root "backend\requirements.txt"

function Write-Step {
    param([string]$Message)
    Write-Host "[board-vision] $Message" -ForegroundColor Cyan
}

function Ensure-Venv {
    if (-not (Test-Path $venvPython)) {
        Write-Step "Creating Python virtual environment..."
        python -m venv (Join-Path $root ".venv")
    }

    Write-Step "Ensuring pip is available in .venv..."
    & $venvPython -m ensurepip --upgrade | Out-Null

    Write-Step "Installing backend dependencies into .venv..."
    & $venvPython -m pip install -r $backendRequirements
}

function Ensure-FrontendDeps {
    if (-not (Test-Path (Join-Path $frontendDir "node_modules"))) {
        Write-Step "Installing frontend dependencies..."
        Push-Location $frontendDir
        try {
            npm install
        }
        finally {
            Pop-Location
        }
        return
    }
    Write-Step "Frontend dependencies already present."
}

function Start-BackendWindow {
    $backendCmd = @"
Set-Location '$root'
& '$venvActivate'
uvicorn backend.main:app --host 0.0.0.0 --port 8000 --reload
"@
    Start-Process powershell -ArgumentList @(
        "-NoExit",
        "-ExecutionPolicy",
        "Bypass",
        "-Command",
        $backendCmd
    )
}

function Start-FrontendWindow {
    $frontendCmd = @"
Set-Location '$frontendDir'
npm run dev
"@
    Start-Process powershell -ArgumentList @(
        "-NoExit",
        "-ExecutionPolicy",
        "Bypass",
        "-Command",
        $frontendCmd
    )
}

Write-Step "Preparing environment..."
Ensure-Venv
Ensure-FrontendDeps

Write-Step "Starting backend window on http://127.0.0.1:8000 ..."
Start-BackendWindow

Write-Step "Starting frontend window on http://127.0.0.1:5173 ..."
Start-FrontendWindow

Write-Step "Board Vision startup commands launched."

