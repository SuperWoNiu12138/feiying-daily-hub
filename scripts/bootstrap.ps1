$ErrorActionPreference = 'Stop'
$taskRoot = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $taskRoot
New-Item -ItemType Directory -Path (Join-Path $taskRoot '.tmp') -Force | Out-Null
$env:TEMP = Join-Path $taskRoot '.tmp'
$env:TMP = $env:TEMP
$env:PYTHONUTF8 = '1'
$taskPython = Join-Path $taskRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $taskPython)) {
    $taskCandidates = @()
    $taskPrograms = Join-Path $env:LOCALAPPDATA 'Programs\Python'
    if (Test-Path -LiteralPath $taskPrograms) {
        $taskCandidates = @(Get-ChildItem -LiteralPath $taskPrograms -Filter python.exe -Recurse -File | Where-Object { $_.Directory.Name -notin @('Scripts', 'venv') } | Sort-Object FullName -Descending)
    }
    if ($taskCandidates.Count -gt 0) {
        & $taskCandidates[0].FullName -m venv .venv
    } else {
        & py -3 -m venv .venv
    }
    if ($LASTEXITCODE -ne 0) { throw 'Could not create the Python environment. Python 3.11+ is required.' }
}
& $taskPython -m ensurepip --upgrade
if ($LASTEXITCODE -ne 0) { throw 'pip bootstrap failed.' }
& $taskPython -m pip install -r requirements.lock
if ($LASTEXITCODE -ne 0) { throw 'Python dependency installation failed.' }
Push-Location -LiteralPath (Join-Path $taskRoot 'frontend')
try {
    & npm.cmd ci --no-audit --no-fund --cache (Join-Path $taskRoot '.tmp\npm-cache')
    if ($LASTEXITCODE -ne 0) { throw 'Frontend dependency installation failed.' }
    & npm.cmd run build
    if ($LASTEXITCODE -ne 0) { throw 'Frontend build failed.' }
} finally { Pop-Location }
Write-Host 'Setup complete. Double-click client.cmd in the project root.'
