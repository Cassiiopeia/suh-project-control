#Requires -Version 5.1
<#
.SYNOPSIS
    Ollama 자동 업데이트 예약 작업 등록 (매주 일요일 05:00, 로그인 없이 SYSTEM)
.DESCRIPTION
    원본은 이 레포, 서버에는 C:\AI\ollama-update 사본 하나.
    끄기: Disable-ScheduledTask -TaskName OllamaAutoUpdate
    지우기: Unregister-ScheduledTask -TaskName OllamaAutoUpdate -Confirm:$false
#>
$ErrorActionPreference = 'Stop'
$script = 'C:\AI\ollama-update\update-ollama.ps1'
if (-not (Test-Path $script)) { throw "script not found: $script" }

$action = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument "-NoProfile -ExecutionPolicy Bypass -File `"$script`""
# Palworld 백업(04:00)과 겹치지 않는 시각
$trigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Sunday -At '05:00'
$principal = New-ScheduledTaskPrincipal -UserId 'SYSTEM' -RunLevel Highest
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Hours 2)
Register-ScheduledTask -TaskName 'OllamaAutoUpdate' -Action $action -Trigger $trigger -Principal $principal -Settings $settings -Force | Out-Null
Get-ScheduledTask -TaskName 'OllamaAutoUpdate' | Get-ScheduledTaskInfo | Select-Object TaskName, NextRunTime, LastRunTime
