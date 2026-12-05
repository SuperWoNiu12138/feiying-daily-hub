# Runs from inside FeiyingDailyHub-update-vX.cmd (scripts/package-update.py fills the placeholders).
# Installs the release beside the current one, keeps data/ and never interrupts a task.
$ErrorActionPreference = 'Stop'
$Version = '@@VERSION@@'
$PayloadSize = [long]'@@SIZE@@'
$PayloadSha = '@@SHA256@@'
$Top = 'FeiyingDailyHub'
$self = $env:FEIYING_UPDATE_SELF
$test = $env:FEIYING_UPDATE_TEST -eq '1'
$Host.UI.RawUI.WindowTitle = "Update v$Version"

function Hold { if (-not $test) { Write-Host ''; [void](Read-Host '按回车关闭') } }
function Fail($text) { Write-Host ''; Write-Host "更新未完成：$text"; Hold; exit 1 }

$identity = [Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()
if (-not $test -and -not $identity.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    try { Start-Process -FilePath $self -Verb RunAs | Out-Null } catch { Fail '需要在 Windows 管理员确认里点“是”。' }
    exit 0
}

function Test-Root($path) {
    $path -and (Test-Path -LiteralPath (Join-Path $path 'client.cmd') -PathType Leaf) -and
        (Test-Path -LiteralPath (Join-Path $path 'versions') -PathType Container)
}

function Find-Root {
    if ($env:FEIYING_UPDATE_ROOT) { return $env:FEIYING_UPDATE_ROOT }
    $candidates = @(Split-Path -Parent $self)
    foreach ($process in @(Get-Process GameDailyHub -ErrorAction SilentlyContinue)) {
        if ($process.Path) {
            $folder = Split-Path -Parent (Split-Path -Parent $process.Path)
            if ((Split-Path -Leaf $folder) -ieq 'versions') { $candidates += Split-Path -Parent $folder }
        }
    }
    $run = Get-ItemProperty 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run' -ErrorAction SilentlyContinue
    $texts = @()
    if ($run) { $texts += @($run.PSObject.Properties | ForEach-Object { [string]$_.Value } | Where-Object { $_ -match 'autostart\.cmd' }) }
    $task = & schtasks.exe /query /tn GameDailyHub /xml 2>$null
    if ($LASTEXITCODE -eq 0) { $texts += ($task -join ' ') }
    foreach ($text in $texts) {
        if ($text -match '([A-Za-z]:\\[^"<>|]*?)\\(autostart|client)\.cmd') { $candidates += $Matches[1] }
    }
    foreach ($candidate in $candidates) { if (Test-Root $candidate) { return $candidate } }
    Add-Type -AssemblyName System.Windows.Forms
    $dialog = New-Object System.Windows.Forms.FolderBrowserDialog
    $dialog.Description = '选择小助手的文件夹（里面有 client.cmd）'
    if ($dialog.ShowDialog() -eq 'OK') { return $dialog.SelectedPath }
    return $null
}

$root = Find-Root
if (-not (Test-Root $root)) { Fail '没有找到小助手的文件夹（里面应有 client.cmd 和 versions）。' }
$root = (Resolve-Path -LiteralPath $root).Path
Write-Host "安装位置：$root"

$client = Join-Path $root 'client.cmd'
$installed = [regex]::Match((Get-Content -LiteralPath $client -Raw), 'GameDailyHub-v(\d+\.\d+\.\d+)').Groups[1].Value
if ($installed) {
    Write-Host "当前版本：v$installed"
    if ([version]$installed -ge [version]$Version) {
        Write-Host "已经是 v$installed，无需更新。"
        Hold
        exit 0
    }
}

$data = Join-Path $root 'data'
$quit = Join-Path $data 'desktop.quit'
$temp = Join-Path $root "update-v$Version.tmp.zip"
$versions = Join-Path $root 'versions'
$target = Join-Path $versions "GameDailyHub-v$Version"
$staging = "$target.installing"
$stopped = $false
$archive = $null

function Remove-Leftovers {
    if ($script:archive) { $script:archive.Dispose(); $script:archive = $null }
    Remove-Item -LiteralPath $temp -Force -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath $staging -Recurse -Force -ErrorAction SilentlyContinue
}

function Get-RunningClient {
    # A desktop.json left by a crash proves nothing on its own: the service at that port must answer.
    $marker = Join-Path $data 'desktop.json'
    if (Test-Path -LiteralPath $marker) {
        try {
            $state = Get-Content -LiteralPath $marker -Raw | ConvertFrom-Json
            $process = Get-Process -Id ([int]$state.pid) -ErrorAction Stop
            $base = "http://127.0.0.1:$([int]$state.port)/api"
            $health = Invoke-RestMethod "$base/health" -TimeoutSec 5
            if ($health.service_id -eq 'game-daily-hub') { return @{ Process = $process; Base = $base } }
        } catch { }
    }
    $own = @(Get-Process GameDailyHub -ErrorAction SilentlyContinue | Where-Object { $_.Path -and $_.Path.StartsWith("$versions\", [StringComparison]::OrdinalIgnoreCase) })
    if ($own.Count) { Fail '小助手正在运行但没有响应。请退出它后再更新。' }
    return $null
}

try {
    Write-Host '正在核对更新包…'
    $source = [IO.File]::OpenRead($self)
    try {
        if ($source.Length -le $PayloadSize) { Fail '更新包不完整，请重新获取。' }
        [void]$source.Seek(-$PayloadSize, [IO.SeekOrigin]::End)
        $sink = [IO.File]::Create($temp)
        try { $source.CopyTo($sink, 1048576) } finally { $sink.Dispose() }
    } finally { $source.Dispose() }
    if ((Get-FileHash -LiteralPath $temp -Algorithm SHA256).Hash -ine $PayloadSha) { Remove-Leftovers; Fail '更新包不完整，请重新获取。' }

    $running = Get-RunningClient
    if ($running) {
        $overview = Invoke-RestMethod "$($running.Base)/overview" -TimeoutSec 10
        if (@($overview.runs | Where-Object { $_.status -in 'queued', 'running', 'cancelling' }).Count) {
            Remove-Leftovers; Fail '有任务在排队或执行。请等它结束后再更新。'
        }
        if ($overview.autorun_pending -or $overview.shutdown_pending) {
            Remove-Leftovers; Fail '自动执行或自动关机正在倒计时。请等它结束或取消后再更新。'
        }
        if (-not $test) {
            Write-Host ''
            $answer = Read-Host '小助手将退出，窗口里未保存的修改会丢失。输入 Y 继续'
            if ($answer -notmatch '^[Yy]') { Remove-Leftovers; Write-Host '已取消，没有改动。'; Hold; exit 0 }
        }
        Write-Host '正在退出小助手…'
        Set-Content -LiteralPath $quit -Value 'update package' -Encoding Ascii
        if (-not $running.Process.WaitForExit(60000)) {
            Remove-Item -LiteralPath $quit -Force -ErrorAction SilentlyContinue
            Remove-Leftovers; Fail '小助手 60 秒内没有退出。请退出它后再更新。'
        }
        $stopped = $true
    }

    $stamp = Get-Date -Format 'yyyyMMddTHHmmss'
    $backup = Join-Path $data "config-backups\update-v$Version-before-$stamp"
    $databases = @(Get-ChildItem -LiteralPath $data -Filter 'hub.sqlite3*' -File -ErrorAction SilentlyContinue)
    if ($databases.Count) {
        New-Item -ItemType Directory -Force -Path $backup | Out-Null
        foreach ($database in $databases) { Copy-Item -LiteralPath $database.FullName -Destination $backup }
    }

    Write-Host '正在安装新版本…'
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    Remove-Item -LiteralPath $staging -Recurse -Force -ErrorAction SilentlyContinue
    $archive = [IO.Compression.ZipFile]::OpenRead($temp)
    $prefix = "$Top/versions/GameDailyHub-v$Version/"
    # A lite package carries only the changed files: start from a copy of the current version.
    $manifest = $archive.GetEntry("$Top/manifest.txt")
    if ($manifest) {
        $current = Join-Path $versions "GameDailyHub-v$installed"
        if (-not $installed -or -not (Test-Path -LiteralPath (Join-Path $current 'GameDailyHub.exe') -PathType Leaf)) {
            throw '这个更新包只含变化的文件，需要已安装的版本。请改用完整更新包。'
        }
        Copy-Item -LiteralPath $current -Destination $staging -Recurse
    }
    foreach ($entry in $archive.Entries) {
        if (-not $entry.FullName.StartsWith($prefix) -or -not $entry.Name) { continue }
        $relative = $entry.FullName.Substring($prefix.Length)
        if ($relative -match '(^|/)\.\.(/|$)') { throw '更新包含有不安全的路径' }
        $destination = Join-Path $staging ($relative -replace '/', '\')
        [void][IO.Directory]::CreateDirectory((Split-Path -Parent $destination))
        [IO.Compression.ZipFileExtensions]::ExtractToFile($entry, $destination, $true)
    }
    if ($manifest) {
        $reader = New-Object IO.StreamReader($manifest.Open(), [Text.Encoding]::UTF8)
        try { $lines = @($reader.ReadToEnd() -split "`n" | Where-Object { $_ }) } finally { $reader.Dispose() }
        $expected = @{}
        foreach ($line in $lines) {
            $field = $line.TrimEnd("`r") -split "`t"
            if ($field[0] -eq 'join') {
                # The file holds its own first bytes; the rest equals the end of another new file.
                $tail = [long]$field[3]
                $from = [IO.File]::OpenRead((Join-Path $staging ($field[2] -replace '/', '\')))
                $into = [IO.File]::Open((Join-Path $staging ($field[1] -replace '/', '\')), 'Append')
                try { [void]$from.Seek(-$tail, [IO.SeekOrigin]::End); $from.CopyTo($into, 1048576) } finally { $into.Dispose(); $from.Dispose() }
            } elseif ($field[0] -eq 'file') {
                $expected[($field[3] -replace '/', '\').ToLowerInvariant()] = $field
            }
        }
        foreach ($file in @(Get-ChildItem -LiteralPath $staging -Recurse -File)) {
            $relative = $file.FullName.Substring($staging.Length + 1)
            $field = $expected[$relative.ToLowerInvariant()]
            if (-not $field) { Remove-Item -LiteralPath $file.FullName -Force; continue }
            if ($file.Length -ne [long]$field[2] -or (Get-FileHash -LiteralPath $file.FullName -Algorithm SHA256).Hash -ine $field[1]) {
                throw '当前安装的文件和这个更新包对不上。请改用完整更新包。'
            }
            $expected.Remove($relative.ToLowerInvariant())
        }
        if ($expected.Count) { throw '当前安装的文件和这个更新包对不上。请改用完整更新包。' }
    }
    if (-not (Test-Path -LiteralPath (Join-Path $staging 'GameDailyHub.exe') -PathType Leaf)) { throw '更新包结构不正确' }
    if (Test-Path -LiteralPath $target) { Remove-Item -LiteralPath $target -Recurse -Force }
    Rename-Item -LiteralPath $staging -NewName (Split-Path -Leaf $target)
    # The launchers change last: until here the current version still starts normally.
    foreach ($launcher in 'mcp.cmd', 'client.cmd') {
        $entry = $archive.GetEntry("$Top/$launcher")
        if (-not $entry) { throw '更新包结构不正确' }
        [IO.Compression.ZipFileExtensions]::ExtractToFile($entry, (Join-Path $root $launcher), $true)
    }
    # A fixed-path icon for shortcuts to client.cmd; an icon that cannot be written never fails the update.
    $icon = $archive.GetEntry("$Top/client.ico")
    if ($icon) { try { [IO.Compression.ZipFileExtensions]::ExtractToFile($icon, (Join-Path $root 'client.ico'), $true) } catch { } }
} catch {
    $reason = $_.Exception.Message
    Remove-Leftovers
    if ($stopped -and -not $test) { Start-Process -FilePath $client -WindowStyle Hidden }
    Fail $reason
}
Remove-Leftovers

Write-Host ''
Write-Host "已更新到 v$Version，设置和记录已保留。"
if ($databases.Count) { Write-Host "数据库备份：$backup" }
if (-not $test) {
    Write-Host '正在启动小助手…'
    Start-Process -FilePath $client -WindowStyle Hidden
    $started = $false
    foreach ($attempt in 1..45) {
        Start-Sleep -Seconds 2
        try {
            if ((Invoke-RestMethod 'http://127.0.0.1:17321/api/health' -TimeoutSec 3).version -eq $Version) { $started = $true; break }
        } catch { }
    }
    if ($started) { Write-Host '小助手已启动。' } else { Write-Host '90 秒内没有等到小助手启动。请双击 client.cmd。' }
}
Hold
exit 0
