$ErrorActionPreference = 'Stop'
$projectDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$appDir = Join-Path $projectDir 'frontend'
if (-not (Get-Command py -ErrorAction SilentlyContinue)) {
  throw 'Python was not found. Install Python 3.11 or newer, then run this script again.'
}
Set-Location -LiteralPath $appDir
Write-Host 'Allora preview: http://127.0.0.1:5500'
py -3 -m http.server 5500 --bind 127.0.0.1
