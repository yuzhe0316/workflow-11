@echo off
chcp 936 >nul
setlocal EnableExtensions
pushd "%~dp0" || (echo 无法进入脚本所在目录 & pause & exit /b 1)

set "PORT=%~1"
if not defined PORT set "PORT=8765"

set "PY=python"
where python >nul 2>nul || (where py >nul 2>nul && set "PY=py -3")
where python >nul 2>nul || where py >nul 2>nul || (echo [X] 没找到 Python，请先安装 Python 3.10+ 并在安装时勾选 Add Python to PATH & popd & pause & exit /b 1)

echo ==========================================================
echo    第 11 组 · 多智能体软件工程工作台
echo    一键演示：重置四条运行 + 启动服务 + 打开浏览器
echo ==========================================================
echo.

netstat -ano | findstr ":%PORT%" | findstr "LISTENING" >nul
if not errorlevel 1 (
    echo [提示] 端口 %PORT% 已经被占用。
    echo        可能上次的演示窗口还开着，先关掉它；
    echo        或者换个端口运行：  启动演示.cmd 8788
    echo.
    popd
    pause
    exit /b 1
)

echo [1/3] 生成演示数据（正常走通 / 门禁阻塞 / 人工裁决 / 断点恢复）...
%PY% -X utf8 scripts\prepare_demo.py --prepare-only
if errorlevel 1 (
    echo.
    echo [X] 演示数据生成失败，请往上翻看报错信息。
    popd
    pause
    exit /b 1
)
echo.

echo [2/3] 启动工作台（端口 %PORT%）...
start "第11组演示服务 - 关闭本窗口即停止" cmd /k "%PY% -X utf8 app.py --db data\demo.sqlite3 --port %PORT%"
echo.

echo [3/3] 打开浏览器...
timeout /t 3 /nobreak >nul
start "" "http://127.0.0.1:%PORT%/"
echo.
echo ----------------------------------------------------------
echo  已启动。左侧应能看到四条运行：
echo    演示1·正常走通   演示2·门禁阻塞
echo    演示3·人工裁决   演示4·断点恢复
echo.
echo  演示服务跑在另一个窗口里，关掉它就是停止服务。
echo  浏览器若显示打不开，等两秒按 F5。
echo ----------------------------------------------------------
echo.
popd
pause
exit /b 0
