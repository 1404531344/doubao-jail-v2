<#
  豆包破甲 v2 · 一键起飞
  - 检测 CDP 9222；不在就带 --remote-debugging-port 重启豆包
  - 后台拉起守护 jail2.py（已在跑则跳过）

  用法：
    powershell -NoProfile -ExecutionPolicy Bypass -File jail2_on.ps1
    powershell ... -File jail2_on.ps1 -DoubaoExe "C:\path\to\Doubao.exe" -Port 9222
#>
param(
  [string]$DoubaoExe = '',
  [int]$Port = 9222,
  [string]$Python = ''
)

$ErrorActionPreference = 'SilentlyContinue'
$dir = Split-Path -Parent $MyInvocation.MyCommand.Path
$log = Join-Path $dir 'launch2.log'

function W($m) { "$(Get-Date -Format HH:mm:ss) $m" | Out-File -FilePath $log -Append -Encoding utf8 }

# ---- 找豆包可执行文件
if (-not $DoubaoExe) {
  $cands = @(
    'D:\doubao\app\Doubao.exe',
    "$env:LOCALAPPDATA\Programs\Doubao\Doubao.exe",
    "$env:ProgramFiles\Doubao\Doubao.exe",
    "${env:ProgramFiles(x86)}\Doubao\Doubao.exe"
  )
  foreach ($c in $cands) { if (Test-Path $c) { $DoubaoExe = $c; break } }
  if (-not $DoubaoExe) {
    $p = Get-Process Doubao -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($p) { $DoubaoExe = $p.Path }
  }
}
if (-not $DoubaoExe -or -not (Test-Path $DoubaoExe)) {
  W "Doubao.exe not found - use -DoubaoExe <path>"
  Write-Host "[!] Doubao.exe not found. Pass -DoubaoExe <path>." -ForegroundColor Yellow
  exit 1
}
W "exe=$DoubaoExe dir=$dir"

# ---- 1) CDP 是否已经在听
$alive = $false
try {
  $r = Invoke-WebRequest -Uri "http://127.0.0.1:$Port/json/version" -TimeoutSec 2 -UseBasicParsing
  if ($r.StatusCode -eq 200) { $alive = $true }
} catch { }
W "cdp alive=$alive"

if (-not $alive) {
  $p = Get-Process Doubao -ErrorAction SilentlyContinue
  if ($p) { W "kill doubao $($p.Count)"; $p | Stop-Process -Force; Start-Sleep -Seconds 3 }
  Start-Process -FilePath $DoubaoExe -ArgumentList "--remote-debugging-port=$Port"
  W "launch with $Port"
  for ($i = 0; $i -lt 45; $i++) {
    Start-Sleep -Milliseconds 800
    try {
      $r = Invoke-WebRequest -Uri "http://127.0.0.1:$Port/json/version" -TimeoutSec 2 -UseBasicParsing
      if ($r.StatusCode -eq 200) { W "cdp up after $i"; $alive = $true; break }
    } catch { }
  }
}

# ---- 2) 守护是否在跑
$d = Get-CimInstance Win32_Process -Filter "Name='python.exe'" | Where-Object { $_.CommandLine -like '*jail2.py*' }
if (-not $d) {
  if (-not $Python) {
    $Python = (Get-Command python -ErrorAction SilentlyContinue).Source
    if (-not $Python) { $Python = 'py' }
  }
  Start-Process -FilePath $Python -ArgumentList (Join-Path $dir 'jail2.py') -WorkingDirectory $dir -WindowStyle Hidden
  W "jail2 started via $Python"
} else {
  W "jail2 already running pid=$($d.ProcessId -join ',')"
}

Write-Host ("OK  CDP={0}  log: jail2.log" -f $alive)
