$ErrorActionPreference = 'Stop'
$taskRoot = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $taskRoot
$taskPython = Join-Path $taskRoot '.venv\Scripts\python.exe'
$env:TEMP = Join-Path $taskRoot '.tmp'
$env:TMP = $env:TEMP
$env:PYTHONUTF8 = '1'
$taskDist = [System.IO.Path]::GetFullPath((Join-Path $taskRoot 'desktop'))
if ($taskDist -ne (Join-Path ([System.IO.Path]::GetFullPath($taskRoot)) 'desktop')) {
    throw 'Invalid desktop output path.'
}
$taskVersion = (& $taskPython -c "from game_hub.version import VERSION; print(VERSION)").Trim()
if ($LASTEXITCODE -ne 0 -or -not $taskVersion) { throw 'Cannot read game_hub/version.py.' }
$taskRelease = Join-Path $taskDist ('GameDailyHub-v' + $taskVersion)
if (Test-Path -LiteralPath $taskRelease) {
    throw 'Release directory already exists. Use a new version; published releases are never rebuilt in place.'
}
$taskBusy = @(Get-Process -Name GameDailyHub,GameDailyHubMCP -ErrorAction SilentlyContinue | Where-Object {
    $_.Path -and $_.Path.StartsWith($taskRelease + [System.IO.Path]::DirectorySeparatorChar, [System.StringComparison]::OrdinalIgnoreCase)
})
if ($taskBusy.Count -gt 0) { throw 'Release is in use. Exit the client and disconnect its MCP before rebuilding.' }
& $taskPython (Join-Path $taskRoot 'scripts\fetch-ocr-model.py')
if ($LASTEXITCODE -ne 0) { throw 'OCR model download or verification failed.' }
Push-Location -LiteralPath (Join-Path $taskRoot 'frontend')
try {
    & npm.cmd run build
    if ($LASTEXITCODE -ne 0) { throw 'Frontend build failed.' }
} finally { Pop-Location }
& $taskPython -c "from pathlib import Path; from game_hub.desktop import save_icon; p=Path('assets'); p.mkdir(exist_ok=True); save_icon(p/'hub.ico')"
if ($LASTEXITCODE -ne 0) { throw 'Icon creation failed.' }
$taskStage = Join-Path $taskRoot ('.tmp\desktop-stage\' + [guid]::NewGuid().ToString('N'))
& $taskPython -m PyInstaller --noconfirm --distpath $taskStage --workpath (Join-Path $taskRoot '.tmp\pyinstaller') scripts/GameDailyHub.spec
if ($LASTEXITCODE -ne 0) { throw 'Desktop packaging failed.' }
New-Item -ItemType Directory -Force -Path $taskDist | Out-Null
Move-Item -LiteralPath (Join-Path $taskStage ('GameDailyHub-v' + $taskVersion)) -Destination $taskRelease
Write-Host ('Ready: desktop\GameDailyHub-v' + $taskVersion + '\GameDailyHub.exe')
