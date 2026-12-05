# Registers two on-demand "run with highest privileges" tasks that start client.cmd, so the
# platform (desktop, MCP lazy start, release switching) no longer shows a UAC prompt.
# Authorized by the user on 2026-10-27. Run it yourself; it asks for UAC once. -Uninstall removes them.
param([switch]$Uninstall)
$ErrorActionPreference = 'Stop'
$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
if (-not ([Security.Principal.WindowsPrincipal]$identity).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    $arguments = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', "`"$PSCommandPath`"")
    if ($Uninstall) { $arguments += '-Uninstall' }
    Start-Process powershell.exe -Verb RunAs -ArgumentList $arguments
    exit
}
$root = Split-Path -Parent $PSScriptRoot
$client = Join-Path $root 'client.cmd'
$tasks = @{ 'GameDailyHub' = ''; 'GameDailyHub-Background' = ' --background' }
try {
    if ($Uninstall) {
        foreach ($name in $tasks.Keys) {
            if (Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue) {
                Unregister-ScheduledTask -TaskName $name -Confirm:$false
            }
        }
        Write-Host '已删除绯英小助手的管理员计划任务；之后启动会恢复弹出 UAC。'
    } else {
        if (-not (Test-Path -LiteralPath $client)) { throw "找不到 $client" }
        $principal = New-ScheduledTaskPrincipal -UserId $identity.Name -LogonType Interactive -RunLevel Highest
        $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
            -ExecutionTimeLimit (New-TimeSpan -Minutes 5) -MultipleInstances Parallel
        foreach ($name in $tasks.Keys) {
            $action = New-ScheduledTaskAction -Execute "$env:WINDIR\System32\conhost.exe" `
                -Argument "--headless cmd.exe /c `"`"$client`"$($tasks[$name])`"" -WorkingDirectory $root
            Register-ScheduledTask -TaskName $name -Action $action -Principal $principal -Settings $settings `
                -Description '绯英小助手：以管理员权限启动本机平台（仅手动/平台触发，无开机自启）' -Force | Out-Null
        }
        Write-Host '已安装：之后从 client.cmd、MCP 或版本切换启动绯英小助手都不会再弹 UAC。'
        Write-Host '如需恢复弹窗：运行 install-elevated-task.cmd -Uninstall'
    }
} catch {
    Write-Host ('失败：' + $_.Exception.Message)
}
Read-Host '按回车关闭'
