# 码传 build.ps1 —— 一键打出单文件 exe
$ErrorActionPreference = 'Stop'

$root = $PSScriptRoot
$py   = Join-Path $root '.venv\Scripts\python.exe'

if (-not (Test-Path -LiteralPath $py)) {
    throw "虚拟环境缺失：先创建 .venv 并安装 pyinstaller / pillow / qrcode"
}

$icon = Join-Path $root 'assets\app.ico'
if (Test-Path -LiteralPath $icon) {
    $iconArg = @('--icon', $icon)
} else {
    $iconArg = @()
}

& $py -m PyInstaller `
    --noconfirm --clean --onefile --windowed `
    --name MaChuan `
    @iconArg `
    --add-data (Join-Path $root 'web;web') `
    --add-data (Join-Path $root 'assets;assets') `
    --distpath (Join-Path $root 'dist') `
    --workpath (Join-Path $root 'build') `
    --specpath (Join-Path $root 'build') `
    (Join-Path $root 'main.py')

if ($LASTEXITCODE -ne 0) { throw "PyInstaller 打包失败，退出码 $LASTEXITCODE" }

$raw = Join-Path $root 'dist\MaChuan.exe'
$out = Join-Path $root 'dist\码传.exe'
Copy-Item -LiteralPath $raw -Destination $out -Force

$mb = [math]::Round((Get-Item -LiteralPath $out).Length / 1MB, 1)
Write-Host "已生成：$out（$mb MB）"
