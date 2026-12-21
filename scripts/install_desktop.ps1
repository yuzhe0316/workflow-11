# Install the verified portable build for this user only.
[CmdletBinding()]
param([switch]$WithProjects)
$ErrorActionPreference = 'Stop'

function Set-HeliuShortcutIdentity([string]$Path, [string]$Destination) {
    # WScript.Shell cannot set System.AppUserModel.ID. Use the Windows property
    # store so pinning the shortcut groups it with the running Electron window.
    if (-not ('HeliuDesktopShortcut' -as [type])) {
        Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
using System.Runtime.InteropServices.ComTypes;
public static class HeliuDesktopShortcut {
    [DllImport("shell32.dll", ExactSpelling=true, CharSet=CharSet.Unicode)]
    static extern void SHChangeNotify(int change, uint flags, string path, IntPtr unused);
    public static void Notify(string path, bool replaced) {
        // SHCNE_UPDATEITEM or SHCNE_CREATE, SHCNF_PATHW | SHCNF_FLUSHNOWAIT.
        SHChangeNotify(replaced ? 0x2000 : 0x0002, 0x2005, path, IntPtr.Zero);
    }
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
    [HeliuDesktopShortcut]::SetAppId($Path, $Destination, 'cn.heliu.Workbench.Desktop')
}

function Test-HeliuShortcutTarget([string]$Path) {
    if (-not (Test-Path -LiteralPath $Path)) { return $true }
    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) { return $false }
    $existing = $shell.CreateShortcut($Path)
    try {
        $target = $existing.TargetPath
        return ($target -and $target.StartsWith(($program + '\'), [StringComparison]::OrdinalIgnoreCase) -and
                [IO.Path]::GetFileName($target) -eq 'Heliu.exe')
    } finally {
        [void][Runtime.InteropServices.Marshal]::ReleaseComObject($existing)
    }
}

function Install-HeliuShortcut([string]$Source, [string]$Path, [string]$Backup) {
    $replaced = Test-Path -LiteralPath $Path
    if ($replaced) {
        if (-not (Test-HeliuShortcutTarget $Path)) { throw "快捷方式已更改，未替换 $Path" }
        [IO.File]::Replace($Source, $Path, $Backup)
    } else {
        [IO.File]::Move($Source, $Path)
    }
    [HeliuDesktopShortcut]::Notify($Path, $replaced)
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
if (-not (Test-HeliuShortcutTarget $link)) {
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
Install-HeliuShortcut $ready $link (Join-Path $staging 'previous.lnk')
# Register the same AppUserModelID, name and icon where Windows resolves taskbar groups.
# Leave pinned items and other applications' shortcuts untouched.
try {
    $programs = [Environment]::GetFolderPath('Programs', 'Create')
    $menu = Join-Path $programs '合流.lnk'
    if (-not (Test-HeliuShortcutTarget $menu)) {
        $menu = Join-Path $programs '合流工作台.lnk'
    }
    $menuDraft = Join-Path $staging 'menu.lnk'
    [IO.File]::Copy($link, $menuDraft)
    Install-HeliuShortcut $menuDraft $menu (Join-Path $staging 'previous-menu.lnk')
} catch {
    Write-Warning "已安装桌面快捷方式，开始菜单快捷方式未更新。$($_.Exception.Message)"
}
if (Get-Process -Name 'Heliu' -ErrorAction SilentlyContinue) {
    Write-Warning '合流仍在运行。退出所有合流窗口后再打开新快捷方式，即可使用新版。'
}
Write-Output $link
Write-Output $exe
