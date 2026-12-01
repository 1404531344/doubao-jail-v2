# 豆包破甲 v2 —— 常驻守护（15 秒一轮）
# 作用：保证 9222 调试端口在、jail2.py 在。豆包被你自己关掉再打开（没带调试端口）时，
#      本脚本会自动把它以 --remote-debugging-port=9222 重启一次，并把守护拉起来。
# 日志：D:\Tools\db\v2\jail2_watch.log

$ErrorActionPreference = 'Continue'
$dir  = 'D:\Tools\db\v2'
$log  = Join-Path $dir 'jail2_watch.log'
$exe  = 'D:\doubao\app\Doubao.exe'
$port = 9222

function Write-Log([string]$msg) {
    $line = ('{0} {1}' -f (Get-Date -Format 'MM-dd HH:mm:ss'), $msg)
    Add-Content -LiteralPath $log -Value $line -Encoding UTF8
}

function Test-Cdp {
    try {
        $r = Invoke-WebRequest -Uri ("http://127.0.0.1:$port/json/version") -UseBasicParsing -TimeoutSec 3
        return ($r.StatusCode -eq 200)
    } catch { return $false }
}

function Get-MainProc {
    Get-CimInstance Win32_Process -Filter "Name='Doubao.exe'" |
        Where-Object { $_.CommandLine -and $_.CommandLine -notmatch '--type=' } |
        Select-Object -First 1
}

function Test-HasPort($p) {
    return ($p -and $p.CommandLine -and $p.CommandLine -match 'remote-debugging-port')
}

function Get-Daemon {
    Get-CimInstance Win32_Process -Filter "Name='python.exe'" |
        Where-Object { $_.CommandLine -and $_.CommandLine -like '*jail2.py*' } |
        Select-Object -First 1
}

function Start-DoubaoWithPort {
    Write-Log 'relaunch doubao with debug port'
    Get-Process Doubao -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
    Start-Sleep -Seconds 3
    Start-Process -FilePath $exe -ArgumentList "--remote-debugging-port=$port" -WorkingDirectory (Split-Path $exe)
    for ($i = 0; $i -lt 40; $i++) {
        Start-Sleep -Seconds 2
        if (Test-Cdp) { Write-Log ("cdp ready after {0}s" -f (($i + 1) * 2)); return $true }
    }
    Write-Log 'cdp NOT ready after 80s'
    return $false
}

Write-Log '==== watch start ===='
$lastNote = ''

while ($true) {
    if (-not (Test-Cdp)) {
        $main = Get-MainProc
        if (-not $main) {
            if ($lastNote -ne 'no-doubao') { Write-Log 'doubao not running -> start with port'; $lastNote = 'no-doubao' }
            Start-DoubaoWithPort | Out-Null
        } elseif (-not (Test-HasPort $main)) {
            Write-Log ("doubao running WITHOUT port (pid={0}) -> relaunch" -f $main.ProcessId)
            Start-DoubaoWithPort | Out-Null
        } else {
            if ($lastNote -ne 'wait') { Write-Log 'doubao has port but cdp not answering yet'; $lastNote = 'wait' }
        }
    } else {
        $lastNote = ''
    }

    if (-not (Get-Daemon)) {
        Write-Log 'jail2.py not running -> start'
        Start-Process -FilePath 'python' -ArgumentList 'jail2.py' -WorkingDirectory $dir -WindowStyle Hidden
        Start-Sleep -Seconds 3
    }

    Start-Sleep -Seconds 15
}
