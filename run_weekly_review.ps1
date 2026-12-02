$ErrorActionPreference = 'Stop'
$ProjectDir = 'D:\liqiaowork\ai_toutiao\media_auto_publisher\'
$Pythonw = Join-Path $ProjectDir '.venv\Scripts\pythonw.exe'
$LogDir = Join-Path $ProjectDir 'logs'
if (-not (Test-Path -LiteralPath $LogDir)) { New-Item -ItemType Directory -Path $LogDir | Out-Null }
$Log = Join-Path $LogDir 'review.log'
$Stamp = Get-Date -Format 'yyyy-MM-dd HH:mm:ss'
# pythonw 汇总的控制台编码不是 UTF-8，先统一成 UTF-8 再捕获，避免中文乱码
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$OutputEncoding = [System.Text.Encoding]::UTF8
Add-Content -Path $Log -Value ('review_start at=' + $Stamp) -Encoding utf8
try {
    $errFile = Join-Path $LogDir 'review_stderr.txt'
    $out = & $Pythonw -u (Join-Path $ProjectDir 'review.py') 2>&1 | Out-String
    Add-Content -Path $Log -Value $out -Encoding utf8
    $code = $LASTEXITCODE
    Add-Content -Path $Log -Value ('review_end at=' + (Get-Date -Format 'yyyy-MM-dd HH:mm:ss') + ' exit=' + $code) -Encoding utf8
} catch {
    Add-Content -Path $Log -Value ('review_failed ' + $_.Exception.Message) -Encoding utf8
}