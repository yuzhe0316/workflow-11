# Install the verified portable build for this user only.
[CmdletBinding()]
param([switch]$WithProjects)
$ErrorActionPreference = 'Stop'

function Set-HeliuShortcutIdentity([string]$Path, [string]$Destination) {
    # WScript.Shell cannot set System.AppUserModel.ID. Use the Windows property
    # store so pinning the shortcut groups it with the running Electron window.
    if (-not ('HeliuShortcut' -as [type])) {
        Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
using System.Runtime.InteropServices.ComTypes;
public static class HeliuShortcut {
    [StructLayout(LayoutKind.Sequential)]
    struct Key { public Guid format; public uint id; }
    [StructLayout(LayoutKind.Explicit, Size = 24)]
    struct Value {
        [FieldOffset(0)] public ushort type;
        [FieldOffset(8)] public IntPtr text;
    }
    [ComImport, Guid("886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    interface IPropertyStore {
        void GetCount(out uint count);
        void GetAt(uint index, out Key key);
        void GetValue(ref Key key, out Value value);
        void SetValue(ref Key key, ref Value value);
        void Commit();
    }
    [ComImport, Guid("00021401-0000-0000-C000-000000000046")]
    class ShellLink {}
    public static void SetAppId(string path, string destination, string id) {
        var key = new Key { format = new Guid("9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3"), id = 5 };
        var link = new ShellLink();
        var file = (IPersistFile)link;
        var store = (IPropertyStore)link;
        var value = new Value { type = 31, text = Marshal.StringToCoTaskMemUni(id) };
        try {
            file.Load(path, 2);
            store.SetValue(ref key, ref value);
            // Persist to a new file. The source may still be memory mapped by Explorer.
            file.Save(destination, true);
        } finally {
            Marshal.FreeCoTaskMem(value.text);
            Marshal.ReleaseComObject(link);
        }
    }
}
'@
    }
    [HeliuShortcut]::SetAppId($Path, $Destination, 'Heliu.Workbench')
}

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
[void][Runtime.InteropServices.Marshal]::ReleaseComObject($shortcut)
$transaction = [Guid]::NewGuid().ToString('N')
$staging = Join-Path $build "shortcut-$transaction"
[void][IO.Directory]::CreateDirectory($staging)
$draft = Join-Path $staging 'launch.lnk'
$ready = Join-Path $staging 'ready.lnk'
$shortcut = $shell.CreateShortcut($draft)
$shortcut.TargetPath = $exe
$shortcut.WorkingDirectory = $folder
$shortcut.IconLocation = (Join-Path $folder 'resources\app\heliu.ico') + ',0'
$shortcut.Arguments = ''
$shortcut.Description = '合流 · 多智能体软件工程工作台'
$shortcut.Save()
[void][Runtime.InteropServices.Marshal]::ReleaseComObject($shortcut)
Set-HeliuShortcutIdentity $draft $ready
if (Test-Path -LiteralPath $link) {
    $existing = $shell.CreateShortcut($link)
    $owned = $existing.TargetPath.StartsWith(($program + '\'), [StringComparison]::OrdinalIgnoreCase)
    [void][Runtime.InteropServices.Marshal]::ReleaseComObject($existing)
    if (-not $owned) { throw '桌面快捷方式已更改，未替换。' }
    [IO.File]::Replace($ready, $link, (Join-Path $staging 'previous.lnk'))
} else {
    [IO.File]::Move($ready, $link)
}
if (Get-Process -Name 'Heliu' -ErrorAction SilentlyContinue) {
    Write-Warning '合流仍在运行。退出所有合流窗口后再打开新快捷方式，即可使用新版。'
}
Write-Output $link
Write-Output $exe
