<#
注册每 7 天一次的数据复盘计划任务。
由 setup.ps1 调用，也可单独执行。
#>

$ErrorActionPreference = 'Stop'
$ProjectDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$Script = Join-Path $ProjectDir 'run_weekly_review.ps1'
$TaskName = 'AI_Content_WeeklyReview'

if (-not (Test-Path -LiteralPath $Script)) { throw "run_weekly_review.ps1 not found: $Script" }

# 首次触发定在下一个周一 06:30（错开 07:00 的第一条发布）
$firstRun = (Get-Date).Date.AddDays(7).AddHours(6.5)
$action = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument ('-NoProfile -ExecutionPolicy Bypass -File "' + $Script + '"') -WorkingDirectory $ProjectDir
$trigger = New-ScheduledTaskTrigger -Once -At $firstRun -RepetitionInterval (New-TimeSpan -Days 7)
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Hours 1) -MultipleInstances IgnoreNew

Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings -Description 'Every 7 days: review stats and update content style' -Force | Out-Null

Write-Host "weekly_review_registered=$TaskName"
Write-Host "first_run=$($firstRun.ToString('yyyy-MM-dd HH:mm'))"