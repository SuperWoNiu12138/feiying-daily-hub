param([switch]$Http)
$ErrorActionPreference = 'Stop'
$taskRoot = Split-Path -Parent $PSScriptRoot
$taskDirectory = Join-Path $taskRoot '.codex'
$taskConfig = Join-Path $taskDirectory 'config.toml'
New-Item -ItemType Directory -Path $taskDirectory -Force | Out-Null
if ($Http) {
    $taskBlock = @'

[mcp_servers.game_daily_hub]
url = "http://127.0.0.1:17321/mcp/"
startup_timeout_sec = 10
tool_timeout_sec = 90
'@
} else {
    $taskVersion = (& (Join-Path $taskRoot '.venv\Scripts\python.exe') -c "from game_hub.version import VERSION; print(VERSION)").Trim()
    $taskMcp = Join-Path $taskRoot ('desktop\GameDailyHub-v' + $taskVersion + '\GameDailyHubMCP.exe')
    if (Test-Path -LiteralPath $taskMcp) {
        $taskCommand = ConvertTo-Json $taskMcp -Compress
        $taskArgs = '["--mcp"]'
    } else {
        $taskCommand = ConvertTo-Json (Join-Path $taskRoot '.venv\Scripts\python.exe') -Compress
        $taskArgs = '["-m", "game_hub.bridge"]'
    }
    $taskCwd = ConvertTo-Json $taskRoot -Compress
    $taskBlock = @"

[mcp_servers.game_daily_hub]
command = $taskCommand
args = $taskArgs
cwd = $taskCwd
startup_timeout_sec = 15
tool_timeout_sec = 90
"@
}
$taskOriginal = if (Test-Path -LiteralPath $taskConfig) { [System.IO.File]::ReadAllText($taskConfig) } else { '' }
$taskPattern = '(?ms)^\[mcp_servers\.game_daily_hub\]\r?\n.*?(?=^\[|\z)'
if ([regex]::IsMatch($taskOriginal, $taskPattern)) {
    $taskUpdated = [regex]::Replace($taskOriginal, $taskPattern, [System.Text.RegularExpressions.MatchEvaluator]{ param($taskMatch) $taskBlock.TrimStart() + [Environment]::NewLine })
} else {
    $taskUpdated = $taskOriginal + [Environment]::NewLine + $taskBlock + [Environment]::NewLine
}
[System.IO.File]::WriteAllText($taskConfig, $taskUpdated, [System.Text.UTF8Encoding]::new($false))
Write-Host 'Project MCP configured. Reload Codex MCP tools to use the new entry.'
