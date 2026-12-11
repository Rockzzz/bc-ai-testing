# Bootstrap local development environment.
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

if (-not (Test-Path ".venv")) {
    python -m venv .venv
}

& .\.venv\Scripts\python.exe -m pip install --upgrade pip
& .\.venv\Scripts\pip.exe install -e ".[dev]"

if (-not (Test-Path ".env") -and (Test-Path ".env.example")) {
    Copy-Item ".env.example" ".env"
    Write-Host "Created .env from .env.example — edit connection settings."
}

Write-Host "Bootstrap complete. Activate with: .\.venv\Scripts\Activate.ps1"
Write-Host "Store secret with: bc-ai-testing secrets set bc-client-secret"
