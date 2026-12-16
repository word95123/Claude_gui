# 把 Python (embeddable 版) 裝到專案目錄的 runtime\ 底下，讓整個資料夾可以直接複製/壓縮帶走。
#   powershell -ExecutionPolicy Bypass -File setup_portable.ps1               # 只裝 Python
#   powershell -ExecutionPolicy Bypass -File setup_portable.ps1 -WithClaude   # 另外複製 claude.exe (~380MB)
param(
    [string]$PythonVersion = "3.12.8",
    [switch]$WithClaude
)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

$root = $PSScriptRoot
$pyDir = Join-Path $root 'runtime\python'
$binDir = Join-Path $root 'runtime\bin'

if (Test-Path (Join-Path $pyDir 'python.exe')) {
    Write-Host "已存在 $pyDir，略過 Python 安裝 (要重裝請先刪除 runtime\python)"
} else {
    $zip = Join-Path $env:TEMP "python-$PythonVersion-embed-amd64.zip"
    $url = "https://www.python.org/ftp/python/$PythonVersion/python-$PythonVersion-embed-amd64.zip"
    Write-Host "下載 $url"
    Invoke-WebRequest -Uri $url -OutFile $zip -UseBasicParsing
    New-Item -ItemType Directory -Force $pyDir | Out-Null
    Expand-Archive -Path $zip -DestinationPath $pyDir -Force
    Remove-Item $zip -Force
    # embeddable 版用 pythonXY._pth 鎖定 sys.path；開啟 site 讓之後需要時可用 pip 裝套件
    Get-ChildItem $pyDir -Filter 'python*._pth' | ForEach-Object {
        (Get-Content $_.FullName) -replace '^#\s*import site', 'import site' | Set-Content $_.FullName -Encoding ascii
    }
    Write-Host "Python $PythonVersion 已安裝到 $pyDir"
}

if ($WithClaude) {
    $src = (Get-Command claude -ErrorAction SilentlyContinue).Source
    if (-not $src) { throw "找不到 claude 指令，無法複製" }
    if ($src -notlike '*.exe') { throw "claude 不是單一執行檔 ($src)，請改用原生安裝版" }
    New-Item -ItemType Directory -Force $binDir | Out-Null
    Copy-Item $src (Join-Path $binDir 'claude.exe') -Force
    Write-Host "已複製 $src -> $binDir"
}

Write-Host "`n完成。執行 start.bat 啟動；執行 pack.ps1 打包成 zip。"
