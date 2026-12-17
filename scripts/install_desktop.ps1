# Install the verified portable build for this user only.
[CmdletBinding()]
param([switch]$WithProjects)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$version = (Get-Content -LiteralPath (Join-Path $root 'desktop\package.json') -Raw -Encoding UTF8 | ConvertFrom-Json).version
$archive = Join-Path $root "dist\Heliu-$version-win32-x64.zip"
$hash = (Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash.Substring(0, 12)
$program = Join-Path $env:LOCALAPPDATA 'Programs\Heliu'
$build = Join-Path $program $hash
$folder = Join-Path $build 'Heliu-win32-x64'
$exe = Join-Path $folder 'Heliu.exe'
$desktop = [Environment]::GetFolderPath('DesktopDirectory')
$link = Join-Path $desktop '合流.lnk'
$shell = New-Object -ComObject WScript.Shell
$shortcut = $shell.CreateShortcut($link)
if ((Test-Path -LiteralPath $link) -and
    -not $shortcut.TargetPath.StartsWith(($program + '\'), [StringComparison]::OrdinalIgnoreCase)) {
    throw '已有其他同名桌面快捷方式，请先将它改名。'
}
if (-not (Test-Path -LiteralPath $build)) {
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    [System.IO.Compression.ZipFile]::ExtractToDirectory($archive, $build)
}
foreach ($item in 'Heliu.exe', 'resources\app\main.cjs', 'resources\app\heliu.ico',
                  'resources\python\python.exe', 'resources\app\backend\app.py') {
    if (-not (Test-Path -LiteralPath (Join-Path $folder $item) -PathType Leaf)) {
        throw "安装文件缺失 $item"
    }
}
if ($WithProjects) {
    $source = Join-Path $root 'data'
    $destination = Join-Path $env:LOCALAPPDATA 'Heliu\Data'
    & (Join-Path $folder 'resources\python\python.exe') -I -B -X utf8 (Join-Path $PSScriptRoot 'seed_desktop.py') $source $destination
    if ($LASTEXITCODE -ne 0) { throw '项目复制未完成，未更新桌面快捷方式。' }
}
$shortcut.TargetPath = $exe
$shortcut.WorkingDirectory = $folder
$shortcut.IconLocation = (Join-Path $folder 'resources\app\heliu.ico') + ',0'
$shortcut.Arguments = ''
$shortcut.Description = '合流 · 多智能体软件工程工作台'
$shortcut.Save()
Write-Output $link
Write-Output $exe
