$ErrorActionPreference = 'Stop'
$backendDir = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location -LiteralPath $backendDir

if (-not (Get-Command py -ErrorAction SilentlyContinue)) {
  throw 'Python was not found. Install Python 3.11 or newer, then run this script again.'
}
if (-not (Test-Path -LiteralPath '.venv\Scripts\python.exe')) {
  py -3 -m venv .venv
}
if (-not (Test-Path -LiteralPath '.env')) {
  Copy-Item -LiteralPath '.env.example' -Destination '.env'
  Write-Host 'Created backend\.env from the example. Edit it to select your model and add optional provider keys.'
}
& '.venv\Scripts\python.exe' -m pip install -r requirements.txt
if ($LASTEXITCODE -ne 0) { throw 'Could not install the API dependencies.' }
& '.venv\Scripts\python.exe' -m uvicorn main:app --host 127.0.0.1 --port 8000 --reload
