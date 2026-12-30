@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
echo ============================================================
echo   合流 Heliu v1.9.5 Windows 独立程序包一键合并与解压
echo ============================================================
echo [1/3] 正在合并 4 个分卷为 Heliu-1.9.5-win32-x64.zip ...
copy /b Heliu-1.9.5-win32-x64.zip.001+Heliu-1.9.5-win32-x64.zip.002+Heliu-1.9.5-win32-x64.zip.003+Heliu-1.9.5-win32-x64.zip.004 Heliu-1.9.5-win32-x64.zip >nul
if errorlevel 1 (
    echo [错误] 合并失败，请确认 .001 至 .004 四个分卷均在当前目录。
    pause
    exit /b 1
)
echo [2/3] 正在校验 SHA-256 完整性 ...
powershell -NoProfile -Command "$h=(Get-FileHash 'Heliu-1.9.5-win32-x64.zip' -Algorithm SHA256).Hash.ToLower(); if ($h -ne '7318dc8f289ecaec04c1a46c1f457b880820f18759c107587b23b51efe267b14') { Write-Host '[错误] 校验不匹配:' $h; exit 1 } else { Write-Host '[通过] SHA-256 校验一致:' $h }"
if errorlevel 1 (
    pause
    exit /b 1
)
echo [3/3] 正在解压到当前目录 Heliu-1.9.5-win32-x64 ...
powershell -NoProfile -Command "Expand-Archive -Path 'Heliu-1.9.5-win32-x64.zip' -DestinationPath 'Heliu-1.9.5-win32-x64' -Force"
if errorlevel 1 (
    echo [提示] 合并包已生成，请右键手动解压 Heliu-1.9.5-win32-x64.zip。
    pause
    exit /b 1
)
echo.
echo [完成] 已解压完成！请进入 Heliu-1.9.5-win32-x64\Heliu-win32-x64 双击 Heliu.exe 启动。
pause
