@echo off
if "%~1"=="" goto desktop
if /I "%~1"=="gui" goto desktopArgs
if /I "%~1"=="desktop" goto desktopArgs
"%~dp0python\python.exe" -B -X utf8 -m sharebus_cli %*
exit /b %errorlevel%
:desktopArgs
if "%~2"=="" goto desktop
if /I not "%~2"=="--workspace" exit /b 2
if "%~3"=="" exit /b 2
start "" "%~dp0ShareBus.exe" --workspace "%~3"
exit /b %errorlevel%
:desktop
start "" "%~dp0ShareBus.exe"
exit /b %errorlevel%
