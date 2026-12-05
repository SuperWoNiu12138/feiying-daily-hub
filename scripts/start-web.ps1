param([int]$Port = 17321)
$ErrorActionPreference = 'Stop'
$taskRoot = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $taskRoot
$taskPython = Join-Path $taskRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $taskPython)) {
    throw 'Please run scripts/bootstrap.ps1 first.'
}
if (-not (Test-Path -LiteralPath (Join-Path $taskRoot 'frontend\dist\index.html'))) {
    throw 'The UI has not been built. Please run scripts/bootstrap.ps1 first.'
}
$env:PYTHONUTF8 = '1'
Write-Host "绯英小助手: http://127.0.0.1:$Port"
Write-Host 'Keep this window running. Press Ctrl+C to stop.'
& $taskPython -m game_hub --port $Port
exit $LASTEXITCODE
