<#
一键安装脚本：换机器后 clone 完代码执行一次即可运行。

用法（在项目根目录执行）：
    powershell -ExecutionPolicy Bypass -File .\setup.ps1

做的事：
    1. 创建 .venv 虚拟环境
    2. 安装 playwright / pillow / tzdata 依赖
    3. 生成 config.json（若不存在）
    4. 注册两个计划任务：自动发布 + 每 7 天复盘

注意：首次使用需人工扫码登录一次今日头条：
    .venv\Scripts\python.exe toutiao_browser.py authorize
#>

$ErrorActionPreference = 'Stop'
$ProjectDir = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location -LiteralPath $ProjectDir

function Step($msg) { Write-Host "[setup] $msg" -ForegroundColor Cyan }

# --- 1. 找 Python ---
Step '查找 Python 解释器'
$python = $null
foreach ($cand in @('py -3', 'python', 'python3')) {
    $parts = $cand -split ' '
    $cmd = Get-Command $parts[0] -ErrorAction SilentlyContinue
    if ($cmd) {
        $ver = & $cmd.Source @($parts[1..($parts.Length-1)]) --version 2>&1 | Out-String
        if ($ver -match 'Python 3\.(1[0-9])') { $python = $cmd.Source; break }
    }
}
if (-not $python) { throw '未找到 Python 3.10+，请先安装：https://www.python.org/downloads/' }
Step "使用 Python: $python"

# --- 2. 创建虚拟环境 ---
$venv = Join-Path $ProjectDir '.venv'
if (-not (Test-Path -LiteralPath $venv)) {
    Step '创建 .venv 虚拟环境'
    & $python -m venv $venv
} else {
    Step '.venv 已存在，跳过'
}
$venvPy = Join-Path $venv 'Scripts\python.exe'
if (-not (Test-Path -LiteralPath $venvPy)) { throw '.venv 创建失败' }

# --- 3. 安装依赖 ---
Step '安装依赖（playwright / pillow / tzdata）'
& $venvPy -m pip install --quiet --upgrade pip
& $venvPy -m pip install --quiet -r (Join-Path $ProjectDir 'requirements.txt')
& $venvPy -m pip install --quiet pillow tzdata
Step '依赖安装完成'

# --- 4. 生成 config.json ---
$cfg = Join-Path $ProjectDir 'config.json'
if (-not (Test-Path -LiteralPath $cfg)) {
    Step '生成 config.json（默认 dry_run=true，不会真发帖）'
    Copy-Item (Join-Path $ProjectDir 'config.example.json') $cfg
} else {
    Step 'config.json 已存在，保留原配置'
}

# --- 5. 验证能用 ---
Step '验证模块可导入'
& $venvPy -c "import playwright, PIL, tzdata; import main, scenes, stats, review, images; print('ok')"
if ($LASTEXITCODE -ne 0) { throw '依赖验证失败' }

# --- 6. 注册计划任务 ---
Step '注册自动发布计划任务'
$publishTask = Join-Path $ProjectDir 'install_startup_task.ps1'
& powershell.exe -NoProfile -ExecutionPolicy Bypass -File $publishTask

Step '注册每 7 天复盘计划任务'
$weeklyTask = Join-Path $ProjectDir 'install_weekly_task.ps1'
& powershell.exe -NoProfile -ExecutionPolicy Bypass -File $weeklyTask

Write-Host ''
Write-Host '========================================' -ForegroundColor Green
Write-Host ' 安装完成' -ForegroundColor Green
Write-Host '========================================' -ForegroundColor Green
Write-Host ''
Write-Host '还需要手动做两件事：'
Write-Host '  1. 扫码登录今日头条（必须，否则无法发布）：'
Write-Host '     .venv\Scripts\python.exe toutiao_browser.py authorize'
Write-Host '  2. 确认内容后开启真实发布：'
Write-Host '     .venv\Scripts\python.exe main.py enable-publish'
Write-Host ''
Write-Host '注册的计划任务会在下次登录时自动启动。'