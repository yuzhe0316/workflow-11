@echo off
setlocal EnableExtensions
pushd "%~dp0" || exit /b 1
set "ELECTRON_RUN_AS_NODE="
set "HELIU_PY=dist\Heliu-win32-x64\resources\python\pythonw.exe"
if exist "%HELIU_PY%" if exist "dist\Heliu-win32-x64\Heliu.exe" (
    start "" "%HELIU_PY%" -I -B -X utf8 "%~dp0scripts\launch_desktop.py"
    if errorlevel 1 goto failed
    goto done
)
chcp 65001 >nul
echo 正在准备合流桌面版，首次运行需要下载运行环境，请稍候。
where py.exe >nul 2>&1
if errorlevel 1 (
    python.exe -I -B -X utf8 scripts\launch_desktop.py
) else (
    py.exe -3 -I -B -X utf8 scripts\launch_desktop.py
)
if errorlevel 1 goto failed
:done
popd
exit /b 0
:failed
chcp 65001 >nul
echo 无法启动。请检查网络和 Python 3.11 或更高版本，或使用便携版 Heliu.exe。
popd
pause
exit /b 1
