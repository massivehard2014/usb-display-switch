@echo off
chcp 65001 >nul
cd /d "%~dp0"

echo ============================================
echo 1/2 检查 Python
echo ============================================
where python >nul 2>nul
if %errorlevel%==0 (
    python --version
    goto HAVE_PY
)
where py >nul 2>nul
if %errorlevel%==0 (
    py --version
    goto HAVE_PY
)
echo [错误] 没有找到 Python。请先安装 Python 3.9-3.12:
echo   https://www.python.org/downloads/
echo 安装时务必勾选 "Add Python to PATH"。
pause
exit /b 1

:HAVE_PY
echo.
echo ============================================
echo 2/2 安装依赖 monitorcontrol
echo ============================================
python -m pip install --upgrade pip
python -m pip install monitorcontrol
if %errorlevel%==0 (
    echo.
    echo 安装完成。运行 probe.bat 做探测。
) else (
    echo.
    echo [错误] 依赖安装失败, 检查网络或代理设置。
)
pause
