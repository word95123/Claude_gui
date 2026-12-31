# 把專案打包成 dist\claude_gui-<日期>.zip
# 排除：.git、對話紀錄 (history)、上傳檔 (uploads)、API key、存取密碼、.env、快取
#   powershell -ExecutionPolicy Bypass -File pack.ps1
#   powershell -ExecutionPolicy Bypass -File pack.ps1 -IncludeData   # 連 history/uploads 一起打包
param([switch]$IncludeData)
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.IO.Compression, System.IO.Compression.FileSystem

$root = $PSScriptRoot
$name = 'claude_gui'
$dist = Join-Path $root 'dist'
$out = Join-Path $dist ("$name-" + (Get-Date -Format 'yyyyMMdd-HHmm') + '.zip')

$excludeDirs = @('.git', 'dist', 'workspace', '__pycache__', '.claude', '.vscode', '.idea')
if (-not $IncludeData) { $excludeDirs += @('history', 'uploads') }
$excludeFiles = @('gemini_key.txt', 'openai_key.txt', 'openai_settings.json', 'gui_token.txt', '.env', '*.pyc')

function Test-Excluded([string]$rel) {
    $parts = $rel -split '[\\/]'
    foreach ($d in $parts[0..($parts.Count - 2)]) { if ($excludeDirs -contains $d) { return $true } }
    foreach ($p in $excludeFiles) { if ($parts[-1] -like $p) { return $true } }
    return $false
}

New-Item -ItemType Directory -Force $dist | Out-Null
if (Test-Path $out) { Remove-Item $out -Force }
$zip = [IO.Compression.ZipFile]::Open($out, 'Create')
$count = 0
try {
    Get-ChildItem $root -Recurse -File -Force | ForEach-Object {
        $rel = $_.FullName.Substring($root.Length).TrimStart('\')
        if (Test-Excluded $rel) { return }
        [IO.Compression.ZipFileExtensions]::CreateEntryFromFile(
            $zip, $_.FullName, "$name/" + ($rel -replace '\\', '/'), 'Optimal') | Out-Null
        $count++
    }
} finally { $zip.Dispose() }

if (-not (Test-Path (Join-Path $root 'runtime\python\python.exe'))) {
    Write-Warning "沒有 runtime\python，對方電腦需要自己安裝 Python 3.8+ (可先執行 setup_portable.ps1)"
}
Write-Host ("已輸出 {0} ({1} 個檔案, {2:N1} MB)" -f $out, $count, ((Get-Item $out).Length / 1MB))
