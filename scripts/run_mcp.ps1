# Launch the BC AI Testing MCP server from the project venv.
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

$Python = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path $Python)) {
    Write-Error "Virtual env not found. Run: python -m venv .venv && .\.venv\Scripts\pip install -e `".[dev]`""
}

& $Python -m bc_ai_testing.mcp_server.server @args
