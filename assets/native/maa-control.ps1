param([long]$WindowHandle, [ValidateSet('start','stop')][string]$Action,
      [string]$Endpoint, [string]$InstanceId, [string]$HubUrl, [string]$RunId)
$ErrorActionPreference = 'Stop'
try {
    foreach ($taskUrl in @($Endpoint, $HubUrl)) {
        $taskUri = [Uri]$taskUrl
        if ($taskUri.Scheme -ne 'http' -or $taskUri.Host -ne '127.0.0.1') { throw 'Loopback only' }
    }
    Add-Type -AssemblyName UIAutomationClient
    Add-Type -AssemblyName UIAutomationTypes
    $taskRoot = [System.Windows.Automation.AutomationElement]::FromHandle([IntPtr]$WindowHandle)
    $taskCondition = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty,[System.Windows.Automation.ControlType]::Button)
    function Find-TaskButton([string[]]$Names) {
        @($taskRoot.FindAll([System.Windows.Automation.TreeScope]::Descendants,$taskCondition) | Where-Object {
            $Names -ccontains $_.Current.Name -and $_.Current.IsEnabled -and -not $_.Current.IsOffscreen
        })
    }
    $taskRequest = Invoke-RestMethod -Uri "$HubUrl/api/runs/$RunId" -TimeoutSec 2
    if (($Action -eq 'start' -and $taskRequest.status -ne 'running') -or
        ($Action -eq 'stop' -and $taskRequest.status -notin @('running','cancelling'))) { throw 'Request is no longer active' }
    $taskConfig = Invoke-RestMethod -Uri "$Endpoint/api/config" -TimeoutSec 2
    if ($taskConfig.lastActiveInstanceId -ne $InstanceId) { throw 'Selected instance changed' }
    $taskState = Invoke-RestMethod -Uri "$Endpoint/api/maa/state" -TimeoutSec 2
    $taskStartNames = @('开始任务','Start Tasks','Start tasks')
    $taskStopNames = @('停止任务','Stop Tasks','Stop tasks')
    if ($Action -eq 'start') {
        if (@($taskState.instances.PSObject.Properties | Where-Object { $_.Value.is_running -or $_.Value.task_run_state.overall_status -eq 'Running' }).Count) { throw 'MaaEnd is already busy' }
        # Notices MaaEnd shows after it updated itself or when its announcement changed (user request
        # 2026-10-28): the announcement's '我知道了'/'Got it', and '知道了' only under the '更新完成' title.
        # The announcement loads after the window, so keep looking a few seconds after the last one closed.
        $noticeDeadline = [DateTime]::UtcNow.AddSeconds(4)
        $noticeLimit = [DateTime]::UtcNow.AddSeconds(15)
        do {
            $noticeNames = @('我知道了','Got it')
            foreach ($title in @('更新完成','Update Complete')) {
                $titleCondition = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::NameProperty,$title)
                if ($taskRoot.FindFirst([System.Windows.Automation.TreeScope]::Descendants,$titleCondition)) { $noticeNames += '知道了' }
            }
            $noticeButtons = @(Find-TaskButton $noticeNames)
            if ($noticeButtons.Count -ne 0) {
                $noticeButtons[0].GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke()
                $noticeDeadline = [DateTime]::UtcNow.AddSeconds(3)
            }
            Start-Sleep -Milliseconds 300
        } while ([DateTime]::UtcNow -lt $noticeDeadline -and [DateTime]::UtcNow -lt $noticeLimit)
        $taskDeadline = [DateTime]::UtcNow.AddSeconds(10)
        do {
            $taskButtons = @(Find-TaskButton $taskStartNames)
            if ($taskButtons.Count -ne 0) { break }
            Start-Sleep -Milliseconds 200
        } while ([DateTime]::UtcNow -lt $taskDeadline)
    } else {
        $taskButtons = @(Find-TaskButton $taskStopNames)
        if ($taskButtons.Count -eq 0 -and @(Find-TaskButton $taskStartNames).Count -eq 1 -and -not $taskState.instances.$InstanceId.is_running) { exit 0 }
    }
    if ($taskButtons.Count -ne 1) { throw 'Expected button is missing or ambiguous' }
    # UI Automation can warm up slowly. Recheck after waiting, immediately
    # before invocation, so cancellation or tab changes during that wait win.
    $taskRequest = Invoke-RestMethod -Uri "$HubUrl/api/runs/$RunId" -TimeoutSec 2
    $taskConfig = Invoke-RestMethod -Uri "$Endpoint/api/config" -TimeoutSec 2
    if ($taskConfig.lastActiveInstanceId -ne $InstanceId) { throw 'Selected instance changed' }
    if ($Action -eq 'start') {
        if ($taskRequest.status -ne 'running' -or $taskStartNames -cnotcontains $taskButtons[0].Current.Name) { throw 'Start request changed' }
        $taskState = Invoke-RestMethod -Uri "$Endpoint/api/maa/state" -TimeoutSec 2
        if (@($taskState.instances.PSObject.Properties | Where-Object { $_.Value.is_running -or $_.Value.task_run_state.overall_status -eq 'Running' }).Count) { throw 'MaaEnd became busy' }
    } elseif ($taskRequest.status -notin @('running','cancelling') -or $taskStopNames -cnotcontains $taskButtons[0].Current.Name) { throw 'Stop request changed' }
    $taskPattern = $taskButtons[0].GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern)
    $taskPattern.Invoke()
    if ($Action -eq 'stop') {
        $taskDeadline = [DateTime]::UtcNow.AddSeconds(10)
        do {
            if (@(Find-TaskButton $taskStartNames).Count -eq 1) { exit 0 }
            Start-Sleep -Milliseconds 200
        } while ([DateTime]::UtcNow -lt $taskDeadline)
        throw 'Stop was not confirmed'
    }
    exit 0
} catch { exit 1 }
