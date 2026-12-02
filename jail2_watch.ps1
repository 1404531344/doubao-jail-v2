# 豆包破甲 v2 —— 常驻守护（15 秒一轮，**不会自己启动豆包**）
#
# 2026-12-03 改版原因：旧版发现"豆包在跑但没调试端口"就强杀重启，用户主动关掉豆包后
# 又被拉起来，桌面底部栏一直冒出豆包。现在默认什么都不做，只做两件安全的事：
#   1) 9222 通、但 jail2.py 不在 → 把守护拉起来（纯粹是后台 python，不起窗口）
#   2) 9222 不通 → 只在日志里记一次，不碰豆包
#
# 想恢复"自动带端口重启豆包"，在 D:\Tools\db\v2 下建一个空文件 watch_autorestart 即可。
# 想整体暂停本脚本，建一个空文件 watch_off。
# 日志：D:\Tools\db\v2\jail2_watch.log

$ErrorActionPreference = 'Continue'
$dir  = 'D:\Tools\db\v2'
$log  = Join-Path $dir 'jail2_watch.log'
$exe  = 'D:\doubao\app\Doubao.exe'
$port = 9222
$autoRestartFlag = Join-Path $dir 'watch_autorestart'
$pauseFlag       = Join-Path $dir 'watch_off'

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

function Get-Daemon {
    Get-CimInstance Win32_Process -Filter "Name='python.exe'" |
        Where-Object { $_.CommandLine -and $_.CommandLine -like '*jail2.py*' } |
        Select-Object -First 1
}

function Start-DoubaoWithPort {
    Write-Log 'AUTORESTART doubao with debug port'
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

Write-Log '==== watch start (mode: never auto-start doubao) ===='
$lastNote = ''

while ($true) {
    if (Test-Path -LiteralPath $pauseFlag) {
        if ($lastNote -ne 'paused') { Write-Log 'paused by watch_off'; $lastNote = 'paused' }
        Start-Sleep -Seconds 15
        continue
    }

    if (Test-Cdp) {
        $lastNote = ''
        if (-not (Get-Daemon)) {
            Write-Log 'cdp ok but jail2.py missing -> start daemon'
            Start-Process -FilePath 'python' -ArgumentList 'jail2.py' -WorkingDirectory $dir -WindowStyle Hidden
            Start-Sleep -Seconds 3
        }
    } else {
        # 9222 不通：豆包没开、或开了但没带调试端口。默认什么都不做，只在状态变化时记一行。
        if (Test-Path -LiteralPath $autoRestartFlag) {
            Start-DoubaoWithPort | Out-Null
        } else {
            $hasDoubao = [bool](Get-Process Doubao -ErrorAction SilentlyContinue)
            $note = 'not-running'
            if ($hasDoubao) { $note = 'no-port' }
            if ($lastNote -ne $note) {
                Write-Log ("cdp down ({0}); not touching doubao (create 'watch_autorestart' to change)" -f $note)
                $lastNote = $note
            }
        }
    }

    Start-Sleep -Seconds 15
}
