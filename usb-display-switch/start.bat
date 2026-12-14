@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo 启动 USB-显示器联动守护程序 (关闭窗口即停止)
echo.
python agent.py config.json
pause
