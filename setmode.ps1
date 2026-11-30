param([Parameter(Mandatory=$true)][ValidateSet('0','1','2')][string]$Mode)
# 0 = 护甲 OFF / 2 = 智能（默认）/ 1 = 全开（无限制）
$p = 'D:\Tools\db\v2\mode.txt'
[IO.File]::WriteAllText($p, $Mode, (New-Object System.Text.UTF8Encoding($false)))
Write-Host ("mode -> {0}  (0=OFF 2=SMART 1=FULL)" -f $Mode)
