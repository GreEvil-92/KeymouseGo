@echo off
title KeymouseGo 可视化版
cd /d "%~dp0"

rem 去掉全局 PYTHONPATH 干扰（WorkBuddy 的 shim 会影响 pip 和程序运行）
set "PYTHONPATH="

rem 优先使用本机已有的 Python
set "PY=C:/Users/Administrator/.workbuddy/binaries/python/versions/3.13.12/python.exe"
if not exist "%PY%" set "PY=python"

"%PY%" -c "print(1)" >nul 2>nul
if errorlevel 1 (
    echo [错误] 没有找到可用的 Python，请先安装 Python 3.9 以上版本。
    pause
    exit /b 1
)

if not exist ".venv\Scripts\pythonw.exe" (
    echo 首次运行，正在创建运行环境，请稍等（需要联网，约 1-3 分钟）...
    "%PY%" -m venv .venv
    if not exist ".venv\Scripts\pythonw.exe" (
        echo [错误] 创建运行环境失败。
        pause
        exit /b 1
    )
    rem 依次尝试多个 pip 镜像，成功一个就继续
    set "INSTALL_OK="
    for %%M in (
        "https://mirrors.cloud.tencent.com/pypi/simple"
        "https://mirrors.aliyun.com/pypi/simple"
        "https://pypi.tuna.tsinghua.edu.cn/simple"
        "https://pypi.org/simple"
    ) do (
        if not defined INSTALL_OK (
            echo 尝试镜像 %%M ...
            ".venv\Scripts\python.exe" -m pip install -q --timeout 30 -i %%~M PySide6==6.9.1 qt-material loguru pyperclip pywin32
            if not errorlevel 1 set "INSTALL_OK=1"
        )
    )
    if not defined INSTALL_OK (
        echo [错误] 依赖安装失败，请检查网络后重新运行本文件。
        pause
        exit /b 1
    )
    echo 环境就绪！
)

start "" ".venv\Scripts\pythonw.exe" KeymouseGo.py
exit /b 0
