@echo off
title KeymouseGo 可视化版（调试）
cd /d "%~dp0"
set "PYTHONPATH="
set "PY=C:/Users/Administrator/.workbuddy/binaries/python/versions/3.13.12/python.exe"
if not exist "%PY%" set "PY=python"

if not exist ".venv\Scripts\python.exe" (
    echo 请先运行一次 启动.bat 完成环境安装。
    pause
    exit /b 1
)

echo 正在以前台模式启动，报错信息会直接显示在这里...
".venv\Scripts\python.exe" KeymouseGo.py
echo.
echo 程序已退出。如果有报错，请把上面的内容截图。
pause
