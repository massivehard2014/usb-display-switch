@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

rem ---- 查找 MinGW (优先 PATH, 其次 scoop 默认位置) ----
set "GCC="
where gcc.exe >nul 2>nul && for /f "delims=" %%i in ('where gcc.exe') do if not defined GCC set "GCC=%%i"
if not defined GCC if exist "C:\Users\Dan\scoop\apps\mingw\current\bin\gcc.exe" set "GCC=C:\Users\Dan\scoop\apps\mingw\current\bin\gcc.exe"
if not defined GCC (
  echo [错误] 找不到 gcc.exe
  echo        请安装 MinGW-w64 并加入 PATH, 或 scoop install mingw
  pause
  exit /b 1
)
for %%i in ("%GCC%") do set "BINDIR=%%~dpi"
set "WINDRES=%BINDIR%windres.exe"
if not exist "%WINDRES%" (
  echo [错误] 找不到 windres.exe: %WINDRES%
  pause
  exit /b 1
)
echo 使用编译器: %GCC%

echo 编译资源...
"%WINDRES%" -i resource.rc -o resource.o
if errorlevel 1 goto FAIL

echo 编译...
"%GCC%" -municode -Os -s -Wall -ffunction-sections -fdata-sections ^
  -Wl,--gc-sections -Wl,--subsystem,windows ^
  main.c resource.o -o "USB显示切换.exe" ^
  -luser32 -lshell32 -ladvapi32 -lsetupapi -ldxva2
if errorlevel 1 goto FAIL

echo.
echo 编译成功!
for %%F in ("USB显示切换.exe") do echo 大小: %%~zF 字节
del /q resource.o 2>nul
pause
endlocal
exit /b 0

:FAIL
echo [编译失败]
del /q resource.o 2>nul
pause
endlocal
exit /b 1
