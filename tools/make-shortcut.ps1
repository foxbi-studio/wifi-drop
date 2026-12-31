# 码传 make-shortcut.ps1 —— 在桌面建一个图标正确的快捷方式
# 用法（用 pwsh 7 跑）：& .\tools\make-shortcut.ps1
# 说明：早期版本的快捷方式把图标指到了 "码传.exe,0"，而 PyInstaller 打进去的图标组 ID 是 1，
#       取 0 取不到，Windows 就退回"白窗口+小齿轮"的空白程序图标。
#       这里一律把图标指向 assets\app.ico（内含 16~256 多档），exe 或目录搬家后重跑一次即可。
$ErrorActionPreference = 'Stop'

$root = Split-Path -Parent $PSScriptRoot
$exe = Join-Path $root 'dist\码传.exe'
if (-not (Test-Path -LiteralPath $exe)) {
    throw "还没打包：先跑 .\build.ps1 得到 dist\码传.exe"
}

$ico = Join-Path $root 'assets\app.ico'
$iconArg = if (Test-Path -LiteralPath $ico) { "$ico,0" } else { "$exe,0" }

$desktop = [Environment]::GetFolderPath('Desktop')
$lnk = Join-Path $desktop '码传.lnk'

$ws = New-Object -ComObject WScript.Shell
$sc = $ws.CreateShortcut($lnk)
$sc.TargetPath = $exe
$sc.WorkingDirectory = Split-Path -Parent $exe
$sc.IconLocation = $iconArg
$sc.Description = '码传 · 手机扫码传文件'
$sc.Save()

Write-Host "已就绪：$lnk"
Write-Host "  目标：$exe"
Write-Host "  图标：$iconArg"

# 让资源管理器丢掉旧图标缓存
try { & ie4uinit.exe -show | Out-Null } catch { }
